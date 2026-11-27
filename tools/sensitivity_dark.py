# -*- coding: utf-8 -*-
"""[2026-11-27] '어두운 구간' 기준을 바꿔도 밝은 길이 어두운 구간을 줄이는지 다시 재 보는 실험.

왜: 대표 숫자(어두운 구간이 줄었다)는 '우리가 정한 어두움'(200m 안에 가로등 5개 미만)을 '우리 길찾기'가 줄였다는 것이라,
     기준을 조금만 바꿔도 결과가 뒤집힌다면 믿기 어렵다. 그래서 길은 그대로 두고 자(기준)만 바꿔서 다시 잰다.
방법: tests/data/pairs.json 의 40쌍마다 자체 길찾기 엔진으로 ①가장 짧은 길 ②밝은 길(지도 화면과 같은 우회 한도 안에서 어두운 구간이 가장 적은 길)을 만들고,
     기준 9가지(구간 길이 100·200·300m × 가로등 3·5·7개 미만)로 어두운 길이를 잰다. 밖의 서비스(카카오·티맵)는 부르지 않아 누구나 다시 돌릴 수 있다.
쓰는 법:  python tools/sensitivity_dark.py   → data/verify/sensitivity_dark.json
"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "tests")); os.chdir(ROOT)
import conftest  # noqa: F401  (시험용 설정: 밖의 서비스를 부르지 않게 함)
import main
import road_engine
from fastapi.testclient import TestClient

BETAS = (1.0, 3.0)
GRID = [(w, t) for w in (100, 200, 300) for t in (3, 5, 7)]


def dark_m(coords, dist):
    return int(sum(max(0, s["end_m"] - s["start_m"]) for s in (main.find_dark_sections(coords, dist) or [])))


def run():
    pairs = json.load(open(os.path.join(ROOT, "tests", "data", "pairs.json"), encoding="utf-8"))
    W0, T0 = main.DARK_WINDOW_M, main.DARK_MIN_LAMPS
    routes = []
    with TestClient(main.app):
        t0 = time.time()
        while not road_engine.ENGINE.ready and time.time() - t0 < 180: time.sleep(0.3)
        eng = road_engine.ENGINE
        for p in pairs:
            a = [float(x) for x in p["sxy"].split(",")]; b = [float(x) for x in p["exy"].split(",")]
            sh = eng.route(a[0], a[1], b[0], b[1], beta=0.0, snap_max=main.ENGINE_SNAP_OK_M)
            if not sh: continue
            limit = min(sh["distance_m"] * 1.25, sh["distance_m"] + 1000.0)
            best, bm = sh, dark_m(sh["coords"], sh["distance_m"])
            for beta in BETAS:
                r = eng.route(a[0], a[1], b[0], b[1], beta=beta, snap_max=main.ENGINE_SNAP_OK_M)
                if not r or r["distance_m"] > limit: continue
                m = dark_m(r["coords"], r["distance_m"])
                if (m, r["distance_m"]) < (bm, best["distance_m"]): best, bm = r, m
            routes.append((p, sh, best))
        def lamps(r):
            idx = set()
            for lat, lng in main.resample_polyline_at_intervals(r["coords"], interval_m=20.0):
                idx.update(main.light_tree.query_ball_point(main.to_meters(lat, lng), r=30))
            return len(idx)
        out = {"pairs": len(routes), "by": "자체 길찾기 엔진 (OSM 도로망). 카카오·티맵 경로가 아님", "grid": []}
        ds, db = sum(s["distance_m"] for _, s, _ in routes), sum(b["distance_m"] for _, _, b in routes)
        out["dist_short_km"], out["dist_bright_km"] = round(ds / 1000, 1), round(db / 1000, 1)
        out["extra_min_avg"] = round((db - ds) / 67.0 / len(routes), 1)
        out["extra_min_max"] = round(max((b["distance_m"] - s["distance_m"]) / 67.0 for _, s, b in routes), 1)
        out["changed"] = sum(1 for _, s, b in routes if b is not s)
        ls, lb = sum(lamps(s) for _, s, _ in routes), sum(lamps(b) for _, _, b in routes)
        out["lamps_per_km_short"], out["lamps_per_km_bright"] = round(ls / (ds / 1000), 1), round(lb / (db / 1000), 1)
        for w, t in GRID:
            main.DARK_WINDOW_M, main.DARK_MIN_LAMPS = w, t
            s_m = sum(dark_m(s["coords"], s["distance_m"]) for _, s, _ in routes)
            b_m = sum(dark_m(b["coords"], b["distance_m"]) for _, _, b in routes)
            worse = sum(1 for _, s, b in routes if dark_m(b["coords"], b["distance_m"]) > dark_m(s["coords"], s["distance_m"]))
            out["grid"].append({"window_m": w, "min_lamps": t, "short_dark_m": s_m, "bright_dark_m": b_m,
                                "cut_pct": (round((1 - b_m / s_m) * 100, 1) if s_m else None), "pairs_worse": worse, "standard": (w, t) == (W0, T0)})
        main.DARK_WINDOW_M, main.DARK_MIN_LAMPS = W0, T0
    return out


if __name__ == "__main__":
    res = run()
    with open(os.path.join(ROOT, "data", "verify", "sensitivity_dark.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(json.dumps(res, ensure_ascii=False))
