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


def test_partner_shop_is_never_a_course_stop(client, monkeypatch):
    """[2026-11-28] 광고는 그냥 광고일 뿐, 추천 코스에는 넣지 않음. 전에는 숙소 3km 안에 제휴 가게가 있으면 식사 자리를 그 가게로 채웠음
    (동문시장에서 출발해도 버스로 2.6km 가서 먹으라고 나옴). 이제는 코스 아래에 '광고'로 따로 보여 줌"""
    import trip_zh
    main._AD_MEM.clear(); main._AD_PENDING.clear()
    partner = main._load_partners()[0]
    # [2026-12-02] 하루 코스 아래의 광고 칸은 꺼 둠 (지도 '장소 찾기'의 광고 칸은 그대로). 꺼져 있으면 광고를 보내지도, 나간 횟수를 세지도 않음
    off = client.get("/api/trip", params={"start": "제주시청", "want": "sight,food,cafe", "pace": "half", "lang": "ko"}).json()
    assert off["success"] and off["ad"] is None and not trip_zh.TRIP_AD_ON
    assert not [p for p in client.get("/api/ads/stats").json()["partners"] if p["id"] == partner["id"] and p["shown"]]
    assert client.get("/api/search", params={"q": "제주시청 주변 음식점"}).json()["ad"]["label"] == "광고"      # 지도 쪽 광고 칸은 그대로
    main._AD_MEM.clear(); main._AD_PENDING.clear()
    monkeypatch.setattr(trip_zh, "TRIP_AD_ON", True)                            # 아래는 다시 켰을 때의 동작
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


# [2026-11-30] 숙소 찾기: AI 채팅에서 "함덕 쪽 숙소"를 물었더니 '숙소'는 0곳, '호텔'은 충전소·사우나가 나왔음
def test_lodging_words_are_recognized_only_when_lodging_is_what_they_want():
    for w in ("숙소", "함덕 숙소 추천", "호텔", "바다 보이는 펜션", "게스트하우스", "묵을 곳", "hotel", "Guesthouse"):
        assert main._want_kind(w) == "숙소", w
    for w, kind in (("숙소 근처 먹을 데", "음식점"), ("호텔 근처 카페", "카페"), ("호텔에서 가까운 바다", "바다"), ("숙소 주변 볼거리", "관광지")):
        assert main._want_kind(w) == kind, w


def _lodge(name, cat, lat, lng):
    return {"name": name, "full_category": "여행 > 숙박 > " + cat, "url": "https://place.map.kakao.com/1", "address": "조천읍", "lat": lat, "lng": lng}


def test_suggest_lodging_returns_real_lodging_mixed_by_type(client, monkeypatch):
    c = (33.5431, 126.6697)
    rows = [_lodge("가호텔", "호텔", c[0] + 0.0010, c[1]), _lodge("나호텔", "호텔", c[0] + 0.0012, c[1]), _lodge("다호텔", "호텔", c[0] + 0.0014, c[1]),
            _lodge("라펜션", "펜션", c[0] + 0.0030, c[1]), _lodge("마게하", "게스트하우스", c[0] + 0.0040, c[1]),
            _lodge("가호텔", "호텔", c[0] + 0.0010, c[1])]                  # 같은 곳이 두 번 와도 한 번만
    monkeypatch.setattr(main, "_kakao_lodging", lambda lat, lng, r: (list(map(dict, rows)), True))
    j = client.get("/api/suggest", params={"start": "함덕해수욕장", "want": "숙소", "start_xy": f"{c[0]},{c[1]}", "k": 4}).json()
    assert j["success"] and j["kind"] == "숙소"
    names = [x["name"] for x in j["candidates"]]
    assert len(names) == 4 == len(set(names)) and {"라펜션", "마게하"} <= set(names)        # 호텔만 4곳이 되지 않음
    assert all(x["type"] in ("호텔", "펜션", "게스트하우스") and x["url"] and x["xy"] for x in j["candidates"])
    assert "가격" in j["note"] and "후기" in j["note"]                                      # 없는 정보는 없다고 말함
    # 종류를 콕 집으면 그 종류만
    j = client.get("/api/suggest", params={"start": "함덕해수욕장", "want": "펜션", "start_xy": f"{c[0]},{c[1]}"}).json()
    assert [x["name"] for x in j["candidates"]] == ["라펜션"]
    # 한 곳도 없으면 지어내지 않고 못 찾았다고 함
    monkeypatch.setattr(main, "_kakao_lodging", lambda lat, lng, r: ([], True))
    j = client.get("/api/suggest", params={"start": "함덕해수욕장", "want": "숙소", "start_xy": f"{c[0]},{c[1]}"}).json()
    assert not j["success"] and "찾지 못했어요" in j["error"]


