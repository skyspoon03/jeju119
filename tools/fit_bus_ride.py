# -*- coding: utf-8 -*-
"""[2026-12-02] 버스 '타는 시간' 어림에 쓰는 두 숫자(bus.RIDE_MIN_PER_KM, bus.RIDE_MIN_PER_STOP)를 시간표에서 다시 구한다.

방법: 시간표가 있는 노선에서, 시각이 적혀 있는 정류장과 그다음 시각이 적혀 있는 정류장 사이를 한 구간으로 보고
      (정류장 사이 직선거리의 합 km, 지나는 정류장 수, 시간표상 걸린 분)을 모은다.
      '어림 ÷ 실제'의 가운데 값이 1 이 되도록(길게 본 것과 짧게 본 것이 반반이 되도록) 두 숫자를 맞춘다.
쓰는 법:  python tools/fit_bus_ride.py      (인터넷을 쓰지 않음. 저장소의 버스 자료와 시간표만 읽음)
버스 자료나 시간표를 새로 받았으면 한 번 돌려 보고, 숫자가 많이 달라졌으면 bus.py 의 두 숫자를 고친다.
"""
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def samples(bus):
    """[(직선거리 합 km, 정류장 수, 시간표상 분, 노선 번호, 버스 종류)] — bus 모듈이 자료를 다 읽은 뒤에 부를 것"""
    out = []
    for r in bus.BUS["routes"]:
        tt, d = bus._tt_dir(r)
        if not d: continue
        mat = bus._tt_matrix(r, d)
        seen = set()
        for k in range(len(mat[0]) if mat else 0):
            exact = [(i, mat[i][k][0]) for i in range(len(mat)) if mat[i][k][0] is not None and mat[i][k][1]]
            for (i0, t0), (i1, t1) in zip(exact, exact[1:]):
                if i1 <= i0 or t1 <= t0 or (i0, i1, round(t1 - t0)) in seen: continue
                seen.add((i0, i1, round(t1 - t0)))
                km = bus._ride_m(r, i0, i1) / bus.ROAD_FACTOR / 1000.0
                if 0.5 <= km <= 60 and 1 <= t1 - t0 <= 180:
                    out.append((km, i1 - i0, t1 - t0, bus._norm_no(r["no"]), bus.kind_of(r["no"])))
    return out


def fit(rows):
    """→ (1km 당 분, 정류장 하나당 분). |log(어림/실제)| 의 합이 가장 작은 값 (어림/실제의 가운데 값이 1 근처가 됨)"""
    from scipy.optimize import minimize
    def loss(c):
        return sum(abs(math.log(max(km * c[0] + n * c[1], 1e-6) / t)) for km, n, t, *_ in rows)
    best = min((minimize(loss, x0, method="Nelder-Mead") for x0 in ([1.3, 0.5], [1.8, 0.3], [1.0, 1.0])), key=lambda r: r.fun)
    return float(best.x[0]), float(best.x[1])


def report(rows, per_km, per_stop):
    """→ (어림/실제의 가운데 값, 가운데 오차 비율)"""
    ratios = sorted((km * per_km + n * per_stop) / t for km, n, t, *_ in rows)
    errs = sorted(abs(x - 1) for x in ratios)
    return ratios[len(ratios) // 2], errs[len(errs) // 2]


if __name__ == "__main__":
    import time
    os.environ.setdefault("KAKAO_API_KEY", "dummy"); os.environ.setdefault("TMAP_API_KEY", "dummy")
    import bus
    bus.load(background=False)
    t0 = time.time()
    while time.time() - t0 < 120 and not bus.BUS.get("ready"): time.sleep(0.3)
    rows = samples(bus)
    a, b = fit(rows)
    mid, err = report(rows, a, b)
    print(f"구간 {len(rows)}개 (노선 {len({r[3] for r in rows})}개)")
    print(f"맞춘 값: 1km 당 {a:.2f}분 + 정류장 하나당 {b:.2f}분  (어림/실제 가운데 값 {mid:.2f}, 가운데 오차 {err * 100:.0f}%)")
    mid0, err0 = report(rows, bus.RIDE_MIN_PER_KM, bus.RIDE_MIN_PER_STOP)
    print(f"지금 bus.py 의 값: {bus.RIDE_MIN_PER_KM}분, {bus.RIDE_MIN_PER_STOP}분  (가운데 값 {mid0:.2f}, 오차 {err0 * 100:.0f}%)")
