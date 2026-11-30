# -*- coding: utf-8 -*-
"""[2026-11-28] 실제 사이트에서 사용자 100명(중국인·영어권·한국인 관광객, 도민, 러너, 숙소 직원 등) 흉내를 내며 써 보고 고친 것을 지키는 시험.
밖의 서비스는 부르지 않음 (카카오 응답은 그때 실제로 본 모양을 본뜬 가짜)."""
import main


def _doc(name, lat, lng, cat="여행 > 숙박 > 호텔"):
    return {"place_name": name, "y": str(lat), "x": str(lng), "category_name": cat, "road_address_name": "제주특별자치도 제주시", "id": "1"}


def test_vague_words_are_not_resolved_to_a_random_place(client):
    """'숙소'→아무 호텔, '맛집'→아무 식당, '🙂'→롯데호텔, '酒店'→함덕의 호텔로 잡혀 길과 코스가 나왔음"""
    for q in ("숙소", "맛집", "호텔", "제주 호텔", "제주 게스트하우스", "酒店", "济州酒店", "hotel", "🙂", "!!!", " "):
        assert main._too_vague(q), q
        assert main.search_kakao_place(q) is None and main.search_place_candidates(q) == [], q
    for q in ("제주", "서귀포", "연동", "제주시청", "롯데시티호텔 제주", "카페 봄날", "Lotte City Hotel", "이마트", "东门市场"):
        assert not main._too_vague(q), q
    js = client.get("/api/navigate", params={"start": "숙소", "end": "탑동광장", "purpose": "밝은 길"}).json()
    assert js["success"] is False and "어디인지 알 수 없어요" in js["error"] and "롯데시티호텔" in js["error"]
    js = client.get("/api/navigate", params={"start": "제주시청", "end": "맛집", "purpose": "밝은 길"}).json()
    assert js["success"] is False and "도착지 '맛집'만으로는" in js["error"]
    js = client.get("/api/trip", params={"start": "酒店", "want": "food", "lang": "zh"}).json()
    assert js["success"] is False and js["code"] == "start_not_found"
    js = client.get("/api/navigate", params={"start": "없는곳없는곳", "end": "탑동광장", "purpose": "밝은 길"}).json()
    assert "위치를 찾을 수 없습니다" in js["error"]                      # 그냥 못 찾은 이름은 예전 말 그대로


def test_hotel_is_chosen_over_the_atm_inside_it(monkeypatch):
    """'오션스위츠 제주호텔'을 찾으면 '제주은행 365코너 오션스위츠 제주호텔'(ATM)이 출발지 이름으로 나왔음"""
    docs = [_doc("제주은행 365코너 오션스위츠 제주호텔", 33.5172, 126.5215, "금융,보험 > 금융서비스 > 은행 > ATM"),
            _doc("롯데ATM 제주은행 오션스위츠호텔제주", 33.5172, 126.5216, "금융,보험 > 금융서비스 > 은행 > ATM"),
            _doc("오션스위츠 제주호텔", 33.5172, 126.5215)]
    monkeypatch.setattr(main, "_kakao_keyword_docs", lambda text: docs)
    hit, _ = main._kakao_keyword_lookup("오션스위츠 제주호텔")
    assert hit["name"] == "오션스위츠 제주호텔"
    assert main.search_place_candidates("오션스위츠 제주호텔")[0]["name"] == "오션스위츠 제주호텔"
    hit, _ = main._kakao_keyword_lookup("오션스위츠 제주호텔 ATM")        # ATM 을 찾는 사람에게는 ATM 을
    assert "365코너" in hit["name"] or "ATM" in hit["name"]
    monkeypatch.setattr(main, "_kakao_keyword_docs", lambda text: docs[:2])   # ATM 밖에 없으면 그거라도
    assert main._kakao_keyword_lookup("오션스위츠 제주호텔")[0] is not None


def test_name_with_jeju_is_retried_without_the_extra_prefix(monkeypatch):
    """'오션스위츠 제주'처럼 이름에 '제주'가 든 곳은 앞에 '제주'를 또 붙여 찾아서 카카오가 아무것도 주지 않았음"""
    asked = []
    def docs(text):
        asked.append(text)
        return [] if text.startswith("제주 ") else [_doc("오션스위츠 제주호텔", 33.5187, 126.5180)]
    monkeypatch.setattr(main, "_kakao_keyword_docs", docs)
    hit, _ = main._kakao_keyword_lookup("오션스위츠 제주")
    assert hit and hit["name"] == "오션스위츠 제주호텔" and asked == ["제주 오션스위츠 제주", "오션스위츠 제주"]
    asked.clear()
    assert main.search_place_candidates("오션스위츠 제주")[0]["name"] == "오션스위츠 제주호텔"
    asked.clear()
    assert main._kakao_keyword_lookup("동문시쟝") == (None, None) and asked == ["제주 동문시쟝"]     # '제주'가 없는 말은 한 번만 찾음


def test_chinese_hotel_names():
    for zh, ko in (("济州梦想大厦", "제주 드림타워"), ("梦想塔", "제주 드림타워"), ("济州君悦酒店", "그랜드 하얏트 제주"), ("济州新罗舒泰酒店", "신라스테이 제주")):
        assert main._ko_place_query(zh) == ko


