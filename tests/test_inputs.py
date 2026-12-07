# -*- coding: utf-8 -*-
"""이상한 입력을 넣어도 서버가 죽지 않고, 개발자용 글자가 밖으로 나가지 않는지"""
import itertools
import random

import bus
import main
from conftest import nav

A, B = "33.499621,126.531188", "33.518079,126.526671"
DEV_WORDS = ("Traceback", "Exception", "JSONDecode", "KeyError", "Tmap", "원인:")


def _check(r, path, params):
    assert r.status_code < 500, (path, params, r.status_code, r.text[:200])
    try: js = r.json()
    except Exception: return None
    if isinstance(js, dict) and js.get("success") is False:
        e = str(js.get("error") or "")
        assert not any(w in e for w in DEV_WORDS), (path, params, e)
    return js


def test_길찾기에_이상한_입력(client):
    rnd = random.Random(3)
    starts = ["제주시청", "", " ", "서울역", "없는곳없는곳", "<script>alert(1)</script>", "제주시청" * 40, "내 위치", "33.5,126.5", "济州市厅", "Jeju City Hall", "마라도"]
    ends = [None, "탑동광장", "제주시청", "", "서울역", "우도", "없는곳"]
    purposes = [None, "", "밝은 길", "빠른 길", "밝은 길 + 평지 길", "가장 예쁜 길", "약국", "러닝 10km", "산책", "a", "x" * 300, "새로운 길", "언덕 길"]
    combos = [(s, e, p) for s in starts for e in ends for p in purposes]
    rnd.shuffle(combos)
    for s, e, p in combos[:150]:
        params = {k: v for k, v in (("start", s), ("end", e), ("purpose", p)) if v is not None}
        js = _check(client.get("/api/navigate", params=params), "/api/navigate", params)
        if isinstance(js, dict) and js.get("success") and js.get("recommended_route"):
            rr = js["recommended_route"]
            assert rr["distance_m"] > 0 and rr["time_min"] > 0, (params, rr["distance_m"])
            assert str(s or "").strip(), ("빈 출발지인데 길이 나옴", params)
    xy = [A, B, "0,0", "abc", "33.6,126.6", "37.5,127.0", "", "-33.4,126.5", "33.1200,126.2670", "999,999"]
    for a, b in itertools.product(xy, xy):
        params = {"start": "출발", "end": "도착", "purpose": rnd.choice(["밝은 길", "빠른 길", "평지 길"]), "start_xy": a, "end_xy": b}
        _check(client.get("/api/navigate", params=params), "/api/navigate", params)
        _check(client.get("/api/lab/route", params={"start_xy": a, "end_xy": b, "beta": rnd.choice(["0", "3", "-5", "999", "abc", "nan"])}), "/api/lab/route", (a, b))
    for lm, v in itertools.product(["0", "-10", "30", "9999", "abc"], ["0", "-1", "abc"]):
        _check(client.get("/api/navigate", params={"start": "출발", "start_xy": A, "purpose": "밝은 길", "loop_minutes": lm, "variant": v}), "/api/navigate", (lm, v))


def test_다른_주소들에_이상한_입력(client):
    for s, e, rn in itertools.product(["제주시청", "", "서울역", "우도", None], ["탑동광장", "제주시청", "우도", "", "없는곳"], [None, "365", "9999", "abc"]):
        params = {k: v for k, v in (("start", s), ("end", e), ("route_no", rn)) if v is not None}
        _check(client.get("/api/bus", params=params), "/api/bus", params)
    for q, nxy, rad in itertools.product(["", "제주시청 주변 카페", "제주시쳥", "x" * 500, "주변 약국"], [None, A, "bad"], [None, "0", "-5", "99999", "abc"]):
        params = {k: v for k, v in (("q", q), ("near_xy", nxy), ("radius_m", rad)) if v is not None}
        _check(client.get("/api/search", params=params), "/api/search", params)
    for s, w, pc in itertools.product(["제주시청", "", "东门市场", "서울역"], ["sight,food,cafe", "", "zzz", "halal"], ["half", "day", "zzz"]):
        _check(client.get("/api/trip", params={"start": s, "want": w, "pace": pc}), "/api/trip", (s, w, pc))
    for s, w in itertools.product(["제주시청", "", "없는곳"], ["바다", "카페", "", "아무거나", "x" * 200]):
        _check(client.get("/api/suggest", params={"start": s, "want": w}), "/api/suggest", (s, w))
    for p in ["/api/status", "/api/config", "/api/landmarks", "/api/bus/status", "/", "/map", "/zh", "/trip", "/en", "/qr", "/status", "/guide", "/sources", "/privacy", "/verify", "/api/route/zzz"]:
        _check(client.get(p), p, None)
    for body in [{}, {"rating": "maybe"}, [], "str", {"rating": "zzz", "pad": "x" * 3000}]:
        assert client.post("/api/feedback", json=body).status_code == 400


