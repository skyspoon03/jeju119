# -*- coding: utf-8 -*-
"""데이터 검증 탭에 적힌 숫자가 저장해 둔 측정 결과(data/verify/*.json)와 같은지 지키는 시험.
측정을 다시 돌려 결과 파일이 바뀌었는데 화면 글자를 안 고치면 여기서 걸린다."""
import json
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load(name):
    return json.load(open(os.path.join(ROOT, "data", "verify", name), encoding="utf-8"))


def _text():
    s = open(os.path.join(ROOT, "pages", "verify.html"), encoding="utf-8").read()
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s))


def test_random_pairs_numbers_on_page():
    d, t = _load("random_pairs.json"), _text()
    assert d["all"]["pairs"] == 1200 and d["dong"]["pairs"] == 600 and d["eupmyeon"]["pairs"] == 600
    assert d["all"]["pairs_worse"] == 0                                   # 밝은 길이 가장 짧은 길보다 어두워지는 쌍은 없어야 함 (고르는 방법상)
    for key in ("pairs40", "dong", "eupmyeon", "all"):
        x = d[key]
        assert f"{round(x['cut_pct'])}% 줄어듦" in t, key
        assert f"다시 뽑아 보면 {round(x['cut_pct_95'][0])}~{round(x['cut_pct_95'][1])}%" in t, key
        assert f"{x['pairs_with_dark']:,}쌍 중 {x['of_those_less_dark']}쌍" in t, key
    assert f"시내 {round(d['dong']['cut_pct'])}%, 읍·면 {round(d['eupmyeon']['cut_pct'])}%가 더 믿을 만한" in t
    dl = d["detour_limits"]
    assert f"시내는 {round(dl['dong'][3]['cut_pct'])}%, 읍·면은 {round(dl['eupmyeon'][3]['cut_pct'])}%까지만" in t


def test_dark_grid_numbers_on_page():
    d, t = _load("sensitivity_dark.json"), _text()
    std = [g for g in d["grid"] if g["standard"]][0]
    assert f"{std['short_dark_m']:,} m → {std['bright_dark_m']:,} m" in t
    cuts = [g["cut_pct"] for g in d["grid"]]
    assert f"{round(min(cuts))}%에서 {round(max(cuts))}%까지" in t
    assert d["pairs"] == 40 and _load("random_pairs.json")["pairs40"]["short_dark_m"] == std["short_dark_m"]   # 두 측정이 같은 40쌍을 같은 자로 잼


def test_satellite_numbers_on_page():
    d, t = _load("satellite_night.json"), _text()
    assert sum(sum(x["satellite_tercile_counts"]) for x in d["by_label"]) == d["sample"]["n"] == 6000
    for x in d["by_label"]:
        assert f"{x['n']:,}" in t
        share = [round(c / x["n"] * 100) for c in x["satellite_tercile_counts"]]
        assert f"{share[0]}% {share[1]}% {share[2]}%" in t, x["label"]
    assert f"{round(d['pairwise']['bright_vs_dark'] * 100)}%는 ‘밝음’ 쪽이" in t
    assert f"‘어두움’ 구간의 13%({d['mismatch']['dark_label_in_brightest_third']}곳)" in t


def test_random_pairs_tool_runs_small():
    import sys
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import bench_random_pairs as B
    out = B.run(per_group=2)
    assert out["all"]["pairs"] == 8 and out["pairs40"]["pairs"] == 40
    assert all(r["bright_dark_m"] <= r["short_dark_m"] for r in out["rows"])
    assert not any(k.startswith("_") for r in out["rows"] for k in r)       # 계산용 임시 값은 결과에 남기지 않음
    full = _load("random_pairs.json")["rows"]
    assert [(r["sxy"], r["exy"]) for r in out["rows"][:2]] == [(r["sxy"], r["exy"]) for r in full[:2]]   # 씨앗이 같으면 같은 쌍이 나옴


def test_map_lamp_percentile_table_matches_sample():
    """[2026-11-28] 지도 화면의 '제주 도로 구간의 N%보다 가로등이 많아요'는 표본 6,000구간의 분포와 견준다.
    처음엔 길은 50m 안, 표본은 30m 안의 가로등으로 세어 순위가 열 계단쯤 높게 나왔음 → 같은 50m 로 맞추고, 화면의 표가 파일과 같은지 지킴"""
    q = _load("lpk_quantiles.json")
    assert q["radius_m"] == 50 and len(q["q"]) == 21 and q["q"] == sorted(q["q"])
    s = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
    m = re.search(r"const LPK_Q = \[([^\]]+)\]", s)
    assert m and [float(x) for x in m.group(1).split(",")] == q["q"]
    rows = _load("road_sample.json")["rows"]
    assert len(rows) == 6000 and [sum(1 for r in rows if r[2] == k) for k in (0, 1, 2)] == [x["n"] for x in _load("satellite_night.json")["by_label"]]
    v = open(os.path.join(ROOT, "pages", "verify.html"), encoding="utf-8").read()
    f = re.search(r"const F = \[([0-9,]+)\]", v)
    assert f and len(f.group(1).split(",")) == 18000                       # 검증 탭의 밤 지도도 같은 6,000구간