def test_renamed_hotel_old_names_point_to_the_new_name():
    """탑동 라마다프라자 제주호텔은 2024-12-31 문을 닫고 '쉐라톤 제주호텔'이 됐다.
    옛 이름(한·영·중)으로 찾아도 새 이름으로 이어져야 한다."""
    import main as M
    new = "쉐라톤 제주호텔"
    for q in ("라마다프라자 제주", "라마다 프라자 제주", "라마다프라자제주호텔", "라마다 프라자", "탑동 라마다"):
        assert M._ko_alias(q) == new, q
    for q in ("Ramada Plaza Jeju", "ramada plaza jeju hotel", "Ramada Plaza Jeju Ocean Front", "Sheraton Jeju"):
        assert M.en_place_alias(q) == new, q
    for q in ("济州华美达广场酒店", "济州喜来登酒店"):
        assert M._ko_place_query(q) == new, q
    assert M._dong_center("탑동 라마다") is None          # 동네 이름으로 잘못 잡히지 않음
    assert M._ko_alias("라마다 제주시티홀") == "라마다 제주시티홀"   # 다른 라마다는 건드리지 않음


def test_nearby_name_search_is_sorted_by_distance(client, monkeypatch):
    """내 위치에서 '환전'·'免税店'을 찾으면 28km 떨어진 곳이 600m 떨어진 곳보다 먼저 나왔음"""
    far = {"name": "먼 환전소", "lat": 33.25, "lng": 126.56, "category": "환전", "address": "", "kind": None, "url": None}
    near = {"name": "가까운 환전소", "lat": 33.4895, "lng": 126.4935, "category": "환전", "address": "", "kind": None, "url": None}
    mid = {"name": "중간 환전소", "lat": 33.51, "lng": 126.52, "category": "환전", "address": "", "kind": None, "url": None}
    got = {}
    def cands(q, limit=4):
        got["limit"] = limit
        return [far, mid, near]
    monkeypatch.setattr(main, "search_place_candidates", cands)
    js = client.get("/api/search", params={"q": "환전", "near_xy": "33.4890,126.4930"}).json()
    assert js["success"] and [i["name"] for i in js["items"]] == ["가까운 환전소", "중간 환전소", "먼 환전소"] and got["limit"] == 15
    js = client.get("/api/search", params={"q": "환전소"}).json()          # 내 위치가 없으면 카카오가 준 순서 그대로
    assert [i["name"] for i in js["items"]] == ["먼 환전소", "중간 환전소", "가까운 환전소"] and got["limit"] == 8


def test_night_return_carries_facility_name():
    """공항에서 출발한 코스의 돌아오는 길이 모두 '어두움'으로 나왔음 → 시설 옆이면 이름을 붙여 화면이 '실제로는 더 밝을 수 있어요'를 보여 줌"""
    for page in ("pages/zh.html", "pages/trip.html", "pages/en.html"):
        s = open(page, encoding="utf-8").read()
        assert "r.facility" in s, page
    assert "시설이 따로 단 조명은 가로등 자료에 없어서" in open("pages/trip.html", encoding="utf-8").read()
    assert "Jeju International Airport" in open("pages/en.html", encoding="utf-8").read()


def test_partner_shop_is_never_a_course_stop(client):
    """[2026-11-28] 광고는 그냥 광고일 뿐, 추천 코스에는 넣지 않음. 전에는 숙소 3km 안에 제휴 가게가 있으면 식사 자리를 그 가게로 채웠음
    (동문시장에서 출발해도 버스로 2.6km 가서 먹으라고 나옴). 이제는 코스 아래에 '광고'로 따로 보여 줌"""
    main._AD_MEM.clear(); main._AD_PENDING.clear()
    partner = main._load_partners()[0]
    for lang in ("zh", "ko", "en"):
        for pace in ("half", "day"):
            js = client.get("/api/trip", params={"start": "제주시청", "want": "sight,food,cafe", "pace": pace, "lang": lang}).json()
            assert js["success"], js
            assert not any(s.get("partner") or s.get("pid") or s["name"] == partner["name"] for s in js["stops"]), js["stops"]
            assert any(s["kind"] == "food" for s in js["stops"]) or "food" in js["missing"]      # 식사 자리는 음식점 거리로 채우고, 없으면 없다고 말함 (광고로 메우지 않음)
            ad = js["ad"]
            assert ad and ad["pid"] == partner["id"] and ad["name"] == partner["name"] and 0 <= ad["dist_m"] <= 3000
            assert "intro_zh" not in ad and "intro_en" not in ad                   # 그 언어의 글만 보냄
    row = next(p for p in client.get("/api/ads/stats").json()["partners"] if p["id"] == partner["id"])
    assert row["shown"] == 6                                                     # 광고가 나간 횟수는 그대로 셈
    far = client.get("/api/trip", params={"start": "성산일출봉", "want": "food", "lang": "ko"}).json()
    assert far.get("ad") is None                                                  # 3km 밖이면 광고도 없음
    for page in ("pages/zh.html", "pages/trip.html", "pages/en.html"):
        s = open(page, encoding="utf-8").read()
        assert 'id="ad"' in s and "d.ad" in s, page
    assert "위 코스에는 들어 있지 않아요" in open("pages/trip.html", encoding="utf-8").read()
