#!/usr/bin/env python3
"""Jana allplant/data/proposal.js daripada PDF cadangan tambah modul Rev 3 (plant layout 2.0, modul 390 W).

Sumber dalam PDF:
  - lukisan susun atur (imej raster, muka surat 25): kedudukan dan warna jadual PV baharu, tag sub destinasi
  - Jadual 4.2 (muka surat 9): bilangan jadual setiap jenis bagi setiap sub, string, input, kWp
  - Jadual 6.4 (muka surat 13): DC/AC sebelum dan selepas

Kaedah: sama dengan tools/build_proposal_data.py (Rev A). Jadual dikesan ikut warna, lalu dipadan ke sub
dengan penugasan optimum (jarak ke tag sub) mengikut bilangan jadual setiap warna dalam Jadual 4.2.
Skrip berhenti jika pendaftaran imej, bilangan tag, bilangan jadual atau aritmetik tak sepadan.

Beza daripada Rev A: tiada keutamaan P1-P3 (semua tag satu warna), tiada simpanan, modul 390 W, jadual kuning
dan biru ada dua saiz (tak dapat dibezakan daripada warna, jadi bilangan setiap saiz diambil dari Jadual 4.2).

Guna: python3 tools/build_proposal_rev3.py <pdf Rev 3> [--layout allplant/data/layout.js] [--out allplant/data/proposal.js]
Perlu: pip install pdfplumber numpy scipy opencv-python-headless pillow

Output sengaja tidak mengandungi nama pemilik, kod plant atau nama pasukan.
"""
import argparse
import collections
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import build_proposal_data as A   # guna semula: load_image, register, classify, find_tables
import numpy as np
import pdfplumber
from scipy.optimize import linear_sum_assignment

PG_DRAWING, PG_T42, PG_T64 = 25, 9, 13
STR_MOD, MOD_W, MOD_OLD, CS_MOD, AC_KW = 20, 0.390, 0.345, 40, 630
# kelas warna: (baris, lajur, modul setiap jadual). Y dan B ada dua saiz, S (kelabu) = kelas 'g'.
TYPES = {'Y': [2, '20/22', '40/44'], 'G': [1, 20, 20], 'B': [2, '10/11', '20/22'], 'P': [2, 6, 12],
         'K': [2, 6, 12], 'O': [2, 4, 8], 'g': [2, 11, 22]}
SIZE = {'Y22': 44, 'Y20': 40, 'G': 20, 'B11': 22, 'B10': 20, 'P': 12, 'K': 12, 'O': 8, 'S': 22}
COL = {'Y22': 'Y', 'Y20': 'Y', 'G': 'G', 'B11': 'B', 'B10': 'B', 'P': 'P', 'K': 'K', 'O': 'O', 'S': 'g'}
# Tag sub destinasi, dibaca secara visual daripada lukisan (tag dikesan ikut warna, disusun (y // 40, x)).
TAGS = ('4-3 4-4 4-3 4-4 3-1 3-1 3-2 4-1 4-2 5-1 5-2 3-1 5-4 3-3 3-4 5-3 3-3 5-4 4-2 8-4 8-4 2-2 6-2 8-4 2-1 6-1 '
        '2-1 2-2 8-4 8-4 6-1 2-1 6-1 2-3 2-4 6-3 6-4 8-3 6-4 8-3 8-3 8-1 7-2 7-1 7-1 7-3 1-3 7-4 1-4 1-2 7-4 1-4 '
        '1-3 1-4 1-4 8-2 7-3 7-4').split()


def num(x):
    x = (x or '').replace(',', '').replace('%', '').replace('\n', '').strip()
    return 0.0 if x in ('', '–', '-') else float(x)


def read_t42(pdf):
    tb = [t for t in pdf.pages[PG_T42 - 1].extract_tables() if t and t[0][0].replace('\n', '') == 'Sub-inv.']
    if len(tb) != 1:
        sys.exit('Jadual 4.2 tak dijumpai')
    keys = list(SIZE)
    sched, total = {}, None
    for r in tb[0][1:]:
        rec = dict(cnt={c: int(num(r[1 + i])) for i, c in enumerate(keys)}, pos=int(num(r[10])), mod=int(num(r[11])),
                   unu=int(num(r[12])), str=int(num(r[13])), inp=int(num(r[14])), kwp=num(r[15]), loc=r[16])
        if r[0] == 'Total':
            total = rec
        elif re.match(r'^\d-\d$', r[0]):
            sched[r[0]] = rec
    if not total or len(sched) != 31:
        sys.exit('Jadual 4.2 tak lengkap')
    return sched, total