def test_오늘_고친_것들이_그대로인지():
    o = nav(A, B, "밝은 길", via_xy="33.4587,126.9425", via_name="성산일출봉")          # 먼 들를 곳
    assert o.get("stop_too_far") and not o["success"]
    o = nav(A, A, "밝은 길")                                                        # 같은 출발·도착 → 산책 + 알림
    assert o["mode"] == "loop" and "같은 곳" in o["distance_notice"]
    o = nav("33.1200,126.2670", B, "빠른 길")                                       # 마라도 → 본섬
    assert o.get("need_ferry")
    assert main.resolve_themes("가장 예쁜 길")[2]["unsupported_theme"]
    assert main._ko_place_query("Jeju City Hall") == "제주시청"
    assert bus.stop_from_foreign(" ") is None and bus.stop_from_foreign("") is None
    assert main._island_of(33.4587, 126.9425)[0] is None and main._island_of(33.5050, 126.9550)[0] == "우도"


def test_버스_가까운_곳과_섬(client):
    r = client.get("/api/bus", params={"start": "제주시청", "end": "제주시청"}).json()
    assert r["success"] is False and r["walk_better"]
    r = client.get("/api/bus", params={"start": "제주국제공항", "end": "우도"}).json()
    assert r["need_ferry"] and "배" in r["error"]


def test_갈아타기_계산이_느리지_않다():
    import time
    t0 = time.time(); bus.plan_transfer(33.499621, 126.531188, 33.499621, 126.531188); dt = time.time() - t0
    assert dt < 3.0, dt          # 고치기 전에는 같은 자리에서 1.4초, 느린 서버에서 20초가 넘었음


def test_내_위치로_잡힌_정류장_이름은_좌표가_없어도_찾는다(client):
    """[2026-12-07] 지도의 '내 위치'가 출발지 칸에 넣는 정류장 이름(예: '산천단 한국폴리텍대학[동]')은 카카오 장소 검색에 없음.
    버스 찾기 화면이 좌표 없이 그 이름만 보내서 "출발지 '…'의 위치를 찾지 못했어요"가 나왔음 (본선 날 실제 화면)"""
    import main
    hit = main.search_kakao_place("산천단 한국폴리텍대학[동]")
    assert hit and abs(hit["lat"] - 33.448) < 0.002 and abs(hit["lng"] - 126.5556) < 0.002
    assert main.search_kakao_place("산천단한국폴리텍대학[동] 정류장")["name"] == "산천단 한국폴리텍대학[동]"      # 띄어쓰기·'정류장'이 붙어도
    assert main.search_kakao_place("없는곳이름[동]") is None and main.search_place_candidates("없는곳이름[동]") == []   # 없는 이름은 그대로 못 찾음
    c = main.search_place_candidates("산천단 한국폴리텍대학[동]")
    assert c and c[0]["category"] == "버스 정류장"
    r = client.get("/api/bus", params={"start": "산천단 한국폴리텍대학[동]", "end": "제주시청", "end_xy": "33.499534,126.531171"}).json()
    assert r.get("success") is True, r.get("error")
    # 지도 화면: 버스 찾기도 '내 위치'로 잡은 좌표를 함께 보냄
    page = open("index.html", encoding="utf-8").read()
    assert "if (hereStart && typedA === hereStart.name) b.start_xy = hereStart.xy;" in page
