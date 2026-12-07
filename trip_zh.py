# -*- coding: utf-8 -*-
"""[2026-11-23] 중국어권 관광객용 '하루 동선' — 새 페이지 /zh 와 새 주소 /api/trip
[2026-11-27] 한국어 페이지 /trip 추가 (같은 계산, lang=ko)
[2026-11-27] 누가 많이 가는 곳인가: 한국어 페이지는 내국인이, 중국어 페이지는 외국인이 많이 가는 관광지·동네를 먼저 추천 (prefer=1, 끌 수 있음)
  - 관광지: 2024년 입장객 통계에서 그 관광객(내국인/외국인) 입장객 상위 10곳은 2.5배 멀어도 먼저 (거리 x 0.4). 단 반나절 3km·하루 6km 안에 있을 때만
  - 동네: 12개월 이동통신 자료에서 그 관광객 방문 상위 10개 동네에 있는 곳은 조금 먼저 (거리 x 0.8)
  - '붐비는 곳 피하기'를 켜면 이 우선 추천은 하지 않음 (서로 반대라서). 표시는 그대로 보여 줌
  - 자료가 나라별 가게 단위로는 없어서 관광지·동네까지만. '외국인'은 모든 나라 합계 (그중 중국이 약 65%)

기존 지도(/map)·길 추천(/api/navigate)·카카오 PlayMCP 도구는 건드리지 않고, 이미 있는 기능을 불러다 씀.
 - 숙소(출발지) 근처의 볼거리·음식점 거리·카페 거리·바닷가를 골라, 숙소로 돌아오는 가장 짧은 순서로 이음
 - 구간마다 걷기 / 버스(노선·요금) / 택시(대략 요금)를 함께 알려 줌
 - 제휴 가게는 '合作(제휴)' 표시를 붙여 동선 안에 넣음 (안전 점수·길 추천에는 여전히 섞지 않음)
 - 동네별 관광객 수(제주관광빅데이터플랫폼)로 '덜 붐비는 곳'을 먼저 고를 수 있음
 - 카카오에서 받은 검색·길찾기 결과는 이 요청에서만 쓰고 저장하지 않음
[2026-11-30] 내가 갈 곳 직접 넣기 (my=성산일출봉,섭지코지): 그곳들로 코스를 짜고, 곳마다 500m 안의 음식점·카페를 가까운 순서로 보여 줌
  - 순서는 가장 덜 돌아가게 바꿈 (keep=1 이면 넣은 순서 그대로). 5곳까지. 못 찾은 곳·제주 밖·배를 타야 하는 곳은 빼고 무엇을 뺐는지 알려 줌
  - 근처 가게는 별점이 아니라 '가까운 순서'. 제휴(광고) 가게를 앞에 넣지 않음
  - kfood=1 이면 음식점을 한국 음식만 (카카오 분류가 '음식점 > 한식'·'음식점 > 분식'인 곳). 갈 곳을 안 넣었을 때는 한식당이 모인 거리를 추천하고, 없으면 종류 구분 없이 추천하며 그렇다고 알려 줌

요금 근거 (바뀌면 아래 숫자만 고치면 됨):
 - 버스: 간선·지선·순환 1,150원(카드), 급행 2,000~3,000원, 공항리무진(600번) 4,500~5,500원 — 2026년 1월 기준
 - 택시(중형): 기본 4,300원(2km), 이후 126m당 100원, 23~04시 20% 할증, 20km 넘는 구간 20% 할증 — 2024년 7월 시행 기준
   (시간 요금은 확인하지 못해 넣지 않음 → 화면에는 '대략'이라고 적고 범위로 보여 줌)
"""
import math
import os
import re
import threading
from datetime import datetime, timezone, timedelta
from itertools import permutations

BUS_FARE = {"간선": (1150, 1150), "지선": (1150, 1150), "순환": (1150, 1150), "급행": (2000, 3000), "공항리무진": (4500, 5500)}
BUS_FARE_ASOF = "2026-01"
TAXI_BASE, TAXI_BASE_M, TAXI_STEP_M, TAXI_STEP_WON = 4300, 2000, 126, 100
TAXI_NIGHT = (23, 4, 1.2)            # 23시~04시 20% 할증
TAXI_LONG_M, TAXI_LONG_RATE = 20000, 1.2
TAXI_ASOF = "2024-07"
TAXI_SLACK = 1.15                    # 막힐 때 시간 요금이 붙는 것을 감안한 위쪽 범위 (정확한 시간 요금은 모름)

POP_SIGHT_FACTOR = 0.4               # 그 관광객 입장객 상위 관광지: 거리 x 0.4 (= 2.5배 멀어도 먼저)
POP_DONG_FACTOR = 0.8                # 그 관광객 방문 상위 동네에 있는 곳: 거리 x 0.8
POP_MAX_M = {"half": 3000, "day": 6000}   # 이 직선 거리 안에 있을 때만 먼저 추천 (입장객을 세는 곳만 통계가 있어서, 멀리 있는 통계 있는 곳이
                                     #  가까운 유명한 무료 명소(용두암 등)를 밀어내지 않게 — 연동 숙소 반나절 코스가 용두암 대신 5km 떨어진 목관아로 갔음)
KO2ZH_MORE = {}                      # audience.json 의 관광지 중국어 이름 (register 에서 채움)

WALK_LEG_M = 1200                    # 직선 이 거리까지는 걸어가는 구간으로 봄
ROAD_FACTOR = 1.3                    # 직선 → 길 거리 어림 (카카오 길찾기를 못 받았을 때만)
CAR_DAILY_LIMIT = int(os.environ.get("TRIP_CAR_DAILY_LIMIT", "1500"))
_car_quota = {"day": None, "count": 0}
_car_lock = threading.Lock()

# 내장 관광지·바닷가 이름의 중국어 표기 (간체). 번역은 사람이 한 번 더 확인해야 함
KO2ZH = {
    "삼성혈": "三姓穴", "제주민속자연사박물관": "济州民俗自然史博物馆", "국립제주박물관": "国立济州博物馆",
    "제주목관아": "济州牧官衙", "관덕정": "观德亭", "동문재래시장": "东门传统市场", "사라봉공원": "纱罗峰公园",
    "탑동광장": "塔洞广场", "용두암": "龙头岩", "도두봉": "道头峰", "천지연폭포": "天地渊瀑布", "정방폭포": "正房瀑布",
    "이중섭거리": "李仲燮街", "새연교": "新缘桥", "외돌개": "独立岩", "용연구름다리": "龙渊云桥",
    "별도봉 산책로": "别刀峰步道", "이호테우해변": "梨湖海边", "삼양검은모래해변": "三阳黑沙海边",
    "함덕해수욕장": "咸德海水浴场", "김녕해안": "金宁海岸", "월정리해변": "月汀里海边",
    "애월 한담해안산책로": "涯月汉潭海岸步道", "곽지해수욕장": "郭支海水浴场", "협재해수욕장": "挟才海水浴场",
    "중문색달해수욕장": "中文穑达海水浴场",
    # [2026-11-26] 관광공사 보고서에 나온 섬 곳곳의 관광지·해변 (시내 밖 숙소용)
    "성산일출봉": "城山日出峰", "섭지코지": "涉地可支", "우도": "牛岛", "비자림": "榧子林", "카멜리아힐": "山茶花之丘",
    "이호테우해변": "梨湖海边", "삼양해수욕장": "三阳海水浴场", "중문색달해변": "中文穑达海边", "김녕해수욕장": "金宁海水浴场",
    "금능해수욕장": "金陵海水浴场", "표선해수욕장": "表善海水浴场", "서귀포매일올레시장": "西归浦每日偶来市场",
    # [2026-11-30] 내가 갈 곳으로 자주 넣을 만한 곳 (카카오에 등록된 이름 그대로)
    "제주동문시장": "济州东门市场", "제주국제공항": "济州国际机场", "제주시청": "济州市厅",
}
KIND_ZH = {"한식": "韩餐", "중식": "中餐", "일식": "日料", "양식": "西餐", "분식": "小吃", "치킨": "炸鸡", "술집": "酒馆",
           "카페": "咖啡", "육류,고기": "烤肉", "해물,생선": "海鲜", "국수": "面", "패스트푸드": "快餐", "간식": "点心",
           "제과,베이커리": "面包店", "디저트카페": "甜品", "커피전문점": "咖啡", "아시아음식": "亚洲菜", "뷔페": "自助餐",
           "도시락": "便当", "샤브샤브": "涮锅", "족발,보쌈": "猪蹄", "호프,요리주점": "啤酒屋", "실내포장마차": "路边摊",
           "회": "生鱼片", "해장국": "醒酒汤", "국밥": "汤饭", "냉면": "冷面", "찌개,전골": "炖锅", "갈비": "排骨",
           "삼겹살": "五花肉", "닭요리": "鸡肉料理", "곱창,막창": "烤肠", "칼국수": "刀削面", "돈까스,우동": "炸猪排", "초밥,롤": "寿司"}


