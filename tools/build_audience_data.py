# -*- coding: utf-8 -*-
"""[2026-11-27] '누가 많이 가는 곳인가' 자료(data/tourism/audience.json)를 만든다.

하루 코스(/trip 한국어, /zh 중국어)가 한국인·외국인 관광객이 많이 가는 곳을 다르게 추천할 때 쓰는 자료.
가게 하나하나를 나라별로 나눈 공개 자료는 없어서, 공개 자료가 나뉘는 데까지만 씀:
  1) 관광지별 내국인·외국인 입장객 (2024년)  — data/tourism/sight_admissions_2024.csv
       공공데이터포털 '제주특별자치도_주요관광지점 입장객 통계_20241231' (이용허락범위 제한 없음) 를 글자 깨짐만 고쳐 그대로 둔 것
  2) 동네(행정동)별 내국인·외국인 방문객 (2025-09~2026-08, 12개월) — visitors_monthly.csv, foreign_visitors_monthly.csv
       제주관광빅데이터플랫폼 '제주 관광객 방문 패턴 분석 보고서'(이동통신 SKT) 3장(행정동별 방문객)·4장(행정동별 외국인 방문객) 표 그대로
  3) 중국 관광객 카드 소비가 많은 동네·업종 (2024년 1~3분기) — 아래 CHINA_CARD
       제주관광공사 '제주방문 관광객: TOP15 지역 중심 카드소비 및 내비게이션 분석' VOL.18·20·21 (신한카드) 의 '외국인 관광객 카드소비 TOP15 국가 분석' 표 그대로
관광지 좌표는 OpenStreetMap (© OpenStreetMap 기여자, ODbL) 에서 2026-11-27 에 찾은 것.

'외국인'은 모든 나라를 합친 숫자다 (같은 이동통신 자료에서 12개월 동안 외국인 방문객의 약 65%가 중국). 화면에는 '외국인'이라고 적는다.

쓰는 법:  python tools/build_audience_data.py
"""
import csv
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
D = os.path.join(ROOT, "data", "tourism")

