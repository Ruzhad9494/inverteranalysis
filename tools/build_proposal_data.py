#!/usr/bin/env python3
"""Jana allplant/data/proposal.js daripada PDF cadangan tambah modul (plant layout 2.0, colour mark-up).

Cara guna (dari root repo, selepas allplant/data/layout.js dijana):
    pip install pdfplumber numpy scipy opencv-python-headless pillow
    python3 tools/build_proposal_data.py "/laluan/ke/cadangan-layout.pdf"

PDF cadangan ialah satu halaman A3. Lukisan layout di sebelah kiri ialah SATU imej raster: base
drawing yang sama dengan plant layout asal, ditambah rangka berwarna (jadual PV baharu) dan tag
(sub destinasi). Legend, jadual peruntukan dan nota di sebelah kanan ialah teks vektor.

Apa yang skrip ini buat:
  1. Nyahkod imej layout daripada PDF (FlateDecode, RGB 8-bit).
  2. Daftar piksel imej ke koordinat pt peta sedia ada: interior sel bersempadan hitam dipadankan
     dengan LAYOUT.cells (skala + anjakan, ICP). Berhenti kalau ralat RMS > 1.5 px.
  3. Kelaskan piksel ikut warna legend dan warna tag.
  4. Jadual baharu = kawasan putih tertutup yang bersempadan warna jadual (tag dikira dinding,
     sebab tag ada halo putih yang memutuskan garisan). Kotak yang separuh terlindung tag
     dilengkapkan ke saiz piawai kelasnya; kotak yang terlindung penuh dalam satu lajur
     disimpulkan daripada jarak baris yang berulang.
  5. Teks tag dibaca secara visual (tiada OCR) dan disimpan dalam TAGS (kedudukan piksel imej).
     Warna setiap tag mesti sama dengan keutamaan sub itu dalam jadual peruntukan.
  6. Baca jadual peruntukan ikut kedudukan lajur tajuk.
  7. Padankan setiap jadual baharu ke sub: kos = jarak ke pusat tag sub itu, kekangan = bilangan
     per (sub, warna) dalam jadual peruntukan (linear_sum_assignment). Tag dalam lukisan memang
     diletak di tengah kumpulannya. Simpanan (RSV) = 3 pink + 2 kelabu, tiada input CB.
  8. Semak semula: bilangan per warna, string = floor(modul / 20), input = ceil(string / 2),
     kWp, dan DC/AC sebelum/selepas (asas 630 kW setiap sub, seperti dalam cadangan) mesti sama
     dengan jadual peruntukan. Kalau ada yang tak sepadan, skrip berhenti tanpa tulis output.

Output sengaja tidak mengandungi nama pemilik, kod plant atau nama pasukan.
"""
import argparse
import collections
import json
import math
import re
import sys

try:
    import cv2
    import numpy as np
    import pdfplumber
    from scipy.optimize import linear_sum_assignment
    from scipy.spatial import cKDTree
except ImportError:
    sys.exit('Perlu: pip install pdfplumber numpy scipy opencv-python-headless pillow')

STR_MOD, MOD_W_NEW, MOD_W_OLD, CS_MOD, AC_KW = 20, 0.380, 0.345, 40, 630
# kelas jadual: (baris, lajur, modul setiap jadual)
TYPES = {'Y': (2, 20, 40), 'G': (1, 20, 20), 'B': (2, 10, 20), 'P': (2, 6, 12), 'K': (2, 5, 10), 'O': (2, 4, 8), 'g': (2, 11, 22)}
# warna rujukan (RGB) dalam imej: jadual dan tag
CEN = {'Y': (250, 242, 0), 'G': (40, 176, 80), 'B': (60, 72, 200), 'P': (160, 72, 160), 'K': (248, 64, 160),
       'O': (248, 120, 32), 'g': (176, 176, 176), 'r': (192, 24, 24), 'n': (48, 72, 112), 't': (232, 120, 24), 'k': (10, 10, 10)}
