"""제주관광빅데이터플랫폼(data.ijto.or.kr) 데이터를 길찾기에 붙이는 모듈 [추가 2026-10-21]

쓰는 파일 (data/tourism/)
- jeju_admin_dong.geojson : 플랫폼 '법정리 경계'를 행정동 43개로 합친 것 (tools/build_tourism_data.py 로 만듦)
- region_stats.json       : 플랫폼 자료실 보고서의 행정동별 관광 지표 (관광객 방문, 내비 검색, 야간 도착, 장애인 관광객)
- spots.json              : 야간관광 분석의 '저녁에 관광객이 많이 가는 곳', 관광약자 분석의 '무장애 관광지'

서버에 따로 설치할 것 없이 표준 파이썬만 씀 (shapely 없이 점이 어느 동네인지 계산)
"""
import json
import os
import threading

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "tourism")
_DONGS = None      # [(이름, 시, [(minx,miny,maxx,maxy), 링 목록])]
STATS = {}
SPOTS = {}


_LOCK = threading.Lock()


def _load():
    """[2026-11-02] 여러 요청이 동시에 처음 부를 때 반쯤 읽은 목록을 보지 않게, 다 읽은 뒤에 한 번에 바꿈"""
    global _DONGS, STATS, SPOTS
    if _DONGS is not None:
        return
    with _LOCK:
        if _DONGS is not None:
            return
        _load_files()


def _load_files():
    global _DONGS, STATS, SPOTS
    dongs = []
    try:
        with open(os.path.join(_DIR, "jeju_admin_dong.geojson"), encoding="utf-8") as fp:
            geo = json.load(fp)
        for f in geo["features"]:
            g = f["geometry"]
            polys = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
            parts = []
            for poly in polys:
                xs = [p[0] for p in poly[0]]; ys = [p[1] for p in poly[0]]
                parts.append(((min(xs), min(ys), max(xs), max(ys)), poly))
            dongs.append((f["properties"]["name"], f["properties"].get("city"), parts))
        with open(os.path.join(_DIR, "region_stats.json"), encoding="utf-8") as fp:
            STATS = json.load(fp)
        with open(os.path.join(_DIR, "spots.json"), encoding="utf-8") as fp:
            SPOTS = json.load(fp)
        print(f"✅ 관광 데이터(제주관광빅데이터플랫폼): 행정동 {len(dongs)}개, 지표 {len(STATS.get('regions', {}))}곳")
    except Exception as e:
        print(f"⚠️ 관광 데이터를 읽지 못함 (이 기능만 꺼짐): {e}")
        dongs = []
    _DONGS = dongs


def ready():
    _load()
    return bool(_DONGS) and bool(STATS)


def _in_ring(x, y, ring):
    inside = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def region_of(lat, lng):
    """좌표 → 행정동 이름 (못 찾으면 None)"""
    _load()
    try:
        x, y = float(lng), float(lat)
    except (TypeError, ValueError):
        return None
    for name, _city, parts in _DONGS or []:
        for (minx, miny, maxx, maxy), poly in parts:
            if minx <= x <= maxx and miny <= y <= maxy and _in_ring(x, y, poly[0]) \
                    and not any(_in_ring(x, y, hole) for hole in poly[1:]):
                return name
    # 바닷가·항구처럼 경계선 바로 밖(바다 쪽)에 찍힌 점은 1km 안의 가장 가까운 동네로
    best, best_d = None, 0.01 ** 2
    for name, _city, parts in _DONGS or []:
        for (minx, miny, maxx, maxy), poly in parts:
            if minx - 0.01 <= x <= maxx + 0.01 and miny - 0.01 <= y <= maxy + 0.01:
                for px, py in poly[0]:
                    d = (px - x) ** 2 + ((py - y) * 1.2) ** 2
                    if d < best_d:
                        best, best_d = name, d
    return best


