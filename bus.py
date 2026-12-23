# -*- coding: utf-8 -*-
"""
[2026-10-15 #41] 제주 버스 노선 자료 (국토교통부 TAGO 버스노선정보 오픈API)

  - 서버가 켜질 때 제주 전체 노선과 '노선마다 지나가는 정류소(순서·좌표)'를 한 번 받아서 기억해 둠
    (받은 자료는 bus_cache.json 에 저장해 두고 3일 동안 다시 씀 → 하루 호출 한도 10,000번을 아낌)
  - 이용허락범위 제한 없음 (공공데이터포털) 이라 저장해서 써도 됨
  - 키: 환경변수 TAGO_API_KEY (공공데이터포털 '일반 인증키')
"""
import os, re, json, math, time, threading
import numpy as np
import requests
from requests.adapters import HTTPAdapter
from scipy.spatial import cKDTree

BASE = "https://apis.data.go.kr/1613000/BusRouteInfoInqireService"
CACHE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bus_cache.json")
CACHE_DAYS = 3
# [수정 2026-10-27] 저장해 둔 노선 자료 (깃허브에 같이 올림). 무료 서버는 꺼졌다 켜질 때마다 bus_cache.json 이
#  지워져서 매번 TAGO 에서 노선 1,000개를 다시 받다가 하루 호출 한도를 다 써 버렸음 → 버스 안내가 통째로 멈춤.
#  이 파일이 있으면 켤 때 TAGO 를 부르지 않음. 새로 만들기: python tools/save_bus_snapshot.py
SNAPSHOT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "bus_routes.json")
RETRY_MIN = 30          # 못 받았으면 이 시간(분)마다 다시 시도 (서버를 다시 켜지 않아도 돌아오게)
# 타는 시간은 어림값이라(아래 RIDE_MIN_PER_KM 설명) 화면엔 '약 ○~○분' 범위로 보여 줌
RIDE_RANGE = (0.8, 1.3)       # 어림값 범위 (빠르면 0.8배, 막히면 1.3배)
WAIT_DEFAULT_MIN = 10         # 배차 간격을 모를 때 기다리는 시간(대략)
NEAR_STOP_M = (500, 900, 1300)      # 출발지·목적지에서 이 거리 안의 정류장을 찾아봄 (없으면 더 넓게)

_http = requests.Session()
_http.mount("https://", HTTPAdapter(pool_connections=4, pool_maxsize=16))
_lock = threading.Lock()
BUS = {"ready": False, "error": None, "loading": False}


def _scrub(text):
    """[2026-11-02] 오류 글에서 API 키 지우기 (requests 오류 글에는 serviceKey=… 가 든 주소가 그대로 들어감)"""
    import re
    return re.sub(r"(serviceKey=)[^&\s)'\"]+", r"\1***", str(text or ""), flags=re.I)


def _key():
    return os.environ.get("TAGO_API_KEY", "").strip()


def _items(js):
    """TAGO 응답에서 목록 꺼내기 (1건이면 dict, 없으면 '' 로 오는 경우도 처리)"""
    body = (js.get("response") or {}).get("body") or {}
    items = body.get("items") or {}
    it = items.get("item") if isinstance(items, dict) else None
    if it is None: return [], int(body.get("totalCount") or 0)
    return (it if isinstance(it, list) else [it]), int(body.get("totalCount") or 0)


def _get(op, _timeout=15, **params):
    params.update(serviceKey=_key(), _type="json")
    r = _http.get(f"{BASE}/{op}", params=params, timeout=_timeout)
    try:
        js = r.json()
    except ValueError:
        raise RuntimeError(f"TAGO 응답을 읽지 못했어요 ({r.status_code}): {r.text[:150]}")
    head = (js.get("response") or {}).get("header") or {}
    if head and str(head.get("resultCode")) not in ("00", "0"):
        raise RuntimeError(f"TAGO 오류 {head.get('resultCode')}: {head.get('resultMsg')}")
    return js


def _get_all(op, **params):
    out, page = [], 1
    while True:
        items, total = _items(_get(op, numOfRows=1000, pageNo=page, **params))
        out += items
        if not items or len(out) >= total: return out
        page += 1


def _jeju_city_code():
    try:
        for c in _get_all("getCtyCodeList"):
            if "제주" in str(c.get("cityname", "")):
                return int(c["citycode"])
    except Exception:
        pass
    return 39


def _download():
    city = _jeju_city_code()
    routes = {}
    try:
        for r in _get_all("getRouteNoList", cityCode=city):
            routes[r["routeid"]] = r
    except Exception:
        pass
    if not routes:      # 번호 없이 전체 목록이 안 오면, 숫자 한 글자씩으로 찾아서 합침
        for d in "0123456789":
            try:
                for r in _get_all("getRouteNoList", cityCode=city, routeNo=d):
                    routes[r["routeid"]] = r
            except Exception:
                continue
    if not routes:
        raise RuntimeError("제주 버스 노선 목록을 받지 못했어요")

    last_err = [None]

    def stops_of(rid):
        try:
            items = _get_all("getRouteAcctoThrghSttnList", cityCode=city, routeId=rid)
            return rid, (items if len(items) >= 2 else None)    # 빈 목록도 거절로 보고 다시 물어봄
        except Exception as e:
            last_err[0] = _scrub(e)
            return rid, None          # 실패 (나중에 다시 시도)

    # 먼저 몇 개만 물어봐서 다 실패하면(하루 한도 초과·키 문제) 나머지 1,000번을 헛되이 부르지 않음
    probe = list(routes)[:5]
    if not any(stops_of(rid)[1] for rid in probe):
        raise RuntimeError(f"노선별 정류장 목록을 받지 못했어요 ({last_err[0] or '빈 응답'})")
    from concurrent.futures import ThreadPoolExecutor
    # [수정 2026-10-20] 한꺼번에 많이 물으면 TAGO 가 일부를 거절해서 노선이 빠졌음 (988개 → 759개)
    #  → 실패한 노선만 천천히 두 번 더 물어봄
    todo, got = list(routes), {}
    for attempt, workers in enumerate((6, 2, 1)):
        if not todo: break
        if attempt: time.sleep(3)
        with ThreadPoolExecutor(max_workers=workers) as ex:
            for rid, items in ex.map(stops_of, todo):
                if items is not None: got[rid] = items
        todo = [rid for rid in todo if rid not in got]
    BUS["failed_routes"] = len(todo)
    if todo: print(f"⚠️ [버스] 노선 {len(todo)}개는 정류장 목록을 받지 못했어요")
    data = {"city": city, "saved": time.time(), "routes": []}
    for rid, r in routes.items():
        seq = []
        for s in got.get(rid, []):
            try:
                seq.append({"id": str(s.get("nodeid")), "name": str(s.get("nodenm") or "").strip(),
                            "no": str(s.get("nodeno") or ""), "ord": int(s.get("nodeord") or 0),
                            "lat": float(s.get("gpslati")), "lng": float(s.get("gpslong")),
                            "ud": str(s.get("updowncd") if s.get("updowncd") is not None else "")})
            except (TypeError, ValueError):
                continue
        seq.sort(key=lambda s: s["ord"])
        if len(seq) >= 2:
            data["routes"].append({"id": rid, "no": str(r.get("routeno") or "").strip(), "type": r.get("routetp"),
                                   "start": r.get("startnodenm"), "end": r.get("endnodenm"), "stops": seq})
    if not data["routes"]:
        raise RuntimeError(f"노선별 정류장 목록을 하나도 받지 못했어요 ({last_err[0] or '빈 응답'})")
    return data


