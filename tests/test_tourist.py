# -*- coding: utf-8 -*-
"""관광객·사려는 쪽 눈으로 본 것들 (2026-11-26 밤에 고친 것)"""
import main
import road_engine
from conftest import Fake, nav

A, B = "33.499621,126.531188", "33.518079,126.526671"


def test_안전한_길과_영어_낱말을_알아듣는다():
    for w in ("안전한 길", "안전한길", "환한 길", "밝은 길", "safe route", "Bright Route", "safest way", "安全的路", "明亮"):
        assert main.normalize_theme(w) == "안심", w
    assert main.normalize_theme("fastest route") == "빠른길" and main.normalize_theme("cafe") == "카페"
    assert main.normalize_theme("coastal walk") == "바닷가" and main.normalize_theme("flat road") == "평지"
    assert main.normalize_theme("약국") is None and main.normalize_theme("가장 예쁜 길") is None
    o = nav(A, B, "안전한 길")
    assert o["success"] and "밝은" in o["purpose_theme"]


def test_중국어_호텔_이름을_한국어로_바꾼다():
    cases = {"济州乐天城市酒店": "롯데시티호텔", "济州神话世界": "신화월드", "济州新罗酒店": "신라", "西归浦华美达酒店": "라마다",
             "济州君悦酒店": "그랜드 하얏트", "济州梦想塔": "드림타워"}
    for zh, must in cases.items():
        ko = main._ko_place_query(zh)
        assert must in ko and "제주" in ko or "서귀포" in ko, (zh, ko)
        assert not any("一" <= ch <= "鿿" for ch in ko), (zh, ko)
    assert main._ko_place_query("东门市场") == "제주동문시장"          # 원래 되던 것은 그대로


def test_편의점_들렀다_가기는_가는_길에서_가까운_곳으로():
    o = nav(A, B, "밝은 길", stops="편의점")
    assert o["success"], o.get("error")
    st = o["stops"][0]
    a, b = (33.499621, 126.531188), (33.518079, 126.526671)
    extra = (main.haversine_distance(a[0], a[1], st["lat"], st["lng"]) + main.haversine_distance(st["lat"], st["lng"], b[0], b[1])
             - main.haversine_distance(a[0], a[1], b[0], b[1]))
    assert extra < 300 and st["name"].startswith("편의점"), (st["name"], extra)
    # 자체 엔진이 그린 가장 짧은 길에서 60m 안에 있는 곳이어야 함 (길에서 먼 곳을 고르면 크게 돌아가게 됨)
    import numpy as np
    from scipy.spatial import cKDTree
    er = road_engine.ENGINE.route(a[0], a[1], b[0], b[1], beta=0.0)
    tree = cKDTree(np.array([main.to_meters(x, y) for x, y in main.resample_polyline_at_intervals(er["coords"], interval_m=20.0)]))
    assert tree.query(main.to_meters(st["lat"], st["lng"]))[0] <= 60
    assert main._stop_by_kind("우진해장국", a, b) is None                # 가게 이름은 예전처럼 이름으로 찾음


def test_영업시간은_읽기_좋게():
    assert main._clean_hours("[영업시간]매일 06:00~22:00;[좌석수]40;") == "매일 06:00~22:00"
    assert main._clean_hours("[영업시간]평일 09:00~18:00;[휴무일]일요일;[주차]가능;") == "평일 09:00~18:00 · 휴무일 일요일"
    assert main._clean_hours("매일 10:00~21:00") == "매일 10:00~21:00"
    assert main._clean_hours("") == "" and main._clean_hours(None) == ""


def test_카카오로_계산해도_같은_거리면_같은_시간():
    Fake.tmap_down = True; Fake.kakao_walk_on = True
    o = nav(A, B, "빠른 길")
    rr = o["recommended_route"]
    assert o["route_engine"] == "kakao"
    assert abs(rr["time_min"] - rr["distance_m"] / main.WALK_SPEED_M_PER_MIN) <= 1.5, (rr["time_min"], rr["distance_m"])