def test_mcp_lodging_answer_tells_ai_not_to_invent_prices(monkeypatch):
    import mcp_server
    class R:
        def json(self):
            return {"success": True, "kind": "숙소", "want": "숙소", "start": "함덕해수욕장", "start_xy": "33.543100,126.669700", "area": None,
                    "note": "가격·후기·빈방은 여기서 알 수 없어요.",
                    "candidates": [{"name": "가호텔", "type": "호텔", "xy": "33.544100,126.669700", "address": "조천읍", "url": "https://place.map.kakao.com/1",
                                    "why": "출발지에서 직선 약 110m", "how": {"text": "걸어서 약 2분"}}]}
    monkeypatch.setattr(mcp_server, "_get", lambda *a, **k: R())
    fn = getattr(mcp_server.suggest_places, "fn", mcp_server.suggest_places)
    out = fn(start="함덕해수욕장", want="숙소")
    assert "가호텔 [호텔]" in out and "카카오맵: https://place.map.kakao.com/1" in out
    assert "지어내지" in out and "어디로 갈까요" not in out


# [2026-11-30] '기타'로 떨어지는 말: 실제 사이트에서 약국·병원·술집·해장국 0곳, '회'는 ○○협회, '시장'은 휴대폰 가게가 나왔음
def _row(name, cat, d=0.0):
    return {"name": name, "full_category": cat, "category": cat.split(">")[-1].strip(), "address": "제주시", "url": "https://place.map.kakao.com/2",
            "lat": 33.4996 + d, "lng": 126.5312}


def test_want_words_that_used_to_be_misread():
    for w, kind in (("저녁 노을 볼 곳", "바다"), ("일몰 명소", "바다"), ("일출", "바다"), ("노을 보이는 카페", "카페"), ("일출 보고 아침 먹을 곳", "음식점"),
                    ("물고기 구경", "관광지"), ("키즈카페", "기타"), ("고기 먹을 곳", "음식점"), ("아침 산책", "기타")):
        assert main._want_kind(w) == kind, w
    for w, dish in (("해장국", "해장국"), ("흑돼지 맛집", "흑돼지"), ("회", "회"), ("고기국수", "고기국수"), ("국밥집", "국밥"), ("횟집", "횟집"),
                    ("맛집", None), ("밥 먹을 곳", None), ("치킨", None), ("물고기 구경", None), ("약국", None)):
        assert main._dish_word(w) == dish, w
    assert main._other_word("근처 약국 추천해줘") == "약국" and main._other_word("술 한잔") == "술집"


