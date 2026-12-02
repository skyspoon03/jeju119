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


def _가짜_가게(monkeypatch, 한식_없음=False, 고장=False):
    """근처 가게 찾기(카카오 카테고리 검색, 거리순)를 가짜로: 찾는 자리 둘레에 음식점 40곳·카페 6곳. 부른 내용은 calls 에 남김"""
    calls = []
    def get(url, **kw):
        q = kw.get("params") or {}
        if "category.json" in url and q.get("category_group_code") in ("FD6", "CE7") and q.get("sort") == "distance":
            calls.append(dict(q))
            if 고장: return Fake.R({}, 500)
            lat, lng = float(q["y"]), float(q["x"])
            if q["category_group_code"] == "FD6":
                kinds = ["음식점 > 양식 > 피자", "음식점 > 한식 > 국수", "음식점 > 한식 > 해물,생선 > 회", "음식점 > 일식 > 초밥,롤", "음식점 > 분식"]
                if 한식_없음: kinds = [k for k in kinds if "한식" not in k and "분식" not in k]
                docs = [{"id": f"f{i}", "place_name": ("쉬는집 (휴업중)" if i == 1 else f"식당{i}"), "category_name": kinds[i % len(kinds)],
                         "y": str(lat + 0.0001 * (i + 1)), "x": str(lng), "place_url": f"http://place.map.kakao.com/{i}"} for i in range(40)]
            else:
                docs = [{"id": f"c{i}", "place_name": f"카페{i}", "category_name": "음식점 > 카페 > 커피전문점 > 스타벅스",
                         "y": str(lat), "x": str(lng + 0.0002 * (i + 1)), "place_url": ""} for i in range(6)]
            pg = int(q.get("page", 1))
            return Fake.R({"documents": docs[(pg - 1) * 15: pg * 15], "meta": {"is_end": pg * 15 >= len(docs), "total_count": len(docs)}})
        return Fake.get(url, **kw)
    monkeypatch.setattr(main._HTTP, "get", get)
    return calls