# [2026-11-27] 영어 페이지(/en)용 이름. 번역은 사람이 한 번 더 확인해야 함
KO2EN = {
    "삼성혈": "Samseonghyeol Shrine", "제주민속자연사박물관": "Jeju Folklore & Natural History Museum", "국립제주박물관": "Jeju National Museum",
    "제주목관아": "Jeju Mokgwana (old government office)", "관덕정": "Gwandeokjeong Pavilion", "동문재래시장": "Dongmun Traditional Market",
    "사라봉공원": "Sarabong Park", "탑동광장": "Tapdong Plaza", "용두암": "Yongduam (Dragon Head Rock)", "도두봉": "Dodubong Peak",
    "천지연폭포": "Cheonjiyeon Falls", "정방폭포": "Jeongbang Falls", "이중섭거리": "Lee Jung-seop Street", "새연교": "Saeyeongyo Bridge",
    "외돌개": "Oedolgae Rock", "용연구름다리": "Yongyeon Suspension Bridge", "별도봉 산책로": "Byeoldobong Trail", "이호테우해변": "Iho Tewoo Beach",
    "삼양검은모래해변": "Samyang Black Sand Beach", "함덕해수욕장": "Hamdeok Beach", "김녕해안": "Gimnyeong Coast", "월정리해변": "Woljeongri Beach",
    "애월 한담해안산책로": "Aewol Handam Coastal Walk", "곽지해수욕장": "Gwakji Beach", "협재해수욕장": "Hyeopjae Beach",
    "중문색달해수욕장": "Jungmun Saekdal Beach", "성산일출봉": "Seongsan Ilchulbong (Sunrise Peak)", "섭지코지": "Seopjikoji", "우도": "Udo Island",
    "비자림": "Bijarim Forest", "카멜리아힐": "Camellia Hill", "삼양해수욕장": "Samyang Beach", "중문색달해변": "Jungmun Saekdal Beach",
    "김녕해수욕장": "Gimnyeong Beach", "금능해수욕장": "Geumneung Beach", "표선해수욕장": "Pyoseon Beach", "서귀포매일올레시장": "Seogwipo Maeil Olle Market",
    "중문대포해안주상절리대": "Jusangjeolli Cliff (Jungmun Daepo)", "천제연폭포": "Cheonjeyeon Falls", "제주해녀박물관": "Jeju Haenyeo Museum",
    "제주돌문화공원": "Jeju Stone Park", "아쿠아플라넷 제주": "Aqua Planet Jeju", "산방산": "Sanbangsan Mountain", "제주도립미술관": "Jeju Museum of Art",
    "서귀포자연휴양림": "Seogwipo Natural Recreation Forest", "제주현대미술관": "Jeju Museum of Contemporary Art",
    "제주절물자연휴양림": "Jeolmul Natural Recreation Forest", "서복전시관": "Seobok Exhibition Hall",
    "오설록티뮤지엄": "Osulloc Tea Museum", "에코랜드 테마파크": "Ecoland Theme Park",
    "제주동문시장": "Jeju Dongmun Market", "제주국제공항": "Jeju International Airport", "제주시청": "Jeju City Hall",
}
KIND_EN = {"한식": "Korean", "중식": "Chinese", "일식": "Japanese", "양식": "Western", "분식": "Snacks (gimbap, tteokbokki)", "치킨": "Fried chicken", "술집": "Bar",
           "카페": "Cafe", "육류,고기": "BBQ / meat", "해물,생선": "Seafood", "국수": "Noodles", "패스트푸드": "Fast food", "간식": "Snacks",
           "제과,베이커리": "Bakery", "디저트카페": "Dessert cafe", "커피전문점": "Coffee", "아시아음식": "Asian", "뷔페": "Buffet",
           "도시락": "Lunch box", "샤브샤브": "Shabu-shabu", "족발,보쌈": "Pork (jokbal, bossam)", "호프,요리주점": "Pub", "실내포장마차": "Street-food bar",
           "회": "Raw fish (hoe)", "해장국": "Hangover soup", "국밥": "Rice soup", "냉면": "Cold noodles", "찌개,전골": "Stew / hot pot", "갈비": "Ribs",
           "삼겹살": "Pork belly", "닭요리": "Chicken dishes", "곱창,막창": "Grilled tripe", "칼국수": "Knife-cut noodles", "돈까스,우동": "Pork cutlet / udon", "초밥,롤": "Sushi"}

# [2026-11-27] 쇼핑 후보 (시장·상점가·면세점). 왜: 2025 실태조사에서 외국인의 81.4%가 쇼핑을 하고, 가는 곳은 시내 상점가 72.4%·면세점 71.9%.
#  (이름, 카카오 검색어 — 좌표는 저장하지 않고 요청 때마다 찾음. None 이면 내장 관광지 목록의 좌표, 종류, 중국어, 영어)
SHOP_SPOTS = [
    ("동문재래시장", None, "market", "东门传统市场", "Dongmun Traditional Market"),
    ("서귀포매일올레시장", "서귀포매일올레시장", "market", "西归浦每日偶来市场", "Seogwipo Maeil Olle Market"),
    ("제주중앙지하상가", "제주중앙지하상가", "street", "济州中央地下商街", "Jungang Underground Shopping Center"),
    ("제주칠성로상점가", "제주칠성로상점가", "street", "七星路购物街", "Chilseong-ro Shopping Street"),
    ("누웨마루거리", "제주 누웨마루거리", "street", "Nuwemaru 步行街（原宝健路）", "Nuwemaru Street"),
    ("신라면세점 제주점", "신라면세점 제주점", "dutyfree", "新罗免税店 济州店", "The Shilla Duty Free Jeju"),
    ("롯데면세점 제주점", "롯데면세점 제주점", "dutyfree", "乐天免税店 济州店", "Lotte Duty Free Jeju"),
]
NIGHT_RETURN_BETAS = (1.0, 3.0)      # 숙소로 돌아가는 밝은 길을 자체 엔진으로 잴 때 써 볼 어두움 벌점 (지도 화면의 실험값과 같음)

HOME_SKIP_M = 150.0       # 출발지에서 이 거리 안의 구경거리는 코스에 넣지 않음 (이미 그 자리에 있음)
# [2026-12-02] 버스 길: 카카오맵 '대중교통 경로 조회'(2026-07-21 공개, 심사 없이 하루 1,000건 무료)를 먼저 씀.
#  왜: 우리 계산은 한 번 갈아타기까지만 찾고 타는 시간도 어림값이라, 네이버 지도·카카오맵과 차이가 컸음
#      (산양큰엉곶 → 중문색달해수욕장: 네이버 63분·두 번 갈아탐, 우리 143분). 못 받으면(한도·오류) 예전처럼 우리 계산을 씀.
#  받은 결과는 그 요청에서만 쓰고 저장하지 않음. 끄려면 서버 설정에 TRIP_TRANSIT=0
TRANSIT_ON = os.environ.get("TRIP_TRANSIT", "1").strip() != "0"
TRANSIT_DAILY_LIMIT = int(os.environ.get("TRIP_TRANSIT_DAILY_LIMIT", "900"))
_transit_quota = {"day": None, "count": 0, "last_error": None}


def _transit_quota_ok():
    if TRANSIT_DAILY_LIMIT <= 0: return False
    today = _kst_now().strftime("%Y-%m-%d")
    with _car_lock:
        if _transit_quota["day"] != today: _transit_quota.update(day=today, count=0)
        if _transit_quota["count"] >= TRANSIT_DAILY_LIMIT: return False
        _transit_quota["count"] += 1
        return True


TRANSIT_NEAR_BEST_MIN = 10       # 가장 빠른 길보다 이만큼(분)까지 느린 길 가운데 가장 싼 길을 고름
TRANSIT_XFER_WON = 2500        # 길을 고를 때 갈아타기 한 번을 이만큼의 요금으로 침 (낯선 곳에서 갈아타는 것은 관광객에게 부담이라서)


NIGHT_BUS_DAY = (5 * 60, 21 * 60)   # 이름에 '심야'가 붙었는데 첫차·막차를 모르는 버스는 05:00~21:00 에는 안 다닌다고 봄


def bus_not_now(name, now_min=None):
    """카카오가 알려 준 버스 번호(예: '3004(심야)')가 지금 탈 수 없는 버스면 True.
    [2026-12-02] 카카오 '대중교통 경로 조회'에는 출발 시각을 넣는 칸이 없어서, 낮 12시에도 밤 10시 넘어 다니는 심야버스(3001·3003·3004)를 알려 줬음.
      → 우리가 가진 첫차·막차 표로 지금 다니는 시간인지 한 번 더 확인함. 운행을 멈춘 번호도 여기서 거름"""
    import bus
    raw = str(name or "").strip()
    no = bus._norm_no(re.sub(r"[(（\[].*?[)）\]]", "", raw))
    if no in bus.DISCONTINUED or raw in bus.DISCONTINUED: return True
    sc = bus.SCHEDULE.get(no) or {}
    if sc.get("first") and sc.get("last"): return bool(bus.off_hours(no, now_min))
    if "심야" in raw or sc.get("kind") == "심야":
        n = bus._now_kst_min() if now_min is None else now_min
        return NIGHT_BUS_DAY[0] <= n % 1440 < NIGHT_BUS_DAY[1]
    return False


