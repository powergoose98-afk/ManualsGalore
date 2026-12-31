#!/usr/bin/env python3
"""Build a .manualpack from a digital PDF (real text, colour) using its bookmarks.
Usage: python3 tools/build_outline.py manual.pdf tools/meta/x.json packs/
The meta file names the pack and can add or replace section starts that bookmarks miss.
"""
import io, json, re, struct, subprocess, sys, tempfile, collections
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import pypdf
from PIL import Image
sys.path.insert(0, str(Path(__file__).parent))
from build_pack import PN, TORQUE, clean

def render(args):
    pdf, page, dpi, quality = args
    with tempfile.TemporaryDirectory() as d:
        subprocess.run(['pdftoppm','-r',str(dpi),'-f',str(page),'-l',str(page),'-singlefile','-png',pdf,d+'/p'], check=True, capture_output=True)
        out = io.BytesIO()
        Image.open(d+'/p.png').convert('RGB').save(out, 'WEBP', quality=quality, method=4)
        return out.getvalue()

def pdftext(pdf, *opts):
    return subprocess.run(['pdftotext',*opts,pdf,'-'], capture_output=True, check=True).stdout.decode('utf-8','replace').split('\f')

def main(pdf, metafile, outdir):
    meta = json.loads(Path(metafile).read_text())
    reader = pypdf.PdfReader(pdf)
    n = len(reader.pages)
    flat = []   # (depth, title, pdf page)
    def walk(items, depth):
        for x in items:
            if isinstance(x, list): walk(x, depth+1); continue
            try: page = reader.get_destination_page_number(x)
            except Exception: continue
            if page is not None and page >= 0: flat.append((depth, x.title, page+1))
    walk(reader.outline, 0)
    secs = {p: t for d, t, p in flat if d == 1 and p > 1}
    subs = {p: t for d, t, p in flat if d == 2}
    for p, t in meta.get('sections', {}).items(): secs[int(p)] = t
    for p, t in meta.get('subsections', {}).items(): subs[int(p)] = t

    layout, plain = pdftext(pdf, '-layout'), pdftext(pdf)
    pages, sec, sub, order = [], 'Front matter', '', 0
    service_end = meta.get('index_parts_before', n+1)
    for i in range(1, n+1):
        if i in secs: sec, sub, order = secs[i], '', 0
        if i in subs: order += 1; sub = f'{order:02d} {subs[i]}'
        if sec in meta.get('use_running_header', []):
            first = next((clean(l) for l in layout[i-1].splitlines() if l.strip()), '')
            if re.fullmatch(r'[A-Z][A-Z ,&\-()/]{6,60}', first): sub = first
        body = '\n'.join(clean(l) for l in plain[i-1].splitlines() if l.strip())
        pages.append({'pdf': i, 'p': None, 's': sec, 'u': sub, 't': body})

    parts, torques = collections.defaultdict(lambda: {'names': collections.Counter(), 'pages': set()}), []
    for k in range(min(service_end-1, n)):
        # torque tables read correctly in plain (column) order: header, label line(s), value
        labelled = []
        rows = [clean(l) for l in plain[k].splitlines() if l.strip()]
        for h, row in enumerate(rows):
            if row != 'TIGHTENING TORQUE': continue
            label = []
            for nxt in rows[h+1:h+14]:
                if TORQUE.search(nxt):
                    if not label or len(label) > 3: break
                    labelled.append((TORQUE.search(nxt)[0], f"{' '.join(label)}: {nxt}")); label = []
                elif nxt.startswith('('): continue
                elif nxt.endswith('.') or len(nxt) > 40 or nxt.startswith(('mmr','WARNING','NOTE')): break
                else: label.append(nxt)
        torques += [[k, t[:160]] for _, t in labelled]
        for line in layout[k].splitlines():
            for m in PN.finditer(line):
                num = ' '.join(m.groups())
                parts[num]['pages'].add(k)
                row = re.match(r'^\s*([A-Za-z][^.]{2,60}?)\s*\.[. ]{3,}$', line[:m.start()])
                if row: parts[num]['names'][clean(row[1])] += 1
            hit = TORQUE.search(line)
            if hit and not any(v == hit[0] for v, _ in labelled): torques.append([k, clean(line)[:160]])
    plist = [{'n': num, 'd': v['names'].most_common(1)[0][0] if v['names'] else '', 'pg': sorted(v['pages'])}
             for num, v in sorted(parts.items())]

    big = set(meta.get('high_res_pages', []))
    with ProcessPoolExecutor() as ex:
        imgs = list(ex.map(render, [(pdf, i, 250 if i in big else 120, 60 if i in big else 50) for i in range(1, n+1)], chunksize=4))
    pos = 0
    for pg, im in zip(pages, imgs):
        pg['o'], pg['l'] = pos, len(im); pos += len(im)
    head = {k: meta[k] for k in ('id','title','short')}
    idx = json.dumps({**head, 'pages': pages, 'parts': plist, 'torques': torques}, ensure_ascii=False).encode()
    Path(outdir).mkdir(parents=True, exist_ok=True)
    dest = Path(outdir)/f"{meta['id']}.manualpack"
    with open(dest,'wb') as f:
        f.write(b'MPK1' + struct.pack('<I', len(idx)) + idx)
        for im in imgs: f.write(im)
    print(dest.name, n, 'pages', len(plist), 'numbers', sum(1 for p in plist if p['d']), 'named', len(torques), 'torque lines', round(dest.stat().st_size/1e6,1), 'MB')

if __name__ == '__main__':
    if len(sys.argv) != 4: sys.exit(__doc__)
    main(*sys.argv[1:])
