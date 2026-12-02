# -*- coding: utf-8 -*-
"""자동 시험 준비 (2026-11-26).

인터넷을 전혀 쓰지 않는다. 티맵·카카오는 '가짜'로 바꿔 끼운다:
  - 가짜 티맵: 두 점 사이를 조금 휜 선으로 이어 주고, 길이를 선보다 살짝 짧게 알려 줌(실제 티맵과 비슷하게)
  - 가짜 카카오: 장소 이름 몇 개와, 제주시내에 흩뿌린 편의점 3,000곳·파출소 60곳을 반경 검색으로 돌려줌
가로등·도로망·버스 자료는 저장소에 있는 진짜 자료를 쓴다.

돌리는 법:  pip install pytest httpx  →  pytest -q
"""
import json
import os
import random
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("KAKAO_API_KEY", "dummy")
os.environ.setdefault("TMAP_API_KEY", "dummy")
os.environ["MCP_HTTP"] = os.environ.get("MCP_HTTP", "1")

import requests  # noqa: E402


def _no_network(self, method, url, *a, **k):          # 가짜로 바꾸지 않은 곳에서 인터넷을 쓰려 하면 바로 알 수 있게
    raise RuntimeError(f"시험 중에는 인터넷을 쓰지 않아요: {method} {url}")


requests.sessions.Session.request = _no_network

import main  # noqa: E402
import bus  # noqa: E402
import road_engine  # noqa: E402

H = main.haversine_distance
KNOWN = {"제주시청": (33.499621, 126.531188), "탑동광장": (33.5165, 126.5255), "제주국제공항": (33.5067, 126.4930),
         "성산일출봉": (33.4587, 126.9425), "제주동문시장": (33.51278, 126.52830), "서울역": (37.5547, 126.9707),
         "협재해수욕장": (33.3938, 126.2397), "한림공원": (33.3897, 126.2396), "우도": (33.5050, 126.9550), "마라도": (33.1200, 126.2670),
         "산양큰엉곶": (33.290923, 126.250631), "중문색달해수욕장": (33.245038, 126.411499)}
_rnd = random.Random(11)
STORES = [{"id": f"s{i}", "place_name": f"편의점{i}", "y": 33.47 + _rnd.random() * 0.07, "x": 126.46 + _rnd.random() * 0.12,
           "category_name": "가정,생활 > 편의점"} for i in range(3000)]
POLICE = [{"id": f"p{i}", "place_name": f"시험지구대{i}", "y": 33.47 + _rnd.random() * 0.07, "x": 126.46 + _rnd.random() * 0.12,
           "category_name": "사회,공공기관 > 행정기관 > 경찰서 > 지구대"} for i in range(60)]