def test_bright_route_says_so_when_no_brighter_route(client):
    """[2026-11-28] 더 밝은 길이 없을 때 '밝은 길'이라는 이름만 보고 오해하지 않게, 못 찾았다는 것과 남은 어두운 구간을 말해야 함"""
    rows = [r for r in _load("random_pairs.json")["rows"] if r["short_dark_m"] > 800 and r["bright_dark_m"] == r["short_dark_m"]][:12]
    seen = 0
    for r in rows:
        js = client.get("/api/navigate", params={"start": r["from"], "end": r["to"], "start_xy": r["sxy"], "end_xy": r["exy"], "purpose": "밝은 길"}).json()
        if not js.get("success"): continue
        dark = sum(d["end_m"] - d["start_m"] for d in (js["recommended_route"].get("dark_sections") or []))
        d = js["recommended_route"]["distance_m"]
        if js.get("has_alternative_route") is False and dark >= 200 and dark >= 0.25 * d:
            seen += 1
            assert "더 밝은 길을 찾지 못했어요" in js["selection_reason"] and "그대로 남아 있어요" in js["selection_reason"], js["selection_reason"]
        elif js.get("has_alternative_route") is False and dark >= 20:      # 조금만 남았으면 '못 찾았어요'라고 하지 않고 남은 길이만 말함
            assert "찾지 못했어요" not in js["selection_reason"] and "남아 있어요" in js["selection_reason"], js["selection_reason"]
        elif js.get("has_alternative_route"):
            assert "찾지 못했어요" not in js["selection_reason"]
    assert seen >= 3


def test_random_pairs_results_stay_consistent(client):
    """[2026-11-28] 무작위 쌍 60개(20개마다 하나)로 길찾기 결과가 앞뒤가 맞는지: 어두운 구간이 길 안에 있고 겹치지 않음,
    세부 점수의 합이 전체 점수, 걷는 속도가 사람 속도.
    티맵·카카오가 멈춘 상황(자체 엔진만)에서는 밝은 길이 엔진의 가장 짧은 길보다 한참 돌아가거나 더 어둡지 않은지도 봄
    (가짜 티맵은 길이 아닌 곳을 직선에 가깝게 잇기 때문에, 그 상황에서는 엔진의 길과 견줄 수 없음)"""
    from conftest import Fake
    rows = _load("random_pairs.json")["rows"][::20]
    for down in (False, True):
        Fake.tmap_down = down
        for r in rows:
            js = client.get("/api/navigate", params={"start": r["from"], "end": r["to"], "start_xy": r["sxy"], "end_xy": r["exy"], "purpose": "밝은 길"}).json()
            if not js.get("success"):
                assert "걷기엔 너무 멀" in str(js.get("error")), js.get("error"); continue
            rr, ss = js["recommended_route"], js["spatial_stats"]
            d, dk = rr["distance_m"], rr.get("dark_sections") or []
            assert d > 0 and rr["time_min"] > 0
            assert all(0 <= s["start_m"] <= s["end_m"] <= d + 1 for s in dk) and all(a["end_m"] <= b["start_m"] for a, b in zip(dk, dk[1:]))
            sub, dark = ss["safety_sub_scores"], sum(s["end_m"] - s["start_m"] for s in dk)
            assert 0 <= ss["safety_total_score"] <= 100 and abs(sub["lamp_score"] + sub["facility_score"] - ss["safety_total_score"]) <= 0.15
            assert abs((sub.get("dark_m") or 0) - dark) <= 2
            assert d <= 300 or 45 <= d / rr["time_min"] <= 115
            if down:
                assert js.get("route_engine") == "own"
                assert d <= min(r["short_m"] * 1.25, r["short_m"] + 1000) + 50, (r["from"], r["to"], d, r["short_m"])
                assert dark <= r["short_dark_m"] + 40, (r["from"], r["to"], dark, r["short_dark_m"])
    Fake.tmap_down = False


def test_facility_lighting_note_on_dark_sections(client):
    """[2026-11-28] 밤 위성에서 '어두움 판정인데 가장 밝게 나온' 구간 가운데 시설 옆이었던 곳들이 실제로 시설 표시 반경 안에 드는지,
    그리고 시설과 먼 곳에는 표시가 붙지 않는지"""
    import main
    ex = _load("satellite_night.json")["mismatch"]["dark_label_brightest_examples"]
    named = [e for e in ex if e[2]]
    assert len(named) == 5
    want = {"공항": "제주국제공항", "월드컵": "제주월드컵경기장", "종합경기장": "제주종합경기장", "제주항": "제주항"}
    for lat, lng, what in named:
        hit = main._facility_near([(lat, lng)])
        key = [k for k in want if k in what]
        assert hit and key and hit[0] == want[key[0]], (lat, lng, what, hit)
    assert main._facility_near([(33.4996, 126.5312)]) is None and main._facility_near([]) is None and main._facility_near(None) is None   # 제주시청
    msg = main._data_gap_notice([{"start_m": 0, "end_m": 300, "coords": [[33.4952, 126.5163]]}], 400)
    assert "제주종합경기장 근처" in msg and "경기장이 따로 단 조명" in msg
    far = main._data_gap_notice([{"start_m": 0, "end_m": 300, "coords": [[33.40, 126.30]]}], 400)
    assert "절반 넘게" in far and "경기장" not in far
