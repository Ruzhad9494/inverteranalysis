#!/usr/bin/env python3
"""Jana allplant/data/stations.js daripada export SCADA P(kW) setiap station.

Input ialah folder data P(kW) yang dimuat turun dari Google Drive: satu subfolder bagi setiap
bulan (contoh "1.NOV 2025", "8.JUNE 2026"), dan dalam setiap subfolder satu fail
"Station N.xls" atau "Station N.xlsx".

Cara guna (dari root repo):
    pip install openpyxl xlrd
    python3 tools/build_allplant_data.py /laluan/ke/folder-drive --root-index index.html

Apa yang skrip ini buat:
  1. Baca setiap fail. Station dikenal pasti daripada kod header, contoh 08INV#1(11801)/P(kW).
  2. Betulkan masalah fail yang dijumpai semasa review: lajur Time teranjak 1 baris, lajur Time
     tiada (masa dibina semula dari hari 1 bulan folder), dan sel masa yang Excel tukar jadi
     tarikh dengan hari/bulan tertukar.
  3. Bacaan "--" dan jam yang tiada baris disimpan sebagai kosong (null), bukan 0.
  4. Nilai beku: nilai sama >=3 jam berturut-turut (>1 kW). Nilai pertama disimpan; selebihnya
     jadi 0 pada waktu malam (20:00-05:00) atau kosong pada waktu siang.
  5. Semua bacaan positif pada 20:00-05:00 dijadikan 0 (panel tidak menjana pada waktu malam).
  6. Kesan event: fail tiada, jurang data, nilai beku, outage station dan sub-inverter trip
     (satu INV ~0 kW sedangkan tiga INV lain dalam station yang sama menjana).
  7. --root-index (pilihan): hari ST1 yang tiada dalam folder diambil daripada RAW dalam
     index.html dashboard asal.
"""
import argparse, calendar, collections, datetime as dt, json, os, re, statistics, sys

try:
    import openpyxl, xlrd
except ImportError:
    sys.exit('Perlu openpyxl dan xlrd: pip install openpyxl xlrd')

HDR = re.compile(r'^\s*(\d{2})INV#(\d)\((\d+)\)/P\(kW\)\s*$')
MON = {'JAN': 1, 'FEB': 2, 'MAC': 3, 'MAR': 3, 'APR': 4, 'MAY': 5, 'MEI': 5, 'JUN': 6, 'JUL': 7,
       'AUG': 8, 'OGO': 8, 'SEP': 9, 'OCT': 10, 'OKT': 10, 'NOV': 11, 'DEC': 12, 'DIS': 12}
NIGHT = set(range(0, 6)) | set(range(20, 24))
KEEP = (6, 19)          # jam yang disimpan dalam fail data; jam lain sentiasa 0 selepas dibersihkan
N_INV = 4


def folder_month(name):
    m = re.search(r'([A-Za-z]{3})[A-Za-z]*\s+(\d{4})', name)
    if not m or m.group(1).upper() not in MON:
        return None
    return int(m.group(2)), MON[m.group(1).upper()]


def read_rows(path):
    if path.lower().endswith('.xlsx'):
        ws = openpyxl.load_workbook(path, read_only=True, data_only=True).worksheets[0]
        return [list(r) for r in ws.iter_rows(values_only=True)]
    sh = xlrd.open_workbook(path).sheets()[0]
    return [[c.value for c in sh.row(i)] for i in range(sh.nrows)]


def parse_time(v, fy, fm):
    """Pulangkan (datetime, nota) atau (None, nota)."""
    if v is None or str(v).strip() == '':
        return None, None
    if isinstance(v, (int, float)) and not isinstance(v, bool):          # nombor siri Excel
        t = dt.datetime(1899, 12, 30) + dt.timedelta(days=float(v))
        t = (t + dt.timedelta(seconds=30)).replace(second=0, microsecond=0)
        if (t.year, t.month) != (fy, fm) and t.day <= 12:
            t2 = t.replace(month=t.day, day=t.month)
            if (t2.year, t2.month) == (fy, fm):
                return t2, 'serial_swap'
        return t, 'serial'
    try:
        return dt.datetime.strptime(str(v).strip(), '%m/%d/%Y %H:%M'), None
    except ValueError:
        return None, 'bad_time'


