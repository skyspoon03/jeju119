# -*- coding: utf-8 -*-
"""[2026-11-27] 제주 전체 도로에서 '길이에 비례한 무작위'로 200m 구간 6,000개를 뽑아, 서비스와 같은 기준으로 어두움/중간/밝음을 매김.
데이터 검증 탭의 밤 지도, 로드뷰로 본 60곳, 지도 화면의 '제주 도로 구간의 N%보다 가로등이 많아요'가 모두 여기서 나온다. 인터넷을 쓰지 않음.
쓰는 법:  python tools/sample_roads.py   → data/verify/road_sample.json (6,000구간), road_sample_60.json (로드뷰로 본 60곳), lpk_quantiles.json
씨앗(seed)을 고정해 누가 돌려도 같은 구간이 나온다. 가로등 파일이나 도로망이 바뀌면 결과도 바뀐다."""
import os, sys, json, time, random, math
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'data', 'verify')
sys.path.insert(0, ROOT); sys.path.insert(0, ROOT + '/tests'); os.chdir(ROOT)
import numpy as np
import conftest, main, road_engine, tourism_data
from fastapi.testclient import TestClient
SGP = {'송산동','정방동','중앙동','천지동','효돈동','영천동','동홍동','서홍동','대륜동','대천동','중문동','예래동','대정읍','남원읍','성산읍','안덕면','표선면'}
def group(name):
    if not name: return None
    city = '서귀포시' if name in SGP else '제주시'
    return city + (' 읍면' if name[-1] in '읍면' else ' 동지역')
