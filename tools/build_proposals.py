#!/usr/bin/env python3
"""Jana allplant/data/proposal<N>.js daripada PDF Executive Proposal 3 (Rev 3) dan 4 (Rev 0), plant layout 2.0.

Sumber dalam PDF (susunan muka surat sama untuk kedua-dua cadangan):
  - lukisan susun atur (imej raster, muka surat 25): kedudukan dan warna jadual PV baharu, tag sub, tanda N/U
  - Jadual 4.2 (muka surat 9): bilangan jadual setiap jenis bagi setiap sub, string, input, kWp
  - Jadual 6.4 (muka surat 13): DC/AC sebelum dan selepas

Kaedah: jadual dikesan ikut warna, lalu dipadan ke sub dengan penugasan optimum (jarak ke tag sub)
mengikut bilangan jadual setiap warna dalam Jadual 4.2. Jadual dalam satu lorong dibahagi berturutan antara sub. Skrip berhenti jika pendaftaran imej, bilangan tag, bilangan jadual atau aritmetik tak sepadan.

Beza utama dalam CONFIG:
  3: modul 390 W, 20 modul/string. String = jumlah kedudukan / 20. Jadual kuning dan biru ada dua saiz yang tak
     dapat dibezakan daripada warna. Satu jadual oren di 4-2 tak diguna tetapi lukisan tak tanda yang mana.
  4: modul 380 W, 19 modul/string. Jadual biru/kelabu ada 20 kedudukan tetapi 19 modul dipasang. Tiga kedudukan
     tak diguna ditanda N/U dalam lukisan.

Guna: python3 tools/build_proposals.py {3|4} <pdf> [--layout allplant/data/layout.js] [--out allplant/data/proposal<N>.js]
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
import build_proposal_data as A   # noqa: E402 - guna semula: load_image, register, classify, find_tables
import cv2
import numpy as np
import pdfplumber
from scipy.optimize import linear_sum_assignment

PG_DRAWING, PG_T42, PG_T64 = 25, 9, 13
MOD_OLD, CS_MOD, AC_KW = 0.345, 40, 630
AISLE = 'PKO'   # jadual lorong: satu string merentas beberapa jadual
# types: kelas warna -> (baris, lajur, modul setiap jadual) untuk paparan. S (kelabu) = kelas 'g'.
# size: kedudukan modul setiap jadual ikut lajur Jadual 4.2; col: lajur -> kelas warna.
# tags: sub destinasi, dibaca secara visual daripada lukisan (tag dikesan ikut warna, disusun (y // 40, x)).
# nu: kedudukan tak diguna. 'tag' = dikesan daripada tanda N/U; senarai = pusat jadual (piksel) yang diandaikan.
CONFIG = {
    3: dict(
        rev='Rev 3 24/12/2026', str_mod=20, mod_w=0.390,
        types={'Y': [2, '20/22', '40/44'], 'G': [1, 20, 20], 'B': [2, '10/11', '20/22'], 'P': [2, 6, 12],
               'K': [2, 6, 12], 'O': [2, 4, 8], 'g': [2, 11, 22]},
        size={'Y22': 44, 'Y20': 40, 'G': 20, 'B11': 22, 'B10': 20, 'P': 12, 'K': 12, 'O': 8, 'S': 22},
        col={'Y22': 'Y', 'Y20': 'Y', 'G': 'G', 'B11': 'B', 'B10': 'B', 'P': 'P', 'K': 'K', 'O': 'O', 'S': 'g'},
        fit=None,
        nu=[(1832, 1163)],   # andaian: jadual oren paling atas di 4-2, sama dengan tanda N/U dalam Proposal 4
        tags='4-3 4-4 4-3 4-4 3-1 3-1 3-2 4-1 4-2 5-1 5-2 3-1 5-4 3-3 3-4 5-3 3-3 5-4 4-2 8-4 8-4 2-2 6-2 8-4 2-1 6-1 '
             '2-1 2-2 8-4 8-4 6-1 2-1 6-1 2-3 2-4 6-3 6-4 8-3 6-4 8-3 8-3 8-1 7-2 7-1 7-1 7-3 1-3 7-4 1-4 1-2 7-4 1-4 '
             '1-3 1-4 1-4 8-2 7-3 7-4'),
    4: dict(
        rev='Rev 0 30/12/2026', str_mod=19, mod_w=0.380,
        types={'Y': [2, 19, 38], 'G': [1, 19, 19], 'B': [2, 10, 19], 'P': [2, 6, 12], 'K': [2, 5, 10], 'O': [2, 4, 8],
               'g': [2, 10, 19]},
        size={'Y': 38, 'G': 19, 'B': 20, 'P': 12, 'K': 10, 'O': 8, 'S': 20},
        col={'Y': 'Y', 'G': 'G', 'B': 'B', 'P': 'P', 'K': 'K', 'O': 'O', 'S': 'g'},
        fit={'Y': 2, 'G': 1, 'B': 1, 'S': 1},   # string setiap jadual penuh; baki daripada jadual lorong
        nu='tag',
        tags='4-3 4-4 4-3 4-4 3-1 3-1 3-2 4-1 4-2 5-1 5-2 3-1 5-4 3-3 3-4 5-3 3-3 5-4 4-2 8-4 8-4 2-2 6-2 8-4 2-1 8-3 '
             '6-1 2-1 2-2 8-4 8-4 6-1 2-1 6-1 2-3 2-4 6-3 6-4 8-3 6-4 8-3 8-3 8-1 7-2 7-1 7-1 7-3 1-3 7-4 1-4 1-2 7-4 '
             '1-4 1-3 1-4 1-4 8-2 7-3 7-4'),
}


def num(x):
    x = (x or '').replace(',', '').replace('%', '').replace('\n', '').strip()
    return 0.0 if x in ('', '–', '-') else float(x)


def read_t42(pdf, keys):
    tb = [t for t in pdf.pages[PG_T42 - 1].extract_tables() if t and t[0][0].replace('\n', '') == 'Sub-inv.']
    if len(tb) != 1:
        sys.exit('Jadual 4.2 tak dijumpai')
    n = len(keys)
    sched, total = {}, None
    for r in tb[0][1:]:
        rec = dict(cnt={c: int(num(r[1 + i])) for i, c in enumerate(keys)}, pos=int(num(r[n + 1])), mod=int(num(r[n + 2])),
                   unu=int(num(r[n + 3])), str=int(num(r[n + 4])), inp=int(num(r[n + 5])), kwp=num(r[n + 6]))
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


def blobs(mask, wmax):
    """Kawasan berisi bersaiz tag dalam mask, disusun ikut baris."""
    m = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (7, 7)))
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9)))
    k, _, st, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    out = []
    for i in range(1, k):
        x, y, w, h, ar = (int(v) for v in st[i])
        if 30 <= w <= wmax and 18 <= h <= 45 and ar > 0.7 * w * h:
            out.append((x, y, w, h))
    return sorted(out, key=lambda o: (o[1] // 40, o[0]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('no', type=int, choices=CONFIG)
    ap.add_argument('pdf')
    ap.add_argument('--layout', default='allplant/data/layout.js')
    ap.add_argument('--out')
    a = ap.parse_args()
    a.out = a.out or f'allplant/data/proposal{a.no}.js'
    cf = CONFIG[a.no]
    TYPES, SIZE, COL, TAGS, STR_MOD, MOD_W = (cf[k] for k in ('types', 'size', 'col', 'tags', 'str_mod', 'mod_w'))
    TAGS = TAGS.split()

    txt = open(a.layout, encoding='utf-8').read()
    L = json.loads(re.search(r'window\.LAYOUT=(\{.*\});', txt, re.S).group(1))
    cells = [[float(v) for v in r.split(',')] for r in L['cells'].split(';')]
    nstr = collections.Counter(f'{int(c[4])}-{int(c[5])}' for c in cells)

    pdf = pdfplumber.open(a.pdf)
    sched, total = read_t42(pdf, list(SIZE))
    dcac = read_t64(pdf)
    im = A.load_image(pdf.pages[PG_DRAWING - 1])
    sx, sy, tx, ty = A.register(im, cells)
    lab, names = A.classify(im)

    raw = blobs(lab == names.index('n'), 80)   # tag = kawasan berisi warna navy
    if len(raw) != len(TAGS):
        sys.exit(f'Tag dikesan {len(raw)}, jangka {len(TAGS)}: baca semula tag')
    tags = [dict(x=x, y=y, w=w, h=h, p=3, s=TAGS[j]) for j, (x, y, w, h) in enumerate(raw)]
    if not set(TAGS) <= set(sched):
        sys.exit('Senarai tag mengandungi sub tak sah')

    # kedudukan tak diguna (N/U): tag kelabu berisi, dilayan sebagai penghalang semasa mengesan jadual
    nu = []
    if cf['nu'] == 'tag':
        grey = (np.abs(im - 128).max(-1) < 14)
        nu = [dict(x=x, y=y, w=w, h=h) for x, y, w, h in blobs(grey, 80)]
        if len(nu) != 3:
            sys.exit(f'Tanda N/U dikesan {len(nu)}, jangka 3')
    tables = A.find_tables(im, lab, names, tags + nu)
    if cf['nu'] != 'tag':
        for cx, cy in cf['nu']:
            hit = [b for b in tables if b['x'] <= cx <= b['x'] + b['w'] and b['y'] <= cy <= b['y'] + b['h']]
            if len(hit) != 1:
                sys.exit(f'Kedudukan tak diguna ({cx},{cy}) tak kena satu jadual')
            nu += hit
    inside = lambda b, q: q['x'] <= b['x'] + b['w'] / 2 <= q['x'] + q['w'] and q['y'] - 6 <= b['y'] + b['h'] / 2 <= q['y'] + q['h'] + 6
    tables = [b for b in tables if not any(inside(b, q) for q in nu)]
    cnt = collections.Counter(b['c'] for b in tables)
    need = collections.Counter()
    for r in sched.values():
        for c, n in r['cnt'].items():
            need[COL[c]] += n
    print('jadual dikesan:', dict(cnt), '| tak diguna:', len(nu))
    if cnt != need or any(total['cnt'][c] != sum(r['cnt'][c] for r in sched.values()) for c in SIZE):
        sys.exit(f'Bilangan jadual tak sama dengan Jadual 4.2: {dict(need)}')

    bysub = collections.defaultdict(list)
    for t in tags:
        bysub[t['s']].append((t['x'] + t['w'] / 2, t['y'] + t['h'] / 2))
    for c in TYPES:
        B = [b for b in tables if b['c'] == c]
        slots = [s for s, r in sched.items() for cc, n in r['cnt'].items() if COL[cc] == c for _ in range(n)]
        C = np.array([[min(math.hypot(b['x'] + b['w'] / 2 - x, b['y'] + b['h'] / 2 - y) for x, y in bysub[s]) for s in slots] for b in B])
        ri, ci = linear_sum_assignment(C)
        for i, j in zip(ri, ci):
            B[i]['s'] = slots[j]
        if c in AISLE:   # satu lorong dibahagi berturutan dari atas ke bawah (Seksyen 4.4), jadi susun semula label
            lanes = collections.defaultdict(list)
            for b in B:
                lanes[round((b['x'] + b['w'] / 2) / 20)].append(b)
            for lane in lanes.values():
                ys = collections.defaultdict(list)
                for b in lane:
                    ys[b['s']].append(b['y'])
                order = [s for s in sorted(ys, key=lambda s: sum(ys[s]) / len(ys[s])) for _ in ys[s]]
                for b, s in zip(sorted(lane, key=lambda b: b['y']), order):
                    b['s'] = s

    bad, sub_out = [], {}
    for s, r in sorted(sched.items(), key=lambda kv: tuple(map(int, kv[0].split('-')))):
        got = collections.Counter(b['c'] for b in tables if b['s'] == s)
        exp = collections.Counter()
        for c, n in r['cnt'].items():
            if n:
                exp[COL[c]] += n
        pos = sum(SIZE[c] * n for c, n in r['cnt'].items())
        if cf['fit']:
            nst = sum(cf['fit'][c] * n for c, n in r['cnt'].items() if c in cf['fit']) \
                + sum(SIZE[c] * n for c, n in r['cnt'].items() if c in AISLE) // STR_MOD
        else:
            nst = pos // STR_MOD
        mod = nst * STR_MOD
        kwp0 = nstr[s] * CS_MOD * MOD_OLD
        kwp1 = mod * MOD_W
        chk = [(dict(got) == dict(exp), 'jadual'), (pos == r['pos'], 'kedudukan'), (mod == r['mod'], 'modul'),
               (pos - mod == r['unu'], 'tak guna'), (nst == r['str'], 'string'),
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
    tot_kwp = round(tot_str * STR_MOD * MOD_W, 1)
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
        'id': a.no, 'src': 'cadangan tambah modul (plant layout 2.0)', 'rev': cf['rev'],
        'nop': 1,   # tiada keutamaan dan tiada simpanan
        'modW': round(MOD_W * 1000), 'strMod': STR_MOD, 'acKw': AC_KW,
        'types': TYPES,
        # x,y,w,h (pt peta),kelas warna,sub destinasi
        'tables': ';'.join(rows),
        'tags': tag_out,                      # x,y,w,h,label,warna
        'nu': [pt(q['x'], q['y'], q['w'], q['h'], 0) for q in nu],   # kedudukan ditanda tetapi tak diguna
        'nuA': cf['nu'] != 'tag',             # benar = kedudukan nu ialah andaian, lukisan tak menandakannya
        'subs': sub_out,
        'total': dict(t=dict(collections.Counter(b['c'] for b in tables)), str=tot_str, inp=total['inp'], kwp=tot_kwp,
                      dcac=[round(kwp0 / ac, 3), round((kwp0 + tot_kwp) / ac, 3)], mod=total['mod'], unu=total['unu'],
                      kwp0=round(kwp0, 1), n=len(tables)),
        'reserve': None,
    }
    with open(a.out, 'w', encoding='utf-8') as f:
        f.write('// Dijana oleh tools/build_proposals.py daripada PDF cadangan tambah modul. Jangan edit dengan tangan.\n')
        f.write('(window.PROPOSALS=window.PROPOSALS||[]).push(' + json.dumps(data, ensure_ascii=False, separators=(',', ':')) + ');\n')
    inf = sum(1 for b in tables if b.get('inferred'))
    print(f'{len(tables)} jadual ({inf} disimpulkan di bawah tag), {len(tags)} tag, {len(sub_out)} sub; '
          f'{total["mod"]} modul dalam {tot_str} string, +{tot_kwp} kWp, DC/AC {data["total"]["dcac"][0]} -> {data["total"]["dcac"][1]}')
    print(f'output: {a.out}')


if __name__ == '__main__':
    main()
