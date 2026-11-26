# -*- coding: utf-8 -*-
"""자체 길찾기 엔진: 계산이 맞는지"""
import main
import road_engine

A, B = "33.499621,126.531188", "33.518079,126.526671"
PLACES = [((33.499621, 126.531188), (33.518079, 126.526671)), ((33.5067, 126.4930), (33.5161, 126.5119)), ((33.4590, 126.5610), (33.4780, 126.5440)),
          ((33.2497, 126.5637), (33.2470, 126.5545)), ((33.2540, 126.4126), (33.2450, 126.4110)), ((33.4587, 126.9425), (33.4240, 126.9310)),
          ((33.2170, 126.2510), (33.2000, 126.2900)), ((33.4630, 126.3100), (33.4500, 126.3050)), ((33.1200, 126.2670), (33.1165, 126.2690))]
BETAS = [0, 1, 2, 3, 5, 8, 20]


def lab(a, b, beta, raw=0):
    return main.lab_route(start_xy=f"{a[0]},{a[1]}", end_xy=f"{b[0]},{b[1]}", beta=float(beta), raw=raw)


def test_가중치를_올리면_화면의_어두운_구간은_늘지_않고_길이는_줄지_않는다(pairs):
    todo = PLACES + [(tuple(map(float, r["sxy"].split(","))), tuple(map(float, r["exy"].split(",")))) for r in pairs]
    for a, b in todo:
        outs = [lab(a, b, be) for be in BETAS]
        assert all(o["success"] for o in outs), (a, b, [o.get("code") for o in outs])
        d, k = [o["distance_m"] for o in outs], [o["dark_m"] for o in outs]
        assert all(d[i] >= d[i - 1] for i in range(1, len(d))), ("길이가 줄었음", a, b, d)
        assert all(k[i] <= k[i - 1] for i in range(1, len(k))), ("어두운 구간이 늘었음", a, b, k)
        assert all(o["dark_m"] <= o["distance_m"] for o in outs)


def test_엔진이_재는_어두운_길이도_가중치를_올리면_늘지_않는다():
    for a, b in PLACES:
        outs = [lab(a, b, be, raw=1) for be in BETAS]
        u = [o["unlit_m"] for o in outs]
        assert all(u[i] <= u[i - 1] + 1 for i in range(1, len(u))), (a, b, u)


def test_거꾸로_가도_같은_길이이고_다시_계산해도_같은_결과():
    for a, b in PLACES:
        x, y, z = lab(a, b, 3, raw=1), lab(b, a, 3, raw=1), lab(a, b, 3, raw=1)
        assert abs(x["distance_m"] - y["distance_m"]) <= 1
        assert x["coords"] == z["coords"] and x["dark_m"] == z["dark_m"]


def test_길은_끊기지_않고_직선거리보다_짧을_수_없다():
    for a, b in PLACES:
        o = lab(a, b, 0, raw=1)
        gaps = [main.haversine_distance(p[0], p[1], q[0], q[1]) for p, q in zip(o["coords"], o["coords"][1:])]
        assert max(gaps) <= 300, max(gaps)                                   # 가장 긴 조각은 '길까지 붙이는 거리(300m)' 안
        assert o["distance_m"] >= main.haversine_distance(a[0], a[1], b[0], b[1]) - 1


def test_끊긴_조각에_붙지_않는다():
    """중문의 이 지점은 예전에 다른 길과 안 이어진 조각에 붙어서 길을 못 찾았음"""
    o = lab((33.2540, 126.4126), (33.2450, 126.4110), 2)
    assert o["success"], o
    st = road_engine.ENGINE.status()
    assert st["components"] >= 1 and st["main_component_pct"] > 90


def test_길까지_너무_멀면_후보로_쓰지_않는다():
    E = road_engine.ENGINE
    assert E.route(33.4587, 126.9425, 33.4240, 126.9310, beta=1.0, snap_max=main.ENGINE_SNAP_OK_M) is None
    assert E.last_fail == "snap_too_far"
    assert lab((33.4587, 126.9425), (33.4240, 126.9310), 3)["snap_warning"]


def test_잘못된_입력은_까닭을_말해_준다():
    cases = {"same_point": (A, A), "start_off_road": ("33.60,126.60", "33.5900,126.6100"), "out_of_jeju": (A, "37.55,126.97"),
             "too_far": (A, "33.4587,126.9425"), "bad_xy": ("abc", B)}
    for code, (s, e) in cases.items():
        o = main.lab_route(start_xy=s, end_xy=e, beta=2.0, raw=0)
        assert o["success"] is False and o["code"] == code and o["error"], (code, o)
    assert main.lab_route(start_xy=A, end_xy=B, beta=float("nan"), raw=0)["beta"] == 2.0
    assert main.lab_route(start_xy=A, end_xy=B, beta=-5.0, raw=0)["beta"] == 0.0
    assert main.lab_route(start_xy=A, end_xy=B, beta=999.0, raw=0)["beta"] == 20.0


def test_도로_이름과_꺾는_방향이_나온다():
    o = lab(PLACES[0][0], PLACES[0][1], 3, raw=1)
    assert o["roads"] and any("따라" in s for s in o["steps"])
    assert road_engine._eul("중앙로") == "중앙로를" and road_engine._eul("광양11길") == "광양11길을"