TAG_PRI = {'r': 1, 't': 2, 'n': 3}
# Teks tag (pusat tag dalam piksel imej). Dibaca secara visual pada 17/12/2026 daripada Rev A.
TAGS = [
    (960, 58, '4-3'), (2700, 58, '4-4'), (1130, 318, '4-3'), (2620, 318, '4-4'), (645, 855, '3-1'), (350, 920, '3-1'),
    (1230, 920, '3-2'), (1568, 918, '4-1'), (2095, 918, '4-2'), (2430, 918, '5-1'), (3310, 918, '5-2'), (645, 965, '3-3'),
    (2980, 960, '5-4'), (898, 982, '3-4'), (2725, 982, '5-3'), (792, 1260, '3-3'), (2871, 1260, '5-4'), (1832, 1320, '4-2'),
    (1650, 1620, '8-4'), (792, 1820, '2-2'), (2871, 1820, '6-2'), (1832, 1860, '8-4'), (645, 2100, '2-1'), (2725, 2100, '6-1'),
    (350, 2165, '2-1'), (1230, 2165, '2-2'), (1650, 2165, '8-4'), (2015, 2165, '8-4'), (2430, 2165, '6-1'), (645, 2210, '2-3'),
    (2725, 2210, '6-3'), (940, 2228, '2-4'), (2980, 2228, '6-4'), (1832, 2420, '8-3'), (2871, 2490, '6-4'), (1650, 2730, '8-3'),
    (2015, 2730, '8-3'), (1832, 2970, '8-1'), (2871, 2990, '7-2'), (2725, 3275, '7-1'), (2350, 3338, '7-1'), (685, 3400, '1-3'),
    (2725, 3385, '7-3'), (2980, 3400, '7-4'), (898, 3420, '1-4'), (792, 3640, '1-4'), (2871, 3680, '7-4'), (434, 3965, '1-3'),
    (1067, 3965, '1-4'), (1365, 3965, 'RSV'), (2014, 3945, '8-2'), (2515, 3945, '7-3'), (3230, 3945, '7-4'),
]
# Tag RSV di hujung lajur pink bersentuh sempadan sel, jadi tak dapat dikesan sebagai kawasan berisi: x, y, w, h piksel.
TAG_MANUAL = [(761, 3885, 62, 31, 'RSV')]
RESERVE = {'K': 3, 'g': 2}   # Nota 4 cadangan: 3 pink + 2 kelabu di ST1 Sub 4, tiada input CB kosong


def load_image(pg):
    ims = [i for i in pg.images if i['srcsize'][0] > 1000]
    if len(ims) != 1:
        sys.exit(f'Jangka satu imej layout, jumpa {len(ims)}')
    st = ims[0]['stream']
    w, h = st.attrs['Width'], st.attrs['Height']
    if st.attrs.get('BitsPerComponent') != 8:
        sys.exit('Imej bukan 8-bit')
    a = np.frombuffer(st.get_data(), np.uint8)
    if a.size < w * h * 3:
        sys.exit('Data imej tak lengkap (jangka RGB)')
    return a[:w * h * 3].reshape(h, w, 3).astype(np.float32)


def classify(im):
    """Label setiap piksel ikut warna terdekat (termasuk campuran dengan putih, kesan anti-alias)."""
    names = list(CEN)
    white = np.array([255, 255, 255], np.float32)
    H, W, _ = im.shape
    best = np.zeros((H, W), np.int16)
    bd = np.full((H, W), 1e9, np.float32)
    ba = np.zeros((H, W), np.float32)
    for k, n in enumerate(names):
        v = np.array(CEN[n], np.float32) - white
        al = np.clip(((im - white) * v).sum(-1) / (v * v).sum(), 0, 1)
        d = np.sqrt(((im - (white + al[..., None] * v)) ** 2).sum(-1))
        m = d < bd
        best[m], bd[m], ba[m] = k, d[m], al[m]
    lab = np.full((H, W), -1, np.int16)
    ok = (bd < 38) & (ba > 0.3)
    lab[ok] = best[ok]
    return lab, names