def parse_transit(js, walk_min_limit=None, skip_nos=(), not_now=None):
    """카카오 '대중교통 경로 조회' 응답 → 화면에 보여 줄 한 가지 길. 쓸 만한 길이 없으면 None
    고르는 법: 가장 빠른 길보다 10분 안으로 느린 길들 가운데 '요금 + 갈아타는 횟수 × 2,500원'이 가장 작은 길 → 빠른 길.
      (실제 사이트에서 공항 → 시내 구간에 5,000원짜리 시티투어 버스(1111번)가 먼저 나왔음. 비슷하게 빠른 일반 버스가 있으면 그쪽을 보여 줌)
    walk_min_limit(분)보다 오래 걸리는 길, skip_nos(운행을 멈춘 번호)·not_now(번호 → 지금 못 타면 True)에 걸리는 버스를 타는 길은 쓰지 않음"""
    if not isinstance(js, dict) or js.get("status") != "OK": return None
    skip = {str(x) for x in skip_nos}
    cands = []
    for r in js.get("routes") or []:
        try:
            pr = r.get("properties") or {}
            steps = []
            for st in r.get("steps") or []:
                sp = (st.get("properties") if isinstance(st, dict) else None) or {}
                typ = str(sp.get("type") or "").upper()
                mins = max(1, int(round(float(sp.get("time") or 0) / 60.0)))
                dist = int(float(sp.get("distance") or 0))
                if typ == "WALKING":
                    if dist >= 30: steps.append({"type": "walk", "m": dist, "min": mins})
                elif typ in ("BUS", "SUBWAY"):
                    names = [str(x.get("name") or "").strip() for x in (sp.get("stops") or []) if isinstance(x, dict)]
                    names = [x for x in names if x]
                    cars = [x for x in (sp.get("vehicles") or []) if isinstance(x, dict) and str(x.get("name") or "").strip()]
                    cars = [c for c in cars if str(c["name"]).strip() not in skip] if skip else cars
                    if not_now: cars = [c for c in cars if not not_now(str(c["name"]).strip())]
                    if not cars or len(names) < 2: raise ValueError("버스 번호나 정류장이 없음")
                    nos = list(dict.fromkeys(str(c["name"]).strip()[:20] for c in cars))      # 같은 번호가 여러 번 오면 한 번만 ('300 · 300 · 300'으로 보였음)
                    steps.append({"type": "bus", "no": nos[0], "also": nos[1:4],
                                  "kind": (str(cars[0].get("type") or "").strip()[:10] or None), "board": names[0][:60], "alight": names[-1][:60],
                                  "n_stops": len(names) - 1, "min": mins, "m": dist})
            rides = [x for x in steps if x["type"] == "bus"]
            total = int(round(float(pr.get("totalTime") or 0) / 60.0))
            if not rides or total <= 0: continue
            if walk_min_limit is not None and total >= walk_min_limit: continue
            fare = (pr.get("fare") or {}).get("value")
            # 카카오의 전체 시간에는 정류장까지 걷는 시간이 들어 있는데 걷는 구간은 따로 안 올 때가 많음 → 전체에서 버스 타는 시간을 빼서 '걷기 약 N분'으로 알려 줌
            #  (실제 사이트: 표선해수욕장 → 섭지코지가 '78분, 201번 24분'으로만 보였음. 카카오맵 화면은 '1시간 18분, 도보 54분')
            foot = max(0, total - sum(x["min"] for x in rides))
            cands.append({"src": "kakao", "min": total, "foot_min": foot, "transfers": max(0, len(rides) - 1), "dist_m": int(float(pr.get("totalDistance") or 0)),
                          "fare": int(fare) if isinstance(fare, (int, float)) and fare > 0 else None,
                          "walk_m": sum(x["m"] for x in steps if x["type"] == "walk"), "steps": steps})
        except (TypeError, ValueError, KeyError, AttributeError):      # 문서와 모양이 다른 응답은 버리고 다음 길을 봄
            continue
    if not cands: return None
    fastest = min(c["min"] for c in cands)
    pool = [c for c in cands if c["min"] <= fastest + TRANSIT_NEAR_BEST_MIN]
    # [2026-12-02] 갈아타기 한 번은 TRANSIT_XFER_WON 원만큼 비싼 것으로 쳐서 고름
    #  (실제 사이트: 공항 → 성산일출봉에 '810-1 → 212, 오름 정류장에서 갈아타기, 112분 1,150원'이 나왔음. 카카오맵 첫 줄은 한 번에 가는 111번 110분 3,000원)
    best = min(pool, key=lambda c: ((c["fare"] if c["fare"] else 10 ** 9) + c["transfers"] * TRANSIT_XFER_WON, c["min"]))
    # 걷는 시간의 60%보다 오래 걸리면 '오래 걸린다'고 알려 줌 (우리 계산의 버스와 같은 기준)
    if walk_min_limit is not None and best["min"] > walk_min_limit * 0.6:
        best["slow"] = True; best["walk_min"] = int(round(walk_min_limit))
    return best


# [2026-12-02] 하루 코스 아래의 광고 칸을 끔 (지도 '장소 찾기'의 광고 칸과 광고 안내 페이지는 그대로). 다시 켜려면 서버 설정에 TRIP_AD=1
TRIP_AD_ON = os.environ.get("TRIP_AD", "0").strip() == "1"

# [2026-11-30] 내가 갈 곳 직접 넣기
MY_MAX = 5                # 직접 넣는 곳은 5곳까지 (가장 덜 돌아가는 순서를 다 따져 보는데, 5곳이면 120가지)
MY_NAME_MAX = 40          # 한 곳 이름의 글자 수 한도
MY_TEXT_MAX = 400         # 받는 글 전체의 글자 수 한도
MY_SAME_M = 100.0         # 넣은 두 곳이 이 거리 안이면 같은 곳으로 봄
NEAR_R_M = 500            # '근처'의 범위 (걸어서 7~8분)
NEAR_WIDER_M = (1000, 2000, 3000)   # [2026-11-30] 그 안에 가게가 NEAR_FEW 곳도 안 되면 차례로 넓혀 다시 찾음 (3곳이 되면 멈춤)
NEAR_FEW = 3              #  (실제 사이트에서 보니 성산일출봉은 카카오 좌표가 봉우리 쪽이라 500m 안에 음식점 1곳·카페 0곳,
                          #   섭지코지는 곶 끝이라 1km 로 넓혀도 음식점 2곳·카페 2곳뿐이었음 → 3km 까지)
TRIP_POI_BUDGET_S = 5.0   # 하루 코스가 음식점·카페 거리를 찾을 때 기다리는 시간 (AI 도구는 3초 안에 답해야 해서 2초, 하루 코스는 조금 더 기다려 결과가 흔들리지 않게)
NEAR_SHOW = 4             # 근처 가게를 몇 곳까지 보여 줄지
KOREAN_FOOD = ("한식", "분식")   # 카카오 분류 '음식점 > 한식', '음식점 > 분식'(김밥·떡볶이). [2026-11-30] 분식도 넣음 — 외국인에게는 분식도 한국 음식
MY_FAR_M = 60000          # 내가 넣은 곳을 다 돌면 이보다 길 때 '하루에 다니기엔 멀 수 있어요'라고 알려 줌 (실제 사이트에서 5곳을 멀리 넣으니 177km 코스가 아무 말 없이 나왔음)
NEAR_BUDGET_S = 4.0       # 근처 가게 찾기를 기다리는 시간 한도. 넘으면 그 칸만 빼고 코스는 그대로 보여 줌
NEAR_DAILY_LIMIT = int(os.environ.get("TRIP_NEAR_DAILY_LIMIT", "20000"))   # 근처 가게 찾기로 하루에 카카오를 부르는 횟수 한도 (누가 마구 불러도 다른 기능이 멈추지 않게)
_near_quota = {"day": None, "count": 0}


def split_my(text):
    """'성산일출봉, 섭지코지' → (['성산일출봉', '섭지코지'], 넘친 것들). 쉼표·줄바꿈·、·；·→ 로 나누고, 같은 말은 한 번만, MY_MAX 곳까지"""
    out = []
    for part in re.split(r"[,\n\r|;，、；→]+", str(text or "")[:MY_TEXT_MAX]):
        nm = re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", part)).strip()[:MY_NAME_MAX].strip()
        if nm and nm not in out: out.append(nm)
    return out[:MY_MAX], out[MY_MAX:]


def is_korean_food(path):
    """카카오 분류 조각 목록(['음식점', '한식', '국수'])이 한국 음식(한식·분식)인지"""
    return len(path) > 1 and path[0] == "음식점" and path[1] in KOREAN_FOOD


def _kst_now():
    return datetime.now(timezone(timedelta(hours=9)))


def thin_path(path, tol_m=12.0):
    """[2026-12-07] 지도에 그릴 길 좌표를 줄임 (더글러스-포이커). 48km 찻길은 좌표가 수천 개라 응답이 무거워져서,
    선에서 tol_m 안으로 벗어나는 점은 빼도 지도에서는 똑같이 보임. path = [[위도, 경도], …]"""
    if len(path) < 3: return [list(p) for p in path]
    k = math.cos(math.radians(path[0][0]))
    xy = [((q[1]) * 111320.0 * k, q[0] * 110540.0) for q in path]
    keep = [False] * len(path); keep[0] = keep[-1] = True
    stack = [(0, len(path) - 1)]
    while stack:
        i, j = stack.pop()
        (x1, y1), (x2, y2) = xy[i], xy[j]
        dx, dy = x2 - x1, y2 - y1
        L2 = dx * dx + dy * dy
        far, idx = -1.0, -1
        for m in range(i + 1, j):
            px, py = xy[m]
            if L2 == 0: dd = math.hypot(px - x1, py - y1)
            else:
                u = max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / L2))
                dd = math.hypot(px - (x1 + u * dx), py - (y1 + u * dy))
            if dd > far: far, idx = dd, m
        if far > tol_m:
            keep[idx] = True
            stack.append((i, idx)); stack.append((idx, j))
    return [[round(p[0], 5), round(p[1], 5)] for p, f in zip(path, keep) if f]


def _car_quota_ok():
    if CAR_DAILY_LIMIT <= 0: return False
    today = _kst_now().strftime("%Y-%m-%d")
    with _car_lock:
        if _car_quota["day"] != today: _car_quota.update(day=today, count=0)
        if _car_quota["count"] >= CAR_DAILY_LIMIT: return False
        _car_quota["count"] += 1
        return True


def _near_quota_ok():
    if NEAR_DAILY_LIMIT <= 0: return False
    today = _kst_now().strftime("%Y-%m-%d")
    with _car_lock:
        if _near_quota["day"] != today: _near_quota.update(day=today, count=0)
        if _near_quota["count"] >= NEAR_DAILY_LIMIT: return False
        _near_quota["count"] += 1
        return True


