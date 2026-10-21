"""제주관광빅데이터플랫폼 '법정리 경계'(SHP)를 행정동 경계 GeoJSON 으로 바꾸는 프로그램 (내 컴퓨터에서 한 번만 실행)

사용법:
    pip install pyshp shapely
    python tools/build_tourism_data.py "제주_법정리_제주관광빅데이터플랫폼_20260527기준.shp"

결과: data/tourism/jeju_admin_dong.geojson
  - 법정리 203개를 행정동(읍·면·동) 43개로 합침
  - 서버가 가볍게 읽도록 경계를 약 20m 단위로 단순하게 만듦 (점이 어느 동네인지 찾는 데는 충분)
"""
import json
import os
import sys

import shapefile                      # pyshp
from shapely.geometry import shape, mapping
from shapely.ops import unary_union
from shapely.validation import make_valid


def _round(geom, nd=5):
    """좌표를 소수점 5자리(약 1m)로 줄이고, 줄이다 생긴 꼬임은 바로잡음"""
    gj = json.loads(json.dumps(mapping(geom), default=float), parse_float=lambda s: round(float(s), nd))
    g = make_valid(shape(gj))
    if g.geom_type == "GeometryCollection":      # 선·점 조각은 버리고 면만
        g = unary_union([p for p in g.geoms if p.geom_type in ("Polygon", "MultiPolygon")])
    return g

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "tourism", "jeju_admin_dong.geojson")


def main(shp_path):
    r = shapefile.Reader(shp_path, encoding="utf-8")
    fields = [f[0] for f in r.fields[1:]]
    groups = {}
    for sr in r.iterShapeRecords():
        rec = dict(zip(fields, sr.record))
        key = (rec["city"], rec["admin_dong"], rec["admin_do_1"])
        groups.setdefault(key, []).append(shape(sr.shape.__geo_interface__))
    feats = []
    for (city, code, name), geoms in sorted(groups.items(), key=lambda x: x[0][1]):
        g = _round(unary_union([make_valid(x) for x in geoms]).simplify(0.0002, preserve_topology=True))
        assert g.is_valid, name
        feats.append({"type": "Feature",
                      "properties": {"city": city, "admin_code": code, "name": name, "n_li": len(geoms)},
                      "geometry": json.loads(json.dumps(mapping(g), default=float))})
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fp:
        json.dump({"type": "FeatureCollection",
                   "source": "제주관광빅데이터플랫폼(data.ijto.or.kr) 법정리 경계 (2026-05-27 기준)",
                   "features": feats}, fp, ensure_ascii=False, separators=(",", ":"))
    print(f"행정동 {len(feats)}개 → {OUT} ({os.path.getsize(OUT) / 1024:.0f}KB)")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1])