def region_facts(name):
    """행정동 하나의 관광 지표를 짧은 문장 조각들로"""
    _load()
    r = (STATS.get("regions") or {}).get(name)
    if not r:
        return []
    # [수정 2026-10-24] 한 달(8월)이 아니라 최근 1년(2025.9~2026.8) 월평균으로 (계절 쏠림 줄이기)
    if r.get("visitors_12m_rank"):
        out = [f"관광객 방문 제주 {r['visitors_12m_rank']}위 (최근 1년 월평균 {r['visitors_12m_avg']:,}명, 이동통신)"]
    else:
        out = [f"관광객 방문 제주 {r['visitors_rank_all']}위 (2026년 8월 이동통신 {r['visitors_2026_08']:,}명)"]
    if r.get("nav_rank"):
        out.append(f"관광객 내비 목적지 검색 {r['nav_rank']}위 (2024년 3분기)")
    if r.get("night_arrival_rank_18_21"):
        out.append(f"저녁 6~9시 관광객 도착 {r['night_arrival_rank_18_21']}위 (2024년 여름)")
    if r.get("disabled_rank"):
        out.append(f"장애인 관광객 방문 {r['disabled_rank']}위 (2020년 6월)")
    return out


def route_context(points):
    """경로가 지나가는 동네들(출발·중간·도착 등 좌표 목록)의 관광 지표 요약 → 결과에 붙일 dict"""
    if not ready():
        return None
    names = []
    for lat, lng in points:
        n = region_of(lat, lng)
        if n and n not in names:
            names.append(n)
    if not names:
        return None
    items = [{"region": n, "facts": region_facts(n)} for n in names[:3]]
    return {"regions": items,
            "source": "제주관광빅데이터플랫폼(data.ijto.or.kr) 법정리 경계·방문 패턴 보고서·카드소비 및 내비게이션 분석·야간관광 분석·관광약자 분석"}


def spot_list(kind):
    """'night_walk' 또는 'barrier_free' 장소 목록 (source, note, items)"""
    _load()
    return SPOTS.get(kind) or {}


def fact(key):
    """실태조사·F&B 등 한 줄 근거 (예: fact('survey_2025'))"""
    _load()
    return STATS.get(key) or {}


# ───────── [2026-11-27] 누가 많이 가는 곳인가 (하루 코스에서 한국인·외국인 추천을 다르게 할 때 씀) ─────────
#  자료: data/tourism/audience.json (tools/build_audience_data.py 가 만듦. 출처는 그 파일의 sources 에 있음)
#  '외국인'은 모든 나라를 합친 숫자다. 가게 하나하나를 나라별로 나눈 공개 자료는 없어서 관광지·동네 단위까지만 씀.
_AUD = None


def audience():
    """{'sights': {이름: {...}}, 'dongs': {동네: {...}}, 'meta': {...}} — 자료를 못 읽으면 빈 것 (이 기능만 꺼짐)"""
    global _AUD
    if _AUD is not None:
        return _AUD
    with _LOCK:
        if _AUD is not None:
            return _AUD
        try:
            with open(os.path.join(_DIR, "audience.json"), encoding="utf-8") as fp:
                raw = json.load(fp)
            aud = {"sights": {s["name"]: s for s in raw.get("sights") or []}, "dongs": raw.get("dongs") or {},
                   "sights_meta": raw.get("sights_meta") or {}, "dongs_meta": raw.get("dongs_meta") or {},
                   "china_card": raw.get("china_card") or {}, "sources": raw.get("sources") or {},
                   "survey_2025": raw.get("survey_2025") or {}}
            aud["china_dong_rank"] = {a: r for a, r in (aud["china_card"].get("stable_top") or [])}
            aud["extra_spots"] = [(s["name"], s["lat"], s["lng"], None) for s in raw.get("sights") or [] if s.get("lat") is not None]
            print(f"✅ 관광객 구성 자료: 관광지 {len(aud['sights'])}곳, 동네 {len(aud['dongs'])}개")
        except Exception as e:
            print(f"⚠️ 관광객 구성 자료를 읽지 못함 (이 기능만 꺼짐): {e}")
            aud = {"sights": {}, "dongs": {}, "sights_meta": {}, "dongs_meta": {}, "china_card": {}, "sources": {}, "china_dong_rank": {}, "extra_spots": [], "survey_2025": {}}
        _AUD = aud
    return _AUD