def to_num(v):
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    s = '' if v is None else str(v).strip().replace(',', '')
    try:
        return float(s)
    except ValueError:
        return None                                                      # '--', kosong, teks


def parse_file(path, fy, fm):
    rows = read_rows(path)
    hi = next((i for i, r in enumerate(rows) if any(c is not None and HDR.match(str(c)) for c in r)), None)
    if hi is None:
        raise ValueError('header 0SINV#k(...)/P(kW) tidak dijumpai')
    hdr = rows[hi]
    cols = {}
    for j, c in enumerate(hdr):
        m = HDR.match(str(c)) if c is not None else None
        if m:
            cols[j] = (int(m.group(1)), int(m.group(2)))
    stations = {s for s, _ in cols.values()}
    if len(stations) != 1 or len(cols) != N_INV:
        raise ValueError(f'header tidak dijangka: {sorted(cols.values())}')
    st = stations.pop()
    first = min(cols)
    tcol = first - 1 if first >= 1 else None
    body = [r for r in rows[hi + 1:] if r and any(c not in (None, '') for c in r)]
    mode, notes = 'normal', collections.Counter()
    if tcol is None or all((r[tcol] if tcol < len(r) else None) in (None, '') for r in body):
        mode = 'rebuilt'
        if len(body) != calendar.monthrange(fy, fm)[1] * 24:
            raise ValueError(f'tiada lajur masa dan {len(body)} baris bukan sebulan penuh')
        times = [dt.datetime(fy, fm, 1) + dt.timedelta(hours=i) for i in range(len(body))]
    else:
        if str(hdr[tcol] or '').strip().lower() != 'time':
            mode = 'shifted'
            cells = [hdr[tcol]] + [r[tcol] for r in body]
        else:
            cells = [r[tcol] for r in body]
        times = []
        for v in cells[:len(body)]:
            t, note = parse_time(v, fy, fm)
            if note in ('serial_swap', 'bad_time'):
                notes[note] += 1
            times.append(t)
    vals, seen, dashes = {}, set(), 0
    for t, r in zip(times, body):
        if t is None or t in seen or (t.year, t.month) != (fy, fm):
            continue
        seen.add(t)
        row = []
        for j in sorted(cols, key=lambda j: cols[j][1]):
            x = to_num(r[j] if j < len(r) else None)
            dashes += x is None
            row.append(x)
        vals[t] = row
    return st, mode, dict(notes), vals, dashes