def _build(data):
    stops, routes = {}, []
    for r in data["routes"]:
        for k in ("start", "end"):      # 버스 방향 글('○○ → △△ 방향')에도 '가상정류소'가 나오지 않게
            if "버스터미널(가상정류소)" in (r.get(k) or ""):
                r[k] = r[k].replace("(가상정류소)", "(출발)")
        for s in r["stops"]:
            # [2026-12-23] 화면에 '가상정류소'라고 나오지 않게 (실제로 버스가 출발하는 터미널) — _no_board 참고
            if "버스터미널(가상정류소)" in (s.get("name") or ""):
                s["name"] = s["name"].replace("(가상정류소)", "(출발)")
            stops.setdefault(s["id"], {"id": s["id"], "name": s["name"], "no": s["no"], "lat": s["lat"], "lng": s["lng"]})
        routes.append(r)
    ids = list(stops)
    if len(ids) < 2:
        raise RuntimeError("정류장 자료가 비어 있어요")
    lat0 = 33.38
    xy = np.array([[stops[i]["lat"] * 111195.0, stops[i]["lng"] * 111195.0 * math.cos(math.radians(lat0))] for i in ids])
    # 정류장 → (노선 번호(인덱스), 그 노선에서의 순서 위치) 목록
    at = {}
    for ri, r in enumerate(routes):
        for pos, s in enumerate(r["stops"]):
            at.setdefault(s["id"], []).append((ri, pos))
    BUS.update(ready=True, error=None, city=data["city"], saved=data["saved"], routes=routes, stops=stops,
               ids=ids, tree=cKDTree(xy), at=at, lat0=lat0)
    print(f"🚌 [버스] 제주 버스 노선 {len(routes)}개, 정류장 {len(stops)}곳 불러옴 (TAGO)")


def to_snapshot(data):
    """노선 자료를 작게 줄여서 저장 (정류장 정보는 한 번만, 노선에는 정류장 번호 순서만)"""
    stops, routes = {}, []
    for r in data["routes"]:
        seq = []
        for s in r["stops"]:
            stops.setdefault(s["id"], [s["name"], s["no"], round(s["lat"], 6), round(s["lng"], 6)])
            seq.append([s["id"], s["ord"], s["ud"]])
        routes.append({k: r.get(k) for k in ("id", "no", "type", "start", "end")} | {"seq": seq})
    return {"city": data["city"], "saved": data["saved"], "source": "국토교통부 TAGO 버스노선정보", "stops": stops, "routes": routes}


def from_snapshot(snap):
    st = snap["stops"]
    routes = []
    for r in snap["routes"]:
        seq = [{"id": sid, "name": st[sid][0], "no": st[sid][1], "lat": st[sid][2], "lng": st[sid][3], "ord": o, "ud": ud}
               for sid, o, ud in r["seq"] if sid in st]
        routes.append({k: r.get(k) for k in ("id", "no", "type", "start", "end")} | {"stops": seq})
    return {"city": snap["city"], "saved": snap["saved"], "routes": routes}


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def load(background=True):
    """서버 시작 때 부름. 순서: 저장해 둔 노선 자료(data/bus_routes.json) → 최근 캐시 → TAGO 에서 새로 받기.
    다 실패하면 RETRY_MIN 분 뒤 다시 시도 (서버를 다시 켜지 않아도 돌아옴)"""

    def work():
        with _lock:
            if BUS.get("loading"): return
            BUS["loading"] = True
        try:
            data = None
            snap = _read_json(SNAPSHOT_FILE)
            if snap and snap.get("routes"):
                data = from_snapshot(snap)
                print(f"🚌 [버스] 저장해 둔 노선 자료를 씀 ({time.strftime('%Y-%m-%d', time.localtime(data['saved']))} 기준)")
            if data is None:
                cache = _read_json(CACHE_FILE)
                if cache and cache.get("routes") and time.time() - cache.get("saved", 0) <= CACHE_DAYS * 86400:
                    data = cache
            if data is None:
                if not _key():
                    raise RuntimeError("TAGO_API_KEY 가 없고 저장해 둔 노선 자료(data/bus_routes.json)도 없어요")
                print("🚌 [버스] TAGO 에서 제주 버스 노선을 받는 중...")
                data = _download()
                try:
                    with open(CACHE_FILE, "w", encoding="utf-8") as f:
                        json.dump(data, f, ensure_ascii=False)
                except OSError:
                    pass
            _build(data)
        except Exception as e:
            BUS.update(ready=False, error=_scrub(e), failed_at=time.time())
            print(f"⚠️ [버스] 버스 노선을 불러오지 못했어요: {_scrub(e)} → {RETRY_MIN}분 뒤 다시 시도")
            if _key():
                t = threading.Timer(RETRY_MIN * 60, load)
                t.daemon = True
                t.start()
        finally:
            BUS["loading"] = False
    if background:
        threading.Thread(target=work, daemon=True).start()
    else:
        work()


def status():
    if BUS.get("ready"):
        return {"ready": True, "routes": len(BUS["routes"]), "stops": len(BUS["stops"]), "failed": BUS.get("failed_routes", 0),
                "saved": time.strftime("%Y-%m-%d %H:%M", time.localtime(BUS["saved"]))}
    err = BUS.get("error")
    return {"ready": False, "loading": bool(BUS.get("loading")), "cause": err,
            "error": ("지금은 버스 노선 자료를 불러오지 못해서 버스 안내를 할 수 없어요. 잠시 뒤 다시 시도해 주세요." if err else None)}


# ── 계산 ──
def _dist(a_lat, a_lng, b_lat, b_lng):
    dy = (a_lat - b_lat) * 111195.0
    dx = (a_lng - b_lng) * 111195.0 * math.cos(math.radians((a_lat + b_lat) / 2))
    return math.hypot(dx, dy)


def _near(lat, lng, radius):
    p = [lat * 111195.0, lng * 111195.0 * math.cos(math.radians(BUS["lat0"]))]
    out = []
    for i in BUS["tree"].query_ball_point(p, r=radius):
        s = BUS["stops"][BUS["ids"][i]]
        out.append((s["id"], _dist(lat, lng, s["lat"], s["lng"])))
    return sorted(out, key=lambda x: x[1])


def _ride_m(route, a, b):
    st = route["stops"]
    return sum(_dist(st[i]["lat"], st[i]["lng"], st[i + 1]["lat"], st[i + 1]["lng"]) for i in range(a, b)) * ROAD_FACTOR


