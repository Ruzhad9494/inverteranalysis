#!/usr/bin/env python3
"""Jana allplant/data/layout.js daripada PDF plant layout (design drawing, 1 halaman).

Cara guna (dari root repo):
    pip install pdfplumber
    python3 tools/build_layout_data.py "/laluan/ke/plant-layout.pdf"

Setiap kotak dalam drawing berlabel S-I-C-a/b:
  S = station, I = sub inverter, C = combiner box (CB), a/b = dua string yang digabung.
  Satu label = satu combine string = 2 string x 20 modul = 40 modul.

Apa yang skrip ini buat:
  1. Baca semua label dan kotak table. Satu table (rect ~53 x 5.2 pt) ada dua kotak label.
  2. Betulkan label yang salah tulis dalam drawing (senarai FIX, disahkan O&M pada 15/12/2026).
  3. Gambar dalam drawing (kotak kuning) = slot cadangan tambah modul, bukan string sedia ada.
  4. Semak jumlah combine string setiap station dengan legend "COMBINE STRING : N NOS" dan
     pastikan tiada label berulang. Kalau tak sepadan, skrip berhenti tanpa tulis output.
  5. Kira kedudukan label untuk peta: tengah bahagian terbesar setiap sub, dan ruang kosong
     tempat legend "CLUSTER N" dalam drawing untuk label station.
"""
import argparse
import collections
import json
import re
import sys

try:
    import pdfplumber
except ImportError:
    sys.exit('Perlu pdfplumber: pip install pdfplumber')

LBL = re.compile(r'^(\d)-(\d)-(\d)-(\d+)/(\d+)$')
# (label dalam drawing, x0, top, label betul). Kedudukan dalam pt, toleransi 3 pt.
FIX = [
    ('4-4-4-15/16', 21, 138, '4-3-4-15/16'),
    ('4-4-2-15/16', 332, 112, '4-4-1-15/16'),
    ('4-4-4-21/22', 503, 125, '4-4-3-21/22'),
    ('4-4-4-23/24', 503, 118, '4-4-3-23/24'),
    ('4-4-4-25/26', 503, 112, '4-4-3-25/26'),
]


def components(cs, gx=3.0, gy=2.5):
    """Kumpulan kotak yang bersambung (jarak <= gx mendatar, <= gy menegak). Terbesar dahulu."""
    par = list(range(len(cs)))

    def root(a):
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a
    for a in range(len(cs)):
        for b in range(a + 1, len(cs)):
            A, B = cs[a], cs[b]
            dx = max(0, max(A[0], B[0]) - min(A[0] + A[2], B[0] + B[2]))
            dy = max(0, max(A[1], B[1]) - min(A[1] + A[3], B[1] + B[3]))
            if dx <= gx and dy <= gy:
                par[root(a)] = root(b)
    g = collections.defaultdict(list)
    for a in range(len(cs)):
        g[root(a)].append(cs[a])
    return sorted(g.values(), key=len, reverse=True)


def bbox_mid(cs):
    x0, x1 = min(c[0] for c in cs), max(c[0] + c[2] for c in cs)
    y0, y1 = min(c[1] for c in cs), max(c[1] + c[3] for c in cs)
    return (x0 + x1) / 2, (y0 + y1) / 2


