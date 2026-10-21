"""관광객이 많이 오는 동네 vs 가로등·보안등 수 비교 (공모전 '데이터 분석' 근거용, 내 컴퓨터에서 실행)

    python tools/analyze_lamps_vs_tourists.py

- 동네 경계: 제주관광빅데이터플랫폼 법정리 경계 → data/tourism/jeju_admin_dong.geojson
- 관광객 수: 제주관광공사 방문 패턴 보고서 2026년 10월호(2026년 8월, 이동통신) → data/tourism/region_stats.json
- 가로등·보안등: lamp1.csv(제주시), lamp2.csv(서귀포시)
결과: data/tourism/lamps_vs_tourists.csv  (콘솔에도 요약 출력)
"""
import csv
import json
import os

import pandas as pd
from shapely.geometry import shape, Point
from shapely.strtree import STRtree

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")


def read_csv_any(path):
    for enc in ("utf-8-sig", "cp949"):
        try:
            return pd.read_csv(path, encoding=enc)
        except UnicodeDecodeError:
            continue
    raise ValueError(path)


def lamp_points():
    pts = []
    for fn in ("lamp1.csv", "lamp2.csv"):
        df = read_csv_any(os.path.join(BASE, fn))
        lat = next(c for c in df.columns if "위도" in c)
        lng = next(c for c in df.columns if "경도" in c)
        d = df[[lat, lng]].apply(pd.to_numeric, errors="coerce").dropna()
        for a, b in zip(d[lat], d[lng]):
            if 126.0 < a < 127.5 and 33.0 < b < 34.0:     # 위도·경도가 서로 바뀌어 적힌 줄 (main.py 와 같은 방식으로 바로잡음)
                a, b = b, a
            if 33.0 < a < 34.0 and 126.0 < b < 127.5:
                pts.append((a, b))
    return pts


def main():
    geo = json.load(open(os.path.join(BASE, "data/tourism/jeju_admin_dong.geojson"), encoding="utf-8"))
    stats = json.load(open(os.path.join(BASE, "data/tourism/region_stats.json"), encoding="utf-8"))["regions"]
    names = [f["properties"]["name"] for f in geo["features"]]
    polys = [shape(f["geometry"]) for f in geo["features"]]
    tree = STRtree(polys)
    count = dict.fromkeys(names, 0)
    pts = lamp_points()
    outside = 0
    for lat, lng in pts:
        p = Point(lng, lat)
        hit = next((i for i in tree.query(p) if polys[i].covers(p)), None)
        if hit is None:
            outside += 1
        else:
            count[names[hit]] += 1
    rows = []
    for n in names:
        s = stats[n]
        v = s["visitors_2026_08"]
        rows.append({"행정동": n, "시": s["city"], "가로등_보안등": count[n],
                     "관광객_2026_08": v, "관광객_순위": s["visitors_rank_all"],
                     "관광객1만명당_가로등": round(count[n] / v * 10000, 1) if v else None,
                     "야간도착_순위_18_21": s.get("night_arrival_rank_18_21", ""),
                     "장애인관광객_순위": s.get("disabled_rank", ""),
                     "내비검색_순위": s.get("nav_rank", "")})
    df = pd.DataFrame(rows).sort_values("관광객_순위")
    out = os.path.join(BASE, "data/tourism/lamps_vs_tourists.csv")
    df.to_csv(out, index=False, encoding="utf-8-sig", quoting=csv.QUOTE_MINIMAL)

    print(f"가로등·보안등 {len(pts):,}개 중 {len(pts) - outside:,}개를 동네에 넣음 (경계 밖 {outside}개)")
    top = df[df["관광객_순위"] <= 15]
    med = df["관광객1만명당_가로등"].median()
    print(f"\n관광객 많은 15개 동네 (전체 중앙값: 관광객 1만 명당 가로등 {med}개)")
    print(top[["행정동", "관광객_2026_08", "가로등_보안등", "관광객1만명당_가로등", "야간도착_순위_18_21"]].to_string(index=False))
    night = df[df["야간도착_순위_18_21"] != ""].sort_values("관광객1만명당_가로등")
    print("\n밤(18~21시) 관광객이 많이 가는 10개 동네 — 관광객 대비 가로등 적은 순")
    print(night[["행정동", "야간도착_순위_18_21", "관광객1만명당_가로등"]].to_string(index=False))


if __name__ == "__main__":
    main()