def kind_of(route_no):
    """버스 종류. TAGO 의 종류 표시는 제주에서 한 칸씩 밀려 있어서(100번대 급행 → '지선', 300번대 간선 → '급행') 쓰지 않음.
    제주시 노선현황 파일의 '구분'이 있으면 그것을, 없으면 제주 번호 체계로 판단
    (100번대 급행, 200·300·500번대 간선, 400·600·700번대 지선, 800번대 관광지순환)"""
    import re
    no = _norm_no(route_no)
    official = (ROUTE_STATS.get(no) or {}).get("type")
    if official in ("간선", "지선", "급행"): return official
    booklet = (SCHEDULE.get(no) or {}).get("kind")          # 버스노선 안내책자의 구분 (공항리무진 등)
    if booklet: return booklet
    head = re.match(r"\d+", no)
    if not head: return None
    h = head.group(0)
    if len(h) == 3:
        return {"1": "급행", "2": "간선", "3": "간선", "5": "간선", "4": "지선", "6": "지선", "7": "지선", "8": "관광지순환"}.get(h[0])
    if len(h) == 2: return "간선"       # 43-1 등
    return None


# [2026-12-02] 타는 시간 어림을 '버스 종류별 속도'에서 '거리 + 정류장 수'로 바꿈.
#  왜: 산양큰엉곶 → 동광환승정류장 820-2번(13정류장)이 63분으로 나왔는데 네이버 지도는 20분대였음.
#      관광지순환을 시속 18km 로 봤기 때문인데, 시간표를 보면 정류장이 띄엄띄엄 있어 실제로는 훨씬 빠름.
#  근거: 시간표가 있는 54개 노선에서 '시각이 적힌 정류장 사이'의 실제 시간 1,001개에 맞춤 (tools/fit_bus_ride.py)
#        → 정류장 사이 직선거리 1km 마다 1.61분 + 정류장 하나마다 0.60분
#        예전 방식은 실제의 1.18배(가운데 값)로 길게 봤고 오차가 35%, 새 방식은 1.00배·28%. 관광지순환은 1.30배·55% → 0.94배·40%
#  그래도 어림값이라 화면에는 '약'과 범위로 보여 줌. 시간표가 있는 노선은 예전처럼 시간표의 시간을 씀
RIDE_MIN_PER_KM = 1.61
RIDE_MIN_PER_STOP = 0.60
ROAD_FACTOR = 1.15            # _ride_m 이 직선거리 합에 곱하는 값 (길이 굽은 만큼)


def _ride_min_est(ride_m, n_stops):
    """타고 가는 시간(분) 어림. ride_m = _ride_m() 값(직선거리 합 × 1.15), n_stops = 지나는 정류장 수"""
    return (ride_m / ROAD_FACTOR / 1000.0) * RIDE_MIN_PER_KM + max(0, n_stops) * RIDE_MIN_PER_STOP


def _wait_min(route):
    """평균 기다리는 시간 = 배차 간격의 절반 (노선현황 파일에 배차 간격이 있을 때). 없으면 10분.
    하루 몇 번 안 다니는 버스가 '가장 빠른 버스'로 먼저 추천되지 않게 하려는 것"""
    import re
    st = ROUTE_STATS.get(_norm_no(route.get("no"))) or {}
    iv = str(st.get("interval") or (SCHEDULE.get(_norm_no(route.get("no"))) or {}).get("interval") or "").strip()
    if iv and "회" not in iv:                       # 예: "25~60" (분)
        nums = [int(x) for x in re.findall(r"\d+", iv)]
        avg = sum(nums) / len(nums) if nums else None
    else:                                           # 예: "1일 10회" → 하루 운행 횟수로 간격 어림 (하루 약 16시간 운행)
        runs = re.findall(r"\d+", iv.split("일")[-1]) if iv else []
        runs = int(runs[0]) if runs else (int(st["daily_runs"]) if str(st.get("daily_runs") or "").isdigit() else 0)
        avg = 960 / runs if runs else None
        if runs: iv = f"하루 {runs}회"
    if not avg: return WAIT_DEFAULT_MIN, None
    return int(round(min(max(avg / 2, 3), 60))), iv


# [2026-11-02] 노선 자료(TAGO)에는 남아 있지만 운행을 멈춘 노선 (노선별 시간표에 '운행 중단'으로 나옴) → 안내하지 않음
DISCONTINUED = {"1112", "1113"}

OFF_HOURS_PENALTY_MIN = 600     # 지금 운행 시간이 아닌 노선은 맨 뒤로 (다른 방법이 없을 때만 보이게)


def _now_kst_min():
    from datetime import datetime, timezone, timedelta
    t = datetime.now(timezone(timedelta(hours=9)))
    return t.hour * 60 + t.minute


def off_hours(route_no, now_min=None):
    """안내책자의 첫차·막차로 볼 때 지금 이 노선이 안 다닐 시간이면 True (둘 다 알 때만 판단).
    첫차·막차는 출발지 기준이라, 막차 뒤 60분까지는 중간 정류장을 지나갈 수 있다고 봄"""
    sc = SCHEDULE.get(_norm_no(route_no)) or {}
    f, l = sc.get("first"), sc.get("last")
    if not f or not l: return False
    tm = lambda x: int(x[:2]) * 60 + int(x[3:5])
    f, l = tm(f), tm(l)
    if l < f: l += 1440                           # 자정을 넘기는 심야버스
    n = _now_kst_min() if now_min is None else now_min
    return not any(f - 10 <= x <= l + 60 for x in (n, n + 1440))


def _norm_no(x):
    return str(x or "").replace("번", "").replace(" ", "").strip()


# ── [2026-11-02] 노선별 운행시간표 (정류장마다 출발 시각) ─────────────────
#  하루 몇 번만 다니는 수요맞춤형·통학 버스는 '평균 기다리는 시간'이 의미가 없어서,
#  시간표로 '이 정류장에 다음 버스가 몇 시에 오는지'와 타고 가는 시간을 직접 계산함.
#  시간표에 없는 중간 정류장은 앞뒤 정류장 시각으로 어림(거리 대신 정류장 순서 비율).
TIMETABLES, _TT_CACHE = {}, {}
try:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "bus_timetables.json"), encoding="utf-8") as _f:
        TIMETABLES = json.load(_f).get("routes", {})
    print(f"🚌 [버스] 노선별 시간표 {len(TIMETABLES)}개 노선 불러옴 ({', '.join(TIMETABLES)})")
except FileNotFoundError:
    pass
except Exception as _e:
    print(f"⚠️ [버스] 노선별 시간표를 읽지 못했어요: {_e}")

_tm = lambda x: int(x[:2]) * 60 + int(x[3:5])
_hhmm = lambda m: f"{int(m) // 60 % 24:02d}:{int(m) % 60:02d}"


def _ns(x):
    return re.sub(r"\s+", "", str(x or ""))


def match_tier(key, name):
    """시간표 칸 이름(key)이 정류장 이름(name)과 얼마나 잘 맞는지 (0 = 안 맞음, 클수록 잘 맞음).
    짧은 마을 이름('화순', '서광')이 다른 정류장 이름의 괄호 안 목록 '(대정,화순,일주서로)'에 걸리지 않게 괄호 밖 이름을 먼저 봄.
    ① 이름이 같거나 '○○리'·'○○리사무소' ② 환승정류장 ③ 그 이름으로 시작 ④ 그 이름이 들어 있음 ⑤ 괄호 안 이름('(운진항)').
    내리기만 하는 정류장('하차전용')은 조금 낮게"""
    k, full = _ns(key), _ns(name)
    if not k: return 0
    base = re.sub(r"\[.*?\]|\(.*?\)", "", full)
    if base in (k, k + "리", k + "리사무소"): t = 5
    elif k in base and "환승" in base: t = 4
    elif base.startswith(k): t = 3
    elif k in base: t = 2
    elif k in full and not re.search(r"\([^)]*,[^)]*" + re.escape(k) + r"|\([^)]*" + re.escape(k) + r"[^)]*,", full): t = 1
    else: return 0
    return t - (0.5 if "하차전용" in full else 0)


