# -*- coding: utf-8 -*-
"""[2026-11-26] 자체 길찾기 엔진 (실험용) — 도로망 위에서 '어두운 길은 더 멀게' 쳐서 가장 밝은 길을 직접 계산

지금까지: 길은 티맵이 준 후보 서너 개 중에서 골랐음 → 후보에 없는 길은 고를 수 없음 (40쌍 시험에서 7쌍은 어두운 구간을 못 피함)
이 엔진:  오픈스트리트맵 도로망(data/roads_jeju.npz, tools/save_road_graph.py 가 만듦)의 모든 길을 놓고 직접 계산

계산 방법
  1. 구간(edge)마다 20m 간격으로 점을 찍어, 30m 안에 가로등이 하나도 없는 점의 비율 = '어두운 비율'(0~1)을 구함
     (30m 는 기존 '어두운 구간' 판정과 같은 반경)
  2. 구간의 비용 = 길이 × (1 + β × 어두운 비율)
       β = 0 이면 그냥 가장 짧은 길, β 가 클수록 어두운 구간을 더 멀리 돌아서 피함
       예) β = 2 이면 어두운 100m 를 밝은 300m 와 같게 침
  3. 비용의 합이 가장 작은 길을 다익스트라 알고리즘으로 찾음 (scipy 의 C 구현 사용)

자료: © OpenStreetMap contributors (ODbL). 받은 길을 저장해도 되는 자료라, 티맵·카카오 결과와 달리 한도·저장 제한이 없음
"""
import json
import math
import os
import threading
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
GRAPH_FILE = os.path.join(HERE, "data", "roads_jeju.npz")
META_FILE = os.path.join(HERE, "data", "roads_jeju.meta.json")
SAMPLE_M = 20.0            # 구간 위에 점을 찍는 간격
LAMP_NEAR_M = 30.0         # 이 안에 가로등이 있으면 그 점은 '밝음'
SNAP_MAX_M = 300.0         # 출발·도착에서 가장 가까운 길까지 이보다 멀면 못 찾은 것으로 봄
WALK_MPS = 1.17            # 걷는 속도 (티맵 보행 시간과 비슷하게 맞춤: 2,873m ≈ 41분)
STEPS_PENALTY = 0.5        # 계단 구간은 길이를 1.5배로 침 (유모차·어르신)


def _bearing(a, b):
    """a→b 로 갈 때 향하는 방향 (도, 북쪽 0·동쪽 90)"""
    return math.degrees(math.atan2((b[1] - a[1]) * math.cos(math.radians(a[0])), b[0] - a[0])) % 360.0


def _turn_word(b_prev, b_next):
    d = ((b_next - b_prev + 180.0) % 360.0) - 180.0        # 오른쪽 +, 왼쪽 -
    if abs(d) < 30: return ""
    if abs(d) > 150: return "유턴 후 "
    return ("우회전" if d > 0 else "좌회전") + " 후 "


def _eul(word):
    """'중앙로' → '중앙로를', '광양11길' → '광양11길을' (받침에 맞는 조사)"""
    ch = word[-1:]
    if "가" <= ch <= "힣": return word + ("을" if (ord(ch) - 0xAC00) % 28 else "를")
    return word + ("을" if ch in "013678" else "를")


SMALL_PIECE_NODES = 50          # 점이 이보다 적은 덩어리는 '끊긴 작은 조각'으로 봄
LADDER = (0.0, 0.5, 1.0, 2.0, 3.0, 5.0, 8.0, 12.0, 20.0)      # route_ranked 가 길을 뽑을 때 쓰는 가중치들