def load_root_raw(index_path):
    src = open(index_path, encoding='utf-8').read()
    m = re.search(r'const RAW="(.*?)";', src, re.S)
    if not m:
        return {}
    out = {}
    for line in m.group(1).split('\\n'):
        p = line.split('|')
        out[p[0]] = [[float(v) for v in s.split(',')] for s in p[1:]]
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('input', help='folder export Drive (subfolder setiap bulan)')
    ap.add_argument('--root-index', help='index.html dashboard asal, untuk hari ST1 yang tiada dalam folder')
    ap.add_argument('--out', default='allplant/data/stations.js')
    a = ap.parse_args()

    # ---- 1. baca semua fail ----
    raw = collections.defaultdict(dict)      # st -> date -> [[24]*4]  (None = tiada bacaan)
    files, months = [], set()
    for folder in sorted(os.listdir(a.input)):
        fpath = os.path.join(a.input, folder)
        if not os.path.isdir(fpath):
            continue
        ym = folder_month(folder)
        if ym is None:
            print(f'abaikan folder (bulan tak dikenal): {folder}')
            continue
        months.add('%04d-%02d' % ym)
        for name in sorted(os.listdir(fpath)):
            if not name.lower().endswith(('.xls', '.xlsx')):
                continue
            st, mode, notes, vals, dashes = parse_file(os.path.join(fpath, name), *ym)
            nd = calendar.monthrange(*ym)[1]
            for d in range(1, nd + 1):
                day = raw[st].setdefault('%04d-%02d-%02d' % (ym[0], ym[1], d), [[None] * 24 for _ in range(N_INV)])
                for h in range(24):
                    row = vals.get(dt.datetime(ym[0], ym[1], d, h))
                    for i in range(N_INV):
                        day[i][h] = row[i] if row else None
            files.append({'m': '%04d-%02d' % ym, 'st': st, 'name': f'{folder}/{name}', 'mode': mode,
                          'notes': notes, 'rows': len(vals), 'dash': dashes})
    months = sorted(months)
    stations = sorted(raw)
    files.sort(key=lambda f: (f['m'], f['st']))
    have = {(f['st'], f['m']) for f in files}

    # ---- 2. tambahan ST1 daripada index.html asal ----
    supp = collections.defaultdict(int)
    if a.root_index:
        for d, arr in load_root_raw(a.root_index).items():
            if d[:7] in months and d not in raw[1] and (1, d[:7]) not in have:
                raw[1][d] = [list(x) for x in arr]
                supp[d[:7]] += 1

    # ---- 3. jurang asal (sebelum dibersihkan) ----
    gaps = collections.defaultdict(list)     # st -> [datetime jam yang ada INV kosong]
    for st in stations:
        for d in sorted(raw[st]):
            base = dt.datetime.fromisoformat(d)
            for h in range(24):
                n = sum(raw[st][d][i][h] is None for i in range(N_INV))
                if n:
                    gaps[st].append((base + dt.timedelta(hours=h), n))

    clean = {st: {d: [list(x) for x in v] for d, v in raw[st].items()} for st in stations}
    events = []

    # ---- 4. nilai beku ----
    stale = collections.defaultdict(lambda: {'st': set(), 'inv': 0, 'kwh': 0.0})
    for st in stations:
        days = sorted(raw[st])
        seq = [(d, h) for d in days for h in range(24)]
        for i in range(N_INV):
            j = 0
            while j < len(seq):
                d, h = seq[j]
                v = raw[st][d][i][h]
                k = j
                if v is not None and v > 1:
                    while k + 1 < len(seq):
                        d2, h2 = seq[k + 1]
                        t1 = dt.datetime.fromisoformat(seq[k][0]) + dt.timedelta(hours=seq[k][1])
                        t2 = dt.datetime.fromisoformat(d2) + dt.timedelta(hours=h2)
                        if raw[st][d2][i][h2] == v and t2 - t1 == dt.timedelta(hours=1):
                            k += 1
                        else:
                            break
                if k - j >= 2:
                    t_from = dt.datetime.fromisoformat(seq[j][0]) + dt.timedelta(hours=seq[j][1])
                    t_to = dt.datetime.fromisoformat(seq[k][0]) + dt.timedelta(hours=seq[k][1])
                    key = (t_from, t_to)
                    stale[key]['st'].add(st)
                    stale[key]['inv'] += 1
                    for x in range(j + 1, k + 1):
                        dd, hh = seq[x]
                        stale[key]['kwh'] += v
                        clean[st][dd][i][hh] = 0.0 if hh in NIGHT else None
                j = k + 1
    for (t_from, t_to), e in sorted(stale.items()):
        events.append({'t': 'stale', 'st': sorted(e['st']), 'inv': e['inv'], 'from': f'{t_from:%Y-%m-%d %H:00}',
                       'to': f'{t_to:%Y-%m-%d %H:00}', 'kwh': round(e['kwh'])})

    # ---- 5. bacaan malam yang tinggal ----
    night = collections.defaultdict(float)
    for st in stations:
        for d, day in clean[st].items():
            for i in range(N_INV):
                for h in NIGHT:
                    v = day[i][h]
                    if v is not None and v > 0:
                        night[(st, i + 1, d)] += v
                    if h in NIGHT and v is not None:
                        day[i][h] = 0.0
    prev = None
    for (st, inv, d), kwh in sorted(night.items()):
        if kwh < 0.5:
            continue
        if prev and prev['st'] == [st] and prev['inv'] == inv and \
                dt.date.fromisoformat(d) - dt.date.fromisoformat(prev['to']) == dt.timedelta(days=1):
            prev['to'] = d
            prev['kwh_f'] += kwh
            continue
        prev = {'t': 'night', 'st': [st], 'inv': inv, 'from': d, 'to': d, 'kwh_f': kwh}
        events.append(prev)
    for e in events:
        if 'kwh_f' in e:
            e['kwh'] = round(e.pop('kwh_f'))

    # ---- 6. jurang data (gabung jam berturut-turut, kemudian gabung station yang sama tetingkap) ----
    win = collections.defaultdict(lambda: {'st': [], 'night': True, 'inv': 0})
    for st in stations:
        run = []
        for t, n in gaps[st] + [(None, 0)]:
            if run and (t is None or t - run[-1][0] != dt.timedelta(hours=1)):
                key = (run[0][0], run[-1][0])
                win[key]['st'].append(st)
                win[key]['night'] &= all(x[0].hour in NIGHT for x in run)
                win[key]['inv'] = max(win[key]['inv'], max(x[1] for x in run))
                run = []
            if t is not None:
                run.append((t, n))
    for (t0, t1), e in sorted(win.items()):
        events.append({'t': 'gap', 'st': e['st'], 'from': f'{t0:%Y-%m-%d %H:00}', 'to': f'{t1:%Y-%m-%d %H:00}',
                       'hrs': int((t1 - t0).total_seconds() // 3600) + 1, 'night': e['night'], 'inv': e['inv']})

    # ---- 7. outage station dan sub-inverter ----
    def kwh(st, d, i=None):
        arr = clean[st][d] if i is None else [clean[st][d][i]]
        return sum(v for a_ in arr for v in a_ if v is not None)
    all_days = sorted({d for st in stations for d in clean[st]})
    out_days = collections.defaultdict(list)
    for d in all_days:
        tot = {st: kwh(st, d) for st in stations if d in clean[st]}
        for st, v in tot.items():
            oth = [x for s2, x in tot.items() if s2 != st]
            if len(oth) >= 3 and statistics.median(oth) > 3000 and v < 0.15 * statistics.median(oth):
                out_days[st].append(d)
    in_out = {(st, d) for st, ds in out_days.items() for d in ds}
    normal = [d for d in all_days if all(d in clean[s] for s in stations) and not any((s, d) in in_out for s in stations)]
    groups = collections.defaultdict(list)
    for st, ds in out_days.items():
        start = prev = None
        for d in ds + [None]:
            cur = dt.date.fromisoformat(d) if d else None
            if start is None:
                start = prev = cur
            elif cur and cur - prev == dt.timedelta(days=1):
                prev = cur
            else:
                groups[(start.isoformat(), prev.isoformat())].append(st)
                start = prev = cur
    for (d0, d1), sts in sorted(groups.items()):
        lost, span = collections.defaultdict(float), {}
        days = [(dt.date.fromisoformat(d0) + dt.timedelta(days=k)).isoformat()
                for k in range((dt.date.fromisoformat(d1) - dt.date.fromisoformat(d0)).days + 1)]
        refs = [s for s in stations if s not in sts]
        for st in sts:
            base_s = sum(kwh(st, d) for d in normal)
            base_r = sum(statistics.mean(kwh(r, d) for r in refs) for d in normal)
            ratio = base_s / base_r if base_r else 1.0
            zero = []
            for d in days:
                for h in range(24):
                    if sum((clean[st][d][i][h] or 0) for i in range(N_INV)) < 1:
                        ref = [sum((clean[r][d][i][h] or 0) for i in range(N_INV)) for r in refs if d in clean[r]]
                        lost[st] += ratio * (statistics.mean(ref) if ref else 0)
                        if ref and statistics.mean(ref) > 20:
                            zero.append(f'{d} {h:02d}:00')
            span[st] = [min(zero), max(zero)] if zero else [d0, d1]
        events.append({'t': 'outage', 'st': sorted(sts), 'from': d0, 'to': d1, 'kwh': round(sum(lost.values())),
                       'by': {str(k): round(v) for k, v in sorted(lost.items())},
                       'span': {str(k): v for k, v in sorted(span.items())}})
    # sub-inverter trip: satu INV ~0 kW sedangkan 3 INV lain dalam station yang sama menjana (>50 kW)
    for st in stations:
        for d in sorted(clean[st]):
            if (st, d) in in_out:
                continue
            day = clean[st][d]
            for i in range(N_INV):
                run = []
                for h in list(range(KEEP[0], KEEP[1] + 1)) + [None]:
                    hit = None
                    if h is not None and day[i][h] is not None:
                        sib = [day[x][h] for x in range(N_INV) if x != i and day[x][h] is not None]
                        if len(sib) == N_INV - 1:
                            m = statistics.median(sib)
                            if m > 50 and day[i][h] < 0.1 * m:
                                hit = (h, m - day[i][h])
                    if hit:
                        run.append(hit)
                    elif run:
                        events.append({'t': 'trip', 'st': [st], 'inv': i + 1, 'from': f'{d} {run[0][0]:02d}:00',
                                       'to': f'{d} {run[-1][0]:02d}:00', 'hrs': len(run), 'kwh': round(sum(x[1] for x in run))})
                        run = []

    # ---- 8. fail tiada, tambahan dan pembetulan ----
    for m in months:
        miss = [s for s in stations if (s, m) not in have and not (s == 1 and supp.get(m))]
        if miss:
            events.append({'t': 'nofile', 'st': miss, 'from': m, 'to': m})
        if supp.get(m):
            events.append({'t': 'supp', 'st': [1], 'from': m, 'to': m, 'days': supp[m]})
    for f in files:
        if f['mode'] != 'normal' or f['notes'].get('serial_swap'):
            events.append({'t': 'fix', 'st': [f['st']], 'from': f['m'], 'to': f['m'], 'mode': f['mode'],
                           'swap': f['notes'].get('serial_swap', 0)})

    # ---- 9. liputan dan fail output ----
    cover = {}
    for st in stations:
        for m in months:
            ds = [d for d in clean[st] if d.startswith(m)]
            if (st, m) in have:
                hrs = [t.hour for t, _ in gaps[st] if t.strftime('%Y-%m') == m]
                state = 'ok' if not hrs else ('night' if all(h in NIGHT for h in hrs) else 'gap')
            elif ds:
                state = 'supp'
            else:
                state = 'none'
            cover[f'{st}|{m}'] = state

    def fmt(v):
        if v is None:
            return ''
        if abs(v) < 0.05:
            return '0'
        s = f'{v:.1f}'
        return s[:-2] if s.endswith('.0') else s
    data = {}
    for st in stations:
        lines = []
        for d in sorted(clean[st]):
            if d[:7] not in months:
                continue
            day = clean[st][d]
            if any(v not in (0.0, None) for i in range(N_INV) for h in range(24) if not KEEP[0] <= h <= KEEP[1] for v in [day[i][h]]):
                raise SystemExit(f'nilai bukan 0 di luar {KEEP} pada ST{st} {d}')
            lines.append(d + '|' + '|'.join(','.join(fmt(day[i][h]) for h in range(KEEP[0], KEEP[1] + 1)) for i in range(N_INV)))
        data[str(st)] = '\n'.join(lines)
    order = {'outage': 0, 'trip': 1, 'nofile': 2, 'stale': 3, 'night': 4, 'fix': 5, 'supp': 6, 'gap': 7}
    events.sort(key=lambda e: (order[e['t']], e['from']))
    n_read = sum(v is not None for st in stations for d in raw[st] for a_ in raw[st][d] for v in a_)
    out = {'built': dt.date.today().isoformat(), 'hours': list(KEEP), 'months': months, 'stations': data,
           'stats': {'readings': n_read, 'files': len(files), 'supp_days': sum(supp.values())},
           'cover': cover, 'events': events,
           'files': [{k: f[k] for k in ('m', 'st', 'name', 'mode', 'rows', 'dash')} for f in files]}
    os.makedirs(os.path.dirname(a.out) or '.', exist_ok=True)
    with open(a.out, 'w', encoding='utf-8') as fh:
        fh.write('/* Dijana oleh tools/build_allplant_data.py. Jangan edit dengan tangan; jana semula. */\n')
        fh.write('window.PV=' + json.dumps(out, ensure_ascii=False, separators=(',', ':')) + ';\n')

    # ---- ringkasan ----
    print(f'{len(files)} fail, {len(stations)} station, {len(months)} bulan ({months[0]} .. {months[-1]}), {n_read:,} bacaan')
    print('tambahan ST1 daripada index.html:', dict(supp) or 'tiada')
    print('event:', dict(collections.Counter(e['t'] for e in events)))
    for e in events:
        if e['t'] in ('outage', 'stale', 'nofile', 'supp', 'night'):
            print('  ', e)
    print(f'output: {a.out} ({os.path.getsize(a.out) / 1024:,.0f} KB)')


if __name__ == '__main__':
    main()