out = {}
with TestClient(main.app):
    t0 = time.time()
    while not road_engine.ENGINE.ready and time.time() - t0 < 120: time.sleep(0.3)
    G = road_engine.ENGINE
    E = len(G.elen); N = len(G.lat)
    classes = G.meta.get('classes') or []
    drive = {classes.index(c) for c in ('living_street', 'residential', 'unclassified', 'tertiary', 'secondary', 'primary', 'trunk') if c in classes}
    ok = np.isin(G.cls, list(drive))
    uu = np.repeat(np.arange(N), np.diff(G.indptr))
    eu = np.full(E, -1); ev = np.full(E, -1); eu[G.adj_eid] = uu; ev[G.adj_eid] = G.indices
    ok &= (eu >= 0)
    w = np.where(ok, G.elen, 0.0); cum = np.cumsum(w); tot = cum[-1]
    print('차가 다니는 길(로드뷰가 있을 만한 길):', round(tot / 1000), 'km /', round(G.elen.sum() / 1000), 'km')
    def geom(e, frm):
        la, lo = G.glat[G.goff[e]:G.goff[e + 1]], G.glng[G.goff[e]:G.goff[e + 1]]
        pts = list(zip(la.tolist(), lo.tolist()))
        if len(pts) < 2: pts = [(G.lat[eu[e]], G.lng[eu[e]]), (G.lat[ev[e]], G.lng[ev[e]])]
        d0 = (pts[0][0] - G.lat[frm]) ** 2 + (pts[0][1] - G.lng[frm]) ** 2; d1 = (pts[-1][0] - G.lat[frm]) ** 2 + (pts[-1][1] - G.lng[frm]) ** 2
        return pts if d0 <= d1 else pts[::-1]
    def bearing(a, b): return math.atan2((G.lng[b] - G.lng[a]) * G.lon_to_m, (G.lat[b] - G.lat[a]) * G.lat_to_m)
    def extend(prev, cur, used, need_m):
        pts, got = [], 0.0
        while got < need_m:
            best = None
            for k in range(G.indptr[cur], G.indptr[cur + 1]):
                nb, e = int(G.indices[k]), int(G.adj_eid[k])
                if e in used or not ok[e]: continue
                turn = abs((bearing(cur, nb) - bearing(prev, cur) + math.pi) % (2 * math.pi) - math.pi)
                if best is None or turn < best[0]: best = (turn, nb, e)
            if not best or best[0] > math.radians(100): break
            _, nb, e = best; used.add(e); pts += geom(e, cur)[1:]; got += G.elen[e]; prev, cur = cur, nb
        return pts, got
    def window(rng):
        e = int(np.searchsorted(cum, rng.random() * tot)); u, v = int(eu[e]), int(ev[e]); used = {e}
        mid = geom(e, u); L = float(G.elen[e])
        fwd, lf = extend(u, v, used, max(0, (200 - L) / 2))
        back, lb = extend(v, u, used, max(0, 200 - L - lf))
        if L + lf + lb < 200:
            f2, l2 = extend(u, v, used, 0) if False else ([], 0)
        line = back[::-1] + mid + fwd; length = L + lf + lb
        if length < 120: return None
        nodes = main.resample_polyline_at_intervals(line, interval_m=20.0)
        idx = set()
        for la, lo in nodes: idx.update(main.light_tree.query_ball_point(main.to_meters(la, lo), r=30))
        n = len(idx); per200 = n * 200.0 / max(length, 1)
        n50 = main.get_unique_lamps_count(nodes)        # 길의 '1km당 가로등 수'는 서비스가 50m 안으로 세므로 같은 자로 따로 셈
        need = 5 if length >= 180 else max(1, math.ceil(5 * length / 200))
        lab = '어두움' if n < need else ('밝음' if per200 >= 15 else '중간')
        m = nodes[len(nodes) // 2]
        g = group(tourism_data.region_of(m[0], m[1]))
        nm = (G.names[int(G.ename[e])] if G.ename is not None else '') or ''
        return {'lat': round(m[0], 6), 'lng': round(m[1], 6), 'len': int(length), 'lamps': n, 'lamps50': n50, 'label': lab, 'group': g, 'dong': tourism_data.region_of(m[0], m[1]), 'road': nm, 'cls': classes[int(G.cls[e])]}
    rng = random.Random(1127); pop = []
    while len(pop) < 6000:
        x = window(rng)
        if x and x['group']: pop.append(x)
out['pop'] = pop
print('\n[제주 전체 무작위 6,000구간] 자료 기준 분포 (길이에 비례해 뽑음)')
gs = ['제주시 동지역', '제주시 읍면', '서귀포시 동지역', '서귀포시 읍면']
for g in gs + ['전체']:
    S = [p for p in pop if g == '전체' or p['group'] == g]; n = len(S)
    c = {k: sum(p['label'] == k for p in S) for k in ('어두움', '중간', '밝음')}
    print(f" {g}: {n}구간({n / len(pop) * 100:.0f}%)  어두움 {c['어두움'] / n * 100:.0f}% · 중간 {c['중간'] / n * 100:.0f}% · 밝음 {c['밝음'] / n * 100:.0f}%  | 가로등 0개 구간 {sum(p['lamps'] == 0 for p in S) / n * 100:.0f}%")
hv = lambda a, b: main.haversine_distance(a['lat'], a['lng'], b['lat'], b['lng'])
rng2 = random.Random(2026); chosen = []
for g in gs:
    for lab, k in (('어두움', 7), ('밝음', 5), ('중간', 3)):
        c = [p for p in pop if p['group'] == g and p['label'] == lab]; rng2.shuffle(c); got = 0
        for p in c:
            if got >= k: break
            if all(hv(p, q) > 500 for q in chosen): chosen.append(p); got += 1
for i, p in enumerate(chosen, 1): p['id'] = i
json.dump([{k: v for k, v in p.items() if k != 'lamps50'} for p in chosen], open(os.path.join(OUT, 'road_sample_60.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=0)
print('\n확인할 표본', len(chosen), '곳')
for p in chosen: print(p['id'], p['group'], p['dong'], p['label'], f"{p['len']}m에 {p['lamps']}개", p['road'] or '(이름 없는 길)', p['cls'], f"{p['lat']},{p['lng']}")

# 지도 그림용: 6,000구간 전체를 가볍게 저장
_L = {'어두움': 0, '중간': 1, '밝음': 2}
# 한 줄 = [위도x1e4, 경도x1e4, 0 어두움·1 중간·2 밝음, 길이(m), 30m 안 가로등 수, 50m 안 가로등 수]
json.dump({'what': '도로 길이에 비례해 무작위로 뽑은 200m 구간', 'seed': 1127, 'n': len(pop),
           'columns': ['lat_e4', 'lng_e4', 'label(0 어두움,1 중간,2 밝음)', 'len_m', 'lamps_30m', 'lamps_50m'],
           'rows': [[int(round(p['lat'] * 1e4)), int(round(p['lng'] * 1e4)), _L[p['label']], p['len'], p['lamps'], p['lamps50']] for p in pop]},
          open(os.path.join(OUT, 'road_sample.json'), 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
_st = {}
for g in gs + ['전체']:
    S = [p for p in pop if g == '전체' or p['group'] == g]; n = len(S)
    _st[g] = {'n': n, 'share': n / len(pop), 'dark': sum(p['label'] == '어두움' for p in S) / n, 'mid': sum(p['label'] == '중간' for p in S) / n, 'bright': sum(p['label'] == '밝음' for p in S) / n, 'zero': sum(p['lamps'] == 0 for p in S) / n}
print(json.dumps(_st, ensure_ascii=False))

# 점수 읽는 법용: 6,000구간의 1km당 가로등 수 분포 (5% 간격)
import numpy as _np
# [2026-11-28 고침] 길의 '1km당 가로등 수'는 50m 안의 가로등으로 세는데, 처음엔 여기서 30m 로 센 분포와 견줘서 순위가 실제보다 높게 나왔음. 같은 50m 로 맞춤
_v = sorted(p['lamps50'] / max(p['len'], 1) * 1000 for p in pop)
_v30 = sorted(p['lamps'] / max(p['len'], 1) * 1000 for p in pop)
json.dump({"what": "6,000구간의 1km당 가로등 수 분포 (0%부터 5% 간격). 지도 화면의 LPK_Q 와 같아야 함", "n": len(_v), "radius_m": 50,
           "q": [round(float(_np.percentile(_v, q)), 1) for q in range(0, 101, 5)],
           "q_30m": [round(float(_np.percentile(_v30, q)), 1) for q in range(0, 101, 5)]},
          open(os.path.join(OUT, 'lpk_quantiles.json'), 'w', encoding='utf-8'), ensure_ascii=False)