def register(im, cells):
    """Padan interior sel hitam dengan LAYOUT.cells. Pulang (sx, sy, tx, ty): px = s * pt + t."""
    white = (im.min(-1) > 225).astype(np.uint8)
    k, lb, st, _ = cv2.connectedComponentsWithStats(white, connectivity=4)
    dark = im.max(-1) < 110
    ic = []
    for i in range(1, k):
        x, y, w, h, a = st[i]
        if 140 <= w <= 170 and 20 <= h <= 36:
            ring = np.r_[dark[y - 3, x:x + w], dark[y + h + 2, x:x + w], dark[y:y + h, x - 3], dark[y:y + h, x + w + 2]]
            if ring.mean() > 0.6:
                ic.append((x + w / 2, y + h / 2))
    ic = np.array(ic)
    pc = np.array([[c[0] + c[2] / 2, c[1] + c[3] / 2] for c in cells])
    sx = np.ptp(ic[:, 0]) / np.ptp(pc[:, 0])
    sy = np.ptp(ic[:, 1]) / np.ptp(pc[:, 1])
    tx, ty = ic[:, 0].min() - sx * pc[:, 0].min(), ic[:, 1].min() - sy * pc[:, 1].min()
    for it in range(6):
        P = np.c_[pc[:, 0] * sx + tx, pc[:, 1] * sy + ty]
        d, j = cKDTree(P).query(ic)
        ok = d < (40 if it < 2 else 12)
        sx, tx = np.polyfit(pc[j[ok], 0], ic[ok, 0], 1)
        sy, ty = np.polyfit(pc[j[ok], 1], ic[ok, 1], 1)
    res = np.c_[pc[j[ok], 0] * sx + tx - ic[ok, 0], pc[j[ok], 1] * sy + ty - ic[ok, 1]]
    rms = float(np.sqrt((res ** 2).sum(1).mean()))
    print(f'daftar: {ok.sum()}/{len(ic)} sel sepadan, skala {sx:.4f}/{sy:.4f} px/pt, ralat RMS {rms:.2f} px')
    if rms > 1.5 or ok.sum() < 0.95 * len(cells):
        sys.exit('Pendaftaran imej gagal: base drawing mungkin bukan plant layout yang sama')
    return float(sx), float(sy), float(tx), float(ty)


def find_tags(lab, names):
    """Tag = kawasan berisi warna tag (bukan garisan), saiz ~49 x 31 px."""
    out = []
    for n, p in list(TAG_PRI.items()) + [('k', 0)]:
        m = (lab == names.index(n)).astype(np.uint8)
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7)))
        m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9)))
        k, lb, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
        for i in range(1, k):
            x, y, w, h, a = (int(v) for v in st[i])
            if 30 <= w <= 80 and 18 <= h <= 45 and a > 0.7 * w * h and (p or 55 <= w <= 70):
                out.append(dict(x=x, y=y, w=w, h=h, p=p))
    for x, y, w, h, s in TAG_MANUAL:
        out.append(dict(x=x, y=y, w=w, h=h, p=0, manual=True))
    used = set()
    for t in out:
        cx, cy = t['x'] + t['w'] / 2, t['y'] + t['h'] / 2
        j = min(range(len(TAGS) + len(TAG_MANUAL)), key=lambda j: math.hypot(cx - _tagpos(j)[0], cy - _tagpos(j)[1]))
        if math.hypot(cx - _tagpos(j)[0], cy - _tagpos(j)[1]) > 12 or j in used:
            sys.exit(f'Tag di ({cx:.0f}, {cy:.0f}) px tiada dalam senarai TAGS: baca semula tag')
        used.add(j)
        t['s'] = _tagpos(j)[2]
    if len(used) != len(TAGS) + len(TAG_MANUAL):
        sys.exit(f'Hanya {len(used)} daripada {len(TAGS) + len(TAG_MANUAL)} tag dijumpai')
    return out