class RoadEngine:
    def __init__(self):
        self.ready = False
        self._tl = threading.local()       # 요청(스레드)마다 따로: 마지막으로 길을 못 찾은 까닭
        self._ladder_cache = {}
        self.meta = {}
        self.error = None

    # ───────── 준비 ─────────
    def load(self, light_tree, to_meters, lat_to_m, lon_to_m, path=GRAPH_FILE):
        """도로망을 읽고, 구간마다 어두운 비율을 계산해 둠. light_tree = 가로등 KD트리(미터 좌표)"""
        t0 = time.time()
        try:
            if not os.path.exists(path):
                self.error = "도로망 파일이 없어요 (data/roads_jeju.npz)"
                return False
            if light_tree is None:
                self.error = "가로등 자료가 아직 준비되지 않았어요"
                return False
            from scipy.sparse import csr_matrix
            from scipy.spatial import cKDTree
            z = np.load(path)
            self.lat = z["node_lat"].astype(np.float64) / 1e7
            self.lng = z["node_lng"].astype(np.float64) / 1e7
            eu, ev = z["edge_u"].astype(np.int64), z["edge_v"].astype(np.int64)
            elen = z["edge_len"].astype(np.float64)
            self.cls = z["edge_cls"]
            # 도로 이름 (없는 옛 자료여도 동작: 이름 없이 길만 돌려줌)
            self.ename = z["edge_name"] if "edge_name" in z.files else None
            self.names = [str(x) for x in z["names"]] if "names" in z.files else [""]
            self.goff = z["geom_off"].astype(np.int64)
            self.glat = z["geom_lat"].astype(np.float64) / 1e7
            self.glng = z["geom_lng"].astype(np.float64) / 1e7
            N, E = len(self.lat), len(eu)
            self.lat_to_m, self.lon_to_m = lat_to_m, lon_to_m
            # 점 좌표(미터)와 가장 가까운 점 찾기용 트리
            self.ny, self.nx = self.lat * lat_to_m, self.lng * lon_to_m
            self.node_tree = cKDTree(np.column_stack([self.ny, self.nx]))

            # 1) 구간마다 어두운 비율: 굽은 모양의 각 선분 위에 SAMPLE_M 간격으로 점을 찍음
            gy, gx = self.glat * lat_to_m, self.glng * lon_to_m
            edge_of_pt = np.repeat(np.arange(E), np.diff(self.goff))            # 굽은 모양의 점 → 어느 구간인지
            seg_ok = edge_of_pt[:-1] == edge_of_pt[1:]                          # 같은 구간 안의 이웃한 두 점
            a_y, a_x, b_y, b_x = gy[:-1][seg_ok], gx[:-1][seg_ok], gy[1:][seg_ok], gx[1:][seg_ok]
            seg_edge = edge_of_pt[:-1][seg_ok]
            seg_len = np.hypot(b_y - a_y, b_x - a_x)
            n_s = np.maximum(1, np.ceil(seg_len / SAMPLE_M).astype(np.int64))   # 선분마다 찍을 점 수
            rep = np.repeat(np.arange(len(seg_len)), n_s)
            k = np.arange(len(rep)) - np.repeat(np.cumsum(n_s) - n_s, n_s)      # 선분 안에서 몇 번째 점인지
            t = (k + 0.5) / n_s[rep]
            sy, sx = a_y[rep] + (b_y[rep] - a_y[rep]) * t, a_x[rep] + (b_x[rep] - a_x[rep]) * t
            d, _ = light_tree.query(np.column_stack([sy, sx]), k=1, distance_upper_bound=LAMP_NEAR_M)
            unlit = ~np.isfinite(d)
            s_edge = seg_edge[rep]
            tot = np.bincount(s_edge, minlength=E).astype(np.float64)
            dark = np.bincount(s_edge, weights=unlit.astype(np.float64), minlength=E)
            self.dark_frac = np.where(tot > 0, dark / np.maximum(tot, 1), 0.0)
            self.elen = elen
            self.steps = (self.cls == self._cls_index("steps"))

            # 2) 양방향 그래프 (같은 두 점을 잇는 길이 여럿이면 가장 짧은 것만)
            uu, vv, ee = np.concatenate([eu, ev]), np.concatenate([ev, eu]), np.concatenate([np.arange(E), np.arange(E)])
            order = np.lexsort((np.concatenate([elen, elen]), vv, uu))
            uu, vv, ee = uu[order], vv[order], ee[order]
            first = np.ones(len(uu), dtype=bool)
            first[1:] = (uu[1:] != uu[:-1]) | (vv[1:] != vv[:-1])
            uu, vv, ee = uu[first], vv[first], ee[first]
            self.indptr = np.concatenate([[0], np.cumsum(np.bincount(uu, minlength=N))]).astype(np.int32)
            self.indices = vv.astype(np.int32)
            self.adj_eid = ee
            self._csr = csr_matrix
            self.N, self.E = N, E
            # 3) [2026-11-26] 서로 이어진 길끼리 '덩어리' 번호를 매김. 지도 자료에는 다른 길과 안 이어진 끊긴 조각이 있어서,
            #    출발지가 그런 조각에 붙으면 길을 못 찾았음(중문). 출발지·도착지는 같은 덩어리 안에서 붙임
            from scipy.sparse.csgraph import connected_components
            n_comp, labels = connected_components(csr_matrix((np.ones(len(self.indices), dtype=np.int8), self.indices, self.indptr), shape=(N, N)),
                                                  directed=False)
            self.comp = labels.astype(np.int32)
            self.comp_size = np.bincount(self.comp, minlength=n_comp)
            self._ladder_cache = {}
            try:
                self.meta = json.load(open(META_FILE, encoding="utf-8"))
            except Exception:
                self.meta = {}
            self.meta.update({"components": int(n_comp), "main_component_pct": round(float(self.comp_size.max()) / max(N, 1) * 100, 1),
                              "small_piece_nodes": int((self.comp_size[self.comp] < SMALL_PIECE_NODES).sum())})
            self.meta.update({"nodes": int(N), "edges": int(E), "dark_edge_pct": round(float((self.dark_frac >= 0.5).mean() * 100), 1),
                              "dark_km": round(float((self.dark_frac * elen).sum() / 1000), 1), "total_km": round(float(elen.sum() / 1000), 1),
                              "load_sec": round(time.time() - t0, 2)})
            self.ready = True
            self.error = None
            print(f"🧭 [자체 길찾기] 도로망 준비: 점 {N:,}개 · 구간 {E:,}개 · 전체 {self.meta['total_km']:,}km "
                  f"(그중 가로등 없는 길 {self.meta['dark_km']:,}km) · {self.meta['load_sec']}초")
            return True
        except Exception as e:
            self.error = f"{type(e).__name__}: {e}"
            print(f"⚠️ [자체 길찾기] 준비 실패 (다른 기능은 그대로 동작): {self.error}")
            return False

    def _cls_index(self, name):
        classes = (self.meta or {}).get("classes") or ["footway", "path", "pedestrian", "steps"]
        return classes.index(name) if name in classes else 3

    # ───────── 길 찾기 ─────────
    def _snap(self, lat, lng):
        d, i = self.node_tree.query([lat * self.lat_to_m, lng * self.lon_to_m], k=1)
        return (int(i), float(d)) if d <= SNAP_MAX_M else (None, float(d))

    @property
    def last_fail(self):
        return getattr(self._tl, "fail", None)

    def _near_by_comp(self, lat, lng, k=24):
        """300m 안의 가까운 점들을 덩어리별로 하나씩(가장 가까운 것): {덩어리 번호: (점 번호, 거리)}"""
        d, i = self.node_tree.query([lat * self.lat_to_m, lng * self.lon_to_m], k=k, distance_upper_bound=SNAP_MAX_M)
        out = {}
        for dd, ii in zip(np.atleast_1d(d), np.atleast_1d(i)):
            if not np.isfinite(dd): continue
            c = int(self.comp[int(ii)])
            if c not in out: out[c] = (int(ii), float(dd))
        return out

    def nearest_road_point(self, lat, lng, max_m=SNAP_MAX_M):
        """가장 가까운 길 위의 점 → (위도, 경도, 거리 m). max_m 안에 없으면 None. 끊긴 작은 조각보다 큰 덩어리의 점을 먼저 고름"""
        if not self.ready: return None
        d, i = self.node_tree.query([lat * self.lat_to_m, lng * self.lon_to_m], k=8, distance_upper_bound=max_m)
        hits = [(float(dd), int(ii)) for dd, ii in zip(np.atleast_1d(d), np.atleast_1d(i)) if np.isfinite(dd)]
        if not hits: return None
        big = [h for h in hits if self.comp_size[self.comp[h[1]]] >= SMALL_PIECE_NODES]
        dd, ii = (big or hits)[0]
        return float(self.lat[ii]), float(self.lng[ii]), dd

    def _snap_pair(self, s_lat, s_lng, e_lat, e_lng):
        """출발지·도착지를 '같은 덩어리'의 점에 붙임 → (s, ds, e, de, 까닭). 못 붙이면 s 가 None 이고 까닭이 들어감"""
        a, b = self._near_by_comp(s_lat, s_lng), self._near_by_comp(e_lat, e_lng)
        if not a: return None, 0.0, None, 0.0, "start_off_road"
        if not b: return None, 0.0, None, 0.0, "end_off_road"
        best = None
        for c in set(a) & set(b):
            # 아주 작은 조각(건물 안 통로 등)보다 큰 덩어리를 먼저 고르도록 30m 만큼 불리하게
            cost = a[c][1] + b[c][1] + (30.0 if self.comp_size[c] < SMALL_PIECE_NODES else 0.0)
            if best is None or cost < best[0]: best = (cost, c)
        if best is None: return None, 0.0, None, 0.0, "not_connected"
        c = best[1]
        return a[c][0], a[c][1], b[c][0], b[c][1], None

    def route(self, s_lat, s_lng, e_lat, e_lng, beta=2.0, avoid_steps=True, snap_max=None):
        """가장 '비용'이 작은 길. 돌려주는 것: {"coords": [[lat, lng], …], "distance_m", "time_sec", "dark_m"(이 엔진 기준), …} 또는 None.
        snap_max = 출발지·도착지에서 길까지 이보다 멀면(m) 길을 만들지 않음 (그 사이는 직선으로 잇기 때문)"""
        self._tl.fail = None
        if not self.ready:
            self._tl.fail = "not_ready"; return None
        from scipy.sparse.csgraph import dijkstra
        t0 = time.time()
        s, ds, e, de, why = self._snap_pair(s_lat, s_lng, e_lat, e_lng)
        if s is None:
            self._tl.fail = why; return None
        if snap_max is not None and max(ds, de) > snap_max:
            self._tl.fail = "snap_too_far"; return None
        if s == e:
            self._tl.fail = "same_point"; return None
        w = self.elen * (1.0 + float(beta) * self.dark_frac)
        if avoid_steps: w = w + self.elen * STEPS_PENALTY * self.steps
        g = self._csr((w[self.adj_eid], self.indices, self.indptr), shape=(self.N, self.N))
        # 너무 먼 곳까지 계산하지 않게 한도를 둠: (직선 거리 × 4 + 2km) × (1 + β)
        straight = math.hypot(self.ny[e] - self.ny[s], self.nx[e] - self.nx[s])
        dist, pred = dijkstra(g, directed=True, indices=s, return_predecessors=True, limit=(straight * 4 + 2000.0) * (1.0 + float(beta)))
        if not np.isfinite(dist[e]):
            self._tl.fail = "no_path"; return None
        nodes = [e]
        while nodes[-1] != s:
            p = int(pred[nodes[-1]])
            if p < 0: return None
            nodes.append(p)
        nodes.reverse()
        coords, total, dark_m, steps_m = [[float(s_lat), float(s_lng)]], 0.0, 0.0, 0.0
        runs = []                                        # 같은 이름의 길을 이어서 걷는 덩어리: [이름, 길이 m, 시작 위도, 시작 경도]
        for a, b in zip(nodes, nodes[1:]):
            lo, hi = self.indptr[a], self.indptr[a + 1]
            j = lo + int(np.nonzero(self.indices[lo:hi] == b)[0][0])
            eid = int(self.adj_eid[j])
            g0, g1 = int(self.goff[eid]), int(self.goff[eid + 1])
            la, ln = self.glat[g0:g1], self.glng[g0:g1]
            # 저장된 방향(u→v)과 반대로 지나면 뒤집음
            if abs(la[0] - self.lat[a]) + abs(ln[0] - self.lng[a]) > abs(la[-1] - self.lat[a]) + abs(ln[-1] - self.lng[a]):
                la, ln = la[::-1], ln[::-1]
            pts = np.column_stack([la, ln]).tolist()
            coords.extend(pts if coords[-1] != pts[0] else pts[1:])
            total += float(self.elen[eid]); dark_m += float(self.elen[eid] * self.dark_frac[eid])
            if self.steps[eid]: steps_m += float(self.elen[eid])
            nm = self.names[int(self.ename[eid])] if self.ename is not None else ""
            b_in, b_out = _bearing(pts[0], pts[1]), _bearing(pts[-2], pts[-1])      # 이 구간에 들어설 때·나올 때 향하는 방향
            if runs and runs[-1][0] == nm:
                runs[-1][1] += float(self.elen[eid]); runs[-1][5] = b_out
            else: runs.append([nm, float(self.elen[eid]), float(pts[0][0]), float(pts[0][1]), b_in, b_out])
        coords.append([float(e_lat), float(e_lng)])
        total_all = total + ds + de                      # 출발·도착에서 길까지의 직선 거리 포함
        # 이름 없는 짧은 덩어리(40m 미만)는 앞 덩어리에 붙여서 안내가 잘게 쪼개지지 않게 함
        merged = []
        for r in runs:
            if merged and (r[0] == merged[-1][0] or (not r[0] and r[1] < 40)):
                merged[-1][1] += r[1]; merged[-1][5] = r[5]
            else: merged.append(list(r))
        roads = []
        for r in merged:
            if r[0] and r[0] not in roads: roads.append(r[0])
        # [2026-11-26] 길이 바뀌는 곳에서 어느 쪽으로 꺾는지도 알려 줌 (앞 덩어리를 나올 때 방향과 다음 덩어리에 들어설 때 방향의 차이)
        steps, prev_out = [], None
        for r in merged:
            if r[1] < 10: continue
            turn = _turn_word(prev_out, r[4]) if prev_out is not None else ""
            # 티맵 안내와 같은 말투로 ("우회전 후 중앙로를 따라 1290m 이동") — 지도 화면의 중국어 바꾸기·짧게 줄이기가 그대로 통함
            steps.append({"text": f"{turn}{(_eul(r[0]) + ' 따라 ') if r[0] else ''}{int(round(r[1] / 10.0)) * 10}m 이동", "lat": r[2], "lng": r[3]})
            prev_out = r[5]
        return {"coords": coords, "distance_m": int(round(total_all)), "time_sec": int(round(total_all / WALK_MPS)),
                "dark_m": int(round(dark_m)), "steps_m": int(round(steps_m)), "cost": float(dist[e]), "beta": float(beta),
                "roads": roads, "steps": steps,
                "snap_m": [int(round(ds)), int(round(de))], "nodes": len(nodes), "ms": int((time.time() - t0) * 1000)}

    def route_ranked(self, s_lat, s_lng, e_lat, e_lng, beta, dark_fn, snap_max=None):
        """[2026-11-26] 화면과 '같은 자'로 고르는 길.
        엔진은 '가로등 30m 안에 없는 길이'를 줄이는데, 화면·점수의 어두운 구간은 '200m 에 가로등 5개 미만'이라 자가 달랐음
        (가중치를 올렸는데 화면의 어두운 구간이 늘어나는 일이 15쌍 중 4쌍).
        → 정해진 가중치 사다리(LADDER)로 길을 여러 개 뽑고, 각 길을 화면과 같은 자(dark_fn)로 다시 잰 뒤,
          '길이 + beta × 어두운 구간'이 가장 작은 길을 고름. 후보가 늘 같으므로, beta 를 올리면 어두운 구간은 절대 늘지 않고 길이는 절대 줄지 않음.
        dark_fn(coords, distance_m) → 화면 기준 어두운 구간 길이(m)"""
        key = (round(s_lat, 5), round(s_lng, 5), round(e_lat, 5), round(e_lng, 5), snap_max)
        cands = self._ladder_cache.get(key)
        t0 = time.time()
        if cands is None:
            uniq = {}
            for b in LADDER:
                r = self.route(s_lat, s_lng, e_lat, e_lng, beta=b, snap_max=snap_max)
                if not r: break
                k = (r["distance_m"], r["nodes"], round(r["cost"] - b * r["dark_m"], 1))
                if k not in uniq:
                    r["dark_window_m"] = int(dark_fn(r["coords"], r["distance_m"]))
                    uniq[k] = r
            cands = list(uniq.values())
            if len(self._ladder_cache) >= 64: self._ladder_cache.pop(next(iter(self._ladder_cache)))
            self._ladder_cache[key] = cands        # 우리 도로망·가로등 자료로 한 계산이라 잠깐 기억해도 됨 (밝기 조절 막대를 움직일 때 바로 답하려고)
        if not cands: return None
        b = float(beta)
        best = min(cands, key=lambda r: (r["distance_m"] + b * r["dark_window_m"], r["distance_m"]))
        out = dict(best); out["beta"] = b; out["ranked_from"] = len(cands); out["ms"] = int((time.time() - t0) * 1000)
        return out

    def status(self):
        return {"ready": self.ready, "error": self.error, **({k: self.meta.get(k) for k in
                ("nodes", "edges", "total_km", "dark_km", "dark_edge_pct", "components", "main_component_pct", "small_piece_nodes",
                 "osm_base", "built_at", "load_sec", "license")} if self.ready else {})}


ENGINE = RoadEngine()