def test_내가_갈_곳을_넣으면_그곳들로_코스를_짜고_근처_가게를_보여_준다(client, monkeypatch):
    """[2026-11-30] 멘토 의견: 여행자가 자기 코스를 넣으면 그 주변 식당·카페를 보여 주기. 넣은 곳만으로 코스를 만들고(우리가 고른 곳을 끼워 넣지 않음),
    곳마다 500m 안의 음식점·카페를 가까운 순서로 붙임"""
    import trip_zh
    assert trip_zh.split_my(" 성산일출봉,  제주동문시장\n탑동광장、탑동광장；\x07한림공원 → 우도 | 마라도,일곱번째 ") == (
        ["성산일출봉", "제주동문시장", "탑동광장", "한림공원", "우도"], ["마라도", "일곱번째"])
    assert trip_zh.split_my(None) == ([], []) and trip_zh.split_my(" , ,") == ([], []) and len(trip_zh.split_my("가" * 999)[0][0]) == trip_zh.MY_NAME_MAX
    calls = _가짜_가게(monkeypatch)
    q = {"start": "제주시청", "start_xy": "33.499621,126.531188", "lang": "ko"}
    d = client.get("/api/trip", params=dict(q, my="탑동광장, 제주동문시장", want="sight,sea,shop")).json()
    assert d["success"] and d["mode"] == "my", d
    assert {s["name"] for s in d["stops"]} == {"탑동광장", "제주동문시장"} and all(s["kind"] == "my" for s in d["stops"])     # 넣은 곳만
    assert len(d["legs"]) == 3 and d["total_m"] == sum(l["dist_m"] for l in d["legs"]) and d["my_skipped"] == []
    assert d["near_kinds"] == ["food", "cafe"]                                          # 음식점·카페를 따로 고르지 않았으면 둘 다
    for s in d["stops"]:
        f, c = s["near"]["food"], s["near"]["cafe"]
        assert f["radius_m"] == 500 and f["total"] == 40 and f["more"] and f["checked"] == 29 and len(f["items"]) == 4 and "korean" not in f
        assert [x["dist_m"] for x in f["items"]] == sorted(x["dist_m"] for x in f["items"])          # 가까운 순서
        assert all(x["dist_m"] <= 550 and x["url"].startswith("https://place.map.kakao.com/") for x in f["items"])
        assert all(x["walk_url"].startswith("https://x.test/map?") and "end_xy=" in x["walk_url"] and "lang=zh" not in x["walk_url"] for x in f["items"])   # 그곳 → 가게 밝은 길
        assert not any("휴업" in x["name"] for x in f["items"])                          # 쉬는 가게는 빼고
        assert c["total"] == 6 and not c["more"] and c["items"][0]["kind"] == "커피전문점"   # 상표 이름('스타벅스')이 아니라 종류로
    assert len(calls) == 2 * (2 + 1) and all(c["radius"] == 500 for c in calls)          # 곳마다 음식점 2쪽 + 카페 1쪽만 부름 (카카오를 아껴 씀)
    assert not any("식당" in str(v) or "카페" in str(v) for v in main._kcache().values())  # 요청이 끝난 뒤 서버에 남기지 않음
    # 순서: 가장 덜 돌아가게 바꾸거나(기본), 넣은 순서 그대로(keep=1)
    far = client.get("/api/trip", params=dict(q, my="제주국제공항,탑동광장,제주동문시장", keep=1)).json()
    assert [s["name"] for s in far["stops"]] == ["제주국제공항", "탑동광장", "제주동문시장"] and far["keep"] and not far["reordered"] and not far["far"]
    loop = client.get("/api/trip", params=dict(q, my="성산일출봉,협재해수욕장")).json()
    assert loop["far"] and loop["total_m"] >= trip_zh.MY_FAR_M and not d["far"]              # 섬을 가로지르는 코스는 '멀다'고 알려 줌
    best = client.get("/api/trip", params=dict(q, my="탑동광장,제주국제공항,제주동문시장")).json()
    assert best["total_m"] <= client.get("/api/trip", params=dict(q, my="탑동광장,제주국제공항,제주동문시장", keep=1)).json()["total_m"] and best["reordered"]
    # 못 쓰는 곳은 빼고, 왜 뺐는지 알려 줌
    bad = client.get("/api/trip", params=dict(q, my="탑동광장,없는곳ㅋㅋ,서울역,우도,제주시청,탑동광장 ,제주동문시장,한림공원,성산일출봉,마라도")).json()
    why = {x["name"]: x["why"] for x in bad["my_skipped"]}
    assert bad["success"] and [s["name"] for s in bad["stops"]] == ["탑동광장"], bad["stops"]
    assert why["없는곳ㅋㅋ"] == "not_found" and why["서울역"] == "out_of_jeju" and why["우도"] == "island" and why["제주시청"] == "at_start"
    assert set(why.values()) >= {"too_many"} and len(bad["my_skipped"]) == 8
    none = client.get("/api/trip", params=dict(q, my="없는곳ㅋㅋ, 서울역", want="")).json()
    assert not none["success"] and none["code"] == "my_not_found" and len(none["my_skipped"]) == 2
    assert client.get("/api/trip", params=dict(q, want="")).json()["code"] == "no_want"   # 갈 곳도 고른 것도 없으면 예전처럼
    # 고른 것(음식점/카페)만 보여 줌, 중국어·영어 화면은 종류를 그 말로
    zh = client.get("/api/trip", params=dict(q, my="탑동광장", want="cafe", lang="zh")).json()
    assert list(zh["stops"][0]["near"]) == ["cafe"] and zh["stops"][0]["near"]["cafe"]["items"][0]["kind"] == "咖啡" and zh["stops"][0]["name_zh"] == "塔洞广场" and "lang=zh" in zh["stops"][0]["near"]["cafe"]["items"][0]["walk_url"]
    en = client.get("/api/trip", params=dict(q, my="Tapdong Plaza", want="food", lang="en")).json()
    assert en["success"] and en["stops"][0]["name"] == "탑동광장" and en["stops"][0]["asked"] == "Tapdong Plaza" and en["stops"][0]["near"]["food"]["items"][0]["kind"]
    # 세 언어 화면 모두에 넣는 칸·한식만 체크·근처 가게 그리기가 있고, 가게 링크는 https 만 걸림
    for p in ("/zh", "/trip", "/en"):
        h = client.get(p).text
        assert 'id="my"' in h and 'id="keep"' in h and 'id="kfood"' in h and "function myStopHTML" in h and "/^https:\\/\\//.test(x.url" in h, p
        assert ('id="kfood" checked' in h) == (p != "/trip"), p                          # 외국어 화면은 '한국 음식만'이 처음부터 켜져 있음
    assert 'id="my"' in client.get("/qr").text and "'&my='" in client.get("/qr").text       # 숙소 QR 에 권할 곳을 함께 담을 수 있음
    # 광고는 코스 아래에 따로 (근처 가게 목록에 섞지 않음)
    pids = {p["name"] for p in main._load_partners()}
    assert not any(x["name"] in pids for s in d["stops"] for k in s["near"].values() for x in k["items"])