class Fake:
    """가짜 티맵·카카오. tmap_down=True 면 티맵이 고장난 것처럼, kakao_calls 는 카카오 검색을 부른 횟수"""
    tmap_down = False
    kakao_walk_on = False      # True 면 가짜 카카오 길찾기가 답함 (단, 진짜처럼 모든 점이 길에서 30m 안일 때만)
    tmap_calls = 0
    kakao_calls = 0
    kakao_walk_calls = 0

    class R:
        def __init__(self, js, code=200): self._js, self.status_code, self.text = js, code, ""
        def json(self): return self._js

    @classmethod
    def post(cls, url, **kw):
        dd = kw.get("data") or {}
        if "pedestrian" not in url: return cls.R({})
        cls.tmap_calls += 1
        if cls.tmap_down: raise ValueError("티맵 고장 흉내")
        x1, y1, x2, y2 = float(dd["startX"]), float(dd["startY"]), float(dd["endX"]), float(dd["endY"])
        via = [tuple(map(float, q.split(","))) for q in str(dd.get("passList") or "").split("_") if "," in q]
        if via:
            nodes = [(x1, y1)] + via + [(x2, y2)]
        else:
            k = {"30": 0.18, "0": 0.10, "4": 0.26, "10": 0.18}.get(str(dd.get("searchOption", "0")), 0.1)
            nodes = [(x1, y1), ((x1 + x2) / 2 - (y2 - y1) * k, (y1 + y2) / 2 + (x2 - x1) * k), (x2, y2)]
        pts = []
        for (ax, ay), (bx, by) in zip(nodes, nodes[1:]):
            pts += [[ax + (bx - ax) * t / 25, ay + (by - ay) * t / 25] for t in range(26)]
        d = int(sum(H(pts[i][1], pts[i][0], pts[i + 1][1], pts[i + 1][0]) for i in range(len(pts) - 1)) * 0.985)
        return cls.R({"features": [
            {"geometry": {"type": "Point", "coordinates": pts[0]}, "properties": {"totalDistance": d, "totalTime": int(d / 1.1), "description": "길을 따라 이동", "name": ""}},
            {"geometry": {"type": "LineString", "coordinates": pts}, "properties": {"name": ""}}]})

    @classmethod
    def get(cls, url, **kw):
        q = kw.get("params") or {}
        if "keyword.json" in url:
            qq = str(q.get("query") or "")
            docs = [{"place_name": k, "y": str(v[0]), "x": str(v[1]), "road_address_name": "제주 어딘가", "category_name": "여행 > 관광,명소",
                     "id": k, "place_url": ""} for k, v in KNOWN.items() if k in qq.replace(" ", "")]
            return cls.R({"documents": docs, "meta": {"is_end": True, "total_count": len(docs)}})
        if "routing/walk" in url:
            cls.kakao_walk_calls += 1
            if not cls.kakao_walk_on: return cls.R({})
            pts = [(float(q["start_y"]), float(q["start_x"]))]
            if q.get("via_x"): pts += list(zip(map(float, q["via_y"].split(",")), map(float, q["via_x"].split(","))))
            pts.append((float(q["end_y"]), float(q["end_x"])))
            if any((road_engine.ENGINE.nearest_road_point(la, lo, 30) is None) for la, lo in pts):
                return cls.R({"status": "START_LINK_NOT_FOUND"})
            path = [[lo, la] for la, lo in pts]
            d = int(sum(H(a[0], a[1], b[0], b[1]) for a, b in zip(pts, pts[1:])) * 1.25)
            return cls.R({"status": "OK", "route": {"properties": {"totalDistance": d, "totalTime": int(d / 1.0)},
                                                    "legs": [{"steps": [{"properties": {"guidance": "길을 따라 이동", "x": path[0][0], "y": path[0][1]}, "path": {"points": path}}]}]}})
        if "category.json" in url:
            cls.kakao_calls += 1
            src = STORES if q.get("category_group_code") == "CS2" else (POLICE if q.get("category_group_code") == "PO3" else [])
            lat, lng, r = float(q["y"]), float(q["x"]), float(q["radius"])
            hit = sorted(((H(lat, lng, d["y"], d["x"]), d) for d in src if H(lat, lng, d["y"], d["x"]) <= r), key=lambda t: t[0])
            pg = int(q.get("page", 1))
            docs = [dict(d, y=str(d["y"]), x=str(d["x"]), distance=str(int(dd)), road_address_name="", place_url="") for dd, d in hit[(pg - 1) * 15: pg * 15]]
            return cls.R({"documents": docs, "meta": {"is_end": pg * 15 >= len(hit), "total_count": len(hit)}})
        return cls.R({"documents": [], "meta": {"is_end": True, "total_count": 0}})


class Req:
    base_url = "https://x.test/"


@pytest.fixture(scope="session", autouse=True)
def client():
    """서버를 실제로 켤 때와 같은 순서로 준비함 (자료 읽기 → 버스 → 도로망 → AI 도구 연결). 그 뒤 바깥 서비스만 가짜로 바꿈"""
    import time
    from fastapi.testclient import TestClient
    main.PUBLIC_BASE_URL = "https://x.test"
    with TestClient(main.app, raise_server_exceptions=False) as c:
        t0 = time.time()
        while time.time() - t0 < 120 and not (road_engine.ENGINE.ready and bus.BUS.get("ready")):
            time.sleep(0.2)
        assert road_engine.ENGINE.ready, road_engine.ENGINE.error
        assert bus.BUS.get("ready"), bus.BUS.get("error")
        bus.arrivals = lambda *a, **k: {"ok": False}
        bus.route_live_info = lambda *a, **k: {}
        main._bus_ride_path = lambda o: None
        main._HTTP.post, main._HTTP.get = Fake.post, Fake.get
        yield c


@pytest.fixture(autouse=True)
def _clean():
    Fake.tmap_down = False
    Fake.kakao_walk_on = False
    main._RATE_HITS.clear()
    main._req_state.lab = None
    main._req_state.lab_betas = None
    yield
    Fake.tmap_down = False


@pytest.fixture(scope="session")
def pairs():
    return json.load(open(os.path.join(os.path.dirname(__file__), "data", "pairs.json"), encoding="utf-8"))


def nav(sxy, exy, purpose, lab=None, **kw):
    """/api/navigate 의 속 함수를 바로 부름"""
    a = dict(request=Req, start="출발", end="도착", purpose=purpose, start_xy=sxy, end_xy=exy, via_xy=None, via_name=None, stops=None,
             loop_minutes=None, variant=0, avoid_roads=None, include_map=0)
    a.update(kw)
    main._new_kcache(); main._req_state.tmap_err = {}; main._req_state.pool_missed = 0
    main._req_state.lab, main._req_state.lab_betas = lab, None
    try:
        return main._navigate_impl(**a)
    finally:
        main._req_state.lab = None