def taxi_fare(road_m, hour):
    """제주 중형택시 대략 요금 (원). (아래쪽, 위쪽, 심야 여부)"""
    road_m = max(0.0, float(road_m))
    steps = math.ceil(max(0.0, road_m - TAXI_BASE_M) / TAXI_STEP_M)
    dist_fare = steps * TAXI_STEP_WON
    if road_m > TAXI_LONG_M:                                  # 20km 넘는 구간의 거리 요금만 20% 더
        far = math.ceil((road_m - TAXI_LONG_M) / TAXI_STEP_M) * TAXI_STEP_WON
        dist_fare += far * (TAXI_LONG_RATE - 1)
    fare = TAXI_BASE + dist_fare
    night = hour >= TAXI_NIGHT[0] or hour < TAXI_NIGHT[1]
    if night: fare *= TAXI_NIGHT[2]
    lo = int(round(fare / 100.0)) * 100
    hi = int(math.ceil(fare * TAXI_SLACK / 100.0)) * 100
    return lo, hi, night


def register(app, M):
    """main.py 맨 끝에서 부름. M = main 모듈 (이미 있는 함수들을 빌려 씀)"""
    from fastapi import Query, Request
    import tourism_data
    import bus

    hav = M.haversine_distance

    def crowd_of(lat, lng):
        """그 자리 동네의 관광객 수 순위 (최근 1년 월평균, 이동통신 자료). 자료가 없으면 None"""
        try:
            dong = tourism_data.region_of(lat, lng)
            r = (tourism_data.STATS.get("regions") or {}).get(dong) or {}
            rank = r.get("visitors_12m_rank") or r.get("visitors_rank_all")
            if not rank: return None
            total = len(tourism_data.STATS.get("regions") or {}) or 43
            level = "busy" if rank <= 10 else ("normal" if rank <= 25 else "quiet")
            return {"dong": dong, "rank": int(rank), "of": total, "level": level,
                    "avg": r.get("visitors_12m_avg") or r.get("visitors_2026_08")}
        except Exception:
            return None

    def car_leg(a, b):
        """카카오모빌리티 자동차 길찾기로 두 점 사이 길 거리(m)·시간(초)·길 모양. 못 받으면 None (받은 값은 저장하지 않음)
        [2026-12-07] 길 모양(path)도 함께 받음 — 하루 코스 지도에 곳과 곳을 직선으로 긋지 않고 실제 찻길을 그리려고.
         (같은 한 번의 호출이라 하루 한도는 그대로. summary=false 로 받으면 roads[].vertexes 에 좌표가 들어 있음)"""
        if not M.KAKAO_API_KEY or not _car_quota_ok(): return None
        try:
            rr = M._HTTP.get("https://apis-navi.kakaomobility.com/v1/directions", timeout=4,
                             headers={"Authorization": f"KakaoAK {M.KAKAO_API_KEY}"},
                             params={"origin": f"{a['lng']:.6f},{a['lat']:.6f}", "destination": f"{b['lng']:.6f},{b['lat']:.6f}",
                                     "summary": "false", "priority": "RECOMMEND"})
            if rr.status_code != 200: return None
            r0 = ((rr.json() or {}).get("routes") or [{}])[0]
            if r0.get("result_code") not in (0, None): return None
            s = r0.get("summary") or {}
            d, t = int(s.get("distance") or 0), int(s.get("duration") or 0)
            if d <= 0: return None
            path = []
            for sec in r0.get("sections") or []:
                for road in sec.get("roads") or []:
                    v = road.get("vertexes") or []
                    for k in range(0, len(v) - 1, 2):
                        pt = [round(float(v[k + 1]), 5), round(float(v[k]), 5)]      # [위도, 경도]
                        if not path or path[-1] != pt: path.append(pt)
            return d, t, (thin_path(path) if len(path) >= 2 else None)
        except Exception:
            return None

    def transit_leg(a, b):
        """카카오 '대중교통 경로 조회'로 두 점 사이 버스 길을 받음 → (응답, 카카오맵에서 보는 주소). 못 받으면 (None, None).
        좌표만 보내고(이름은 보내지 않음), 받은 값은 저장하지 않음"""
        if not TRANSIT_ON or not M.KAKAO_API_KEY or not _transit_quota_ok(): return None, None
        try:
            rr = M._HTTP.get("https://dapi.kakao.com/v2/routing/publictraffic", timeout=4,
                             headers={"Authorization": f"KakaoAK {M.KAKAO_API_KEY}"},
                             params={"start_x": f"{a['lng']:.6f}", "start_y": f"{a['lat']:.6f}", "end_x": f"{b['lng']:.6f}", "end_y": f"{b['lat']:.6f}"})
            if rr.status_code != 200:
                _transit_quota["last_error"] = f"HTTP {rr.status_code}"
                return None, None
            js = rr.json() or {}
            _transit_quota["last_error"] = None if js.get("status") == "OK" else str(js.get("status"))[:40]
            url = str(((js.get("properties") or {}).get("landingURL")) or "")
            return js, (url if url.startswith("https://") else None)
        except Exception as ex:
            _transit_quota["last_error"] = type(ex).__name__
            return None, None

    AUD = tourism_data.audience()
    for _s in AUD["sights"].values():
        if _s.get("zh"): KO2ZH_MORE[_s["name"]] = _s["zh"]
    ALL_SIGHTS = list(M.ATTRACTION_SPOTS) + [x for x in AUD["extra_spots"] if not any(x[0] == a[0] for a in M.ATTRACTION_SPOTS)]

    def who_of(c, ko, prefer, max_m=6000):
        """후보 한 곳에 '누가 많이 가는 곳인가'를 붙임. adm=입장객 통계, fdong=동네의 외국인 방문 순위, popular·dong_pop=먼저 추천할지"""
        top_s = (AUD["sights_meta"].get("top_n") or 10); top_d = (AUD["dongs_meta"].get("top_n") or 10)
        st = AUD["sights"].get(c["name"]) if c["kind"] == "sight" else None
        if st:
            tot = st["domestic"] + st["foreign"]
            c["adm"] = {"year": AUD["sights_meta"].get("year"), "total": tot, "domestic": st["domestic"], "foreign": st["foreign"],
                        "foreign_pct": round(st["foreign"] / tot * 100, 1) if tot else 0, "rank_domestic": st["rank_domestic"],
                        "rank_foreign": st["rank_foreign"], "of": AUD["sights_meta"].get("ranked")}
            if (st["rank_domestic"] if ko else st["rank_foreign"]) <= top_s:
                c["popular_with"] = "domestic" if ko else "foreign"
        dn = (c.get("crowd") or {}).get("dong") or tourism_data.region_of(c["lat"], c["lng"])
        ds = AUD["dongs"].get(dn)
        if ds:
            c["fdong"] = {"dong": dn, "rank": ds["rank_foreign"], "of": AUD["dongs_meta"].get("n"), "top": ds["rank_foreign"] <= top_d,
                          "china_card_rank": AUD["china_dong_rank"].get(dn)}
            c["dong_pop"] = bool(prefer and (ds["rank_domestic"] if ko else ds["rank_foreign"]) <= top_d)
        c["popular"] = bool(prefer and c.get("popular_with") and c.get("d0", 0) <= max_m)

    def en_kinds(kinds):
        out = []
        for k in kinds or []:
            nm, _, cnt = str(k).partition("(")
            out.append((KIND_EN.get(nm.strip(), nm.strip()), cnt))
        return _merge_kinds(out, sep=" ")

    def walk_path(a, b):
        """[2026-12-07] 걷는 구간의 실제 길 모양 (자체 길찾기 엔진의 가장 짧은 길). 못 만들면 None → 화면은 직선으로 그림"""
        try:
            eng = M.road_engine.ENGINE
            if not eng.ready: return None
            r = eng.route(a["lat"], a["lng"], b["lat"], b["lng"], beta=0.0, snap_max=M.ENGINE_SNAP_OK_M)
            return thin_path(r["coords"], 5.0) if r and len(r.get("coords") or []) >= 2 else None
        except Exception:
            return None

    def night_return(a, home):
        """[2026-11-27] 마지막 곳에서 숙소까지 걸어서 돌아가는 길: 자체 길찾기 엔진으로 가장 짧은 길과 밝은 길을 재서 견줌.
        밖의 서비스를 부르지 않고 우리 계산만 씀 (몇 ms). 길을 못 만들면 None → 화면은 지도 링크만 보여 줌"""
        try:
            eng = M.road_engine.ENGINE
            if not eng.ready: return None
            xy = (a["lat"], a["lng"], home["lat"], home["lng"])
            sh = eng.route(*xy, beta=0.0, snap_max=M.ENGINE_SNAP_OK_M)
            if not sh: return None
            def dark(r):
                secs = M.find_dark_sections(r["coords"], r["distance_m"]) or []
                return len(secs), int(sum(max(0, s["end_m"] - s["start_m"]) for s in secs))
            # 지도 화면의 밝은 길과 같은 한도: 가장 짧은 길보다 25%(또는 1km) 넘게 돌아가는 길은 추천하지 않음
            #  (한도가 없을 때 서귀포 시내에서 17분 길 대신 32분 길을 권했음)
            limit = min(sh["distance_m"] * 1.25, sh["distance_m"] + 1000.0)
            best, (sn, sm) = sh, dark(sh)
            bn, bm = sn, sm
            for beta in NIGHT_RETURN_BETAS:
                r = eng.route(*xy, beta=beta, snap_max=M.ENGINE_SNAP_OK_M)
                if not r or r["distance_m"] > limit: continue
                n_, m_ = dark(r)
                if (m_, n_, r["distance_m"]) < (bm, bn, best["distance_m"]): best, bn, bm = r, n_, m_
            out = {"min": max(1, int(round(best["distance_m"] / 67.0))), "dist_m": int(best["distance_m"]), "dark_n": bn, "dark_m": bm,
                   "path": thin_path(best["coords"], 5.0), "short_path": thin_path(sh["coords"], 5.0),
                   "short_min": max(1, int(round(sh["distance_m"] / 67.0))), "short_dist_m": int(sh["distance_m"]), "short_dark_n": sn, "short_dark_m": sm}
            # [2026-11-28] 공항·항구·경기장·광장 옆의 어두운 구간이면 시설 이름을 붙임 (시설이 따로 단 조명은 자료에 없어 실제로는 더 밝을 수 있음.
            #  공항에서 출발한 코스의 돌아오는 길 708m가 모두 '어두움'으로 나왔음)
            if bm:
                for s in (M.find_dark_sections(best["coords"], best["distance_m"]) or []):
                    hit = M._facility_near(s.get("coords"))
                    if hit: out["facility"] = hit[0]; break
            return out
        except Exception as ex:
            print(f"⚠️ [하루 동선] 돌아가는 밝은 길 계산 실패 (그냥 넘어감): {type(ex).__name__}: {ex}")
            return None

    def _merge_kinds(pairs, sep=""):
        """[2026-11-28] 번역하면 같은 말이 되는 종류('카페'·'커피전문점' → 둘 다 咖啡)가 '咖啡(7)、咖啡(2)'로 두 번 나왔음 → 하나로 합쳐 수를 더함"""
        tot, order = {}, []
        for nm, cnt in pairs:
            if nm not in tot: order.append(nm); tot[nm] = None
            try: n = int(str(cnt).rstrip(")"))
            except ValueError: n = None
            if n is not None: tot[nm] = (tot[nm] or 0) + n
        return [nm + (f"{sep}({tot[nm]})" if tot[nm] is not None else "") for nm in order]

    def zh_kinds(kinds):
        out = []
        for k in kinds or []:
            nm, _, cnt = str(k).partition("(")
            out.append((KIND_ZH.get(nm.strip(), nm.strip()), cnt))
        return _merge_kinds(out)

    def pick(pool, used, quiet, n=1):
        """후보 중에서 가까운 순(조용한 곳 우선이면 붐비는 동네를 뒤로)으로, 이미 고른 곳과 250m 넘게 떨어진 것 n개"""
        def score(c):
            f = 1.0
            if quiet and c.get("crowd"):
                f = {"busy": 1.6, "normal": 1.2}.get(c["crowd"]["level"], 1.0)
            if c.get("popular"): f *= POP_SIGHT_FACTOR          # [2026-11-27] 그 관광객이 많이 가는 관광지 먼저
            elif c.get("dong_pop"): f *= POP_DONG_FACTOR        #              그 관광객이 많이 가는 동네 조금 먼저
            return c["d0"] * f
        out = []
        if n <= 0: return out
        for c in sorted(pool, key=score):
            if any(hav(c["lat"], c["lng"], u["lat"], u["lng"]) < 250 for u in used + out): continue
            out.append(c)
            if len(out) >= n: break
        return out

    def best_order(home, stops):
        """숙소 → 들를 곳들 → 숙소로 돌아오는 가장 짧은 순서 (직선 거리). 식사가 연달아 나오지 않게, 첫 곳은 되도록 식사가 아니게"""
        if len(stops) <= 1: return list(stops)
        def length(seq):
            pts = [home] + list(seq) + [home]
            return sum(hav(pts[i]["lat"], pts[i]["lng"], pts[i + 1]["lat"], pts[i + 1]["lng"]) for i in range(len(pts) - 1))
        def meals_adjacent(seq):
            return any(seq[i]["meal"] and seq[i + 1]["meal"] for i in range(len(seq) - 1))
        perms = list(permutations(stops))
        ok = [p for p in perms if not meals_adjacent(p)] or perms
        shortest = min(length(p) for p in ok)
        near = [p for p in ok if length(p) <= shortest * 1.05 + 50]      # 거의 같은 길이면 구경부터 시작하는 순서
        near.sort(key=lambda p: (p[0]["meal"], p[0]["kind"] == "cafe", length(p)))
        return list(near[0])

    @app.get("/api/trip")
    def trip(request: Request, start: str = Query(""), start_xy: str = Query(None), want: str = Query("sight,food,cafe"),
             pace: str = Query("half"), quiet: int = Query(0), lang: str = Query("zh"), prefer: int = Query(1),
             my: str = Query(None), keep: int = Query(0), kfood: int = Query(0)):
        """숙소(출발지) 근처 하루·반나절 동선. 화면(/zh 중국어, /trip 한국어)이 풀어서 보여 줌.
        [2026-11-27] lang=ko 이면 가게 종류·출발지 이름을 한국어로, 지도 링크도 한국어 지도로 줌 (고르는 방법은 두 언어가 같음)"""
        ko = (str(lang or "").strip().lower() == "ko")
        en = (str(lang or "").strip().lower() == "en")
        prefer_on = bool(prefer) and not bool(quiet)             # '붐비는 곳 피하기'와 '많이 가는 곳 먼저'는 서로 반대라 함께 쓰지 않음
        M._new_kcache()
        M._req_state.rules = {}
        try:
            wants = {w.strip() for w in str(want or "").split(",") if w.strip()} & {"sight", "sea", "food", "cafe", "halal", "shop"}
            my_names, my_over = split_my(my)                     # [2026-11-30] 내가 갈 곳을 직접 넣었으면 그곳들로 코스를 짬
            korean = bool(kfood)
            korean_miss = []                                     # 한식당이 모인 거리를 못 찾아 종류 구분 없이 추천했으면 여기에 표시가 들어감
            if not wants and not my_names:
                return {"success": False, "code": "no_want"}
            sxy = M._parse_xy(start_xy) if start_xy else None
            if sxy:
                home = {"name": (start or "").strip() or ("출발지" if ko else ("Start" if en else "出发地")), "lat": sxy[0], "lng": sxy[1]}
            else:
                if not str(start or "").strip():
                    return {"success": False, "code": "no_start"}
                # [2026-11-26] 지도 화면과 같은 방법으로 찾음: 동네 이름(老衡洞=노형동)은 가게가 아니라 동네 가운데로
                #  (예전엔 '검색 첫 결과'를 써서 老衡洞 이 '신비의도로'로 잡혔음)
                c = M.search_kakao_place(start) or (M.search_place_candidates(start, limit=1) or [None])[0]
                if not c:
                    return {"success": False, "code": "start_not_found"}
                if c.get("out_of_jeju"):
                    return {"success": False, "code": "out_of_jeju"}
                home = {"name": c["name"], "lat": c["lat"], "lng": c["lng"], "address": c.get("address")}
            if not M.is_in_jeju(home["lat"], home["lng"]):
                return {"success": False, "code": "out_of_jeju"}
            lat, lng = home["lat"], home["lng"]
            day = (pace == "day")
            R_sight = 8000 if day else 4500

            def finish(order, missing, extra):
                """[2026-11-30] 고른 곳들(order)을 이어 구간별 가는 방법·차비·돌아오는 밝은 길을 붙이고 응답을 만듦.
                우리가 골라 준 코스와 내가 직접 넣은 코스가 이 부분을 함께 씀 (예전에는 아래쪽에 한 덩어리로 있었음)"""
                # [2026-11-28 바꿈] 제휴 가게는 코스에 넣지 않음. 광고는 그냥 광고일 뿐이고, 추천 코스는 광고와 상관없이 고름.
                #  (전에는 숙소에서 3km 안에 제휴 가게가 있으면 식사 한 자리를 그 가게로 채웠음 → 동문시장에서 출발해도 버스로 2.6km 가서 먹으라고 나왔고,
                #   반나절 코스는 식사가 한 번이라 추천 음식점 거리가 아예 빠졌음. 실제 사이트에서 코스 33개 중 5개가 그랬음)
                #  → 가장 가까운 제휴 가게 한 곳을 응답의 'ad' 에 따로 담고, 화면은 코스 아래에 '광고' 딱지를 붙여 따로 보여 줌
                ad = None
                for p in (M._load_partners() if TRIP_AD_ON else []):
                    d = hav(lat, lng, float(p["lat"]), float(p["lng"]))
                    if d > 3000: continue
                    kinds = p.get("kinds") or []
                    k = "cafe" if "카페" in kinds else ("food" if "음식점" in kinds else None)
                    if not k or (ad and ad["dist_m"] <= d): continue
                    sfx = "" if ko else ("_en" if en else "_zh")
                    ad = {"pid": p.get("id"), "kind": k, "name": p["name"], "lat": float(p["lat"]), "lng": float(p["lng"]), "dist_m": int(d),
                          "address": p.get("address") or None, "intro": p.get("intro" + sfx) or None, "offer": p.get("offer" + sfx) or None,
                          "phone": p.get("phone") or None, "url": p.get("url") or None, "menu_zh": bool(p.get("menu_zh")), "halal": bool(p.get("halal"))}
                # ── 구간마다 가는 방법 ──
                now = _kst_now()
                hour = now.hour
                night = hour >= 18 or hour < 5
                pts = [home] + order + [home]
                pairs = [(pts[i], pts[i + 1]) for i in range(len(pts) - 1)]
                straight = [hav(a["lat"], a["lng"], b["lat"], b["lng"]) for a, b in pairs]
                ride_idx = [i for i, d in enumerate(straight) if d > WALK_LEG_M]
                # 차로 가는 거리(택시 요금용)와 버스 길(카카오 대중교통)을 한꺼번에 받음
                both = M._parallel([(lambda i=i: car_leg(*pairs[i])) for i in ride_idx] + [(lambda i=i: transit_leg(*pairs[i])) for i in ride_idx]) if ride_idx else []
                car_by = dict(zip(ride_idx, both[:len(ride_idx)]))
                transit_by = dict(zip(ride_idx, both[len(ride_idx):]))
                base = (M.PUBLIC_BASE_URL or "")
                from urllib.parse import urlencode
                lang_q = {} if (ko or en) else {"lang": "zh"}
                legs = []
                for i, (a, b) in enumerate(pairs):
                    d0 = straight[i]
                    xy = {"start": a["name"], "start_xy": f"{a['lat']:.6f},{a['lng']:.6f}", "end": b["name"], "end_xy": f"{b['lat']:.6f},{b['lng']:.6f}"}
                    if d0 <= WALK_LEG_M:
                        road = int(d0 * 1.25)
                        last = (i == len(pairs) - 1)
                        wl = {"mode": "walk", "dist_m": road, "min": max(1, int(round(road / 67.0))),
                              "map_url": f"{base}/map?" + urlencode({**lang_q, **xy, "purpose": ("밝은 길" if (night or last) else "빠른 길")})}
                        if last and len(pairs) > 1:                           # 숙소로 돌아가는 마지막 구간: 밝은 길을 미리 재서 보여 줌
                            nr = night_return(a, b)
                            if nr:
                                wl["path"] = nr.pop("path", None)                     # [2026-12-07] 지도에는 추천하는 밝은 길을 그림
                                nr.pop("short_path", None)
                                wl["night_return"] = nr
                                wl["dist_m"], wl["min"] = nr["short_dist_m"], nr["short_min"]      # 이 구간의 거리·시간도 어림값(직선×1.25) 대신 실제 길로
                        if not wl.get("path"):
                            wl["path"] = walk_path(a, b)                          # [2026-12-07] 걷는 구간도 실제 길 모양으로 (자체 길찾기 엔진, 밖의 서비스 안 부름)
                        if not wl.get("path"): wl.pop("path", None)
                        legs.append(wl)
                        continue
                    got_car = car_by.get(i)
                    road, sec, car_path = (got_car if got_car else (int(d0 * ROAD_FACTOR), None, None))
                    lo, hi, tnight = taxi_fare(road, hour)
                    leg = {"mode": "ride", "dist_m": int(road), "road_exact": bool(got_car),
                           "taxi": {"low": lo, "high": hi, "night": tnight, "min": (max(1, int(round(sec / 60.0))) if sec else None)},
                           "map_url": f"{base}/map?" + urlencode({**lang_q, "mode": "bus", **xy})}
                    if car_path: leg["path"] = car_path                          # [2026-12-07] 지도에 그릴 실제 찻길 (못 받으면 화면이 예전처럼 점선 직선)
                    try:
                        opts = bus.plan(a["lat"], a["lng"], b["lat"], b["lng"], max_options=1) if bus.BUS.get("ready") else []
                    except Exception:
                        opts = []
                    # [2026-11-26] 걸어가는 것보다 느리거나 지금 다니지 않는 버스는 보여 주지 않음 (5km 구간에 '버스 80~94분'이 나왔음)
                    # [2026-12-02] 카카오 대중교통 길을 받았으면 그것을 보여 주고(여러 번 갈아타는 길 포함), 못 받았을 때만 아래 우리 계산을 씀
                    t_js, t_url = transit_by.get(i) or (None, None)
                    tr = parse_transit(t_js, walk_min_limit=road / 67.0, skip_nos=bus.DISCONTINUED, not_now=bus_not_now)
                    if tr:
                        if t_url: tr["url"] = t_url
                        leg["transit"] = tr
                        legs.append(leg)
                        continue
                    had_direct = bool(opts)
                    if opts and (opts[0].get("off_hours") or opts[0]["cost"] >= road / 67.0):
                        opts = []
                    # [2026-12-02] 한 번에 가는 버스가 없으면 한 번 갈아타는 방법을 찾아 보여 줌 (산양큰엉곶 → 중문색달해수욕장처럼
                    #  갈아타면 갈 수 있는데 '버스 없음'으로만 나왔음). 지금 안 다니는 버스가 끼었거나 걷는 것보다 느리면 보여 주지 않음
                    if not had_direct:
                        try:
                            xf = bus.plan_transfer(a["lat"], a["lng"], b["lat"], b["lng"], max_options=1) if bus.BUS.get("ready") else []
                        except Exception:
                            xf = []
                        if xf and not any(l.get("off_hours") for l in xf[0]["legs"]) and xf[0]["cost"] < road / 67.0:
                            def _x(l):
                                bn, an = bus.stop_names(l["board"].get("id")), bus.stop_names(l["alight"].get("id"))
                                return {"no": l["route"]["no"], "kind": l.get("kind"), "ride_min": int(l["ride_min"]), "wait_min": l.get("wait_min"),
                                        "board": l["board"]["name"], "board_zh": bn.get("zh"), "board_en": bn.get("en"),
                                        "alight": l["alight"]["name"], "alight_zh": an.get("zh"), "alight_en": an.get("en")}
                            leg["bus2"] = {"min": int(round(xf[0]["cost"])), "xfer_walk_m": int(xf[0].get("xfer_walk_m") or 0),
                                           "walk_m": int(xf[0]["legs"][0].get("walk1_m", 0) + xf[0]["legs"][1].get("walk2_m", 0)),
                                           "legs": [_x(l) for l in xf[0]["legs"]]}
                    if opts:
                        o = opts[0]
                        fare = BUS_FARE.get(o.get("kind"))
                        bn, an = bus.stop_names(o["board"].get("id")), bus.stop_names(o["alight"].get("id"))
                        leg["bus"] = {"no": o["route"]["no"], "kind": o.get("kind"), "min": int(round(o["cost"])),
                                      "board": o["board"]["name"], "board_zh": bn.get("zh"), "alight": o["alight"]["name"], "alight_zh": an.get("zh"),
                                      "board_en": bn.get("en"), "alight_en": an.get("en"),
                                      "walk_m": int(o.get("walk1_m", 0) + o.get("walk2_m", 0)), "wait_min": o.get("wait_min"),
                                      "fare": (list(fare) if fare else None)}
                        # [2026-11-27] 걷는 시간의 60%보다 오래 걸리는 버스는 숨기지 않고 '느리다'고 알려 줌 (4.8km 구간에 '버스 66분'이 나왔음: 차로 11분, 걸어서 72분.
                        #  차가 없는 외국인은 그래도 버스를 탈 수 있으니 번호·정류장은 그대로 보여 주고, 걸어서 걸리는 시간을 옆에 적음)
                        if o["cost"] > road / 67.0 * 0.6:
                            leg["bus"]["slow"] = True; leg["bus"]["walk_min"] = int(round(road / 67.0))
                    legs.append(leg)

                if ad and ad.get("pid"): M._ad_count(ad["pid"], "shown")      # 광고가 화면에 나갔으면 '보임' 1번 (가게 번호만 셈)
                fields = ("kind", "name", "asked", "near", "korean", "name_zh", "name_en", "shop_type", "lat", "lng", "partner", "pid", "address", "intro_zh", "offer_zh", "intro", "offer", "intro_en", "offer_en", "phone", "url", "menu_zh", "halal",
                        "count", "kinds", "examples", "landmark", "category", "night_view", "crowd", "meal", "adm", "fdong", "popular", "popular_with")
                stops = [{k: c[k] for k in fields if c.get(k) not in (None, "", [])} for c in order]
                total_m = sum(l["dist_m"] for l in legs)
                return {"success": True, "start": home, "pace": ("day" if day else "half"), "wants": sorted(wants), "quiet": bool(quiet),
                        "ad": ({k: v for k, v in ad.items() if v not in (None, "", False)} if ad else None),
                        "prefer": prefer_on, "audience": ("domestic" if ko else "foreign"), "lang": ("ko" if ko else ("en" if en else "zh")),
                        "prefer_hit": bool(prefer_on and any(c.get("popular") for c in order)),      # 실제로 '많이 가는 곳'이 코스에 들어갔는지 (안내 문구를 보여 줄지)
                        "aud_basis": {"sight_year": AUD["sights_meta"].get("year"), "sight_top": AUD["sights_meta"].get("top_n"), "sights": AUD["sights_meta"].get("ranked"),
                                      "dong_top": AUD["dongs_meta"].get("top_n"), "dongs": AUD["dongs_meta"].get("n"),
                                      "months": [(AUD["dongs_meta"].get("months") or [None])[0], (AUD["dongs_meta"].get("months") or [None])[-1]],
                                      "china_share_pct": AUD["dongs_meta"].get("china_share_pct"),
                                      "rentcar_pct": (AUD["survey_2025"].get("domestic_transport_pct") or {}).get("렌터카"),
                                      "f_taxi_pct": (AUD["survey_2025"].get("foreign_transport_pct") or {}).get("택시"),
                                      "f_bus_pct": (AUD["survey_2025"].get("foreign_transport_pct") or {}).get("버스"),
                                      "f_shop_street_pct": (AUD["survey_2025"].get("foreign_shopping_place_pct") or {}).get("시내 상점가"),
                                      "f_shop_dutyfree_pct": (AUD["survey_2025"].get("foreign_shopping_place_pct") or {}).get("면세점")},
                        "night": night, "time": now.strftime("%H:%M"), "stops": stops, "legs": legs, "total_m": int(total_m),
                        "missing": sorted(set(missing)),
                        "far": bool(extra.get("mode") == "my" and total_m >= MY_FAR_M),
                        "transit_info": {"on": TRANSIT_ON, "used": sum(1 for l in legs if l.get("transit")), "error": _transit_quota["last_error"]},
                        "fare_basis": {"bus_asof": BUS_FARE_ASOF, "taxi_asof": TAXI_ASOF, "taxi_base": TAXI_BASE, "taxi_base_m": TAXI_BASE_M,
                                       "taxi_step_m": TAXI_STEP_M, "taxi_step_won": TAXI_STEP_WON},
                        **extra}


            def near_shops(p_lat, p_lng, kind, p_name=""):
                """[2026-11-30] 내가 넣은 곳 근처(NEAR_R_M)의 음식점·카페를 '가까운 순서'로. 별점으로 고르지 않고, 제휴 가게를 앞에 두지 않음.
                카카오 카테고리 검색(거리순)을 이 요청에서만 쓰고 저장하지 않음. 못 받으면 None (화면은 그 칸을 보여 주지 않음)
                total = 반경 안 전체 수(카카오가 알려 준 값), checked = 실제로 살펴본 가까운 곳 수, more = 살펴보지 못한 곳이 더 있음"""
                if not M.KAKAO_API_KEY: return None
                only_korean = korean and kind == "food"
                def fetch(radius):
                    """반경 안의 가게를 거리순으로 → (가게들, 카카오가 알려 준 전체 수, 더 못 본 곳이 있는지). 못 받으면 None"""
                    docs, total, is_end = [], None, True
                    try:
                        for page in ((1, 2, 3) if only_korean else (1, 2)):
                            if not _near_quota_ok():
                                if page == 1: return None
                                is_end = False; break
                            rr = M._HTTP.get("https://dapi.kakao.com/v2/local/search/category.json", timeout=3,
                                             headers={"Authorization": f"KakaoAK {M.KAKAO_API_KEY}"},
                                             params={"category_group_code": ("CE7" if kind == "cafe" else "FD6"), "x": f"{p_lng:.6f}", "y": f"{p_lat:.6f}",
                                                     "radius": radius, "sort": "distance", "size": 15, "page": page})
                            if rr.status_code != 200:
                                if page == 1: return None
                                is_end = False; break
                            js = rr.json() or {}
                            meta = js.get("meta") or {}
                            if total is None and isinstance(meta.get("total_count"), int): total = meta["total_count"]
                            docs += js.get("documents") or []
                            is_end = bool(meta.get("is_end", True))
                            if is_end: break
                    except Exception as ex:
                        print(f"⚠️ [하루 동선] 근처 가게 찾기 실패 (그냥 넘어감): {type(ex).__name__}: {ex}")
                        if not docs: return None
                        is_end = False
                    seen, got = set(), []
                    for doc in docs:
                        try:
                            s_lat, s_lng = float(doc["y"]), float(doc["x"])
                        except (KeyError, TypeError, ValueError):
                            continue
                        nm = str(doc.get("place_name") or "").strip()
                        if not nm or doc.get("id") in seen or M._closed_name(nm): continue      # 이름 없는 곳·같은 곳·'(휴업중)' 표시가 붙은 곳은 뺌
                        seen.add(doc.get("id"))
                        d = hav(p_lat, p_lng, s_lat, s_lng)
                        if d > radius + 50: continue
                        path = [x.strip() for x in str(doc.get("category_name") or "").split(">") if x.strip()]
                        got.append({"name": nm, "path": path, "lat": s_lat, "lng": s_lng, "dist_m": int(d), "url": M._place_link(doc)})
                    got.sort(key=lambda x: x["dist_m"])
                    return got, int(total or 0), not is_end
                def usable(got):
                    return [x for x in got if is_korean_food(x["path"])] if only_korean else got
                radius = NEAR_R_M
                res = fetch(radius)
                if res is None: return None
                for wider in NEAR_WIDER_M:                         # 너무 적으면 차례로 넓혀서 다시. 더 많이 찾았을 때만 넓힌 쪽을 씀 (못 받으면 앞의 결과 그대로)
                    if len(usable(res[0])) >= NEAR_FEW: break
                    wide = fetch(wider)
                    if wide is not None and len(usable(wide[0])) > len(usable(res[0])): radius, res = wider, wide
                shops, total, cut = res
                checked = len(shops)
                shops = usable(shops)
                def label(path):
                    """가게 종류 한 낱말: 우리가 번역해 둔 낱말 중 가장 자세한 것 (맨 끝 조각은 '스타벅스' 같은 상표일 때가 있음)"""
                    k = next((x for x in reversed(path[1:]) if x in KIND_ZH), path[1] if len(path) > 1 else None)
                    if not k: return None
                    return k if ko else (KIND_EN.get(k, k) if en else KIND_ZH.get(k, k))
                total = max(total, checked)
                def walk_url(x):
                    """[2026-11-30] 그곳에서 이 가게까지 우리 지도의 밝은 길로 가는 주소 (누르기 전에는 길을 계산하지 않음)"""
                    from urllib.parse import urlencode
                    return (M.PUBLIC_BASE_URL or "") + "/map?" + urlencode({**({} if (ko or en) else {"lang": "zh"}), "start": p_name, "start_xy": f"{p_lat:.6f},{p_lng:.6f}",
                                                                          "end": x["name"], "end_xy": f"{x['lat']:.6f},{x['lng']:.6f}", "purpose": "밝은 길"})
                out = {"radius_m": radius, "total": total, "checked": checked, "more": bool(cut or total > checked),
                       "items": [{"name": x["name"], "kind": label(x["path"]), "dist_m": x["dist_m"], "lat": round(x["lat"], 6), "lng": round(x["lng"], 6),
                                  "url": x["url"], "walk_url": walk_url(x)} for x in shops[:NEAR_SHOW]]}
                if only_korean: out.update(korean=True, korean_n=len(shops))
                return out

            # ── [2026-11-30] 내가 갈 곳을 직접 넣었을 때: 그곳들로 코스를 짜고, 곳마다 근처 음식점·카페를 붙임 ──
            if my_names:
                def find_place(q):
                    try:
                        return M.search_kakao_place(q) or (M.search_place_candidates(q, limit=1) or [None])[0]
                    except Exception as ex:
                        print(f"⚠️ [하루 동선] 넣은 곳 찾기 실패 (그냥 넘어감): {type(ex).__name__}: {ex}")
                        return None
                found = M._parallel([(lambda q=q: find_place(q)) for q in my_names])
                home_isl = M._island_of(lat, lng)[0]
                mine, skipped = [], []
                for q, c in zip(my_names, found or []):
                    if not c: skipped.append({"name": q, "why": "not_found"}); continue
                    try:
                        c_lat, c_lng = float(c["lat"]), float(c["lng"])
                    except (KeyError, TypeError, ValueError):
                        skipped.append({"name": q, "why": "not_found"}); continue
                    if c.get("out_of_jeju") or not M.is_in_jeju(c_lat, c_lng): skipped.append({"name": q, "why": "out_of_jeju"}); continue
                    if M._island_of(c_lat, c_lng)[0] != home_isl: skipped.append({"name": q, "why": "island"}); continue      # 배를 타야 하는 곳
                    d = hav(lat, lng, c_lat, c_lng)
                    if d < HOME_SKIP_M: skipped.append({"name": q, "why": "at_start"}); continue                              # 출발지 바로 그 자리
                    if any(hav(c_lat, c_lng, m["lat"], m["lng"]) < MY_SAME_M for m in mine): skipped.append({"name": q, "why": "same"}); continue
                    nm = str(c.get("name") or q)
                    mine.append({"kind": "my", "name": nm, "asked": (q if q != nm else None), "lat": c_lat, "lng": c_lng, "d0": d,
                                 "address": c.get("address"), "meal": False, "crowd": crowd_of(c_lat, c_lng),
                                 "name_zh": KO2ZH.get(nm) or KO2ZH_MORE.get(nm), "name_en": KO2EN.get(nm)})
                skipped += [{"name": q, "why": "too_many"} for q in my_over]
                if not mine:
                    return {"success": False, "code": "my_not_found", "start": home, "my_skipped": skipped}
                order = list(mine) if keep else best_order(home, mine)
                near_kinds = [k for k in ("food", "cafe") if k in wants] or ["food", "cafe"]
                jobs = [(m, k) for m in order for k in near_kinds]
                # 시간 한도(NEAR_BUDGET_S) 안에 온 것만 씀. _parallel 은 일이 하나뿐이면 한도를 보지 않아서, 빈 일을 하나 더해 한도가 걸리게 함
                for (m, k), r in zip(jobs, M._parallel([(lambda m=m, k=k: near_shops(m["lat"], m["lng"], k, m["name"])) for m, k in jobs] + [lambda: None],
                                                    deadline=NEAR_BUDGET_S, fail=None) or []):
                    if r: m.setdefault("near", {})[k] = r
                return finish(order, [], {"mode": "my", "my_skipped": skipped, "keep": bool(keep), "kfood": korean, "near_kinds": near_kinds,
                                          "reordered": [m["name"] for m in order] != [m["name"] for m in mine]})


            # ── 후보 모으기 (한꺼번에) ──
            def sights():
                return [{"kind": "sight", "name": nm, "lat": la, "lng": ln, "d0": d}
                        for d, nm, la, ln, region in M._attr_near(lat, lng, R_sight, spots=ALL_SIGHTS)]
            def seas():
                return [{"kind": "sea", "name": nm, "lat": la, "lng": ln, "d0": d, "night_view": bool(view)}
                        for d, nm, la, ln, region, view, sea in M._coast_near(lat, lng, R_sight * 1.5) if sea]
            def streets(code, kind):
                # [2026-11-30] '한식만': 카카오 분류가 '음식점 > 한식'인 가게만 세어 모인 곳을 찾음. 그런 거리가 없으면 종류 구분 없이 찾고 그렇다고 알려 줌
                only = (lambda p: is_korean_food([x.strip() for x in str(p.get("kind") or "").split("›") if x.strip()])) if (korean and kind == "food") else None
                got, total = M._food_streets(lat, lng, 1200, code=code, only=only, budget=TRIP_POI_BUDGET_S)
                if only and not got:
                    korean_miss.append(1); only = None
                    got, total = M._food_streets(lat, lng, 1200, code=code, budget=TRIP_POI_BUDGET_S)
                return [{"kind": kind, "name": s["name"], "lat": s["lat"], "lng": s["lng"], "d0": hav(lat, lng, s["lat"], s["lng"]), "korean": (True if only else None),
                         "count": s.get("count_200m"), "kinds": (list(s.get("kinds") or []) if ko else (en_kinds(s.get("kinds")) if en else zh_kinds(s.get("kinds")))), "examples": s.get("examples") or [],
                         "landmark": s.get("landmark")} for s in got]
            def halals():
                out = []
                for p in M._kakao_keyword_wide("할랄", lat, lng, radius_m=10000):
                    if "음식점" not in (p.get("full_category") or ""): continue
                    out.append({"kind": "halal", "name": p["name"], "lat": p["lat"], "lng": p["lng"], "d0": hav(lat, lng, p["lat"], p["lng"]),
                                "address": p.get("address"), "url": p.get("url"), "category": p.get("category")})
                return out
            def shops():
                todo = [s for s in SHOP_SPOTS if s[1]]
                found = M._parallel([(lambda q=s[1]: M._spot_xy(q)) for s in todo])
                got = list(zip(todo, found or []))
                for s in SHOP_SPOTS:                                     # 내장 좌표가 있는 곳
                    if not s[1]:
                        a = next((x for x in M.ATTRACTION_SPOTS if x[0] == s[0]), None)
                        if a: got.append((s, {"lat": a[1], "lng": a[2]}))
                out, home_isl = [], M._island_of(lat, lng)[0]
                for (nm, _q, typ, zh_nm, en_nm), hit in got:
                    if not hit: continue
                    d = hav(lat, lng, hit["lat"], hit["lng"])
                    if d > R_sight or M._island_of(hit["lat"], hit["lng"])[0] != home_isl: continue
                    out.append({"kind": "shop", "shop_type": typ, "name": nm, "lat": hit["lat"], "lng": hit["lng"], "d0": d, "address": hit.get("address")})
                return out
            calls, keys = [], []
            for key, fn in (("sight", sights), ("sea", seas), ("food", lambda: streets("FD6", "food")),
                            ("cafe", lambda: streets("CE7", "cafe")), ("halal", halals), ("shop", shops)):
                if key in wants:
                    calls.append(fn); keys.append(key)
            got = M._parallel(calls)
            pools = {k: (v or []) for k, v in zip(keys, got)}
            # [2026-11-26] 시내 밖(성산·한림·중문 등)은 내장 관광지 목록에 가까운 곳이 없어 '附近没有找到'만 나왔음.
            #  → 구경거리가 2곳도 안 되면, 제주관광공사 보고서에 나온 관광지·해변(data/tourism/spots.json)을 더 넓게 찾아 채움.
            #    좌표는 이 요청 안에서만 카카오 검색으로 찾고 저장하지 않음 (기존 '밤 산책 추천'과 같은 방법). 실패하면 그냥 넘어감
            try:
                view_now = sum(len([c for c in pools.get(k, []) if c["d0"] >= HOME_SKIP_M]) for k in ("sight", "sea"))
                if (wants & {"sight", "sea"}) and view_now < 2:
                    items = []
                    for it in (tourism_data.spot_list("night_walk").get("items") or []) + (tourism_data.spot_list("barrier_free").get("items") or []):
                        if "야간 관광지" in str(it.get("kind") or ""): continue          # 밤에만 여는 곳은 낮 코스에 넣지 않음
                        if "야시장" in str(it.get("name") or "") and 5 <= _kst_now().hour < 17: continue      # 야시장은 저녁에만
                        if not any(x["name"] == it["name"] for x in items): items.append(it)
                    found = M._parallel([(lambda it=it: M._spot_xy(it["query"])) for it in items])
                    home_isl = M._island_of(lat, lng)[0]
                    for it, hit in zip(items, found):
                        if not hit: continue
                        d = hav(lat, lng, hit["lat"], hit["lng"])
                        if d > R_sight * 2 or M._island_of(hit["lat"], hit["lng"])[0] != home_isl: continue      # 배를 타야 하는 곳은 뺌
                        k = "sea" if it.get("kind") == "해변" else "sight"
                        if k not in wants: continue
                        if any(hav(hit["lat"], hit["lng"], c["lat"], c["lng"]) < 300 for c in pools.get(k, [])): continue
                        pools.setdefault(k, []).append({"kind": k, "name": it["name"], "lat": hit["lat"], "lng": hit["lng"], "d0": d,
                                                        "crowd": crowd_of(hit["lat"], hit["lng"]), "from_report": True})
            except Exception as ex:
                print(f"⚠️ [하루 동선] 보고서 관광지 더 찾기 실패 (그냥 넘어감): {type(ex).__name__}: {ex}")
            # [2026-11-26] 출발지 바로 그 자리(150m 안)의 구경거리는 뺌 (东门市场 에서 출발했는데 첫 코스가 동문시장 0m 로 나왔음)
            # [2026-11-28] 실제 사이트에서 사용자 100명 흉내를 내 보니, 함덕해수욕장에서 '바다+카페' 반나절을 고르면
            #  9km 떨어진 삼양해수욕장과 반대쪽 10km 떨어진 김녕해수욕장을 모두 넣어 버스로 38km를 도는 코스가 나왔음 (이미 바다 앞인데).
            #  ① 출발지가 바로 그 종류의 장소면(300m 안) '그 종류를 못 찾았다'고 하지 않음
            #  ② 반나절 코스에서는 먼 곳(직선 R_sight 밖, 시내 밖에서 넓게 찾아 채운 곳)을 가장 가까운 한 곳만 남김
            at_home = {k: any(c["d0"] < 300 for c in pools.get(k, [])) for k in ("sight", "sea")}
            for k in ("sight", "sea"):
                if k in pools: pools[k] = [c for c in pools[k] if c["d0"] >= HOME_SKIP_M]
            if not day:
                far = sorted((c for k in ("sight", "sea") for c in pools.get(k, []) if c["d0"] > R_sight), key=lambda c: c["d0"])
                drop = {id(c) for c in far[1:]}
                for k in ("sight", "sea"):
                    if k in pools: pools[k] = [c for c in pools[k] if id(c) not in drop]
            for lst in pools.values():
                for c in lst:
                    c["crowd"] = crowd_of(c["lat"], c["lng"])
                    who_of(c, ko, prefer_on, POP_MAX_M["day" if day else "half"])

            # ── 무엇을 몇 곳 넣을지 ──
            view_kinds = [k for k in ("sight", "sea") if k in wants]
            meal_kind = "halal" if "halal" in wants else ("food" if "food" in wants else None)
            target = 5 if day else 3
            n_meal = (2 if day else 1) if meal_kind else 0
            n_cafe = 1 if "cafe" in wants else 0
            n_shop = 1 if "shop" in wants else 0
            n_view = max(0, min(4, target - n_meal - n_cafe - n_shop)) if view_kinds else 0
            plan = [view_kinds[i % len(view_kinds)] for i in range(n_view)]
            if meal_kind: plan += [meal_kind] * n_meal
            if n_cafe: plan.append("cafe")
            if n_shop: plan.append("shop")

            chosen, missing = [], []
            # [2026-11-30] 고르는 순서를 늘 같게 (볼거리 → 식사 → 카페 → 쇼핑). 예전엔 set 을 돌아서 서버가 다시 켜질 때마다 순서가 달라졌고,
            #  먼저 고른 곳에서 250m 안은 다음 종류가 못 고르기 때문에 같은 조건인데 음식점 거리가 '제주시청 근처'였다가 '이도2동주민센터 근처'로 바뀌었음
            want_n = {k: plan.count(k) for k in dict.fromkeys(plan)}
            for k, n in want_n.items():
                pool = list(pools.get(k) or [])
                picks = []
                picks += pick(pool, chosen + picks, bool(quiet), n - len(picks))
                if len(picks) < n and not at_home.get(k): missing.append(k)
                chosen += picks
            if not chosen:
                return {"success": False, "code": "nothing_near", "start": home, "missing": sorted(set(missing))}
            for c in chosen:
                c["meal"] = c["kind"] in ("food", "halal")
                _sh = next((s for s in SHOP_SPOTS if s[0] == c["name"]), None) if c["kind"] == "shop" else None
                c["name_zh"] = KO2ZH.get(c["name"]) or KO2ZH_MORE.get(c["name"]) or (_sh[3] if _sh else None)
                c["name_en"] = KO2EN.get(c["name"]) or (_sh[4] if _sh else None)
            order = best_order(home, chosen)

            return finish(order, missing, {"mode": "auto", "kfood": korean, "kfood_fallback": bool(korean_miss)})
        except Exception as e:
            print(f"⚠️ [하루 동선] 계산 실패: {type(e).__name__}: {e}")
            return {"success": False, "code": "error"}

    @app.get("/zh")
    def page_zh():
        return M._static_page("zh.html")

    @app.get("/en")
    def page_en():
        """[2026-11-27] 영어 하루 코스. pages/en.html 은 tools/build_trip_en.py 가 zh.html 에서 만든 파일"""
        return M._static_page("en.html")

    @app.get("/qr")
    def page_qr():
        """[2026-11-27] 숙소·가게가 '여기서 출발하는 하루 코스' QR 을 만드는 페이지 (QR 은 화면에서 그리고 서버로 보내지 않음)"""
        return M._static_page("qr.html")

    @app.get("/trip")
    def page_trip():
        """[2026-11-27] 한국어 하루 코스. pages/trip.html 은 tools/build_trip_ko.py 가 zh.html 에서 만든 파일"""
        return M._static_page("trip.html")