# 통계에 나오는 이름 → (하루 코스에 보여 줄 이름, 위도, 경도, 중국어 이름, 좌표를 찾은 OSM 대상). 좌표가 None 이면 내장 목록(main.ATTRACTION_SPOTS)의 이름과 같은 곳
SIGHTS = {
    "성산일출봉":            ("성산일출봉", 33.45889, 126.94082, "城山日出峰", "node 330006952"),
    "중문대포해안주상절리대":  ("중문대포해안주상절리대", 33.23769, 126.42596, "中文大浦海岸柱状节理带", "way 369452392 (방문객센터)"),
    "천제연폭포":            ("천제연폭포", 33.25015, 126.41654, "天帝渊瀑布", "node 3763564987"),
    "해녀 박물관":           ("제주해녀박물관", 33.52209, 126.86354, "济州海女博物馆", "node 368735470"),
    "카멜리아힐":            ("카멜리아힐", 33.28963, 126.36989, "山茶花之丘", "way 375165594"),
    "제주돌문화공원":         ("제주돌문화공원", 33.44960, 126.65879, "济州石文化公园", "way 375490037"),
    "한화아쿠아플라넷제주":    ("아쿠아플라넷 제주", 33.43320, 126.92744, "济州韩华水族馆", "way 274779702"),
    "산방산":               ("산방산", 33.24156, 126.31334, "山房山", "node 1658963947"),
    "비자림":               ("비자림", 33.48307, 126.80619, "榧子林", "way 370342656"),
    "도립미술관":            ("제주도립미술관", 33.45268, 126.48940, "济州道立美术馆", "node 2457564574"),
    "제주도립 김창열미술관":   ("제주도립 김창열미술관", 33.33872, 126.26937, "金昌烈美术馆", "node 10694705421 (미술관 옆 화장실)"),
    "서귀포자연휴양림":       ("서귀포자연휴양림", 33.31310, 126.46530, "西归浦自然休养林", "way 375163385"),
    "제주현대미술관":         ("제주현대미술관", 33.33966, 126.26562, "济州现代美术馆", "node 368726197"),
    "항몽 유적지":           ("항파두리 항몽유적지", 33.45233, 126.40825, "抗蒙遗址", "node 11338569715 (버스정류장 '항몽유적지')"),
    "이중섭미술관":           ("이중섭미술관", 33.24586, 126.56486, "李仲燮美术馆", "way 375049062"),
    "제주국제평화센터":        ("제주국제평화센터", 33.24511, 126.42129, "济州国际和平中心", "way 242553870"),
    "제주별빛누리공원":        ("제주별빛누리공원", 33.44455, 126.54885, "济州星光世界公园", "way 375344847"),
    "감귤박물관":            ("감귤박물관", 33.27154, 126.60745, "柑橘博物馆", "way 374925555"),
    "제주추사관":            ("제주추사관", 33.24998, 126.27827, "济州秋史馆", "way 375190745"),
    "제주항일기념관":         ("제주항일기념관", 33.54163, 126.64279, "济州抗日纪念馆", "way 659700413"),
    "기당미술관":            ("기당미술관", 33.24481, 126.55118, "奇堂美术馆", "way 372525817"),
    "절물자연휴양림":         ("제주절물자연휴양림", 33.43969, 126.62990, "寺泉自然休养林", "node 10694705198 (휴양림 안 화장실)"),
    "서복전시관":            ("서복전시관", 33.24502, 126.57044, "徐福展示馆", "node 11338571888 (버스정류장 '서복전시관')"),
    # 내장 목록에 이미 있는 곳 (이름만 맞춤)
    "천지연폭포":            ("천지연폭포", None, None, None, None),
    "정방폭포":             ("정방폭포", None, None, None, None),
    "제주목관아지":           ("제주목관아", None, None, None, None),
    "민속자연사박물관":        ("제주민속자연사박물관", None, None, None, None),
    "국립제주박물관":         ("국립제주박물관", None, None, None, None),
}
# 순위에는 들어가지만 하루 코스 후보로는 넣지 않는 곳 (한 점으로 찍을 수 없거나 배를 타야 함) / 2024년 입장객이 0 (문을 닫았거나 집계가 없음)
NOT_A_STOP = {"한라산국립공원", "마라해양도립공원", "서귀포도립해양공원", "삼양선사유적지"}
TOP_N = 10
MIN_NEW_STOP = 100_000      # 내장 목록에 없던 관광지는 2024년 입장객이 이만큼 넘는 곳만 하루 코스 후보로 더함 (작은 전시관까지 넣으면 코스가 약해져서)