def match_stop_idx(key, names):
    """칸 이름 하나 → 가장 잘 맞는 정류장 순번 (같은 점수면 앞 정류장)"""
    sc = [match_tier(key, n) for n in names]
    best = max(sc, default=0)
    return sc.index(best) if best > 0 else None


def align_keys(keys, names):
    """시간표 칸들(노선 순서) ↔ 노선 정류장들(순서)을 순서를 지키며 가장 잘 맞게 짝지음 (글자 맞추기 점수의 합이 가장 크게).
    한 칸이 멀리 뒤쪽 정류장에 잘못 걸려 나머지 칸이 모두 빠지는 일을 막음. 반환: 칸마다 정류장 순번 또는 None"""
    K, N = len(keys), len(names)
    sc = [[match_tier(k, n) for n in names] for k in keys]
    dp = [[0.0] * (N + 1) for _ in range(K + 1)]
    for a in range(1, K + 1):
        for b in range(1, N + 1):
            m = dp[a - 1][b - 1] + sc[a - 1][b - 1] if sc[a - 1][b - 1] > 0 else -1
            dp[a][b] = max(dp[a - 1][b], dp[a][b - 1], m)
    out, a, b = [None] * K, K, N
    while a > 0 and b > 0:
        s_ = sc[a - 1][b - 1]
        if s_ > 0 and dp[a][b] == dp[a - 1][b - 1] + s_ and dp[a][b] > dp[a - 1][b]:
            out[a - 1] = b - 1; a -= 1; b -= 1
        elif dp[a][b] == dp[a][b - 1] and b > 1:
            b -= 1
        else:
            a -= 1
    return out


_TT_DIR_CACHE = {}


def _tt_dir(route):
    """이 노선(TAGO 노선 하나 = 한 방향)에 맞는 시간표 방향 (노선·요일 종류별로 한 번만 계산)"""
    tt = TIMETABLES.get(_norm_no(route.get("no")))
    if not tt: return None, None
    ck = (route.get("id"), route.get("start"), _weekend())
    if ck not in _TT_DIR_CACHE: _TT_DIR_CACHE[ck] = _tt_dir_find(route, tt)
    return tt, _TT_DIR_CACHE[ck]


def _tt_dir_find(route, tt):
    start = _ns(route.get("start"))
    first2 = [s.get("name") or "" for s in route["stops"][:2]]     # 출발지가 '가상정류소'면 두 번째 정류장으로
    cands = [d for d in tt["dirs"] if _ns(d["from"]) in start or match_stop_idx(d["from"], first2) is not None]
    today = "holiday" if _weekend() else "weekday"
    if any(d.get("day_type") for d in cands):     # 평일·휴일 시간표가 따로 있으면 오늘에 맞는 것
        cands = [d for d in cands if d.get("day_type") in (None, today)] or cands
    if not cands:       # 중간에서 출발하는 갈래 노선: 정류장 순서가 가장 많이 맞는 방향의 시간표를 씀
        names = [s.get("name") or "" for s in route["stops"]]
        pool = [d for d in tt["dirs"] if d.get("day_type") in (None, today)] or tt["dirs"]
        sc = [(sum(i is not None for i in align_keys([re.sub(r"@\d+$", "", k) for k in d["stops"]], names)), d) for d in pool]
        sc.sort(key=lambda x: -x[0])
        if sc and sc[0][0] >= 2 and (len(sc) == 1 or sc[0][0] > sc[1][0]): cands = [sc[0][1]]
    return max(cands, key=lambda d: len(d["from"])) if cands else None


def _weekend():
    from datetime import datetime, timezone, timedelta
    return datetime.now(timezone(timedelta(hours=9))).weekday() >= 5


def _tt_matrix(route, d):
    """정류장 순서마다 [버스 회차별 (시각(분), 시간표에 그대로 있는 값인지)] — 노선·방향별로 한 번만 계산"""
    ck = (route.get("id"), d["from"], d.get("day_type"))
    if ck in _TT_CACHE: return _TT_CACHE[ck]
    names = [s.get("name") or "" for s in route["stops"]]
    keys = [None] * len(names)
    ks = list(d["stops"])                     # 같은 정류장을 두 번 지나는 순환 노선은 '위미리@2'처럼 적어 둠
    for k, i in zip(ks, align_keys([re.sub(r"@\d+$", "", k) for k in ks], names)):
        if i is not None: keys[i] = k
    n_trips = len(next(iter(d["stops"].values())))
    mat = [[(None, False)] * n_trips for _ in route["stops"]]
    for k in range(n_trips):
        known, last, skip = [], -1, set()
        for i, key in enumerate(keys):
            if not key: continue
            v = d["stops"][key][k]
            if v == "~": continue                 # '●' 서지만 시각 없음 → 앞뒤로 어림
            if not v: skip.add(i); continue       # 빈칸·X = 이 회차는 이 정류장에 안 섬
            if _tm(v) >= last:                    # 시각이 거꾸로 가는 값(순환 노선의 마지막 '공항' 등)은 빼기
                known.append((i, _tm(v))); last = _tm(v)
        for i in range(len(keys)):
            if i in skip: continue
            before = [x for x in known if x[0] <= i]
            after = [x for x in known if x[0] >= i]
            if not before or not after: continue  # 이 회차가 지나지 않는 구간
            (i0, t0), (i1, t1) = before[-1], after[0]
            mat[i][k] = (t0 if i0 == i1 else t0 + (t1 - t0) * (i - i0) / (i1 - i0), i0 == i1 == i)
    _TT_CACHE[ck] = mat
    return mat


def _runs_today(tt):
    from datetime import datetime, timezone, timedelta
    wd = datetime.now(timezone(timedelta(hours=9))).weekday()
    if wd in (tt.get("skip_weekdays") or []): return False     # 예: 시티투어 월요일 쉼
    if tt.get("skip_first_friday") and wd == 4 and datetime.now(timezone(timedelta(hours=9))).day <= 7: return False
    if tt.get("days") == "weekday": return wd < 5                # 토·일 운행 안 함 (공휴일은 날짜 자료가 없어 안내 글로만)
    return True


