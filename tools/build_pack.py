#!/usr/bin/env python3
"""Turn a shop-manual PDF into .manualpack files for the Manual Search app.
Needs poppler (pdftotext, pdftoppm), pypdf, Pillow.
Usage: python3 tools/build_pack.py manual.pdf packs/
Layout: b'MPK1' + uint32 LE index length + UTF-8 JSON index + WebP page images.
"""
import io, json, re, struct, subprocess, sys, tempfile, collections
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import pypdf
from PIL import Image

DPI, QUALITY = 130, 45
PN = re.compile(r'(?<![\d.])([2-7]\d{2}) ?(\d{3}) ?(\d{3})(?!\d)')
TORQUE = re.compile(r'\d+(?:\.\d+)?\s*(?:N\s?[•·.\-*e°]\s?m)\b')
HDR = re.compile(r'S\s?u\s?b\s?s\s?e\s?c[\s\w]{0,8}?n\s*([0-9 ]{2,3})\s*\((.*)')

# the PDF's own bookmarks mislabel two RF engine sections; page headers say otherwise
SECTION_FIX = {('2008 SKID', '04 Engine (552)'): 'ENGINE (552)', ('2008 SKID', 'ENGINE (552)'): 'ENGINE (810 / V800)'}

def clean(s): return re.sub(r'\s+', ' ', s).strip()

def title_fix(s):
    s = clean(s).rstrip(' )I|»')
    s = re.sub(r'(?<=[A-Z]) ?1$', '', s)
    if s.count('(') > s.count(')'): s += ')'
    for a, b in (('50055','500SS'),('SOORI','800R'),('BOOR','800R'),('B OOR','800R'),('600 HO SOl','600 HO SDI'),
                 ('(501)1','(SDI)'),('(50)','(SDI)'),('vaoo','V800'),('VaOO','V800'),('V8DD','V800'),('(593 1','(593)'),('(59311','(593)'),
                 ('ENG INE','ENGINE'),('REMOVA LJINSTALLATION','REMOVAL/INSTALLATION'),('EX HAUST','EXHAUST'),('EXHAU ','EXHAUST '),
                 ('M AG NETO','MAGNETO'),('BOTTOM ENO','BOTTOM END'),('BOnOM','BOTTOM'),('(600 HO SD)','(600 HO SDI)'),
                 ('(SOOR)','(800R)'),('FU EL PU M P','FUEL PUMP'),('TANK/ ','TANK/'),('RE VERSE','REVERSE'),('LIG HTS','LIGHTS'),
                 ('DR IVE','DRIVE'),('DI AGRAMS','DIAGRAMS'),('lPV','LPV'),('CARBU (','CARBURETOR ('),('(593))','(593)')):
        s = s.replace(a, b)
    return s

def render(args):
    pdf, page, sharp = args
    dpi, q = (170, 60) if sharp else (DPI, QUALITY)
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(['pdftoppm','-r',str(dpi),'-gray','-f',str(page),'-l',str(page),'-singlefile','-png',pdf,d+'/p'], check=True)
        out = io.BytesIO()
        Image.open(d+'/p.png').convert('L').save(out, 'WEBP', quality=q, method=4)
        return out.getvalue()

def main(pdf, outdir):
    reader = pypdf.PdfReader(pdf)
    text = subprocess.run(['pdftotext','-layout',pdf,'-'], capture_output=True, check=True).stdout.decode('utf-8','replace').split('\f')
    n = len(reader.pages)
    top = reader.outline
    books = []   # (title, first page, [(section title, page)])
    for i, item in enumerate(top):
        if isinstance(item, list): continue
        kids = top[i+1] if i+1 < len(top) and isinstance(top[i+1], list) else []
        books.append((item.title, reader.get_destination_page_number(item),
                      [(k.title.replace('"','').upper(), reader.get_destination_page_number(k)) for k in kids if not isinstance(k, list)]))
    if not books: books = [(Path(pdf).stem, 0, [('MANUAL', 0)])]
    Path(outdir).mkdir(parents=True, exist_ok=True)

    for bi, (btitle, start, secs) in enumerate(books):
        end = books[bi+1][1] if bi+1 < len(books) else n
        # printed page number offset: most common (pdf index - footer number)
        offs = collections.Counter()
        for i in range(start, end):
            lines = [l for l in text[i].splitlines() if l.strip()]
            m = lines and re.search(r'(?:^|\s{3,})(\d{1,3})\s*$', lines[-1])
            if m: offs[i - int(m.group(1))] += 1
        off = offs.most_common(1)[0][0] if offs else start - 1
        pages, sub, secname = [], '', 'Front matter'
        for i in range(start, end):
            for t, p in secs:
                if p == i: secname, sub = SECTION_FIX.get((btitle[:9], t), t).replace('SYSrEM','SYSTEM'), ''
            raw = text[i] if i < len(text) else ''
            head = [l.strip() for l in raw.strip().splitlines()[:3]]
            for l in head:
                m = HDR.search(l)
                if m:
                    num = m.group(1).replace(' ','')[:2]
                    # keep the first spelling seen for each subsection number
                    if num and not sub.startswith(num+' '): sub = f'{num} {title_fix(m.group(2))}'
            body = '\n'.join(clean(l) for l in raw.splitlines() if l.strip())
            printed = i - off
            pages.append({'pdf': i+1, 'p': printed if printed > 0 else None, 's': secname, 'u': sub, 't': body})

        parts, torques = collections.defaultdict(lambda: {'names': collections.Counter(), 'pages': set()}), []
        for k, pg in enumerate(pages):
            raw = text[start+k]
            for line in raw.splitlines():
                for m in PN.finditer(line):
                    num = ' '.join(m.groups())
                    parts[num]['pages'].add(k)
                    # description only from table rows: "name ....... 420 876 081 ..... 90"
                    row = re.match(r'^\s*([A-Za-z][^.]{2,60}?)\s*\.[. ]{3,}$', line[:m.start()])
                    if row: parts[num]['names'][clean(row.group(1))] += 1
                if TORQUE.search(line): torques.append([k, clean(line)[:160]])
        plist = [{'n': num, 'd': v['names'].most_common(1)[0][0] if v['names'] else '', 'pg': sorted(v['pages'])}
                 for num, v in sorted(parts.items())]

        with ProcessPoolExecutor() as ex:
            imgs = list(ex.map(render, [(pdf, i+1, 'WIRING' in pages[i-start]['s']) for i in range(start, end)], chunksize=4))
        pos = 0
        for pg, im in zip(pages, imgs):
            pg['o'], pg['l'] = pos, len(im); pos += len(im)
        slug = re.sub(r'[^a-z0-9]+','-', btitle.lower()).strip('-')
        idx = json.dumps({'id': slug, 'title': btitle.title().replace('Rev/Xp','REV/XP').replace('Rev-Xp','REV-XP').replace('Rf ','RF '),
                          'pages': pages, 'parts': plist, 'torques': torques}, ensure_ascii=False).encode()
        dest = Path(outdir)/f'{slug}.manualpack'
        with open(dest,'wb') as f:
            f.write(b'MPK1' + struct.pack('<I', len(idx)) + idx)
            for im in imgs: f.write(im)
        print(dest.name, len(pages), 'pages', len(plist), 'part numbers', sum(1 for p in plist if p['d']), 'named',
              len(torques), 'torque lines', round(dest.stat().st_size/1e6,1), 'MB')

if __name__ == '__main__':
    if len(sys.argv) != 3: sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
