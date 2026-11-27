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
    ko = client.get("/api/trip", params={"start": "제주시청", "want": "sight,food,cafe", "pace": "half", "lang": "ko", "prefer": 0}).json()
    zhj = client.get("/api/trip", params={"start": "제주시청", "want": "sight,food,cafe", "pace": "half", "prefer": 0}).json()
    assert ko.get("success") == zhj.get("success")
    if ko.get("success"):
        assert [s["name"] for s in ko["stops"]] == [s["name"] for s in zhj["stops"]]      # '많이 가는 곳 먼저'를 끄면 두 언어가 같은 곳을 고름 (글자만 다름)
        assert all("lang=zh" not in l["map_url"] for l in ko["legs"]) and all("lang=zh" in l["map_url"] for l in zhj["legs"])


def test_누가_많이_가는_곳인가(client):
    """[2026-11-27] 한국어 페이지는 내국인, 중국어 페이지는 외국인이 많이 가는 관광지를 먼저 추천. 근거 숫자는 원본 파일에서 다시 계산해 맞는지 봄"""
    import os, sys, json, csv
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(root, "tools"))
    import build_audience_data
    saved = json.load(open(os.path.join(root, "data", "tourism", "audience.json"), encoding="utf-8"))
    assert build_audience_data.build() == saved, "원본 CSV 를 고쳤으면 python tools/build_audience_data.py 로 audience.json 을 다시 만들어 주세요"
    rows = list(csv.DictReader(open(os.path.join(root, "data", "tourism", "sight_admissions_2024.csv"), encoding="utf-8-sig")))
    f = {r["관광지"]: int(r["총계"]) for r in rows if r["내외국인"] == "외국인"}
    assert max(f, key=f.get) == "성산일출봉" and f["제주목관아지"] == 57590                 # 원본 그대로
    by = {x["name"]: x for x in saved["sights"]}
    assert by["성산일출봉"]["rank_foreign"] == 1 and by["천지연폭포"]["rank_domestic"] == 1 and by["제주목관아"]["rank_foreign"] == 6
    assert saved["dongs"]["연동"]["rank_foreign"] == 1 and saved["dongs"]["용담2동"]["rank_domestic"] == 1
    assert 60 < saved["dongs_meta"]["china_share_pct"] < 70 and saved["china_card"]["stable_top"] == [["연동", 1], ["노형동", 2]]
    assert all(x.get("lat") is None or (x["domestic"] + x["foreign"]) >= saved["sights_meta"]["min_new_stop"] for x in saved["sights"])
    q = {"start": "제주시청", "start_xy": "33.4996,126.5312", "want": "sight", "pace": "day"}
    zh = client.get("/api/trip", params=dict(q, lang="zh")).json()
    ko = client.get("/api/trip", params=dict(q, lang="ko")).json()
    off = client.get("/api/trip", params=dict(q, lang="zh", prefer=0)).json()
    quiet = client.get("/api/trip", params=dict(q, lang="zh", quiet=1)).json()
    assert zh["success"] and ko["success"] and off["success"] and quiet["success"]
    mok = [s for s in zh["stops"] if s["name"] == "제주목관아"]
    assert mok and mok[0]["popular"] and mok[0]["adm"]["foreign"] == 57590 and mok[0]["adm"]["foreign_pct"] == 42.9      # 외국인 입장객 6위 → 중국어 코스에 먼저
    assert not any(s["name"] == "제주목관아" for s in ko["stops"]) and not any(s["name"] == "제주목관아" for s in off["stops"])   # 한국어 코스·끈 코스는 가까운 순
    assert zh["prefer"] and zh["audience"] == "foreign" and ko["audience"] == "domestic" and not off["prefer"]
    assert not quiet["prefer"] and not any(s.get("popular") for s in quiet["stops"])        # '붐비는 곳 피하기'를 켜면 먼저 추천하지 않음
    assert all(s["fdong"]["of"] == 43 for s in zh["stops"]) and zh["aud_basis"]["china_share_pct"] == saved["dongs_meta"]["china_share_pct"]
    sgp = client.get("/api/trip", params={"start": "서귀포", "start_xy": "33.2497,126.5640", "want": "sight", "pace": "half", "lang": "ko"}).json()
    assert {"정방폭포", "천지연폭포"} <= {s["name"] for s in sgp["stops"] if s.get("popular")}      # 내국인 입장객 1위·8위


