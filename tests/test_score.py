# -*- coding: utf-8 -*-
"""안전 점수: 같은 길은 항상 같은 점수, 숫자끼리 앞뒤가 맞는지"""
import math

from scipy.spatial import cKDTree

import main
from conftest import POLICE, STORES, Fake, nav


def _shortest(o):
    return next(c for c in o["lab"]["candidates"] if c["name"] == "최단")


def test_같은_길은_다른_후보가_무엇이든_같은_점수(pairs):
    """예전엔 후보에 엔진의 길이 끼면 같은 '최단' 길의 점수가 달라졌음 (제주시청→탑동 53.7 ↔ 54.6)"""
    for r in pairs[:16]:
        got = {lab: nav(r["sxy"], r["exy"], "밝은 길", lab=lab) for lab in ("off", "add", "only")}
        assert all(o["success"] for o in got.values())
        scores = {lab: _shortest(o)["score"] for lab, o in got.items()}
        assert len(set(scores.values())) == 1, (r["i"], scores)


def test_길에서_150m_안의_시설을_빠짐없이_찾는다(pairs):
    miss = total = 0
    for r in pairs[:16]:
        a, b = tuple(map(float, r["sxy"].split(","))), tuple(map(float, r["exy"].split(",")))
        poly = [(a[0] + (b[0] - a[0]) * t / 40, a[1] + (b[1] - a[1]) * t / 40 + 0.002 * math.sin(t / 6)) for t in range(41)]
        main._new_kcache(); main._req_state.timing = None
        pool, _ = main.build_poi_pool([poly], "안심")
        got = {p["id"] for p in main.pois_near_route(poly, pool, max_m=150)}
        tree = cKDTree([main.to_meters(x, y) for x, y in main.resample_polyline_at_intervals(poly, interval_m=10.0)])
        truth = {d["id"] for d in STORES + POLICE if tree.query(main.to_meters(d["y"], d["x"]))[0] <= 150}
        total += len(truth); miss += len(truth - got)
        assert not (got - truth)
    assert total > 100 and miss == 0, (miss, total)


def test_검색_횟수가_지나치게_많지_않다(pairs):
    for r in pairs[:8]:
        Fake.kakao_calls = 0
        assert nav(r["sxy"], r["exy"], "밝은 길")["success"]
        assert Fake.kakao_calls <= 120, Fake.kakao_calls


def test_세부_점수로_손으로_다시_계산하면_전체_점수가_나온다(pairs):
    for r in pairs[:20]:
        o = nav(r["sxy"], r["exy"], "밝은 길")
        s, dist = o["spatial_stats"]["safety_sub_scores"], o["recommended_route"]["distance_m"]
        density = min(30.0, s["lamps_per_km"] / 110.0 * 30.0)
        continuity = max(0.0, 20.0 * (1.0 - min(1.0, (s["dark_m"] / dist) / 0.5)))
        facility = min(50.0, s["facility_points_per_km"] / 20.0 * 50.0)
        assert s["facility_points"] == s["police"] * 5 + s["safe_paths"] * 3 + s["stores"]
        assert abs(density - s["lamp_density_score"]) <= 0.15 and abs(continuity - s["lamp_continuity_score"]) <= 0.15
        assert abs(facility - s["facility_score"]) <= 0.3
        assert abs(o["spatial_stats"]["safety_total_score"] - (s["lamp_score"] + s["facility_score"])) <= 0.11
        assert 0 <= o["spatial_stats"]["safety_total_score"] <= 100


def test_어두운_구간은_길보다_길_수_없고_밝은_길은_최단보다_점수가_낮지_않다(pairs):
    for r in pairs:
        o = nav(r["sxy"], r["exy"], "밝은 길")
        assert o["success"], o.get("error")
        d = o["recommended_route"]["distance_m"]
        assert o["spatial_stats"]["safety_sub_scores"]["dark_m"] <= d
        assert all(x["start_m"] <= x["end_m"] <= d for x in o["recommended_route"]["dark_sections"])
        assert o["route_engine"] in ("own", "tmap")
        if o["has_alternative_route"]:
            c = o["comparison_with_shortest"]
            assert o["spatial_stats"]["safety_total_score"] >= c["shortest_safety_score"]
            assert o["spatial_stats"]["safety_sub_scores"]["dark_m"] <= c["shortest_dark_m"] + main.BRIGHT_DARK_TOL_M
            assert "+" not in o["selection_reason"] and "km당 -" not in o["selection_reason"]


def test_짧은_조각은_가로등_기준도_길이만큼_줄인다():
    a = (33.499621, 126.531188); b = main._offset_point(a[0], a[1], 60, 45)
    o = nav(f"{a[0]},{a[1]}", f"{b[0]:.6f},{b[1]:.6f}", "밝은 길")
    assert o["success"] and "아주 짧은 길" in o["distance_notice"]