def test_pick_other_keeps_what_was_asked_and_drops_name_only_matches():
    pick = lambda want, rows: ([p["name"] for p in main._pick_other(want, rows)[0]], main._pick_other(want, rows)[1])
    # 찾는 종류가 '잡음' 목록에 있어도 버리지 않음
    assert pick("약국", [_row("온누리약국", "의료,건강 > 약국"), _row("약국앞분식", "음식점 > 분식")]) == (["온누리약국"], "cat")
    assert pick("편의점", [_row("CU 시청점", "가정,생활 > 편의점 > CU"), _row("대광편의점", "가정,생활 > 슈퍼마켓")]) == (["CU 시청점"], "cat")
    # 이름에만 그 글자가 든 곳은 뺌
    assert pick("시장", [_row("LG유플러스 도남시장점", "가정,생활 > 통신판매"), _row("도남시장", "가정,생활 > 시장"), _row("보성시장 번영회", "사회,공공기관 > 단체,협회")]) == (["도남시장"], "cat")
    assert pick("회", [_row("대한간호조무사협회", "사회,공공기관 > 단체,협회"), _row("대일횟집", "음식점 > 일식 > 회")]) == (["대일횟집"], "cat")
    assert pick("은행", [_row("NH농협은행", "금융,보험 > 금융서비스 > 은행 > NH농협은행"), _row("롯데ATM", "금융,보험 > 금융서비스 > 은행 > ATM")])[0] == ["NH농협은행"]
    # 음식이면 분류는 달라도 이름에 그 말이 든 음식점은 함께
    assert pick("해장국", [_row("대춘해장국", "음식점 > 한식 > 해장국"), _row("만성복해장국", "음식점 > 일식 > 복어"), _row("해장국사무소", "서비스,산업 > 사무실")])[0] == ["대춘해장국", "만성복해장국"]
    # 분류에 그 말이 없어도 한 분류가 대부분이면 그 분류를 찾는 것으로 봄
    rows = [_row(f"흑돼지{i}", "음식점 > 한식 > 육류,고기") for i in range(4)] + [_row("흑돼지정육", "가정,생활 > 식품판매 > 정육점")]
    assert pick("흑돼지구이집", rows)[1] == "majority" and len(pick("흑돼지구이집", rows)[0]) == 4
    # 어느 쪽도 아니면 예전처럼 잡음을 빼고, '이름에만 있음'으로 표시
    assert pick("일출상회", [_row("일출당구장", "스포츠,레저 > 당구장"), _row("일출식당", "음식점 > 한식")]) == (["일출당구장"], "name")


def test_suggest_other_and_dish_use_the_new_picking(client, monkeypatch):
    calls = []
    def wide(word, lat, lng, radius_m=0, code=None):
        calls.append((word, code))
        if code == "FD6":
            return [_row("대춘해장국", "음식점 > 한식 > 해장국", 0.001), _row("광양해장국", "음식점 > 한식 > 해장국", 0.003)]
        if word == "약국":
            return [_row("온누리약국", "의료,건강 > 약국", 0.001), _row("시청약국", "의료,건강 > 약국", 0.002)]
        if word == "풍경":
            return [_row("풍경소리", "서비스,산업 > 사무실", 0.002)]
        return []
    monkeypatch.setattr(main, "_kakao_keyword_wide", wide)
    q = {"start": "제주시청", "start_xy": "33.4996,126.5312"}
    j = client.get("/api/suggest", params={**q, "want": "약국"}).json()
    assert j["success"] and [c["name"] for c in j["candidates"]] == ["온누리약국", "시청약국"] and "별점" in j["note"]      # 0곳이었음
    j = client.get("/api/suggest", params={**q, "want": "해장국 맛집"}).json()
    assert j["kind"] == "음식종류" and ("해장국", "FD6") in calls and [c["name"] for c in j["candidates"]] == ["대춘해장국", "광양해장국"]
    assert "별점이나 후기로 고른 것이 아니에요" in j["note"] and all(c.get("url") for c in j["candidates"])
    j = client.get("/api/suggest", params={**q, "want": "풍경"}).json()
    assert j["success"] and "그 말로 검색된 곳" in j["note"] and j["web_hint"]          # 확실하지 않으면 그렇다고 말하고, 웹에서 찾는 길도 안내
    j = client.get("/api/suggest", params={**q, "want": "조용한 곳"}).json()
    assert not j["success"] and "장소 종류로 말해 주세요" in j["error"]