def test_영어_페이지_쇼핑_돌아가는_밝은_길_QR(client):
    """[2026-11-27] 영어 하루 코스(/en), 쇼핑 고르기, 숙소로 돌아가는 밝은 길, 숙소용 QR 만들기(/qr)"""
    import os, sys, re
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(root, "tools"))
    import build_trip_en
    zh = open(os.path.join(root, "pages", "zh.html"), encoding="utf-8").read()
    saved = open(os.path.join(root, "pages", "en.html"), encoding="utf-8").read()
    assert build_trip_en.build(zh) == saved, "zh.html 을 고쳤으면 python tools/build_trip_en.py 로 en.html 을 다시 만들어 주세요"
    r = client.get("/en")
    assert r.status_code == 200 and "Plan my route" in r.text and "lang: 'en'" in r.text and "Show to driver" in r.text
    assert not (set(re.findall(r"[\u4e00-\u9fff]+", r.text)) - {"中文"})
    for p in ("/zh", "/trip", "/en"):                                                   # 세 페이지 모두 쇼핑·버스로 다닐 때 비용·돌아가는 밝은 길이 있음
        h = client.get(p).text
        assert 'data-w="shop"' in h and "busLegs" in h and "night_return" in h, p
    assert "First time on a Jeju bus?" in r.text and "details class" not in client.get("/trip").text.split("function busHow")[1].split("function nightReturn")[0]
    q = client.get("/qr")
    assert q.status_code == 200 and "qrcode" in q.text and "Kazuhiko Arase" in q.text and "{{" not in q.text and 'href="/qr"' in client.get("/ads").text
    # 영어: 관광지 이름·외국인 기준 추천
    en = client.get("/api/trip", params={"start": "City Hall", "start_xy": "33.4996,126.5312", "want": "sight", "pace": "day", "lang": "en"}).json()
    assert en["success"] and en["lang"] == "en" and en["audience"] == "foreign"
    mok = [s for s in en["stops"] if s["name"] == "제주목관아"]
    assert mok and mok[0]["popular"] and mok[0]["name_en"].startswith("Jeju Mokgwana") and all("lang=zh" not in l["map_url"] for l in en["legs"])
    # 돌아가는 밝은 길: 서귀포 시내 반나절(마지막 구간을 걸어서 돌아옴)
    sg = client.get("/api/trip", params={"start": "서귀포", "start_xy": "33.2497,126.5640", "want": "sight", "pace": "half", "lang": "ko"}).json()
    last = sg["legs"][-1]
    assert last["mode"] == "walk" and "밝은+길" in last["map_url"].replace("%EB%B0%9D%EC%9D%80+%EA%B8%B8", "밝은+길")
    nr = last.get("night_return")
    assert nr and nr["min"] >= 1 and nr["dark_m"] <= nr["short_dark_m"] and nr["dist_m"] >= nr["short_dist_m"] * 0.99      # 밝은 길은 짧은 길보다 어둡지 않음
    assert all("night_return" not in l for l in sg["legs"][:-1])                         # 마지막 구간에만
    # 쇼핑: 고르면 계획에 한 자리 들어감 (시험 서버는 카카오가 없어 동문재래시장처럼 좌표가 내장된 곳만 나옴)
    sh = client.get("/api/trip", params={"start": "제주시청", "start_xy": "33.4996,126.5312", "want": "sight,shop", "pace": "half", "lang": "zh"}).json()
    assert sh["success"] and "shop" in sh["wants"]
    shops = [s for s in sh["stops"] if s["kind"] == "shop"]
    assert len(shops) <= 1 and all(s["shop_type"] in ("market", "street", "dutyfree") and s["name_zh"] for s in shops)
    assert len({s["name"] for s in sh["stops"]}) == len(sh["stops"])                     # 같은 곳이 볼거리와 쇼핑으로 두 번 나오지 않음