def board_sched(route, a, b=None, after_min=0.0):
    """시간표가 있는 노선: a 번째 정류장에서 (지금 + after_min분 뒤부터) 탈 수 있는 버스 시각, b 번째 정류장 도착 시각.
    시간표가 없거나 이 방향·정류장이 시간표 구간 밖이면 None"""
    tt, d = _tt_dir(route)
    if not d: return None
    mat = _tt_matrix(route, d)
    notes = d.get("trip_notes") or []
    trips = []
    wkend = _weekend()
    for k, (ta, exact) in enumerate(mat[a]):
        if ta is None: continue
        nt = notes[k] if k < len(notes) else ""
        if wkend and re.search(r"(토|주말)[^,]{0,12}(운행|운영)\s*안", nt): continue     # 이 회차만 주말에 안 다님
        tb = mat[b][k][0] if b is not None else None
        if b is not None and (tb is None or tb <= ta): continue      # 내릴 정류장까지 안 가는 회차(예: '한라병원까지만 감')
        trips.append({"dep": ta, "arr": tb, "exact": exact, "note": notes[k] if k < len(notes) else ""})
    if not trips: return None
    trips.sort(key=lambda t: t["dep"])
    today = _runs_today(tt)
    now = _now_kst_min() + after_min
    nxt = [t for t in trips if t["dep"] >= now - 1] if today else []
    first = nxt[0] if nxt else None
    return {"as_of": d.get("as_of") or tt.get("as_of"), "note": tt.get("note"), "operator": tt.get("operator"),
            "weekday_only": tt.get("days") == "weekday", "runs_today": today, "exact": all(t["exact"] for t in trips),
            "times": [_hhmm(round(t["dep"])) + (f"({t['note']})" if t["note"] else "") for t in trips],
            "next": [_hhmm(round(t["dep"])) for t in nxt],
            "wait_min": max(0, int(round(first["dep"] - now))) if first else None,
            "ride_min": int(round(first["arr"] - first["dep"])) if first and first["arr"] is not None and first["arr"] > first["dep"] else None,
            "trips_per_day": len(trips)}


# [2026-12-23] 같은 버스를 앞 정류장에서 탈 수 있으면 그쪽을 고름
#  왜: 세컨드밀(제주버스터미널 바로 옆) → 렛츠런파크에서, 253번이 터미널에서 출발하는데도
#      다음 정류장 동산교까지 걸어가라고 했음. 어림 계산으로 0.7분 빨랐을 뿐인데, 버스를 쫓아가는 셈이라 놓칠 수 있고
#      앉아 가기도 어려움 → 버스가 처음 출발하는 정류장(터미널 등)은, 걷는 거리가 거의 같고(150m 안)
#      어림 시간 차이가 3분 안이면 그곳에서 타기. 중간 정류장끼리는 예전처럼 더 빠른 곳
BOARD_EARLY_MIN = 3.0
BOARD_EARLY_WALK_M = 150


def _better_board(rank, route, pa, w1, cur):
    """같은 번호 버스 후보 중 지금 것(rank, route, pa, w1)이 지금까지 고른 cur 보다 나은지"""
    if cur["route"].get("id") == route.get("id") and cur.get("_pa") is not None:
        if pa == 0 and cur["_pa"] > 0 and w1 <= cur["walk1_m"] + BOARD_EARLY_WALK_M:
            return rank < cur["rank"] + BOARD_EARLY_MIN       # 출발 정류장: 조금 느려도 고름
        if cur["_pa"] == 0 and pa > 0 and w1 + BOARD_EARLY_WALK_M >= cur["walk1_m"]:
            return rank < cur["rank"] - BOARD_EARLY_MIN       # 이미 출발 정류장을 골랐으면, 확실히 빠를 때만 바꿈
    return rank < cur["rank"]


def plan(s_lat, s_lng, e_lat, e_lng, route_no=None, max_options=3, radii=None):
    """출발지 → (걸어서) 탈 정류장 → 버스 → 내릴 정류장 → (걸어서) 목적지. 환승 없는 경우만.
    route_no 를 주면 그 번호 버스만 봄. 반환: 좋은 순서대로 안을 최대 max_options개"""
    if not BUS.get("ready"): return []
    want = _norm_no(route_no) if route_no else None
    best = {}
    for radius in (radii or NEAR_STOP_M):      # radii: [2026-12-23] 오래 걸릴 때 '조금 더 걸어서 타는 다른 버스'를 찾을 때만 넓게
        near_s, near_e = _near(s_lat, s_lng, radius), _near(e_lat, e_lng, radius)
        if not near_s or not near_e: continue
        e_walk = dict(near_e)
        for sid, w1 in near_s:
            for ri, pa in BUS["at"].get(sid, []):
                r = BUS["routes"][ri]
                if want and _norm_no(r["no"]) != want: continue
                if _norm_no(r["no"]) in DISCONTINUED: continue
                if _no_board(r["stops"][pa]): continue
                has_tt = _norm_no(r["no"]) in TIMETABLES
                for pb, s2 in enumerate(r["stops"][pa + 1:], pa + 1):
                    w2 = e_walk.get(s2["id"])
                    if w2 is None or _no_alight(s2): continue
                    ride = _ride_m(r, pa, pb)
                    # 걷는 시간(분속 67m) + 타고 가는 시간(버스 종류별 속도) + 기다림(배차 간격의 절반)
                    wait, _ = _wait_min(r)
                    ride_t = _ride_min_est(ride, pb - pa)
                    off = off_hours(r["no"])
                    bs = board_sched(r, pa, pb, after_min=w1 / 67.0) if has_tt else None
                    if bs:      # 시간표가 있으면 다음 버스까지 실제로 기다리는 시간과 시간표상 타는 시간
                        off = bs["wait_min"] is None
                        if not off: wait = bs["wait_min"]
                        if bs["ride_min"]: ride_t = bs["ride_min"]
                    cost = (w1 + w2) / 67.0 + ride_t + wait
                    rank = cost + (OFF_HOURS_PENALTY_MIN if off else 0)
                    key = r["no"]
                    if key not in best or _better_board(rank, r, pa, w1, best[key]):
                        best[key] = {"cost": cost, "rank": rank, "route": r, "board": r["stops"][pa], "alight": s2,
                                     "n_stops": pb - pa, "walk1_m": int(w1), "walk2_m": int(w2), "ride_m": int(ride),
                                     "_bs": bs, "_off": off, "_wait": wait, "_pa": pa}
        if best: break
    opts = sorted(best.values(), key=lambda o: o["rank"])[:max_options]
    for o in opts:
        m = _ride_min_est(o["ride_m"], o["n_stops"])
        o["ride_min"] = max(1, int(round(m)))
        o["ride_min_range"] = [max(1, int(round(m * RIDE_RANGE[0]))), max(1, int(round(m * RIDE_RANGE[1])))]
        o["wait_min"], o["interval_text"] = _wait_min(o["route"])
        o["kind"] = kind_of(o["route"]["no"])
        o["off_hours"] = o.pop("_off")
        o.pop("_pa", None)
        bs = o.pop("_bs"); wt = o.pop("_wait")
        if bs:
            o["timetable"] = bs
            o["wait_min"] = wt
            o["interval_text"] = f"하루 {bs['trips_per_day']}회"
            if bs["ride_min"]:
                o["ride_min"] = bs["ride_min"]
                o["ride_min_range"] = [bs["ride_min"], int(round(bs["ride_min"] * 1.15)) + 1]
        if o["kind"] not in ("급행", "공항리무진") and o["ride_m"] / max(o["n_stops"], 1) >= 2000:
            o["kind"] = None          # 띄엄띄엄 서는데 종류를 모르는 버스는 번호로 단정하지 않음 (안내책자에 있으면 그 값)
    return opts


