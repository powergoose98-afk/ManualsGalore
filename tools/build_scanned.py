#!/usr/bin/env python3
"""Build a .manualpack from a scanned PDF (no text layer): OCR + a hand-made section map.
Needs poppler, tesseract, pypdf, Pillow.
Usage: python3 tools/build_scanned.py manual.pdf tools/meta/x.json packs/ [ocr-cache-dir]
"""
import json, re, struct, subprocess, sys, tempfile, collections
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path
import pypdf
sys.path.insert(0, str(Path(__file__).parent))
from build_pack import render, clean

PN = re.compile(r'(?<![0-9A-Z])(0[78][0-9A-Z]{3}|\d{5,6})\s?[-–—]{1,2}\s?([0-9A-Z]{7}|\d{3}\s?[-–—]\s?\d{3})(?![0-9A-Z])')
TORQUE = re.compile(r'\d\s*(?:N\s?[·•+\-.*°e]?\s?m|kg-m|ft-lb)\b')

def ocr(pdf, page, cache, psm=None):
    out = Path(cache)/(f'{page}.txt' if psm is None else f'{page}-psm{psm}.txt')
    if not out.exists():
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(['pdftoppm','-r','200','-gray','-f',str(page),'-l',str(page),'-singlefile','-png',pdf,d+'/p'], check=True)
            subprocess.run(['tesseract',d+'/p.png',str(out.with_suffix('')),'-c','preserve_interword_spaces=1']+([] if psm is None else ['--psm',str(psm)]), check=True, capture_output=True)
    return out.read_text(errors='replace')

def main(pdf, metafile, outdir, cache=None):
    meta = json.loads(Path(metafile).read_text())
    cache = cache or tempfile.mkdtemp(); Path(cache).mkdir(parents=True, exist_ok=True)
    n = len(pypdf.PdfReader(pdf).pages)
    with ThreadPoolExecutor(2) as ex:
        text = list(ex.map(lambda p: ocr(pdf, p, cache), range(1, n+1)))
    text = ['\n'.join(l for l in t.splitlines() if meta.get('strip','\0') not in l.lower()) for t in text]
    secs, pages = meta['sections'], []
    for i in range(1, n+1):
        sec = next((s for s in reversed(secs) if i >= s['start']), None)
        name, sub, label = 'FRONT MATTER', '', None
        if sec:
            k = i - sec['start'] + sec['label']
            name, label = sec['name'], f"{sec['num']}-{k}"
            begun = [t for t in sec['topics'] if t[1] <= k]
            if begun:   # topics that begin on the same page share one entry
                last = begun[-1][1]
                names = [t[0] for t in begun if t[1] == last]
                sub = f'{last:02d} ' + ' · '.join(names)
        body = '\n'.join(clean(l) for l in text[i-1].splitlines() if l.strip())
        pages.append({'pdf': i, 'p': label, 's': name, 'u': sub, 't': body})

    parts, torques = collections.defaultdict(lambda: {'names': collections.Counter(), 'pages': set()}), []
    for k, raw in enumerate(text):
        # spec tables: default OCR splits columns apart, so re-read those pages row by row
        if 'TORQUE VALUES' in raw.upper() and 'TORQUE VALUES' in pages[k]['t'].upper():
            raw = ocr(pdf, k+1, cache, psm=4)
        for line in raw.splitlines():
            fixed = re.sub(r'(?<=[0-9])O|O(?=[0-9])', '0', line)
            for m in PN.finditer(fixed):
                num = m[1] + '-' + re.sub(r'\s?[-–—]\s?', '-', m[2]).replace('O', '0')   # Honda numbers have no letter O
                parts[num]['pages'].add(k)
                cols = [c.strip(' .:|') for c in re.split(r'\s{3,}', fixed[:m.start()]) if c.strip(' .:|')]
                name = cols[-1] if cols else ''
                if re.match(r'[A-Z][A-Za-z]', name) and len(name) > 3 and not PN.search(name) and not name.lower().startswith('or '):
                    parts[num]['names'][name] += 1
            if TORQUE.search(line): torques.append([k, clean(line)[:160]])
    plist = [{'n': num, 'd': v['names'].most_common(1)[0][0] if v['names'] else '', 'pg': sorted(v['pages'])}
             for num, v in sorted(parts.items())]

    with ProcessPoolExecutor() as ex:
        imgs = list(ex.map(render, [(pdf, i+1, 'WIRING' in pages[i]['s']) for i in range(n)], chunksize=4))
    pos = 0
    for pg, im in zip(pages, imgs):
        pg['o'], pg['l'] = pos, len(im); pos += len(im)
    idx = json.dumps({'id': meta['id'], 'title': meta['title'], 'short': meta['short'],
                      'pages': pages, 'parts': plist, 'torques': torques}, ensure_ascii=False).encode()
    Path(outdir).mkdir(parents=True, exist_ok=True)
    dest = Path(outdir)/f"{meta['id']}.manualpack"
    with open(dest,'wb') as f:
        f.write(b'MPK1' + struct.pack('<I', len(idx)) + idx)
        for im in imgs: f.write(im)
    print(dest.name, n, 'pages', len(plist), 'numbers', sum(1 for p in plist if p['d']), 'named', len(torques), 'torque lines', round(dest.stat().st_size/1e6,1), 'MB')

if __name__ == '__main__':
    if len(sys.argv) not in (4, 5): sys.exit(__doc__)
    main(*sys.argv[1:])
