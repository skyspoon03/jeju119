# -*- coding: utf-8 -*-
"""[2026-11-28] 우리가 고른 40쌍이 아니라 '무작위로 뽑은 버스정류장 쌍'에서도 밝은 길이 어두운 구간을 줄이는지 재 보는 실험.

왜: 대표 숫자(어두운 구간 81% 감소)는 40쌍에서 나왔다. 쌍이 적고, 어떻게 골랐느냐에 따라 달라질 수 있다.
     그래서 제주 전체 버스정류장에서 컴퓨터가 무작위로 쌍을 뽑아 같은 방법으로 다시 잰다.
뽑는 법: 버스정류소현황(2022-11-01)의 정류장을 네 지역(제주시 동지역·읍면, 서귀포시 동지역·읍면)으로 나누고,
     지역마다 출발 정류장을 무작위로 뽑은 뒤, 직선으로 500m~2,500m 떨어진 정류장 가운데 하나를 무작위로 도착지로 삼는다.
     지역마다 300쌍. 씨앗(seed)을 고정해 누가 돌려도 같은 쌍이 나온다.
재는 법: tools/sensitivity_dark.py 와 같다. 자체 길찾기 엔진으로 ①가장 짧은 길 ②밝은 길(지도 화면과 같은 우회 한도
     안에서 어두운 구간이 가장 적은 길)을 만들고, 서비스 기준(200m 안에 가로등 5개 미만)으로 어두운 길이를 잰다.
     밖의 서비스(카카오·티맵)는 부르지 않는다.
쓰는 법:  python tools/bench_random_pairs.py   → data/verify/random_pairs.json   (몇 분 걸림)
"""
import contextlib
import csv
import json
import math
import os
import random
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "tests")); os.chdir(ROOT)
import conftest  # noqa: F401  (시험용 설정: 밖의 서비스를 부르지 않게 함)
import main
import road_engine
import tourism_data
from fastapi.testclient import TestClient

SEED = 20261128
PER_GROUP = 300
D_MIN, D_MAX = 500.0, 2500.0
BETAS = (1.0, 3.0)                       # 서비스가 자체 엔진에서 뽑는 후보와 같음
BETAS_WIDE = (1.0, 3.0, 6.0, 10.0, 20.0)   # '더 돌아가도 된다면'을 볼 때만 쓰는 넓은 후보
DETOURS = [("10%까지", 1.10, 400.0), ("25%까지 (지금 서비스)", 1.25, 1000.0), ("50%까지", 1.50, 2000.0), ("2배까지", 2.00, 4000.0)]
WALK_M_PER_MIN = 67.0
GROUPS = ["제주시 동지역", "제주시 읍면", "서귀포시 동지역", "서귀포시 읍면"]
SGP = {"송산동", "정방동", "중앙동", "천지동", "효돈동", "영천동", "동홍동", "서홍동", "대륜동", "대천동", "중문동", "예래동",
       "대정읍", "남원읍", "성산읍", "안덕면", "표선면"}
STOPS_CSV = os.path.join(ROOT, "data", "제주특별자치도_버스정류소현황_20221101.csv")


def group_of(lat, lng):
    name = tourism_data.region_of(lat, lng)
    if not name: return None, None
    city = "서귀포시" if name in SGP else "제주시"
    return city + (" 읍면" if name[-1] in "읍면" else " 동지역"), name


def load_stops():
    for enc in ("utf-8-sig", "cp949"):
        try:
            with open(STOPS_CSV, encoding=enc) as f: rows = list(csv.DictReader(f))
            break
        except UnicodeDecodeError: continue
    out, seen = [], set()
    for r in rows:
        try: lat, lng = float(r["위도"]), float(r["경도"])
        except (KeyError, ValueError): continue
        key = (round(lat, 5), round(lng, 5))
        if key in seen or not (33.0 < lat < 34.1 and 126.0 < lng < 127.1): continue    # 같은 자리 두 번, 제주 밖 좌표는 뺌
        seen.add(key)
        g, dong = group_of(lat, lng)
        if g: out.append({"name": r["정류소명"], "lat": lat, "lng": lng, "group": g, "dong": dong})
    return out