# ── [2026-10-30] 한 번 갈아타기 ──────────────────────────────
#  한 번에 가는 버스가 없을 때: 출발지 근처에서 버스 A → (같은 정류장이거나 걸어서 300m 안 정류장) → 버스 B → 목적지 근처
def _no_board(stop):     # 타면 안 되는 정류장: 내리기만 하는 곳, 시스템용 가상 정류장
    n = stop.get("name") or ""
    # [2026-12-23] 시외버스(251·253·282번 등)는 실제로 버스터미널에서 출발하는데, TAGO 는 그 첫 정류장을
    #  '제주버스터미널(가상정류소)'로 적어 둠. 이걸 '타면 안 되는 곳'으로 빼서, 터미널 바로 앞에서도
    #  다음 정류장(동산교 등)까지 걸어가라고 안내했음 → 버스터미널 가상정류소에서는 탈 수 있게 함
    if "버스터미널(가상" in n: return False
    return "하차전용" in n or "가상" in n


def _no_alight(stop):
    return "가상" in (stop.get("name") or "")


TRANSFER_WALK_M = 300          # 갈아탈 때 걸어서 옮겨 갈 수 있는 거리 (길 건너편 정류장 포함)
TRANSFER_PENALTY_MIN = 5       # 갈아타기 자체의 불편(내리고 다시 타기)을 시간으로 어림


def _leg(route, a, b, walk_before, walk_after, start_after_min=0.0):
    """노선 route 를 a 번째 정류장에서 타서 b 번째에서 내리는 한 구간 (plan() 결과와 같은 모양).
    start_after_min: 지금부터 이 구간의 출발 정류장으로 걸어가기 시작할 때까지 걸리는 시간 (갈아탈 때 두 번째 버스용)"""
    ride = _ride_m(route, a, b)
    m = _ride_min_est(ride, b - a)
    rng = [max(1, int(round(m * RIDE_RANGE[0]))), max(1, int(round(m * RIDE_RANGE[1])))]
    wait, iv = _wait_min(route)
    # [2026-11-02] 갈아탈 버스는 '지금'이 아니라 그 정류장에 도착할 무렵에 다니는지로 봄
    off = off_hours(route["no"], (_now_kst_min() + start_after_min + walk_before / 67.0) % 1440)
    bs = board_sched(route, a, b, after_min=start_after_min + walk_before / 67.0) if _norm_no(route["no"]) in TIMETABLES else None
    if bs:
        off = bs["wait_min"] is None
        if not off: wait = bs["wait_min"]
        iv = f"하루 {bs['trips_per_day']}회"
        if bs["ride_min"]:
            m = bs["ride_min"]; rng = [m, int(round(m * 1.15)) + 1]
    kind = kind_of(route["no"])
    if kind not in ("급행", "공항리무진") and ride / max(b - a, 1) >= 2000: kind = None
    out = {"route": route, "board": route["stops"][a], "alight": route["stops"][b], "n_stops": b - a,
           "ride_m": int(ride), "ride_min": max(1, int(round(m))), "ride_min_range": rng,
           "wait_min": wait, "interval_text": iv, "kind": kind, "off_hours": off,
           "walk1_m": int(walk_before), "walk2_m": int(walk_after),
           "cost": walk_before / 67.0 + m + wait + walk_after / 67.0}
    if bs: out["timetable"] = bs
    return out


def plan_transfer(s_lat, s_lng, e_lat, e_lng, max_options=3):
    """한 번 갈아타서 가는 방법. 반환: [{cost, legs: [첫 버스, 두 번째 버스], xfer_walk_m}] 좋은 순"""
    if not BUS.get("ready"): return []
    routes, stops = BUS["routes"], BUS["stops"]
    for radius in NEAR_STOP_M:
        near_s, near_e = _near(s_lat, s_lng, radius), _near(e_lat, e_lng, radius)
        if not near_s or not near_e: continue
        # 두 번째 버스: 목적지 근처 정류장 E 에 서는 노선 → 그 노선에서 E 보다 앞의 정류장 = 갈아탈 수 있는 곳
        second = {}            # 정류장ID → [(노선 인덱스, 탈 위치, 내릴 위치, 내려서 걷는 거리)]
        for eid, w2 in near_e:
            for ri, pb in BUS["at"].get(eid, []):
                if _no_alight(routes[ri]["stops"][pb]) or _norm_no(routes[ri]["no"]) in DISCONTINUED: continue
                for pa in range(max(0, pb - 80), pb):
                    if _no_board(routes[ri]["stops"][pa]): continue
                    second.setdefault(routes[ri]["stops"][pa]["id"], []).append((ri, pa, pb, w2))
        if not second: continue
        best = {}
        # [2026-11-26] 빠르게: 노선 번호 정리와 정류장 사이 거리를 조합마다 다시 계산하지 않음
        #  (시청처럼 버스가 많은 곳은 조합이 190만 개라, 느린 서버에서 이 계산만 20초가 넘게 걸렸음)
        norm = {}
        def nno(ri):
            v = norm.get(ri)
            if v is None: v = norm[ri] = _norm_no(routes[ri]["no"])
            return v
        near_cache = {}      # 내린 정류장 → [(걸어서 갈 수 있는 정류장, 걷는 거리)]
        for sid, w1 in near_s:
            for ri1, pa1 in BUS["at"].get(sid, []):
                r1 = routes[ri1]
                n1 = nno(ri1)
                if _no_board(r1["stops"][pa1]) or n1 in DISCONTINUED: continue
                no1 = r1["no"]
                for pb1 in range(pa1 + 1, min(len(r1["stops"]), pa1 + 81)):
                    t1 = r1["stops"][pb1]
                    if _no_alight(t1): continue
                    # 내린 정류장에서 걸어서 갈 수 있는 정류장들 (자기 자신 포함)
                    walkable = near_cache.get(t1["id"])
                    if walkable is None:
                        p = [t1["lat"] * 111195.0, t1["lng"] * 111195.0 * math.cos(math.radians(BUS["lat0"]))]
                        walkable = []
                        for i in BUS["tree"].query_ball_point(p, r=TRANSFER_WALK_M):
                            t2id = BUS["ids"][i]
                            if t2id in second:
                                walkable.append((t2id, _dist(t1["lat"], t1["lng"], stops[t2id]["lat"], stops[t2id]["lng"])))
                        near_cache[t1["id"]] = walkable
                    ride1 = pb1 - pa1
                    for t2id, xw in walkable:
                        wx = w1 + xw
                        for ri2, pa2, pb2, w2 in second[t2id]:
                            # 빠른 어림 (자세한 계산은 상위 후보만)
                            approx = (wx + w2) / 67.0 + (ride1 + pb2 - pa2) * 1.3
                            key = (no1, routes[ri2]["no"])
                            cur = best.get(key)
                            if cur is not None and cur[0] <= approx: continue
                            if nno(ri2) == n1: continue
                            best[key] = (approx, ri1, pa1, pb1, w1, ri2, pa2, pb2, w2, xw)
        if not best: continue
        cands = []
        for approx, ri1, pa1, pb1, w1, ri2, pa2, pb2, w2, xw in sorted(best.values(), key=lambda x: x[0])[:40]:
            l1 = _leg(routes[ri1], pa1, pb1, w1, 0)
            l2 = _leg(routes[ri2], pa2, pb2, xw, w2, start_after_min=w1 / 67.0 + l1["wait_min"] + l1["ride_min"])
            cost = l1["cost"] + l2["cost"] + TRANSFER_PENALTY_MIN
            rank = cost + OFF_HOURS_PENALTY_MIN * (l1["off_hours"] + l2["off_hours"])
            cands.append({"cost": cost, "rank": rank, "legs": [l1, l2], "xfer_walk_m": int(xw)})
        cands.sort(key=lambda c: c["rank"])
        out, seen = [], set()
        for c in cands:              # 같은 첫 버스·같은 갈아타는 곳만 다른 후보는 하나만
            k = (c["legs"][0]["route"]["no"], c["legs"][1]["route"]["no"])
            if k in seen: continue
            seen.add(k); out.append(c)
            if len(out) >= max_options: break
        return out
    return []