def read_t64(pdf):
    tb = [t for t in pdf.pages[PG_T64 - 1].extract_tables() if t and t[0][0].startswith('Sub')]
    if len(tb) != 1:
        sys.exit('Jadual 6.4 tak dijumpai')
    out = {}
    for r in tb[0][1:]:
        if re.match(r'^\d-\d$', r[0]):
            out[r[0]] = (num(r[3]), num(r[7]))
    if len(out) != 32:
        sys.exit('Jadual 6.4 tak lengkap')
    return out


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

    pdf = pdfplumber.open(a.pdf)
    sched, total = read_t42(pdf)
    dcac = read_t64(pdf)
    im = A.load_image(pdf.pages[PG_DRAWING - 1])
    sx, sy, tx, ty = A.register(im, cells)
    lab, names = A.classify(im)

    # tag: kawasan berisi warna navy
    import cv2
    m = (lab == names.index('n')).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7)))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9)))
    k, _, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    raw = []
    for i in range(1, k):
        x, y, w, h, ar = (int(v) for v in st[i])
        if 30 <= w <= 80 and 18 <= h <= 45 and ar > 0.7 * w * h:
            raw.append((x, y, w, h))
    raw.sort(key=lambda o: (o[1] // 40, o[0]))
    if len(raw) != len(TAGS):
        sys.exit(f'Tag dikesan {len(raw)}, jangka {len(TAGS)}: baca semula tag')
    tags = [dict(x=x, y=y, w=w, h=h, p=3, s=TAGS[j]) for j, (x, y, w, h) in enumerate(raw)]
    if not set(TAGS) <= set(sched):
        sys.exit('Senarai tag mengandungi sub tak sah')

    tables = A.find_tables(im, lab, names, tags)
    cnt = collections.Counter(b['c'] for b in tables)
    need = collections.Counter()
    for r in sched.values():
        for c, n in r['cnt'].items():
            need[COL[c]] += n
    print('jadual dikesan:', dict(cnt), '| jangka (Jadual 4.2):', dict(need))
    extra = {c: cnt[c] - need[c] for c in cnt if cnt[c] != need[c]}
    if extra not in ({}, {'O': 1}):
        sys.exit(f'Bilangan jadual dikesan tak sama dengan Jadual 4.2: {extra}')
    for r in (total,):
        if sum(r['cnt'][c] for c in r['cnt'] if COL[c] == 'O') != need['O']:
            sys.exit('Jumlah O tak sepadan')

    bysub = collections.defaultdict(list)
    for t in tags:
        bysub[t['s']].append((t['x'] + t['w'] / 2, t['y'] + t['h'] / 2))
    dropped = []
    for c in TYPES:
        B = [b for b in tables if b['c'] == c]
        slots = [s for s, r in sched.items() for cc, n in r['cnt'].items() if COL[cc] == c for _ in range(n)]
        C = np.array([[min(math.hypot(b['x'] + b['w'] / 2 - x, b['y'] + b['h'] / 2 - y) for x, y in bysub[s]) for s in slots] for b in B])
        ri, ci = linear_sum_assignment(C)
        for i, j in zip(ri, ci):
            B[i]['s'] = slots[j]
        for b in B:
            if 's' not in b:
                dropped.append(b)
    for b in dropped:
        near = min(tags, key=lambda t: math.hypot(t['x'] - b['x'], t['y'] - b['y']))
        print(f"jadual {b['c']} tak diguna (Jadual 4.2 guna {need[b['c']]}): tag terdekat {near['s']}, piksel ({b['x']},{b['y']})")
    tables = [b for b in tables if 's' in b]

    bad, sub_out = [], {}
    for s, r in sorted(sched.items(), key=lambda kv: tuple(map(int, kv[0].split('-')))):
        got = collections.Counter(b['c'] for b in tables if b['s'] == s)
        exp = collections.Counter()
        for c, n in r['cnt'].items():
            if n:
                exp[COL[c]] += n
        pos = sum(SIZE[c] * n for c, n in r['cnt'].items())
        mod = pos // STR_MOD * STR_MOD
        kwp0 = nstr[s] * CS_MOD * MOD_OLD
        kwp1 = mod * MOD_W
        chk = [(dict(got) == dict(exp), 'jadual'), (pos == r['pos'], 'kedudukan'), (mod == r['mod'], 'modul'),
               (pos - mod == r['unu'], 'tak guna'), (mod // STR_MOD == r['str'], 'string'),
               (math.ceil(r['str'] / 2) == r['inp'], 'input'), (abs(kwp1 - r['kwp']) < 0.05, 'kWp'),
               (round(kwp0 / AC_KW, 3) == dcac[s][0], 'DC/AC sebelum'),
               (round((kwp0 + kwp1) / AC_KW, 3) == dcac[s][1], 'DC/AC selepas')]
        bad += [f'{s}: {n}' for ok, n in chk if not ok]
        sub_out[s] = dict(p=3, t={c: exp[c] for c in 'YGBPKOg' if exp[c]},
                          d={c: n for c, n in r['cnt'].items() if n}, mod=mod, str=r['str'], inp=r['inp'], unu=r['unu'],
                          kwp=round(kwp1, 1), kwp0=round(kwp0, 1), dcac=list(dcac[s]))
    kwp0 = sum(nstr[f'{s}-{i}'] * CS_MOD * MOD_OLD for s in range(1, 9) for i in range(1, 5))
    ac = 32 * AC_KW
    tot_str = sum(r['str'] for r in sched.values())
    tot_kwp = round(sum(r['kwp'] for r in sched.values()), 1)
    if (tot_str, tot_kwp) != (total['str'], total['kwp']) or sum(r['inp'] for r in sched.values()) != total['inp']:
        bad.append('Jumlah: string/input/kWp')
    if sum(r['unu'] for r in sched.values()) != total['unu'] or sum(r['mod'] for r in sched.values()) != total['mod']:
        bad.append('Jumlah: modul/tak guna')
    if bad:
        sys.exit('Tak sepadan dengan Jadual 4.2/6.4: ' + ', '.join(bad))

    def pt(x, y, w, h, pad):
        return [round((x - pad - tx) / sx, 1), round((y - pad - ty) / sy, 1), round((w + 2 * pad) / sx, 1), round((h + 2 * pad) / sy, 1)]
    rows = [','.join(str(v) for v in pt(b['x'], b['y'], b['w'], b['h'], 1.5) + [b['c'], b['s']])
            for b in sorted(tables, key=lambda b: (b['s'], b['c'], b['y'], b['x']))]
    tag_out = [pt(t['x'], t['y'], t['w'], t['h'], 0) + [t['s'], 3] for t in sorted(tags, key=lambda t: (t['y'], t['x']))]
    data = {
        'src': 'cadangan tambah modul (plant layout 2.0), Rev 3 24/12/2026',
        'rev': 'Rev 3 24/12/2026',
        'nop': 1,   # tiada keutamaan dalam Rev 3 dan tiada simpanan
        'modW': round(MOD_W * 1000), 'strMod': STR_MOD, 'acKw': AC_KW,
        'types': TYPES,
        # x,y,w,h (pt peta),kelas warna,sub destinasi
        'tables': ';'.join(rows),
        'tags': tag_out,                      # x,y,w,h,label,warna
        'subs': sub_out,
        'total': dict(t=dict(collections.Counter(b['c'] for b in tables)), str=tot_str, inp=total['inp'], kwp=tot_kwp,
                      dcac=[round(kwp0 / ac, 3), round((kwp0 + tot_kwp) / ac, 3)], mod=total['mod'], unu=total['unu'],
                      kwp0=round(kwp0, 1), n=len(tables)),
        'reserve': None,
    }
    with open(a.out, 'w', encoding='utf-8') as f:
        f.write('// Dijana oleh tools/build_proposal_rev3.py daripada PDF cadangan tambah modul. Jangan edit dengan tangan.\n')
        f.write('window.PROPOSAL=' + json.dumps(data, ensure_ascii=False, separators=(',', ':')) + ';\n')
    inf = sum(1 for b in tables if b.get('inferred'))
    print(f'{len(tables)} jadual ({inf} disimpulkan di bawah tag), {len(tags)} tag, {len(sub_out)} sub; '
          f'{total["mod"]} modul dalam {tot_str} string, +{tot_kwp} kWp, DC/AC {data["total"]["dcac"][0]} -> {data["total"]["dcac"][1]}')
    print(f'output: {a.out}')


if __name__ == '__main__':
    main()
