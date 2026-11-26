# -*- coding: utf-8 -*-
"""서버 보호: 횟수 제한, 잘못된 방식, 보안 머리말, 바깥 길찾기가 멈췄을 때"""
import time

import main
from conftest import Fake, nav

A, B = "33.499621,126.531188", "33.518079,126.526671"
OUT = {"cf-connecting-ip": "203.0.113.7"}          # 바깥에서 온 요청 흉내


def test_보안_머리말과_다른_사이트_허용(client):
    r = client.get("/api/status", headers={"Origin": "https://other.example", "x-forwarded-proto": "https"})
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers.get("referrer-policy")
    assert "strict-transport-security" in r.headers
    assert r.headers.get("access-control-allow-origin") == "*" and "access-control-allow-credentials" not in r.headers


def test_잘못된_방식은_405(client):
    for method, path in (("post", "/api/status"), ("delete", "/api/navigate"), ("put", "/api/lab/route"), ("get", "/api/feedback")):
        r = getattr(client, method)(path)
        assert r.status_code == 405 and r.headers.get("allow"), (method, path, r.status_code)
    assert client.post("/api/feedback", json={}).status_code == 400            # 맞는 방식은 그대로
    assert client.post("/nope").status_code in (404, 405)


def test_긴_입력(client):
    assert client.get("/api/search", params={"q": "a" * 9000}).status_code == 414
    r = client.get("/api/search", params={"q": "가" * 300})
    assert r.status_code == 200 and len(r.json()["error"]) < 200


def test_아이콘과_robots(client):
    assert client.get("/favicon.ico").status_code == 200 and client.get("/robots.txt").status_code == 200


def test_횟수_제한(client, monkeypatch):
    monkeypatch.setattr(main, "ROUTE_RATE_PER_MIN", 5); monkeypatch.setattr(main, "LAB_RATE_PER_MIN", 5)
    q = {"start_xy": A, "end_xy": B}
    codes = [client.get("/api/lab/route", params=q, headers=OUT).status_code for _ in range(8)]
    assert codes == [200] * 5 + [429] * 3
    r = client.get("/api/lab/route", params=q, headers=OUT)
    assert r.json()["rate_limited"] and r.headers["retry-after"] == "60"
    assert client.get("/api/lab/route", params=q, headers={"cf-connecting-ip": "203.0.113.8"}).status_code == 200        # 다른 주소
    assert client.get("/api/lab/route", params=q, headers={**OUT, "x-forwarded-for": "198.51.100.1"}).status_code == 429   # 지어낸 주소로 못 피함
    assert all(client.get("/api/lab/route", params=q).status_code == 200 for _ in range(12))                               # 서버 안에서 부른 요청
    assert all(client.get("/api/lab/route", params=q, headers={**OUT, "x-internal-token": main.INTERNAL_TOKEN}).status_code == 200 for _ in range(12))
    assert all(client.get("/api/status", headers=OUT).status_code == 200 for _ in range(12))                               # 가벼운 주소는 안 셈
    codes = [client.get("/api/search", params={"q": "제주시청"}, headers={"cf-connecting-ip": "203.0.113.9"}).status_code for _ in range(7)]
    assert codes[:5] == [200] * 5 and codes[5:] == [429] * 2


def test_1분이_지나면_풀린다():
    assert main._rate_over("t", limit=2, now=100.0) is False and main._rate_over("t", limit=2, now=101.0) is False
    assert main._rate_over("t", limit=2, now=102.0) is True and main._rate_over("t", limit=2, now=161.5) is False


def test_예비_길찾기_상태는_사용자_입력에_흔들리지_않는다():
    main._kakao_walk_health.update(result="OK", at=time.time())
    main._kakao_walk_mark("START_LINK_NOT_FOUND", about_input=True)
    assert main._kakao_walk_health["result"] == "OK" and main._kakao_walk_health["last_no_route"] == "START_LINK_NOT_FOUND"
    main._kakao_walk_mark("HTTP 401 x")
    assert main._kakao_walk_health["result"].startswith("HTTP 401")
    main._kakao_walk_health.update(result="OK", at=time.time())


def test_티맵과_카카오가_모두_멈춰도_자체_엔진으로_길을_준다():
    Fake.tmap_down = True          # 가짜 카카오 길찾기는 원래 답을 못 줌 → 둘 다 멈춘 상황
    o = nav(A, B, "빠른 길")
    assert o["success"] and "자체 길찾기 엔진" in o["distance_notice"]
    assert nav(A, B, "밝은 길")["success"]
    assert nav(A, B, "밝은 길", via_xy="33.5080,126.5290", via_name="중간")["success"]
    assert nav(A, None, "밝은 길", end=None, loop_minutes=30)["success"]
    o = nav("33.60,126.60", B, "밝은 길")                                     # 바다: 엔진도 길이 없음 → 쉬운 안내
    assert o["success"] is False and "걸을 수 있는 길이 없어요" in o["error"] and "Tmap" not in o["error"]


def test_티맵이_멈추면_카카오로_넘어가고_누가_계산했는지_맞게_적는다():
    Fake.tmap_down = True; Fake.kakao_walk_on = True
    o = nav(A, B, "빠른 길")
    assert o["success"] and o["route_engine"] == "kakao" and "카카오맵" in o["distance_notice"]


def test_길에서_떨어진_출발지도_카카오로_다시_물어서_길을_만든다():
    """성산일출봉(가장 가까운 길까지 267m)에서, 티맵이 멈췄을 때 산책 코스를 못 만들었음"""
    S = "33.4587,126.9425"
    Fake.tmap_down = True; Fake.kakao_walk_on = True
    o = nav(S, None, "밝은 길", end=None, loop_minutes=30)
    assert o["success"] and o["mode"] == "loop", o.get("error")
    import road_engine
    d = road_engine.ENGINE.nearest_road_point(33.4500, 126.9300, 1500)          # 1km쯤 떨어진, 길 위의 한 점
    o = nav(S, f"{d[0]:.6f},{d[1]:.6f}", "빠른 길")
    assert o["success"] and o["route_engine"] == "kakao", o.get("error")
    Fake.kakao_walk_on = False                                   # 카카오까지 멈추면 자체 엔진으로 (꼭짓점이 바다에 찍혀도 가까운 길로 옮김)
    o = nav(S, None, "밝은 길", end=None, loop_minutes=30)
    assert o["success"] and o["mode"] == "loop", o.get("error")