def _tagpos(j):
    if j < len(TAGS):
        return TAGS[j]
    x, y, w, h, s = TAG_MANUAL[j - len(TAGS)]
    return (x + w // 2, y + h // 2, s)


def find_tables(im, lab, names, tags):
    H, W = lab.shape
    PAD = 3
    wall = np.zeros((H, W), bool)
    for t in tags:
        wall[t['y'] - PAD:t['y'] + t['h'] + PAD, t['x'] - PAD:t['x'] + t['w'] + PAD] = True
    white = (im.min(-1) > 225) & ~wall
    k, lb, st, _ = cv2.connectedComponentsWithStats(white.astype(np.uint8), connectivity=4)
    cls = list(TYPES)
    parts = []
    for i in range(1, k):
        x, y, w, h, a = (int(v) for v in st[i])
        if x == 0 or y == 0 or x + w >= W or y + h >= H or w < 5 or h < 5 or a < 40 or w > 400 or h > 400:
            continue
        x0, y0, x1, y1 = x - 3, y - 3, x + w + 3, y + h + 3
        if x0 < 0 or y0 < 0 or x1 > W or y1 > H:
            continue
        ring = np.ones((y1 - y0, x1 - x0), bool)
        ring[3:3 + h, 3:3 + w] = False
        lr, wr = lab[y0:y1, x0:x1][ring], wall[y0:y1, x0:x1][ring]
        cnt = {n: int(((lr == names.index(n)) & ~wr).sum()) for n in cls}
        c = max(cls, key=lambda n: cnt[n])
        vis = int((~wr).sum())
        if vis == 0 or cnt[c] < 0.25 * vis:
            continue
        side = dict(l=bool(wall[y:y + h, max(x - PAD - 1, 0)].any()), r=bool(wall[y:y + h, min(x + w + PAD, W - 1)].any()),
                    t=bool(wall[max(y - PAD - 1, 0), x:x + w].any()), b=bool(wall[min(y + h + PAD, H - 1), x:x + w].any()))
        parts.append(dict(c=c, x=x, y=y, w=w, h=h, side=side))
    std = {}
    for c in cls:
        full = [p for p in parts if p['c'] == c and not any(p['side'].values())]
        mine = [p for p in parts if p['c'] == c]
        if full:
            std[c] = (int(np.median([p['w'] for p in full])), int(np.median([p['h'] for p in full])))
        elif mine:
            std[c] = (max(p['w'] for p in mine), max(p['h'] for p in mine))
    boxes = []
    for p in parts:   # lengkapkan bahagian yang terpotong oleh tag ke saiz piawai
        c = p['c']
        sw, sh = std[c]
        x, y, w, h = p['x'], p['y'], p['w'], p['h']
        if w < sw - 4:
            if p['side']['r'] and not p['side']['l']:
                w = sw
            elif p['side']['l'] and not p['side']['r']:
                x, w = x + w - sw, sw
        if h < sh - 4 and c != 'Y':
            if p['side']['b'] and not p['side']['t']:
                h = sh
            elif p['side']['t'] and not p['side']['b']:
                y, h = y + h - sh, sh
        boxes.append(dict(c=c, x=x, y=y, w=w, h=h))

    def iou(a, b):
        ix = max(0, min(a['x'] + a['w'], b['x'] + b['w']) - max(a['x'], b['x']))
        iy = max(0, min(a['y'] + a['h'], b['y'] + b['h']) - max(a['y'], b['y']))
        return ix * iy / (a['w'] * a['h'] + b['w'] * b['h'] - ix * iy)
    merged = []
    for b in sorted(boxes, key=lambda b: -b['w'] * b['h']):
        if not any(u['c'] == b['c'] and iou(u, b) > 0.5 for u in merged):
            merged.append(b)
    # kotak yang terlindung penuh oleh tag dalam lajur (jarak baris berulang)
    added = []
    for c in cls:
        cols = collections.defaultdict(list)
        for b in merged:
            if b['c'] == c:
                cols[round((b['x'] + b['w'] / 2) / 6)].append(b)
        for L in cols.values():
            if len(L) < 3:
                continue
            L.sort(key=lambda b: b['y'])
            pitch = float(np.median(np.diff([b['y'] for b in L])))
            for a, b in zip(L, L[1:]):
                if pitch * 1.6 < b['y'] - a['y'] < pitch * 2.4:
                    ny = int(round(a['y'] + pitch))
                    if wall[ny + a['h'] // 2, a['x'] + a['w'] // 2]:
                        added.append(dict(c=c, x=a['x'], y=ny, w=a['w'], h=a['h'], inferred=True))
    return merged + added


def read_schedule(pg):
    ws = pg.extract_words(x_tolerance=1.5, y_tolerance=1.5)
    keys = ('Pri.', 'Y', 'G', 'B', 'P', 'K', 'O', 'Str.', 'Inputs', 'kWp')
    pri = [w for w in ws if w['text'] == 'Pri.']
    if len(pri) != 1:
        sys.exit('Tajuk jadual peruntukan (Pri.) tak dijumpai')
    hdr = {w['text']: w for w in ws if w['text'] in keys and abs(w['top'] - pri[0]['top']) < 3 and w['x0'] >= pri[0]['x0']}
    if set(hdr) != set(keys):
        sys.exit('Tajuk jadual peruntukan tak dijumpai')
    top = max(v['top'] for v in hdr.values()) + 8
    x0 = min(v['x0'] for v in hdr.values()) - 60
    cols = [(k, (v['x0'] + v['x1']) / 2) for k, v in hdr.items()]
    lastx = max(x for _, x in cols)
    rows = collections.defaultdict(list)
    for w in ws:
        if w['top'] > top and x0 < w['x0'] < lastx + 120:
            rows[round(w['top'])].append(w)
    sched, total = {}, None
    for y in sorted(rows):
        L = sorted(rows[y], key=lambda w: w['x0'])
        key = L[0]['text']
        if not (re.match(r'^\d-\d$', key) or key == 'Total'):
            continue
        rec, dc = {}, []
        for w in L[1:]:
            cx = (w['x0'] + w['x1']) / 2
            if '→' in w['text']:
                continue
            if cx > lastx + 25:
                dc.append(float(w['text']))
                continue
            k = min(cols, key=lambda kv: abs(cx - kv[1]))[0]
            rec[k] = float(w['text'].replace(',', ''))
        r = dict(t={c: int(rec[c]) for c in 'YGBPKO' if c in rec}, str=int(rec['Str.']), inp=int(rec['Inputs']),
                 kwp=rec['kWp'], dcac=dc)
        if key == 'Total':
            total = r
        else:
            r['p'] = int(rec['Pri.'])
            sched[key] = r
    if not total or len(sched) < 10:
        sys.exit('Jadual peruntukan tak lengkap')
    return sched, total


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('pdf')
    ap.add_argument('--layout', default='allplant/data/layout.js')
    ap.add_argument('--out', default='allplant/data/proposal.js')
    a = ap.parse_args()

    txt = open(a.layout, encoding='utf-8').read()
    L = json.loads(re.search(r'window\.LAYOUT=(\{.*\});', txt, re.S).group(1))
    cells = [[float(v) for v in r.split(',')] for r in L['cells'].split(';')]
    nstr = collections.Counter(f'{int(c[4])}-{int(c[5])}' for c in cells)

    pg = pdfplumber.open(a.pdf).pages[0]
    im = load_image(pg)
    sx, sy, tx, ty = register(im, cells)
    lab, names = classify(im)
    tags = find_tags(lab, names)
    sched, total = read_schedule(pg)
    for t in tags:
        want = 0 if t['s'] == 'RSV' else sched[t['s']]['p']
        if t['p'] != want:
            sys.exit(f"Warna tag {t['s']} (P{t['p']}) tak sama dengan keutamaan jadual (P{want})")
    tables = find_tables(im, lab, names, tags)
    cnt = collections.Counter(b['c'] for b in tables)
    need = collections.Counter()
    for r in sched.values():
        need.update(r['t'])
    need.update(RESERVE)
    print('jadual dikesan:', dict(cnt), '| jangka:', dict(need))
    if cnt != need:
        sys.exit('Bilangan jadual dikesan tak sama dengan jadual peruntukan + simpanan')

    # padankan jadual ke sub
    bysub = collections.defaultdict(list)
    for t in tags:
        bysub[t['s']].append((t['x'] + t['w'] / 2, t['y'] + t['h'] / 2))
    for c in TYPES:
        B = [b for b in tables if b['c'] == c]
        slots = [s for s, r in sched.items() for _ in range(r['t'].get(c, 0))] + ['RSV'] * RESERVE.get(c, 0)
        C = np.array([[min(math.hypot(b['x'] + b['w'] / 2 - x, b['y'] + b['h'] / 2 - y) for x, y in bysub[s]) for s in slots] for b in B])
        ri, ci = linear_sum_assignment(C)
        for i, j in zip(ri, ci):
            B[i]['s'] = slots[j]

    # semak aritmetik jadual peruntukan
    bad = []
    sub_out = {}
    for s, r in sorted(sched.items()):
        got = collections.Counter(b['c'] for b in tables if b.get('s') == s)
        mod = sum(TYPES[c][2] * n for c, n in got.items())
        st_ = mod // STR_MOD
        kwp0 = nstr[s] * CS_MOD * MOD_W_OLD
        kwp1 = st_ * STR_MOD * MOD_W_NEW
        chk = [(dict(got) == r['t'], 'jadual'), (st_ == r['str'], 'string'), (math.ceil(st_ / 2) == r['inp'], 'input'),
               (abs(kwp1 - r['kwp']) < 0.05, 'kWp'), (round(kwp0 / AC_KW, 3) == r['dcac'][0], 'DC/AC sebelum'),
               (round((kwp0 + kwp1) / AC_KW, 3) == r['dcac'][1], 'DC/AC selepas')]
        bad += [f'{s}: {n}' for ok, n in chk if not ok]
        sub_out[s] = dict(p=r['p'], t=r['t'], mod=mod, str=st_, inp=r['inp'], kwp=round(kwp1, 1),
                          kwp0=round(kwp0, 1), dcac=r['dcac'])
    kwp0 = sum(nstr[f'{s}-{i}'] * CS_MOD * MOD_W_OLD for s in range(1, 9) for i in range(1, 5))
    ac = 32 * AC_KW
    if round(kwp0 / ac, 3) != total['dcac'][0] or round((kwp0 + total['kwp']) / ac, 3) != total['dcac'][1]:
        bad.append('Total: DC/AC')
    if sum(r['str'] for r in sched.values()) != total['str'] or abs(sum(r['kwp'] for r in sched.values()) - total['kwp']) > 0.05:
        bad.append('Total: string/kWp')
    if bad:
        sys.exit('Tak sepadan dengan jadual peruntukan: ' + ', '.join(bad))

    def pt(x, y, w, h, pad):
        return [round((x - pad - tx) / sx, 1), round((y - pad - ty) / sy, 1), round((w + 2 * pad) / sx, 1), round((h + 2 * pad) / sy, 1)]
    rows = []
    for b in sorted(tables, key=lambda b: (b['s'], b['c'], b['y'], b['x'])):
        rows.append(','.join(str(v) for v in pt(b['x'], b['y'], b['w'], b['h'], 1.5) + [b['c'], b['s'] if b['s'] != 'RSV' else 'R']))
    tag_out = [pt(t['x'], t['y'], t['w'], t['h'], 0) + [t['s'], t['p']] for t in sorted(tags, key=lambda t: (t['y'], t['x']))]
    mods = sum(TYPES[b['c']][2] for b in tables if b['s'] != 'RSV')
    data = {
        'src': 'cadangan tambah modul (plant layout 2.0, colour mark-up), Rev A 17/12/2026',
        'modW': MOD_W_NEW * 1000, 'strMod': STR_MOD, 'acKw': AC_KW,
        'types': {c: list(v) for c, v in TYPES.items()},
        # x,y,w,h (pt peta),kelas,sub destinasi (R = simpanan, tiada input CB)
        'tables': ';'.join(rows),
        'tags': tag_out,                      # x,y,w,h,label,keutamaan (0 = RSV)
        'subs': sub_out,
        'total': dict(t=total['t'], str=total['str'], inp=total['inp'], kwp=total['kwp'], dcac=total['dcac'],
                      mod=mods, kwp0=round(kwp0, 1), n=sum(1 for b in tables if b['s'] != 'RSV')),
        'reserve': dict(t=RESERVE, sub='1-4'),
    }
    with open(a.out, 'w', encoding='utf-8') as f:
        f.write('// Dijana oleh tools/build_proposal_data.py daripada PDF cadangan tambah modul. Jangan edit dengan tangan.\n')
        f.write('window.PROPOSAL=' + json.dumps(data, ensure_ascii=False, separators=(',', ':')) + ';\n')
    inf = sum(1 for b in tables if b.get('inferred'))
    print(f'{len(tables)} jadual ({inf} disimpulkan di bawah tag), {len(tags)} tag, {len(sub_out)} sub; '
          f'{mods} kedudukan modul, {total["str"]} string ({total["str"] * STR_MOD} modul), +{total["kwp"]} kWp')
    print(f'output: {a.out}')


if __name__ == '__main__':
    main()