def stops_of_route_near(route_no, lat, lng, k=3):
    """'○○번 타고 노형 가요' → 그 번호 버스 정류장 중 목적지에서 가까운 곳
    (같은 이름 정류장은 길 건너편 방향까지 하나로 묶고, 지나는 방향을 모두 적음)"""
    if not BUS.get("ready"): return []
    want = _norm_no(route_no)
    by_name = {}
    for r in BUS["routes"]:
        if _norm_no(r["no"]) != want: continue
        for s in r["stops"]:
            d = int(_dist(lat, lng, s["lat"], s["lng"]))
            cur = by_name.get(s["name"])
            dirn = f"{r.get('start')} → {r.get('end')}"
            if cur is None or d < cur["dist_m"]:
                by_name[s["name"]] = {**s, "route": r, "dist_m": d,
                                      "directions": sorted(set((cur or {}).get("directions", [])) | {dirn})}
            else:
                cur["directions"] = sorted(set(cur["directions"]) | {dirn})
    return sorted(by_name.values(), key=lambda s: s["dist_m"])[:k]


def route_numbers():
    return sorted({r["no"] for r in BUS.get("routes", [])}) if BUS.get("ready") else []


def route_live_info(route_id):
    """노선의 첫차·막차·배차간격 (그때그때 TAGO 에 물어봄)
    [수정 2026-11-19] TAGO 가 늦게 답하면 버스 안내 전체가 15초 넘게 걸렸음 → 4초만 기다리고, 안 오면 안내책자 시간표로 안내"""
    try:
        items, _ = _items(_get("getRouteInfoIem", _timeout=4, cityCode=BUS.get("city", 39), routeId=route_id))
        return items[0] if items else {}
    except Exception:
        return {}


# ── [2026-10-30] 실시간 도착 정보 (국토교통부 TAGO 버스도착정보, 2026-10-30 활용 승인) ──
#  정류장에 '지금 몇 분 뒤, 몇 정거장 전'에 오는지. 사용자가 버스 안내를 물을 때만 그 정류장 하나를 조회하고,
#  같은 정류장은 30초 동안 다시 묻지 않음(하루 호출 한도 아끼기). 받은 정보는 화면에 보여 주는 데만 쓰고 저장하지 않음
ARR_BASE = "https://apis.data.go.kr/1613000/ArvlInfoInqireService"
ARR_CACHE_SEC = 30
_arr_cache = {}


def arrivals(node_id):
    """정류장 도착 예정 버스 목록 [{route_no, route_id, min, stops_left, lowfloor}] (빨리 오는 순).
    키가 아직 승인 전이거나 TAGO 가 응답하지 않으면 {"ok": False, "reason": ...}"""
    if not node_id: return {"ok": False, "reason": "정류장 ID 없음"}
    now = time.time()
    hit = _arr_cache.get(node_id)
    if hit and now - hit[0] < ARR_CACHE_SEC: return hit[1]
    try:
        r = _http.get(f"{ARR_BASE}/getSttnAcctoArvlPrearngeInfoList", timeout=4,
                      params=dict(serviceKey=_key(), _type="json", cityCode=BUS.get("city", 39), nodeId=node_id, numOfRows=40, pageNo=1))
        try:
            js = r.json()
        except ValueError:      # 키 오류는 json 대신 XML 로 옴 (예: SERVICE_KEY_IS_NOT_REGISTERED_ERROR)
            import re
            m = re.search(r"<returnAuthMsg>(.*?)</returnAuthMsg>|<resultMsg>(.*?)</resultMsg>", r.text or "")
            return {"ok": False, "reason": (m.group(1) or m.group(2)) if m else f"응답 형식 오류 ({r.status_code})"}
        head = (js.get("response") or {}).get("header") or {}
        if head and str(head.get("resultCode")) not in ("00", "0"):
            return {"ok": False, "reason": f"TAGO {head.get('resultCode')}: {head.get('resultMsg')}"}
        items, _ = _items(js)
        buses = []
        for it in items:
            try: sec = int(it.get("arrtime") or 0)
            except (TypeError, ValueError): sec = 0
            buses.append({"route_no": str(it.get("routeno") or "").strip(), "route_id": it.get("routeid"),
                          "min": max(0, int(round(sec / 60))), "stops_left": int(it.get("arrprevstationcnt") or 0),
                          "lowfloor": "저상" in str(it.get("vehicletp") or "")})
        out = {"ok": True, "buses": sorted(buses, key=lambda b: b["min"])}
        _arr_cache[node_id] = (now, out)
        if len(_arr_cache) > 500:          # [2026-11-02] 다른 요청이 동시에 넣어도 안 깨지게 복사본으로 훑음
            for k, v in list(_arr_cache.items()):
                if now - v[0] > ARR_CACHE_SEC: _arr_cache.pop(k, None)
        return out
    except Exception as e:
        return {"ok": False, "reason": f"{type(e).__name__}"}


# ── 함께 쓰는 공공데이터 파일 (data 폴더, 이용허락범위 제한 없음) ──
#  - 제주시내버스노선현황(2025-12-31): 노선별 하루 운행 횟수·배차간격·운행 대수·운행 구간
#  - 저상버스운행노선현황(2024-12-31): 노선별 저상버스(휠체어·유모차 타기 쉬운 버스) 대수
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
ROUTE_STATS, LOWFLOOR, STOP_INFO = {}, {}, {}   # STOP_INFO: 정류소ID → 주변 설명 (예: "에코마트 앞")


def _load_csv_stats():
    import csv, glob, re
    def rows(pattern):
        files = sorted(glob.glob(os.path.join(DATA_DIR, pattern)))
        if not files: return []
        for enc in ("utf-8-sig", "cp949"):
            try:
                with open(files[-1], encoding=enc) as f:
                    return list(csv.DictReader(f))
            except UnicodeDecodeError:
                continue
        return []
    prev = None
    for r in rows("*버스노선현황*.csv"):
        no = re.sub(r"\(.*?\)", "", str(r.get("노선명") or "")).strip()
        if not no: continue
        sec = str(r.get("운행구간") or "").strip()
        m = re.search(r"(\d[\d-]*)\s*노선과 (반대|동일)", sec)
        if m and m.group(1) in ROUTE_STATS:
            sec = ROUTE_STATS[m.group(1)]["section"] + (" (반대 방향)" if m.group(2) == "반대" else "")
        ROUTE_STATS[no] = {"type": r.get("구분"), "section": sec, "km": r.get("거리(km)"),
                           "daily_runs": r.get("1일운행횟수(평일)"), "interval": r.get("배차간격(분)(평일)"),
                           "vehicles": r.get("운행대수(평일)"), "company": r.get("운행업체"),
                           "as_of": r.get("데이터기준일자")}
        prev = no
    for r in rows("*버스정류소현황*.csv"):
        sid = re.sub(r"\D", "", str(r.get("정류소아이디") or ""))
        if sid: STOP_INFO[sid] = str(r.get("위치정보(주변설명)") or "").strip()
    for r in rows("*저상버스*.csv"):
        try: n = int(r.get("저상버스대수") or 0)
        except ValueError: n = 0
        for no in str(r.get("노선정보") or "").split("+"):
            no = no.strip()
            if no and re.match(r"^\d", no):
                LOWFLOOR[no] = n
    if ROUTE_STATS or LOWFLOOR:
        print(f"🚌 [버스] 노선현황 {len(ROUTE_STATS)}개, 저상버스 노선 {len(LOWFLOOR)}개 불러옴 (공공데이터 파일)")