CHINA_CARD = {
    "source": "제주관광공사 「제주방문 관광객: TOP15 지역 중심 카드소비 및 내비게이션 분석」 VOL.18(2024년 1분기 p8~9), VOL.20(2분기 p8~9), VOL.21(3분기 p11~12) — 신한카드, '외국인 관광객 카드소비 TOP15 국가 분석' 표의 중국 줄",
    "top3_area_pct": {"2024Q1": [["연동", 34], ["노형동", 17], ["용담2동", 6]],
                      "2024Q2": [["연동", 28], ["노형동", 16], ["예래동", 7]],
                      "2024Q3": [["연동", 25.2], ["노형동", 16.4], ["예래동", 8.4]]},
    "top3_industry_pct": {"2024Q1": [["음식점업", 52], ["소매업", 35], ["숙박업", 10]],
                          "2024Q2": [["음식점업", 51], ["소매업", 32], ["숙박업", 12]],
                          "2024Q3": [["음식점업", 49.9], ["소매업", 28.3], ["숙박업", 16.5]]},
    "amount_mil_won": {"2024Q1": 31857, "2024Q2": 46164, "2024Q3": 63583},
    "note": "카드 발급 나라 기준. 현금·간편결제는 빠져 있음. 세 분기 모두 1위 연동, 2위 노형동",
}
# 2025 제주특별자치도 방문관광객 실태조사 정량조사 결과보고서(12개년도 통합 분석, 제주특별자치도·제주관광공사) 에서 옮겨 적은 2025년 값 (단위 %)
SURVEY_2025 = {
    "source": "2025 제주특별자치도 방문관광객 실태조사 정량조사 결과보고서: 12개년도 통합 분석 (제주특별자치도·제주관광공사). 내국인 약 7,000명·외국인 약 4,000명 면접조사",
    "domestic_transport_pct": {"렌터카": 80.5, "버스": 9.8, "택시": 6.2, "자차": 5.1, "page": 17},
    "foreign_transport_pct": {"택시": 61.0, "버스": 48.8, "렌터카": 27.3, "전세버스": 13.2, "page": 40},
    "foreign_complaint_pct": {"대중교통 이용이 불편함": 21.4, "언어 소통이 불편함": 21.2, "음식 가격이 비쌈": 18.2, "여행 정보를 얻기 어려움": 13.5, "불만족 사항 없음": 30.8, "page": 48},
    "foreign_activity_pct": {"자연경관 감상": 94.6, "식도락(맛집 여행)": 85.7, "쇼핑": 81.4, "page": 38},
    "foreign_shopping_place_pct": {"시내 상점가": 72.4, "면세점": 71.9, "page": 43},
    "foreign_complaint_transit_by_year_pct": {"2023": 15.9, "2024": 19.2, "2025": 21.4},
}
# 외국인 방문객 가운데 중국 (같은 보고서 1장 '국적별 외국인 방문객', 분석월별 1위 국적) — 월, 중국 방문객, 전체 외국인 방문객
CHINA_SHARE = [["2025-09", 197385, 280147], ["2025-10", 133609, 247351], ["2025-11", 97057, 169830], ["2025-12", 110875, 178432],
               ["2026-01", 123998, 162302], ["2026-02", 154001, 198638], ["2026-03", 108938, 197484], ["2026-04", 136299, 240874],
               ["2026-05", 153747, 261237], ["2026-06", 162865, 291927], ["2026-07", 255579, 357309], ["2026-08", 341509, 474771]]


