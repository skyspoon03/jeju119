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