@contextlib.contextmanager
def _app_started():
    """가로등·도로망 자료를 읽어 둔 상태로 만든다. 이미 켜져 있으면(자동 시험 안에서 부를 때) 다시 켜지 않는다"""
    if road_engine.ENGINE.ready:
        yield; return
    with TestClient(main.app):
        t0 = time.time()
        while not road_engine.ENGINE.ready and time.time() - t0 < 180: time.sleep(0.3)
        yield


def dark_m(coords, dist):
    return int(sum(max(0, s["end_m"] - s["start_m"]) for s in (main.find_dark_sections(coords, dist) or [])))


def measure(eng, a_lat, a_lng, b_lat, b_lng):
    """한 쌍: 가장 짧은 길과, 우회 한도 안에서 어두운 구간이 가장 적은 길. 길을 못 찾으면 None"""
    sh = eng.route(a_lat, a_lng, b_lat, b_lng, beta=0.0, snap_max=main.ENGINE_SNAP_OK_M)
    if not sh or sh["distance_m"] < 100: return None
    limit = min(sh["distance_m"] * 1.25, sh["distance_m"] + 1000.0)
    best, bm = sh, dark_m(sh["coords"], sh["distance_m"])
    sm = bm
    wide = []
    for beta in BETAS_WIDE:
        r = eng.route(a_lat, a_lng, b_lat, b_lng, beta=beta, snap_max=main.ENGINE_SNAP_OK_M)
        if not r: continue
        m = dark_m(r["coords"], r["distance_m"])
        wide.append((m, r["distance_m"]))
        if beta in BETAS and r["distance_m"] <= limit and (m, r["distance_m"]) < (bm, best["distance_m"]): best, bm = r, m
    return {"short_m": int(sh["distance_m"]), "bright_m": int(best["distance_m"]), "short_dark_m": sm, "bright_dark_m": bm,
            "changed": best is not sh, "_wide": wide, "_short": float(sh["distance_m"])}


def detour_table(rows):
    """돌아가도 되는 한도를 바꾸면 어두운 구간이 얼마나 더 줄어드는지 (넓은 후보 BETAS_WIDE 로)"""
    out = []
    for name, mul, add in DETOURS:
        s = b = 0; extra = 0.0; cleared = 0
        for r in rows:
            limit = min(r["_short"] * mul, r["_short"] + add); best = (r["short_dark_m"], r["_short"])
            for c in r["_wide"]:
                if c[1] <= limit and c < best: best = c
            s += r["short_dark_m"]; b += best[0]; extra += (best[1] - r["_short"]) / WALK_M_PER_MIN
            cleared += 1 if (r["short_dark_m"] > 0 and best[0] == 0) else 0
        out.append({"limit": name, "cut_pct": round((1 - b / s) * 100, 1) if s else None, "extra_min_avg": round(extra / max(len(rows), 1), 2), "no_dark_left": cleared})
    return out


def pct(a, f):
    s = sorted(a)
    return s[min(len(s) - 1, int(f * len(s)))] if s else None