def build():
    # 1) 관광지
    adm = {}
    with open(os.path.join(D, "sight_admissions_2024.csv"), encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            adm.setdefault(r["관광지"], {"city": r["군구"]})[r["내외국인"]] = int(r["총계"])
    for nm, v in adm.items():
        assert v["내국인"] + v["외국인"] == v["합계"], nm
    counted = {k: v for k, v in adm.items() if v["합계"] > 0}
    rank_d = {k: i + 1 for i, k in enumerate(sorted(counted, key=lambda k: -counted[k]["내국인"]))}
    rank_f = {k: i + 1 for i, k in enumerate(sorted(counted, key=lambda k: -counted[k]["외국인"]))}
    sights = []
    for stat, (name, lat, lng, zh, osm) in SIGHTS.items():
        v = counted.get(stat)
        if not v: continue
        it = {"name": name, "stat_name": stat, "domestic": v["내국인"], "foreign": v["외국인"],
              "rank_domestic": rank_d[stat], "rank_foreign": rank_f[stat]}
        if lat is not None and v["합계"] >= MIN_NEW_STOP: it.update(lat=lat, lng=lng, zh=zh, osm=osm)
        elif lat is not None: it["as_stop"] = False       # 통계에는 있지만 입장객이 적어 후보로 더하지 않음
        sights.append(it)
    missing = set(counted) - set(SIGHTS) - NOT_A_STOP
    assert not missing, f"좌표를 정하지 않은 관광지: {missing}"
    # 2) 동네
    dom, fo, months = {}, {}, set()
    with open(os.path.join(D, "visitors_monthly.csv"), encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            dom[r["행정동"]] = dom.get(r["행정동"], 0) + int(r["관광객_방문"]); months.add(r["분석월"])
    fmonths = set()
    with open(os.path.join(D, "foreign_visitors_monthly.csv"), encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            fo[r["행정동"]] = fo.get(r["행정동"], 0) + int(r["외국인_방문"]); fmonths.add(r["분석월"])
    assert months == fmonths and len(months) == 12 and set(dom) == set(fo), "두 자료의 달·동네가 서로 달라요"
    n = len(months)
    rd = {k: i + 1 for i, k in enumerate(sorted(dom, key=lambda k: -dom[k]))}
    rf = {k: i + 1 for i, k in enumerate(sorted(fo, key=lambda k: -fo[k]))}
    dongs = {k: {"domestic_avg": round(dom[k] / n), "foreign_avg": round(fo[k] / n), "rank_domestic": rd[k], "rank_foreign": rf[k],
                 "foreign_share_pct": round(fo[k] / (fo[k] + dom[k]) * 100, 1)} for k in sorted(dom, key=lambda k: rf[k])}
    china = sum(c for _, c, _ in CHINA_SHARE); allf = sum(t for _, _, t in CHINA_SHARE)
    assert [m for m, _, _ in CHINA_SHARE] == sorted(months)
    assert allf == sum(fo.values()), "국적 표의 외국인 합계와 동네 표의 합계가 달라요"
    # 3) 중국 카드 소비: 세 분기 모두 3위 안에 든 동네와 그 순위
    q = CHINA_CARD["top3_area_pct"]
    stable = [a for a, _ in q["2024Q3"] if all(a in [x for x, _ in rows] for rows in q.values())]
    card = dict(CHINA_CARD, stable_top=[[a, [x for x, _ in q["2024Q3"]].index(a) + 1] for a in stable])
    return {
        "about": "하루 코스에서 '누가 많이 가는 곳인가'를 보여 주는 자료. tools/build_audience_data.py 가 만든 파일이라 직접 고치지 않음",
        "sources": {
            "sights": "제주특별자치도 「주요관광지점 입장객 통계」 2024년 (공공데이터포털, 이용허락범위 제한 없음)",
            "dongs": "제주관광빅데이터플랫폼 「제주 관광객 방문 패턴 분석 보고서」 분석월 2025-09~2026-08, 이동통신(SKT) 행정동별 방문객·외국인 방문객 월평균. 2일 이상 머물면 중복 집계, 외국인은 좁은 지역일수록 오차가 큼",
            "china_card": CHINA_CARD["source"],
            "survey_2025": SURVEY_2025["source"],
            "coords": "관광지 좌표: © OpenStreetMap 기여자 (ODbL), 2026-11-27 확인",
        },
        "sights_meta": {"year": 2024, "ranked": len(counted), "top_n": TOP_N, "min_new_stop": MIN_NEW_STOP, "domestic_total": sum(v["내국인"] for v in counted.values()),
                        "foreign_total": sum(v["외국인"] for v in counted.values())},
        "sights": sights,
        "dongs_meta": {"months": sorted(months), "n": len(dom), "top_n": TOP_N, "china_share_pct": round(china / allf * 100, 1),
                       "china_share_min_pct": round(min(c / t for _, c, t in CHINA_SHARE) * 100, 1),
                       "china_share_max_pct": round(max(c / t for _, c, t in CHINA_SHARE) * 100, 1)},
        "dongs": dongs,
        "china_card": card,
        "survey_2025": SURVEY_2025,
    }


if __name__ == "__main__":
    out = build()
    with open(os.path.join(D, "audience.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("data/tourism/audience.json 을 만들었어요:", len(out["sights"]), "곳,", len(out["dongs"]), "개 동네, 중국 비중", out["dongs_meta"]["china_share_pct"], "%")