def test_stop_by_kind_also_handles_kinds_and_chains_not_in_the_list(monkeypatch):
    """'꽃집', '다이소'처럼 목록에 없는 종류·체인점도 가는 길에서 찾고, 가게 이름('우진해장국')은 예전처럼 이름 찾기로 넘김"""
    S, E = (33.4996, 126.5312), (33.5100, 126.5312)
    seen = []
    def worker(lat, lng, r, rule):
        seen.append(rule)
        req = rule.get("require") or []
        pool = [{"name": "다이소 제주시청점", "cat": "가정,생활 > 생활용품점 > 다이소", "lat": 33.5040, "lng": 126.5313},
                {"name": "미미꽃집", "cat": "가정,생활 > 꽃집,꽃배달", "lat": 33.5060, "lng": 126.5314},
                {"name": "우진해장국", "cat": "음식점 > 한식 > 해장국", "lat": 33.5050, "lng": 126.5312}]
        return ([dict(p, category=p["cat"].split(">")[-1].strip()) for p in pool if any(w in p["cat"] for w in req)], False, True)
    monkeypatch.setattr(main, "fetch_kakao_poi_worker", worker)
    assert main._stop_by_kind("다이소", S, E)["name"] == "다이소 제주시청점"
    assert main._stop_by_kind("꽃집", S, E)["name"] == "미미꽃집"
    assert seen[-1]["require_in_category"] and seen[-1]["require"] == ["꽃집"]
    assert main._stop_by_kind("우진해장국", S, E) is None          # 분류에 없는 가게 이름 → 이름 찾기로
    assert main._stop_by_kind("식당", S, E) is None                # 어디인지 알 수 없는 말은 그대로 이름을 묻게 둠
    assert main._stop_by_kind("서광로3길 26-2", S, E) is None      # 주소


def test_lodging_hotel_includes_resorts_and_dish_puts_direct_matches_first(client, monkeypatch):
    c = (33.5431, 126.6697)
    rows = [_lodge("가호텔", "호텔", c[0] + 0.0010, c[1]), _lodge("큰리조트", "콘도,리조트", c[0] + 0.0020, c[1]), _lodge("라펜션", "펜션", c[0] + 0.0005, c[1])]
    monkeypatch.setattr(main, "_kakao_lodging", lambda lat, lng, r: (list(map(dict, rows)), True))
    j = client.get("/api/suggest", params={"start": "함덕해수욕장", "want": "호텔", "start_xy": f"{c[0]},{c[1]}"}).json()
    assert [x["name"] for x in j["candidates"]] == ["가호텔", "큰리조트"]            # 펜션은 빼고, 리조트는 함께
    # 음식 종류: 차림표에만 있는 가까운 집보다, 이름·분류에 그 음식이 든 집이 먼저
    monkeypatch.setattr(main, "_kakao_keyword_wide", lambda word, lat, lng, radius_m=0, code=None: [
        _row("시청삼겹살", "음식점 > 한식 > 육류,고기 > 삼겹살", 0.0005), _row("광양해장국집", "음식점 > 한식 > 해장국", 0.002), _row("만성복해장국", "음식점 > 일식 > 복어", 0.003)])
    j = client.get("/api/suggest", params={"start": "제주시청", "start_xy": "33.4996,126.5312", "want": "해장국"}).json()
    assert [x["name"] for x in j["candidates"]] == ["광양해장국집", "만성복해장국", "시청삼겹살"]


# [2026-11-30] 넓은 말: AI가 웹에서 찾고 → 우리가 지도에서 확인 → 확인된 곳만 추천
def test_broad_words_are_split_from_concrete_ones():
    assert main._broad_rest("실내 데이트") == (True, "")
    assert main._broad_rest("비 올 때 갈 곳") == (True, "")
    assert main._broad_rest("아이랑 갈 곳 추천해줘") == (True, "")
    assert main._broad_rest("아이랑 갈 키즈카페") == (True, "키즈카페")
    assert main._broad_rest("혼자 갈 술집") == (True, "술집")
    assert main._broad_rest("약국") == (False, "약국")