# [2026-11-02] 노선별 첫차·막차·배차간격·구분 (제주특별자치도 버스노선 안내책자 2024-03-04 판에서 옮김)
#  노선현황 파일(제주시 65개 노선)에 없는 급행·서귀포·읍면 노선의 기다리는 시간과 첫차·막차를 채우는 데 씀.
#  2024년 3월 기준이라 그 뒤 바뀐 노선은 다를 수 있음 → 실시간 정보(TAGO)가 있으면 그것을 먼저 씀
SCHEDULE, SCHEDULE_AS_OF = {}, None
try:
    with open(os.path.join(DATA_DIR, "bus_route_schedule.json"), encoding="utf-8") as _f:
        _sj = json.load(_f)
    SCHEDULE, SCHEDULE_AS_OF = _sj.get("routes", {}), _sj.get("as_of")
    print(f"🚌 [버스] 노선 안내책자 시간표 {len(SCHEDULE)}개 노선 불러옴 ({SCHEDULE_AS_OF} 기준)")
except FileNotFoundError:
    pass
except Exception as _e:
    print(f"⚠️ [버스] 노선 안내책자 시간표를 읽지 못했어요: {_e}")


# [2026-10-30] 정류장 이름 번역 (제주특별자치도_버스정류장외국어번역정보_20240905, 이용허락범위 제한 없음)
#  정류장번호(TAGO ID 의 숫자 부분) → 중국어·영어 이름. 중국어·영어로 적은 정류장 이름 → 한국어 이름 찾기에도 씀
STOP_I18N, FOREIGN_TO_KO = {}, {}
try:
    with open(os.path.join(DATA_DIR, "bus_stop_names_i18n.json"), encoding="utf-8") as _f:
        STOP_I18N = json.load(_f).get("stops", {})
    for _v in STOP_I18N.values():
        for _k in ("zh", "en"):
            if _v.get(_k): FOREIGN_TO_KO.setdefault(_v[_k].strip().lower(), _v["ko"])
    print(f"🚌 [버스] 정류장 이름 번역 {len(STOP_I18N)}개 불러옴")
except Exception as _e:
    print(f"⚠️ [버스] 정류장 이름 번역 파일을 읽지 못했어요: {_e}")


def stop_names(stop_id):
    """정류장 ID → {"zh": 중국어 이름, "en": 영어 이름} (번역 자료에 있을 때만)"""
    import re
    v = STOP_I18N.get(re.sub(r"\D", "", str(stop_id or ""))) or {}
    return {k: v[k] for k in ("zh", "en") if v.get(k)}


def stop_from_foreign(text):
    """중국어·영어로 적은 정류장 이름 → 그 정류장 {name(한국어), lat, lng}. 카카오 검색에 정류장 이름을 그대로 넣으면
    '제주국제공항(600번)'처럼 괄호가 붙은 이름을 못 찾는 경우가 있어서, 정류장 좌표를 바로 씀"""
    import re
    t = str(text or "").strip().lower()
    t2 = t.removesuffix("站").removesuffix(" bus stop").strip()
    if not t or not t2: return None      # [2026-11-26] 빈칸을 넣으면 번역이 비어 있는 정류장과 '같다'고 보고 엉뚱한 정류장을 돌려줬음
    nums = [k for k, v in STOP_I18N.items() if any(str(v.get(x) or "").strip().lower() in (t, t2) for x in ("zh", "en") if str(v.get(x) or "").strip())]
    if not nums or not BUS.get("ready"): return None
    for sid, s in BUS["stops"].items():
        if re.sub(r"\D", "", sid) in nums:
            return {"name": STOP_I18N[re.sub(r"\D", "", sid)]["ko"] + " 정류장", "lat": s["lat"], "lng": s["lng"]}
    return None


def stop_by_name(text):
    """한국어 정류장 이름과 똑같은 정류장 {name, lat, lng} (예: '예초리'). 양쪽 정류장이 있으면 가운데 점.
    '예초리'처럼 마을 이름을 장소 검색에 넣으면 그 마을 안 아무 관광지가 먼저 나오는 경우가 있어서 씀"""
    import re
    q = re.sub(r"\s+", "", str(text or ""))
    if not q or not BUS.get("ready"): return None
    hit = [s for s in BUS["stops"].values() if re.sub(r"\s+|\[.\]$", "", s.get("name") or "") == q]
    if not hit: return None
    return {"name": f"{q} 정류장", "lat": sum(s["lat"] for s in hit) / len(hit), "lng": sum(s["lng"] for s in hit) / len(hit)}


def ko_from_foreign(text):
    """중국어·영어로 적은 정류장 이름 → 한국어 이름 (정확히 같을 때만). 없으면 None"""
    t = str(text or "").strip().lower()
    if not t: return None
    return FOREIGN_TO_KO.get(t) or FOREIGN_TO_KO.get(t.removesuffix("站").removesuffix(" bus stop").strip())


def stop_landmark(stop_id):
    """정류장 주변 설명 (정류소현황 파일, TAGO 정류장ID 의 숫자 부분으로 맞춤)"""
    import re
    return STOP_INFO.get(re.sub(r"\D", "", str(stop_id or ""))) or None


def route_stats(route_no):
    """노선 번호 → 하루 운행 횟수·배차간격·저상버스 대수 (파일에 있는 것만)"""
    no = _norm_no(route_no)
    out = dict(ROUTE_STATS.get(no) or {})
    if no in LOWFLOOR: out["lowfloor"] = LOWFLOOR[no]
    sc = SCHEDULE.get(no) or {}
    for k in ("first", "last", "interval"):          # 노선현황 파일에 없는 값은 안내책자 값으로
        if sc.get(k) and not out.get(k): out[k] = sc[k]
    if sc: out["schedule_as_of"] = SCHEDULE_AS_OF
    tt = TIMETABLES.get(no)
    if tt:          # 노선별 시간표가 있으면 첫차·막차는 그것으로 (각 방향 출발지 기준)
        deps = [t for d in tt["dirs"] for t in (next(iter(d["stops"].values())) or []) if t]
        if deps:
            out["first"], out["last"] = min(deps), max(deps)
            out["schedule_as_of"] = max((d.get("as_of") or tt.get("as_of") or "") for d in tt["dirs"]) or tt.get("as_of")
            out["timetable"] = True
            if tt.get("note"): out["note"] = tt["note"]
    return out


try:
    _load_csv_stats()
except Exception as _e:
    print(f"⚠️ [버스] 노선현황 파일을 읽지 못했어요: {_e}")