def summarize(rows, rng):
    n = len(rows)
    if not n: return {"pairs": 0}
    s_dark, b_dark = sum(r["short_dark_m"] for r in rows), sum(r["bright_dark_m"] for r in rows)
    s_dist, b_dist = sum(r["short_m"] for r in rows), sum(r["bright_m"] for r in rows)
    had = [r for r in rows if r["short_dark_m"] > 0]
    extra = [(r["bright_m"] - r["short_m"]) / WALK_M_PER_MIN for r in rows]
    extra_changed = [(r["bright_m"] - r["short_m"]) / WALK_M_PER_MIN for r in rows if r["changed"]]
    boots = []
    for _ in range(2000):                                    # 쌍을 다시 뽑아 보는 방식(부트스트랩)으로 줄어든 비율이 얼마나 흔들리는지 봄
        sm = bm = 0
        for _ in range(n):
            r = rows[rng.randrange(n)]; sm += r["short_dark_m"]; bm += r["bright_dark_m"]
        if sm: boots.append((1 - bm / sm) * 100)
    return {
        "pairs": n,
        "avg_short_m": int(s_dist / n),
        "short_dark_m": s_dark, "bright_dark_m": b_dark,
        "cut_pct": round((1 - b_dark / s_dark) * 100, 1) if s_dark else None,
        "cut_pct_95": [round(pct(boots, 0.025), 1), round(pct(boots, 0.975), 1)] if boots else None,
        "dark_share_short_pct": round(s_dark / s_dist * 100, 1), "dark_share_bright_pct": round(b_dark / b_dist * 100, 1),
        "pairs_with_dark": len(had),
        "pairs_with_dark_pct": round(len(had) / n * 100, 1),
        "of_those_less_dark": sum(1 for r in had if r["bright_dark_m"] < r["short_dark_m"]),
        "of_those_no_dark_left": sum(1 for r in had if r["bright_dark_m"] == 0),
        "of_those_same": sum(1 for r in had if r["bright_dark_m"] == r["short_dark_m"]),
        "pairs_worse": sum(1 for r in rows if r["bright_dark_m"] > r["short_dark_m"]),
        "route_changed": sum(1 for r in rows if r["changed"]),
        "extra_min_avg": round(sum(extra) / n, 2), "extra_min_p90": round(pct(extra, 0.9), 1), "extra_min_max": round(max(extra), 1),
        "extra_min_avg_when_changed": round(sum(extra_changed) / len(extra_changed), 1) if extra_changed else 0.0,
    }