def test_broad_want_gives_a_web_hint_instead_of_a_random_place(client, monkeypatch):
    called = []
    monkeypatch.setattr(main, "_kakao_keyword_wide", lambda word, lat, lng, radius_m=0, code=None: called.append(word) or
                        ([_row("블럭키즈카페", "서비스,산업 > 키즈카페", 0.002)] if word == "키즈카페" else [_row("실내포장마차", "음식점 > 술집 > 실내포장마차", 0.001)]))
    q = {"start": "제주시청", "start_xy": "33.4996,126.5312"}
    j = client.get("/api/suggest", params={**q, "want": "실내 데이트"}).json()
    assert not j["success"] and not j["candidates"] and called == []                     # 실내포장마차를 추천하지 않음 (지도 검색도 안 함)
    assert j["web_hint"]["query"] == "제주시 실내 데이트" and j["web_hint"]["verify"].startswith("확인:")
    j = client.get("/api/suggest", params={**q, "want": "아이랑 갈 키즈카페"}).json()
    assert j["success"] and [c["name"] for c in j["candidates"]] == ["블럭키즈카페"] and "키즈카페" in j["note"] and not j["web_hint"]


def test_verify_mode_only_returns_places_that_exist_on_the_map(client, monkeypatch):
    def cands(query, limit=4):
        book = {"아르떼뮤지엄": [{"name": "아르떼뮤지엄 제주", "category": "전시관", "address": "애월읍", "lat": 33.3968, "lng": 126.3451, "xy": "33.396800,126.345100", "url": "https://place.map.kakao.com/3"}],
                "넥슨컴퓨터박물관": [{"name": "넥슨컴퓨터박물관", "category": "박물관", "address": "노형동", "lat": 33.4717, "lng": 126.4860, "xy": "33.471700,126.486000", "url": "https://place.map.kakao.com/4"}],
                "제주실내데이트파크": [{"name": "제주시청", "category": "시청", "address": "이도이동", "lat": 33.4996, "lng": 126.5312, "xy": "33.499600,126.531200", "url": None}]}
        return [dict(c) for c in book.get(query, [])]
    monkeypatch.setattr(main, "search_place_candidates", cands)
    j = client.get("/api/suggest", params={"start": "제주시청", "start_xy": "33.4996,126.5312",
                                           "want": "확인: 아르떼뮤지엄, 넥슨컴퓨터박물관, 제주실내데이트파크, 없는곳"}).json()
    assert j["success"] and j["kind"] == "확인"
    assert [c["name"] for c in j["candidates"]] == ["아르떼뮤지엄 제주", "넥슨컴퓨터박물관"]      # 지어낸 이름은 다른 곳으로 바꿔치기하지 않고 뺌
    assert "제주실내데이트파크" in j["note"] and "없는곳" in j["note"] and "추천하지 마세요" in j["note"]
    assert all(c["xy"] and c["how"] for c in j["candidates"])


def test_mcp_text_for_broad_and_verified_results(monkeypatch):
    import mcp_server
    fn = getattr(mcp_server.suggest_places, "fn", mcp_server.suggest_places)
    class R:
        def __init__(self, js): self._js = js
        def json(self): return self._js
    monkeypatch.setattr(mcp_server, "_get", lambda *a, **k: R({"success": False, "error": "넓은 말은 지도 분류로 찾을 수 없어요.",
                                                             "web_hint": {"query": "제주시 실내 데이트", "verify": "확인: 이름1, 이름2, 이름3"}}))
    out = fn(start="제주시청", want="실내 데이트")
    assert "'제주시 실내 데이트'" in out and "want='확인: 이름1, 이름2, 이름3'" in out and "지어내지 말고" in out
    monkeypatch.setattr(mcp_server, "_get", lambda *a, **k: R({"success": True, "kind": "확인", "want": "확인: 아르떼뮤지엄", "start": "제주시청",
        "start_xy": "33.499600,126.531200", "area": None, "note": "보낸 이름 1개 가운데 1개를 지도에서 확인했어요.",
        "candidates": [{"name": "아르떼뮤지엄 제주", "type": "전시관", "xy": "33.396800,126.345100", "address": "애월읍", "url": "https://place.map.kakao.com/3",
                        "why": "'아르떼뮤지엄'(으)로 찾아 지도에서 확인한 곳이에요", "how": {"text": "직선 20.6km — 버스 추천"}}]}))
    out = fn(start="제주시청", want="확인: 아르떼뮤지엄")
    assert "아르떼뮤지엄 제주 [전시관]" in out and "지도에서 확인된 곳만 추천" in out and "링크" in out