def test_한식만_고르기와_근처_가게를_못_받았을_때(client, monkeypatch):
    """[2026-11-30] 멘토 의견: 코스가 없으면 근처의 한국 음식 추천. kfood=1 이면 카카오 분류가 '음식점 > 한식'인 곳만"""
    import trip_zh
    assert trip_zh.is_korean_food(["음식점", "한식", "국수"]) and trip_zh.is_korean_food(["음식점", "한식"]) and trip_zh.is_korean_food(["음식점", "분식"])
    assert not trip_zh.is_korean_food(["음식점", "치킨"]) and not trip_zh.is_korean_food(["음식점"]) and not trip_zh.is_korean_food([])
    assert not trip_zh.is_korean_food(["여행", "한식", "체험"])                            # 음식점이 아닌 곳의 '한식'은 아님
    q = {"start": "제주시청", "start_xy": "33.499621,126.531188", "lang": "ko", "my": "탑동광장", "want": "food"}
    calls = _가짜_가게(monkeypatch)
    k = client.get("/api/trip", params=dict(q, kfood=1)).json()
    f = k["stops"][0]["near"]["food"]
    assert k["kfood"] and f["korean"] and f["korean_n"] == 23 and f["checked"] == 39 and len(f["items"]) == 4      # 40곳 중 쉬는 곳(한식) 1곳을 빼고 39곳을 봄 → 한식·분식 23곳
    assert all(x["kind"] in ("국수", "회", "해물,생선", "분식") for x in f["items"]) and len(calls) == 3                  # 한식만 고를 때는 3쪽까지 봄
    _가짜_가게(monkeypatch, 한식_없음=True)
    f0 = client.get("/api/trip", params=dict(q, kfood=1)).json()["stops"][0]["near"]["food"]
    assert f0["korean"] and f0["korean_n"] == 0 and f0["items"] == [] and f0["total"] == 40                        # 한식이 없으면 없다고 (다른 음식으로 슬쩍 채우지 않음)
    _가짜_가게(monkeypatch, 고장=True)
    down = client.get("/api/trip", params=q).json()
    assert down["success"] and "near" not in down["stops"][0] and len(down["legs"]) == 2                           # 근처 가게를 못 받아도 코스는 나옴
    # 근처에 가게가 3곳도 안 되면 1km 로 넓혀 한 번 더 찾음 (성산일출봉은 500m 안에 음식점이 1곳뿐이었음). 넓혀도 더 없으면 좁은 쪽 그대로
    def sparse(url, **kw):
        p = kw.get("params") or {}
        if "category.json" in url and p.get("sort") == "distance":
            lat, lng, r = float(p["y"]), float(p["x"]), float(p["radius"])
            ds = [100, 600, 700, 800, 900] if p["category_group_code"] == "FD6" else [300]
            docs = [{"id": f"w{m}", "place_name": f"먼집{m}", "category_name": "음식점 > 한식", "y": str(lat + m / 111320.0), "x": str(lng), "place_url": ""} for m in ds if m <= r]
            return Fake.R({"documents": docs, "meta": {"is_end": True, "total_count": len(docs)}})
        return Fake.get(url, **kw)
    monkeypatch.setattr(main._HTTP, "get", sparse)
    w = client.get("/api/trip", params=dict(q, want="food,cafe")).json()["stops"][0]["near"]
    assert w["food"]["radius_m"] == 1000 and w["food"]["total"] == 5 and [x["name"] for x in w["food"]["items"]] == ["먼집100", "먼집600", "먼집700", "먼집800"]
    assert w["cafe"]["radius_m"] == 500 and w["cafe"]["total"] == 1 and not w["cafe"]["more"]
    # 섭지코지처럼 1km 로도 모자라면 2km·3km 까지 차례로 넓힘 (3곳이 되면 멈춤)
    def cape(url, **kw):
        p = kw.get("params") or {}
        if "category.json" in url and p.get("sort") == "distance":
            lat, lng, r = float(p["y"]), float(p["x"]), float(p["radius"])
            rads.append((p["category_group_code"], int(r)))
            ds = [800, 850, 1600, 1700, 2500] if p["category_group_code"] == "FD6" else [650, 2200, 2900, 2950]
            docs = [{"id": f"c{m}", "place_name": f"곶집{m}", "category_name": "음식점 > 한식", "y": str(lat + m / 111320.0), "x": str(lng), "place_url": ""} for m in ds if m <= r]
            return Fake.R({"documents": docs, "meta": {"is_end": True, "total_count": len(docs)}})
        return Fake.get(url, **kw)
    rads = []
    monkeypatch.setattr(main._HTTP, "get", cape)
    c = client.get("/api/trip", params=dict(q, want="food,cafe")).json()["stops"][0]["near"]
    assert c["food"]["radius_m"] == 2000 and c["food"]["total"] == 4 and c["cafe"]["radius_m"] == 3000 and c["cafe"]["total"] == 4
    assert sorted(r for k, r in rads if k == "FD6") == [500, 1000, 2000] and sorted(r for k, r in rads if k == "CE7") == [500, 1000, 2000, 3000]
    # 갈 곳을 안 넣었을 때: 한식당이 모인 거리가 없으면 종류 구분 없이 찾고 그렇다고 알려 줌 (시험 서버에는 음식점 자료가 없어 둘 다 못 찾음)
    auto = client.get("/api/trip", params={"start": "제주시청", "start_xy": "33.499621,126.531188", "lang": "ko", "want": "sight,food", "kfood": 1}).json()
    assert auto["success"] and auto["mode"] == "auto" and auto["kfood"] and auto["kfood_fallback"] and "food" in auto["missing"]
    # 고르는 순서가 늘 같음 (볼거리 → 식사 → 카페 → 쇼핑): 서버가 다시 켜져도 같은 조건이면 같은 코스
    import inspect
    assert "for k in dict.fromkeys(plan)" in inspect.getsource(trip_zh) and "for k in set(plan)}" not in inspect.getsource(trip_zh)
    plain = client.get("/api/trip", params={"start": "제주시청", "start_xy": "33.499621,126.531188", "lang": "ko", "want": "sight,food"}).json()
    assert plain["mode"] == "auto" and not plain["kfood"] and not plain["kfood_fallback"]
    # 한식만 세어 모인 곳을 찾는 계산 (main._food_streets 의 only)
    shops = [{"id": f"k{i}", "name": f"집{i}", "lat": 33.5 + 0.0001 * (i % 6), "lng": 126.53 + 0.0001 * (i // 6), "category": "국수" if i % 2 else "피자",
              "kind": "음식점 › 한식 › 국수" if i % 2 else "음식점 › 양식 › 피자", "address": "제주 제주시 시험로 1"} for i in range(24)]
    monkeypatch.setattr(main, "fetch_kakao_poi_worker", lambda la, ln, r, rule: (shops, False, True))
    monkeypatch.setattr(main, "_landmarks_near", lambda la, ln: [])
    main._new_kcache()
    all_, n_all = main._food_streets(33.5, 126.53, 450)
    kor, n_kor = main._food_streets(33.5, 126.53, 450, only=lambda p: "한식" in p["kind"])
    assert n_all == 24 and n_kor == 12 and all_[0]["count_200m"] == 24 and kor[0]["count_200m"] == 12 and kor[0]["kinds"] == ["국수(12)"]


def test_버스_타는_시간_어림은_시간표에_맞춘_값(monkeypatch):
    """[2026-12-02] 산양큰엉곶 → 동광 820-2번이 63분으로 나왔음(네이버 지도 20분대). 관광지순환을 시속 18km 로 봤기 때문.
    '거리 + 정류장 수'로 바꾸고, 두 숫자는 시간표가 있는 노선의 실제 시간에 맞춤. 숫자가 자료와 계속 맞는지 봄"""
    import os, sys
    import bus
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, os.path.join(root, "tools"))
    import fit_bus_ride
    monkeypatch.setattr(bus, "_weekend", lambda: False)                # 평일 시간표로 고정 (요일에 따라 결과가 흔들리지 않게)
    bus._TT_DIR_CACHE.clear(); bus._TT_CACHE.clear()
    try:
        rows = fit_bus_ride.samples(bus)
        assert len(rows) >= 800 and len({r[3] for r in rows}) >= 40
        a, b = fit_bus_ride.fit(rows)
        assert abs(a - bus.RIDE_MIN_PER_KM) <= 0.15 and abs(b - bus.RIDE_MIN_PER_STOP) <= 0.15, (a, b)   # 자료를 새로 받아 많이 달라졌으면 bus.py 의 숫자를 고칠 것
        mid, err = fit_bus_ride.report(rows, bus.RIDE_MIN_PER_KM, bus.RIDE_MIN_PER_STOP)
        assert 0.92 <= mid <= 1.08 and err <= 0.32, (mid, err)          # 길게 본 것과 짧게 본 것이 반반, 가운데 오차 30% 안팎
        tour = [r for r in rows if r[4] == "관광지순환"]
        mid_t, _ = fit_bus_ride.report(tour, bus.RIDE_MIN_PER_KM, bus.RIDE_MIN_PER_STOP)
        old = sorted((km * bus.ROAD_FACTOR / 18.0 * 60) / t for km, n, t, *_ in tour)[len(tour) // 2]       # 예전: 시속 18km
        assert abs(mid_t - 1) < abs(old - 1) and old > 1.2, (mid_t, old)                                  # 관광지순환은 예전보다 실제에 가까움
    finally:
        bus._TT_DIR_CACHE.clear(); bus._TT_CACHE.clear()
    # 문제가 됐던 구간: 산양큰엉곶 → 중문색달해수욕장. 첫 버스(큰엉곶 → 동광) 타는 시간이 40분을 넘지 않음 (예전 63~67분)
    xf = bus.plan_transfer(33.290923, 126.250631, 33.245038, 126.411499, max_options=3)
    assert xf and all(c["legs"][0]["ride_min"] <= 40 for c in xf if c["legs"][0]["route"]["no"].startswith("820")), [(c["legs"][0]["route"]["no"], c["legs"][0]["ride_min"]) for c in xf]
    assert bus._ride_min_est(0, 0) == 0 and 13 <= bus._ride_min_est(5000 * bus.ROAD_FACTOR, 12) <= 17      # 시내 5km·12정류장은 예전과 비슷한 15분쯤


def test_한_번에_가는_버스가_없으면_갈아타는_방법을_보여_준다(client, monkeypatch):
    """[2026-12-02] 산양큰엉곶 → 중문색달해수욕장은 갈아타면 갈 수 있는데 하루 코스에는 '버스 없음'으로만 나왔음"""
    import bus
    monkeypatch.setattr(bus, "_now_kst_min", lambda: 11 * 60)           # 평일 오전 11시로 고정 (820번은 17:30 까지만 다님)
    monkeypatch.setattr(bus, "_weekend", lambda: False)
    bus._TT_DIR_CACHE.clear(); bus._TT_CACHE.clear()
    try:
        q = {"start": "산양큰엉곶", "start_xy": "33.290923,126.250631", "my": "중문색달해수욕장", "want": "food"}
        d = client.get("/api/trip", params=dict(q, lang="zh")).json()
        assert d["success"] and d["mode"] == "my", d
        leg = d["legs"][0]
        assert leg["mode"] == "ride" and "bus" not in leg and leg["taxi"]["low"] > 0
        x = leg["bus2"]
        assert len(x["legs"]) == 2 and all(g["ride_min"] <= 40 for g in x["legs"])                                   # 버스 한 대를 타는 시간이 40분 안 (예전엔 첫 버스만 63~67분)
        assert 60 <= x["min"] <= 160 and x["min"] < leg["dist_m"] / 67.0                                             # 전체(걷기·기다리기 포함)는 걷는 것보다 빠름
        assert all(g["board"] and g["alight"] and g["ride_min"] >= 1 for g in x["legs"]) and x["xfer_walk_m"] <= 300
        monkeypatch.setattr(bus, "_now_kst_min", lambda: 21 * 60)       # 밤 9시: 820번이 끊겼으면 갈아타는 방법도 보여 주지 않음
        night = client.get("/api/trip", params=dict(q, lang="ko")).json()["legs"][0]
        assert "bus2" not in night or not any(bus.off_hours(g["no"], 21 * 60) for g in night["bus2"]["legs"])
    finally:
        bus._TT_DIR_CACHE.clear(); bus._TT_CACHE.clear()
    for p in ("/zh", "/trip", "/en"):
        h = client.get(p).text
        assert "function xferHTML" in h and "l.bus2" in h, p


def _카카오_대중교통(monkeypatch, 상태="OK", 고장=False):
    """카카오 '대중교통 경로 조회'를 가짜로: 문서에 나온 모양 그대로 (걷기 → 버스 → 걷기 → 버스 → 버스 → 걷기, 두 번 갈아탐)"""
    calls = []
    def get(url, **kw):
        if "routing/publictraffic" in url:
            calls.append(dict(kw.get("params") or {}))
            if 고장: return Fake.R({}, 500)
            bus_step = lambda no, typ, stops, sec, m: {"properties": {"guidance": "", "type": "BUS", "distance": m, "time": sec, "stops": [{"name": s} for s in stops],
                                                                   "vehicles": [{"name": no, "type": typ}]}, "path": {"points": []}}
            walk = lambda m, sec: {"properties": {"guidance": "", "type": "WALKING", "distance": m, "time": sec, "stops": [], "vehicles": []}, "path": {"points": []}}
            return Fake.R({"status": 상태, "properties": {"total": 1, "bus": 1, "subway": 0, "busAndSubway": 0, "landingURL": "https://map.kakao.com/link/by/traffic/x"},
                           "routes": [{"properties": {"type": "BUS", "totalDistance": 23000, "totalTime": 63 * 60, "transfers": 2, "fare": {"value": 1150}},
                                       "steps": [walk(20, 20), bus_step("820-2", "순환", ["산양 큰엉곶 입구", "조롱물", "테디밸리"], 23 * 60, 14000), walk(250, 240),
                                                 bus_step("282", "간선", ["테디밸리", "동광", "중문관광단지"], 13 * 60, 7000), bus_step("510", "간선", ["중문관광단지", "중문색달해수욕장 입구"], 4 * 60, 1500), walk(400, 360)]}]} if 상태 == "OK" else {"status": 상태})
        return Fake.get(url, **kw)
    monkeypatch.setattr(main._HTTP, "get", get)
    return calls


def test_버스_길은_카카오_대중교통_결과를_먼저_쓴다(client, monkeypatch):
    """[2026-12-02] 네이버 지도처럼 여러 번 갈아타는 길과 실제에 가까운 시간을 보여 주려고, 카카오맵 '대중교통 경로 조회'를 먼저 쓰고 못 받으면 우리 계산을 씀"""
    import bus, trip_zh
    monkeypatch.setattr(bus, "_now_kst_min", lambda: 11 * 60)           # 오전 11시로 고정 (가짜 응답의 820-2번은 17:30 까지만 다녀서, 밤에 시험을 돌리면 걸러짐)
    q = {"start": "산양큰엉곶", "start_xy": "33.290923,126.250631", "my": "중문색달해수욕장", "want": "food", "lang": "ko"}
    calls = _카카오_대중교통(monkeypatch)
    trip_zh._transit_quota.update(day=None, count=0, last_error=None)
    d = client.get("/api/trip", params=q).json()
    t = d["legs"][0]["transit"]
    assert d["success"] and t["src"] == "kakao" and t["min"] == 63 and t["transfers"] == 2 and t["fare"] == 1150 and t["url"].startswith("https://map.kakao.com/")
    assert [s["no"] for s in t["steps"] if s["type"] == "bus"] == ["820-2", "282", "510"]
    b0 = next(s for s in t["steps"] if s["type"] == "bus")
    assert b0["board"] == "산양 큰엉곶 입구" and b0["alight"] == "테디밸리" and b0["n_stops"] == 2 and b0["min"] == 23
    assert [s["m"] for s in t["steps"] if s["type"] == "walk"] == [250, 400] and t["walk_m"] == 650        # 30m 안 되는 걷기는 뺌
    assert "bus" not in d["legs"][0] and "bus2" not in d["legs"][0] and d["legs"][0]["taxi"]["low"] > 0      # 택시 요금은 그대로 함께 보여 줌
    assert d["transit_info"] == {"on": True, "used": 2, "error": None} and len(calls) == 2                   # 가는 길·돌아오는 길 한 번씩만 부름
    assert set(calls[0]) == {"start_x", "start_y", "end_x", "end_y"}                                         # 좌표만 보냄 (이름은 보내지 않음)
    # 못 받으면(오류·결과 없음·하루 한도) 우리 계산으로
    for kw in ({"고장": True}, {"상태": "NO_RESULTS"}):
        _카카오_대중교통(monkeypatch, **kw)
        f = client.get("/api/trip", params=q).json()
        assert f["success"] and "transit" not in f["legs"][0] and f["transit_info"]["used"] == 0 and f["transit_info"]["error"]
    c2 = _카카오_대중교통(monkeypatch)
    monkeypatch.setattr(trip_zh, "TRANSIT_DAILY_LIMIT", 0)
    assert "transit" not in client.get("/api/trip", params=q).json()["legs"][0] and not c2                    # 한도를 다 쓰면 부르지 않음
    # 걷는 것보다 오래 걸리는 길, 모양이 다른 응답은 쓰지 않음
    js = {"status": "OK", "routes": [{"properties": {"totalTime": 3600, "fare": {"value": 1150}}, "steps": [{"properties": {"type": "BUS", "time": 600, "distance": 3000, "stops": [{"name": "가"}, {"name": "나"}], "vehicles": [{"name": "1"}]}}]}]}
    assert trip_zh.parse_transit(js)["min"] == 60 and trip_zh.parse_transit(js, walk_min_limit=50) is None
    # 여러 길이 오면: 가장 빠른 길보다 10분 안으로 느린 길 가운데 가장 싼 길 (5,000원짜리 시티투어 버스보다 비슷하게 빠른 일반 버스)
    rt = lambda no, sec, fare: {"properties": {"totalTime": sec, "fare": {"value": fare}}, "steps": [{"properties": {"type": "BUS", "time": sec, "distance": 5000, "stops": [{"name": "가"}, {"name": "나"}], "vehicles": [{"name": no}]}}]}
    pick = lambda *rs, **kw: trip_zh.parse_transit({"status": "OK", "routes": list(rs)}, **kw)
    assert pick(rt("1111", 35 * 60, 5000), rt("315", 41 * 60, 1150))["steps"][0]["no"] == "315"          # 6분 느리지만 훨씬 쌈
    assert pick(rt("1111", 35 * 60, 5000), rt("315", 50 * 60, 1150))["steps"][0]["no"] == "1111"         # 15분이나 느리면 빠른 쪽
    assert pick(rt("1112", 20 * 60, 1150), rt("315", 40 * 60, 1150), skip_nos={"1112"})["steps"][0]["no"] == "315"   # 운행을 멈춘 번호는 쓰지 않음
    # 카카오는 출발 시각을 모르고 답하므로, 지금 안 다니는 버스(낮의 심야버스·운행을 멈춘 번호)는 우리 첫차·막차 표로 거름
    낮, 밤 = (lambda n: trip_zh.bus_not_now(n, 12 * 60)), (lambda n: trip_zh.bus_not_now(n, 22 * 60 + 40))
    assert 낮("3004(심야)") and 낮("3001") and 낮("3003 (심야)") and 낮("9999(심야)") and 낮("1112")
    assert not 밤("3004(심야)") and not 밤("3001") and not 밤("9999(심야)") and 밤("1112")
    assert not 낮("201") and not 낮("601") and not 낮("784-2") and not 낮("처음 보는 번호")              # 모르는 번호는 그대로 둠
    assert pick(rt("3004(심야)", 20 * 60, 1150), rt("315", 40 * 60, 1150), not_now=낮)["steps"][0]["no"] == "315"
    assert pick(rt("3004(심야)", 20 * 60, 1150), not_now=낮) is None                                       # 남는 길이 없으면 우리 계산으로 넘어감
    assert pick(rt("3004(심야)", 20 * 60, 1150), rt("315", 40 * 60, 1150), not_now=밤)["steps"][0]["no"] == "3004(심야)"
    # 한 번에 가는 길과 갈아타는 길이 비슷하게 빠르면: 갈아타기 한 번을 2,500원으로 쳐서 고름 (공항 → 성산: 111번 110분 3,000원 / 810-1 → 212 112분 1,150원)
    two = lambda a, b, sec, fare: {"properties": {"totalTime": sec, "fare": {"value": fare}}, "steps": [rt(a, sec // 2, 0)["steps"][0], rt(b, sec // 2 - 300, 0)["steps"][0]]}
    assert pick(rt("111", 110 * 60, 3000), two("810-1", "212", 112 * 60, 1150))["transfers"] == 0
    assert pick(rt("1111", 35 * 60, 5000), two("315", "316", 40 * 60, 1150))["transfers"] == 1          # 한 번에 가도 훨씬 비싸면 갈아타는 쪽
    # 전체 시간에서 버스 타는 시간을 뺀 것이 걷는 시간. 같은 번호가 여러 번 오면 한 번만
    f = pick(two("810-1", "212", 112 * 60, 1150))
    assert f["foot_min"] == 112 - 56 - 51 and f["min"] == 112
    dup = rt("300", 46 * 60, 1150); dup["steps"][0]["properties"]["vehicles"] = [{"name": n} for n in ("300", "300", "301", "300")]
    assert (pick(dup)["steps"][0]["no"], pick(dup)["steps"][0]["also"]) == ("300", ["301"])
    slow = pick(rt("295", 73 * 60, 1150), walk_min_limit=84)
    assert slow["slow"] and slow["walk_min"] == 84 and "slow" not in pick(rt("295", 30 * 60, 1150), walk_min_limit=84)   # 걷는 시간의 60%를 넘으면 '오래 걸린다'고 알려 줌
    for bad in (None, {}, {"status": "OK"}, {"status": "OK", "routes": [{"properties": {"totalTime": "x"}, "steps": "?"}]},
                {"status": "OK", "routes": [{"properties": {"totalTime": 600}, "steps": [{"properties": {"type": "BUS", "stops": [{"name": "가"}], "vehicles": []}}]}]}):
        assert trip_zh.parse_transit(bad) is None
    for p in ("/zh", "/trip", "/en"):
        h = client.get(p).text
        assert "function transitHTML" in h and "l.transit" in h and "fareOf" in h, p