def run(per_group=PER_GROUP):
    rng = random.Random(SEED)
    stops = load_stops()
    by_group = {g: [s for s in stops if s["group"] == g] for g in GROUPS}
    K = math.cos(math.radians(33.38))
    def dist(a, b): return math.hypot((a["lat"] - b["lat"]) * 111_320.0, (a["lng"] - b["lng"]) * 111_320.0 * K)
    rows, skipped = [], {"no_partner": 0, "no_route": 0}
    with _app_started():
        eng = road_engine.ENGINE
        for g in GROUPS:
            got, tries = 0, 0
            while got < per_group and tries < per_group * 20:
                tries += 1
                a = by_group[g][rng.randrange(len(by_group[g]))]
                near = [b for b in stops if D_MIN <= dist(a, b) <= D_MAX]
                if not near: skipped["no_partner"] += 1; continue
                b = near[rng.randrange(len(near))]
                m = measure(eng, a["lat"], a["lng"], b["lat"], b["lng"])
                if not m: skipped["no_route"] += 1; continue
                rows.append({"group": g, "from": a["name"], "from_dong": a["dong"], "to": b["name"], "to_dong": b["dong"],
                             "sxy": f"{a['lat']:.6f},{a['lng']:.6f}", "exy": f"{b['lat']:.6f},{b['lng']:.6f}", **m})
                got += 1
        # 견줄 기준: 지금까지 대표 숫자를 낸 40쌍(tests/data/pairs.json)도 같은 자로 다시 잼
        rows40 = []
        for p in json.load(open(os.path.join(ROOT, "tests", "data", "pairs.json"), encoding="utf-8")):
            a = [float(x) for x in p["sxy"].split(",")]; b = [float(x) for x in p["exy"].split(",")]
            m = measure(eng, a[0], a[1], b[0], b[1])
            if m: rows40.append(m)
    dong = [r for r in rows if r["group"].endswith("동지역")]
    # 무작위 시내 쌍에서 40쌍씩 다시 뽑으면 줄어든 비율이 어디까지 나오는지 (40쌍의 81%가 흔한 값인지 보려고)
    rs, re40 = random.Random(SEED + 99), []
    for _ in range(20000):
        sm = bm = 0
        for _ in range(40):
            r = dong[rs.randrange(len(dong))]; sm += r["short_dark_m"]; bm += r["bright_dark_m"]
        if sm: re40.append((1 - bm / sm) * 100)
    cut40 = summarize(rows40, random.Random(SEED + 98))
    detour = {"explain": "돌아가는 한도를 바꿨을 때. 후보를 넓게(어두움 벌점 1·3·6·10·20) 뽑아서 잰 값이라 '지금 서비스' 줄도 위 숫자보다 조금 큼",
              "dong": detour_table(dong), "eupmyeon": detour_table([r for r in rows if r["group"].endswith("읍면")])}
    for r in rows + rows40: r.pop("_wide", None); r.pop("_short", None)
    def share(r): return r["short_dark_m"] / max(r["short_m"], 1)
    out = {
        "what": "무작위로 뽑은 버스정류장 쌍에서 가장 짧은 길과 밝은 길의 어두운 구간을 견줌",
        "measured_on": time.strftime("%Y-%m-%d"), "seed": SEED, "per_group": per_group,
        "by": "자체 길찾기 엔진 (OSM 도로망). 카카오·티맵 경로가 아님",
        "frame": f"버스정류소현황(2022-11-01) 가운데 제주 안, 자리가 겹치지 않는 정류장 {len(stops)}곳. 도착지는 직선 {int(D_MIN)}~{int(D_MAX)}m 안의 정류장",
        "stops_by_group": {g: len(by_group[g]) for g in GROUPS},
        "dark_rule": f"{int(main.DARK_WINDOW_M)}m 안에 가로등 {int(main.DARK_MIN_LAMPS)}개 미만",
        "skipped": skipped,
        "all": summarize(rows, random.Random(SEED + 1)),
        "groups": {g: summarize([r for r in rows if r["group"] == g], random.Random(SEED + 2 + i)) for i, g in enumerate(GROUPS)},
        "dong": summarize(dong, random.Random(SEED + 20)),
        "eupmyeon": summarize([r for r in rows if r["group"].endswith("읍면")], random.Random(SEED + 21)),
        "pairs40": cut40,
        "pairs40_vs_random": {"explain": "무작위 시내(동지역) 쌍에서 40쌍씩 2만 번 다시 뽑았을 때 줄어든 비율",
                              "p05": round(pct(re40, 0.05), 1), "p50": round(pct(re40, 0.5), 1), "p95": round(pct(re40, 0.95), 1),
                              "share_at_least_pairs40_pct": round(sum(c >= (cut40["cut_pct"] or 0) for c in re40) / len(re40) * 100, 2)},
        "detour_limits": detour,
        "by_dark_share": {name: summarize([r for r in rows if r["short_dark_m"] > 0 and lo <= share(r) < hi], random.Random(SEED + 30 + i))
                          for i, (name, lo, hi) in enumerate([("길의 4분의 1 미만이 어두움", 0, 0.25), ("4분의 1 ~ 절반", 0.25, 0.5), ("절반 이상이 어두움", 0.5, 9)])},
        "by_length": {name: summarize([r for r in rows if lo <= r["short_m"] < hi], random.Random(SEED + 10 + i))
                      for i, (name, lo, hi) in enumerate([("1km 미만", 0, 1000), ("1~2km", 1000, 2000), ("2km 이상", 2000, 10 ** 9)])},
        "rows": rows,
    }
    return out


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else PER_GROUP
    t0 = time.time()
    res = run(n)
    if n == PER_GROUP:
        with open(os.path.join(ROOT, "data", "verify", "random_pairs.json"), "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, separators=(",", ":"))
    slim = {k: v for k, v in res.items() if k != "rows"}
    print(json.dumps(slim, ensure_ascii=False, indent=1))
    print("걸린 시간", round(time.time() - t0), "초", file=sys.stderr)