def free_rect(px, py, obs, band=3):
    """Ruang kosong di sekeliling titik (px, py): pancar ke kiri, kanan, atas dan bawah sampai kena kotak."""
    def ov(a0, a1, b0, b1):
        return a0 < b1 and b0 < a1
    row = [o for o in obs if ov(o[1], o[1] + o[3], py - band, py + band)]
    col = [o for o in obs if ov(o[0], o[0] + o[2], px - band, px + band)]
    L = max([o[0] + o[2] for o in row if o[0] + o[2] <= px], default=px - 30)
    R = min([o[0] for o in row if o[0] >= px], default=px + 30)
    U = max([o[1] + o[3] for o in col if o[1] + o[3] <= py], default=py - 15)
    D = min([o[1] for o in col if o[1] >= py], default=py + 15)
    return L, U, R, D


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('pdf', help='PDF plant layout, design drawing (1 halaman)')
    ap.add_argument('--out', default='allplant/data/layout.js')
    a = ap.parse_args()

    pg = pdfplumber.open(a.pdf).pages[0]
    # toleransi kecil: baris label hanya ~6.5 pt jarak, toleransi lalai akan campur dua baris
    words = pg.extract_words(x_tolerance=1.5, y_tolerance=1)
    labels = [w for w in words if LBL.match(w['text'])]
    rects = [(r['x0'], r['top'], r['x1'], r['bottom']) for r in pg.rects]

    fixed = []
    for old, fx, fy, new in FIX:
        hit = [w for w in labels if w['text'] == old and abs(w['x0'] - fx) <= 3 and abs(w['top'] - fy) <= 3]
        if len(hit) != 1:
            sys.exit(f'FIX tak jumpa tepat satu label {old} dekat ({fx},{fy}): {len(hit)}')
        hit[0]['text'] = new
        fixed.append([old, new])

    cells, seen = [], collections.Counter()
    for w in labels:
        s, i, c, sa, sb = map(int, LBL.match(w['text']).groups())
        cx, cy = (w['x0'] + w['x1']) / 2, (w['top'] + w['bottom']) / 2
        box = [r for r in rects if r[0] <= cx <= r[2] and r[1] <= cy <= r[3]]
        if not box:
            sys.exit(f'Label {w["text"]} tiada kotak table')
        x0, y0, x1, y1 = min(box, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))
        if x1 - x0 > 40:                      # table penuh: dua kotak, pilih separuh yang ada label
            mid = (x0 + x1) / 2
            x0, x1 = (x0, mid) if cx < mid else (mid, x1)
        cells.append([round(x0, 1), round(y0, 1), round(x1 - x0, 1), round(y1 - y0, 1), s, i, c, sa])
        seen[w['text']] += 1
    dup = {k: v for k, v in seen.items() if v > 1}
    if dup:
        sys.exit(f'Label berulang selepas FIX: {dup}')

    # slot cadangan tambah modul (gambar kotak kuning): pecah ikut grid kotak
    slots = []
    for im in pg.images:
        w, h = im['x1'] - im['x0'], im['bottom'] - im['top']
        cols, rows = max(1, round(w / 27.4)), max(1, round(h / 6.5))
        for r in range(rows):
            for c in range(cols):
                x, y = im['x0'] + c * w / cols + .4, im['top'] + r * h / rows + .4
                near = min(cells, key=lambda q: (q[0] - x) ** 2 + (q[1] - y) ** 2)
                slots.append([round(x, 1), round(y, 1), round(w / cols - .8, 1), 5.2, near[4], near[5]])

    # legend setiap cluster (cluster N = station N); label station diletak dalam ruang kosong legend itu
    legend, clusters = {}, []
    obstacles = cells + [s[:4] for s in slots]
    for k, w in enumerate(words):
        if w['text'] == 'CLUSTER' and k + 1 < len(words) and words[k + 1]['text'].isdigit():
            n = int(words[k + 1]['text'])
            crop = pg.crop((max(0, w['x0'] - 6), w['top'], min(pg.width, w['x0'] + 70), min(pg.height, w['top'] + 16)))
            txt = crop.extract_text(x_tolerance=1.5, y_tolerance=1) or ''
            m = re.search(r'COMBINE STRING\s*:\s*(\d+)', txt)
            if m:
                legend[n] = int(m.group(1))
            lw = [q for q in crop.extract_words(x_tolerance=1.5, y_tolerance=1) if '-' not in q['text'] and '/' not in q['text']]
            px = (min(q['x0'] for q in lw) + max(q['x1'] for q in lw)) / 2
            py = (min(q['top'] for q in lw) + max(q['bottom'] for q in lw)) / 2
            L, U, R, D = free_rect(px, py, obstacles)
            clusters.append([n, round((L + R) / 2, 1), round((U + D) / 2, 1), round(R - L, 1), round(D - U, 1)])
    count = collections.Counter(c[4] for c in cells)
    bad = {s: (count[s], legend.get(s)) for s in sorted(set(count) | set(legend)) if count[s] != legend.get(s)}
    if bad:
        sys.exit(f'Jumlah combine string tak sama dengan legend (kiraan, legend): {bad}')

    # label sub: tengah bahagian terbesar (kalau dua bahagian sama besar, tengah keseluruhan)
    by_sub = collections.defaultdict(list)
    for c in cells:
        by_sub[(c[4], c[5])].append(c)
    anchors = {}
    for (s, i), cs in sorted(by_sub.items()):
        cc = components(cs)
        x, y = bbox_mid(cc[0] if len(cc) == 1 or len(cc[0]) > len(cc[1]) else cs)
        anchors[f'{s}-{i}'] = [round(x, 1), round(y, 1)]

    xs = [c[0] for c in cells] + [c[0] + c[2] for c in cells] + [s[0] + s[2] for s in slots]
    ys = [c[1] for c in cells] + [c[1] + c[3] for c in cells] + [s[1] + s[3] for s in slots]
    box = [round(min(xs) - 4), round(min(ys) - 4), round(max(xs) + 4), round(max(ys) + 4)]
    data = {
        'src': 'plant layout (design drawing)',
        'box': box,
        # x,y,w,h,station,sub,CB,string pertama (string kedua = +1); disusun ikut station, sub, CB, string
        'cells': ';'.join(','.join(str(v) for v in c) for c in sorted(cells, key=lambda c: (c[4], c[5], c[6], c[7]))),
        'slots': slots,                       # x,y,w,h,station,sub berdekatan
        'anchors': anchors,                   # "S-I": [x,y] label sub
        'clusters': sorted(clusters),         # [station, x, y, lebar, tinggi] ruang label station
        'legend': legend,
        'fixes': fixed,
    }
    with open(a.out, 'w', encoding='utf-8') as f:
        f.write('// Dijana oleh tools/build_layout_data.py daripada PDF plant layout. Jangan edit dengan tangan.\n')
        f.write('window.LAYOUT=' + json.dumps(data, ensure_ascii=False, separators=(',', ':')) + ';\n')

    print(f'{len(cells)} kotak label, {len(slots)} slot cadangan, {len(fixed)} label dibetulkan')
    for s in sorted(count):
        print(f'  ST{s}: {count[s]} combine string (legend {legend.get(s)}) | '
              + ' '.join(f'INV#{i}={len(by_sub[(s, i)])}' for i in range(1, 5)))
    print('  label station (x, y, lebar, tinggi):', ' '.join(f'ST{c[0]}={c[1:]}' for c in sorted(clusters)))
    print(f'output: {a.out}')


if __name__ == '__main__':
    main()