def test_버스_요금이_나온다(client):
    r = client.get("/api/bus", params={"start": "제주시청", "end": "제주국제공항"}).json()
    assert r["success"], r.get("error")
    legs = [r["best"]] if r["mode"] == "bus" else r["best"]["legs"]
    assert all("fare" in l for l in legs)
    assert any(l["fare"] and l["fare"]["won_min"] >= 1000 and l["fare"]["asof"] for l in legs)
    assert main._bus_fare("간선")["text"] == "1,150원" and main._bus_fare("급행")["text"] == "2,000~3,000원" and main._bus_fare(None) is None


def test_광고가_보이고_눌린_횟수를_센다(client):
    main._AD_MEM.clear(); main._AD_PENDING.clear()
    pid = main._load_partners()[0]["id"]
    r = client.get("/api/search", params={"q": "제주시청 주변 음식점"}).json()
    assert r["success"] and r["ad"] and r["ad"]["label"] == "광고"
    assert client.post("/api/ad/click", json={"id": pid}).status_code == 200
    assert client.post("/api/ad/click", json={"id": "없는가게"}).status_code == 400
    assert client.post("/api/ad/click", content=b"{{{").status_code == 400
    s = client.get("/api/ads/stats").json()
    row = next(p for p in s["partners"] if p["id"] == pid)
    assert row["shown"] == 1 and row["clicked"] == 1 and row["name"]
    assert "ip" not in str(s).lower() and s["stored"] == "memory"
    codes = [client.post("/api/ad/click", json={"id": pid}, headers={"cf-connecting-ip": "203.0.113.50"}).status_code for _ in range(33)]
    assert codes.count(429) == 3                                         # 한 곳에서 마구 눌러 숫자를 부풀리지 못하게


def test_소개_페이지와_메뉴(client):
    r = client.get("/about")
    assert r.status_code == 200 and "이용 안내" in r.text and "{{" not in r.text
    for p in ("/guide", "/ads", "/sources", "/privacy", "/analysis", "/verify"):
        assert 'href="/about"' in client.get(p).text, p
        assert 'href="/verify"' in client.get(p).text, p              # 데이터 검증 탭이 모든 안내 페이지 메뉴에 있음
    v = client.get("/verify").text
    assert "{{" not in v and v.count('"la":') == 60 and "map.kakao.com/link/roadview/" in v   # 직접 본 60곳과 로드뷰 연결
    assert 'href="/verify"' in client.get("/map").text
    assert "첫 제휴 가게를 기다리고" not in client.get("/ads").text
    assert "실험용" not in client.get("/sources").text


def test_한국어_하루_코스_페이지(client):
    """[2026-11-27] /trip 은 중국어 페이지(zh.html)에서 만든 한국어 페이지. 한쪽만 고치고 잊지 않게, 다시 만든 것과 저장된 파일이 같은지 봄"""
    import os, sys, re
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(root, "tools"))
    import build_trip_ko
    zh = open(os.path.join(root, "pages", "zh.html"), encoding="utf-8").read()
    saved = open(os.path.join(root, "pages", "trip.html"), encoding="utf-8").read()
    assert build_trip_ko.build(zh) == saved, "zh.html 을 고쳤으면 python tools/build_trip_ko.py 로 trip.html 을 다시 만들어 주세요"
    r = client.get("/trip")
    assert r.status_code == 200 and "코스 짜기" in r.text and "lang: 'ko'" in r.text
    assert not (set(re.findall(r"[\u4e00-\u9fff]+", r.text)) - {"中文"})          # 한국어 페이지에 중국어 글자가 남지 않음 (중국어 페이지 링크 글자만)
    assert 'href="/trip"' in client.get("/zh").text and 'href="/zh"' in r.text and 'href="/trip"' in client.get("/map").text
    ko = client.get("/api/trip", params={"start": "제주시청", "want": "sight,food,cafe", "pace": "half", "lang": "ko"}).json()
    zhj = client.get("/api/trip", params={"start": "제주시청", "want": "sight,food,cafe", "pace": "half"}).json()
    assert ko.get("success") == zhj.get("success")
    if ko.get("success"):
        assert [s["name"] for s in ko["stops"]] == [s["name"] for s in zhj["stops"]]      # 고르는 방법은 두 언어가 같음 (글자만 다름)
        assert all("lang=zh" not in l["map_url"] for l in ko["legs"]) and all("lang=zh" in l["map_url"] for l in zhj["legs"])
