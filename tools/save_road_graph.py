# -*- coding: utf-8 -*-
"""[2026-11-26] 제주 '걷는 길' 도로망을 오픈스트리트맵(OSM)에서 받아 작은 파일(data/roads_jeju.npz)로 만든다.

왜: 지금까지 길 자체는 티맵이 준 후보 서너 개 중에서 골랐다. 자체 길찾기 엔진(road_engine.py)이 쓸 도로망이 필요하다.
자료: © OpenStreetMap contributors (ODbL 1.0) — 출처를 밝히면 저장·가공해도 된다 (카카오·티맵 결과와 다름).

만드는 것 (모두 numpy 배열):
  node_lat, node_lng   int32  도(°) × 1e7        — 갈림길·끝점, 그리고 80m마다 끊은 점
  edge_u, edge_v       int32  잇는 두 점의 번호
  edge_len             float32  길이(m)
  edge_cls             uint8  도로 종류 번호 (meta 의 classes 순서)
  edge_name            int32  도로 이름 번호 (names 배열의 순서, 0 = 이름 없음)
  names                문자열 배열  도로 이름 (0번은 빈 문자열)
  geom_off             int32  [E+1]  edge i 의 굽은 모양 = geom_lat/lng[geom_off[i]:geom_off[i+1]] (양 끝점 포함)
  geom_lat, geom_lng   int32  도(°) × 1e7
와 설명 파일 data/roads_jeju.meta.json.

쓰는 법: python tools/save_road_graph.py            (오버패스 서버에서 받음)
        python tools/save_road_graph.py some.json   (이미 받아 둔 오버패스 JSON 으로 만들기 — 시험용)
"""
import json
import math
import os
import sys
import time
from collections import Counter
from datetime import datetime, timezone

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_NPZ = os.path.join(ROOT, "data", "roads_jeju.npz")
OUT_META = os.path.join(ROOT, "data", "roads_jeju.meta.json")
OUT_ERR = os.path.join(ROOT, "data", "roads_jeju.error.txt")

BBOX = (33.10, 126.08, 33.60, 127.00)            # 남, 서, 북, 동 (제주 본섬과 우도·가파도·마라도)
SPLIT_M = 80.0                                   # 한 구간(edge)을 이쯤에서 끊음 (가장 길어도 140m 안팎) → 구간마다 밝기를 따로 매길 수 있음
# 걸을 수 없는 길은 뺌: 자동차전용도로와 그 나들목, 공사 중·계획 중인 길, 걷지 말라고 표시된 길, 사유지
EXCLUDE_HIGHWAY = "motorway|motorway_link|trunk_link|construction|proposed|raceway|bus_guideway|escape|rest_area|services|platform|corridor|elevator|bridleway"
CLASSES = ["footway", "path", "pedestrian", "steps", "living_street", "residential", "service", "track", "unclassified",
           "tertiary", "secondary", "primary", "trunk", "cycleway", "other"]
CLS_OF = {c: i for i, c in enumerate(CLASSES)}
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter",
            "https://overpass.private.coffee/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter"]
QUERY = f"""[out:json][timeout:600][maxsize:1073741824];
way["highway"]["highway"!~"^({EXCLUDE_HIGHWAY})$"]["foot"!~"^(no|private)$"]["access"!~"^(no|private)$"]["area"!="yes"]({BBOX[0]},{BBOX[1]},{BBOX[2]},{BBOX[3]});
out body;
>;
out skel qt;"""


def hav(lat1, lng1, lat2, lng2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return 6371000.0 * 2 * math.asin(math.sqrt(a))


def fetch():
    import requests
    last = None
    for attempt in range(3):
        for url in OVERPASS:
            try:
                print(f"오버패스 요청: {url} (시도 {attempt + 1})", flush=True)
                r = requests.post(url, data={"data": QUERY}, timeout=900, headers={"User-Agent": "jeju119-road-graph/1.0 (student capstone)"})
                if r.status_code != 200:
                    last = f"{url} → HTTP {r.status_code} {r.text[:200]}"
                    print("  실패:", last, flush=True)
                    continue
                js = r.json()
                if len(js.get("elements") or []) < 1000:
                    last = f"{url} → 요소가 너무 적음 ({len(js.get('elements') or [])}) {str(js.get('remark'))[:200]}"
                    print("  실패:", last, flush=True)
                    continue
                return js, url
            except Exception as e:
                last = f"{url} → {type(e).__name__}: {str(e)[:200]}"
                print("  실패:", last, flush=True)
        time.sleep(30 * (attempt + 1))
    raise RuntimeError(f"오버패스 서버에서 받지 못했어요. 마지막 오류: {last}")


def build(js):
    """오버패스 JSON → 그래프 배열. 갈림길·끝점은 그대로 점이 되고, 긴 길은 SPLIT_M 마다 점을 넣어 끊는다."""
    coord = {}
    ways = []
    for el in js.get("elements") or []:
        if el.get("type") == "node":
            coord[el["id"]] = (el["lat"], el["lon"])
        elif el.get("type") == "way" and len(el.get("nodes") or []) >= 2:
            ways.append(el)
    use = Counter()
    for w in ways:
        ns = w["nodes"]
        for n in ns: use[n] += 1
        use[ns[0]] += 1; use[ns[-1]] += 1            # 끝점은 항상 점으로
    node_id = {}                                     # OSM 점 번호 → 우리 점 번호
    nlat, nlng = [], []

    def node_of(key, lat, lng):
        i = node_id.get(key)
        if i is None:
            i = node_id[key] = len(nlat)
            nlat.append(lat); nlng.append(lng)
        return i

    eu, ev, elen, ecls, goff, glat, glng = [], [], [], [], [0], [], []
    ename, names, name_id = [], [""], {"": 0}
    virt = 0
    cls_count = Counter()
    for w in ways:
        tags = w.get("tags") or {}
        hw = tags.get("highway", "")
        base = hw[:-5] if hw.endswith("_link") else hw
        cls = CLS_OF.get(base, CLS_OF["other"])
        nm = str(tags.get("name") or tags.get("name:ko") or "").strip()
        if nm not in name_id:
            name_id[nm] = len(names); names.append(nm)
        nmi = name_id[nm]
        pts = []                                     # (키, lat, lng) — 긴 직선은 SPLIT_M 마다 점을 끼워 넣음
        prev = None
        for n in w["nodes"]:
            c = coord.get(n)
            if c is None: continue
            if prev is not None:
                d = hav(prev[1], prev[2], c[0], c[1])
                if d > SPLIT_M:
                    k = int(math.ceil(d / SPLIT_M))
                    for j in range(1, k):
                        virt += 1
                        pts.append((("v", virt), prev[1] + (c[0] - prev[1]) * j / k, prev[2] + (c[1] - prev[2]) * j / k))
            cur = (n, c[0], c[1])
            pts.append(cur); prev = cur
        if len(pts) < 2: continue
        start = 0
        acc = 0.0
        for i in range(1, len(pts)):
            acc += hav(pts[i - 1][1], pts[i - 1][2], pts[i][1], pts[i][2])
            key = pts[i][0]
            is_last = (i == len(pts) - 1)
            is_junction = (not isinstance(key, tuple)) and use[key] > 1      # 다른 길과 만나는 점 (끼워 넣은 점은 해당 없음)
            is_break = is_last or is_junction or isinstance(key, tuple) or acc >= SPLIT_M * 0.75      # 끼워 넣은 점에서는 항상 끊음
            if not is_break: continue
            if acc < 0.5:                            # 같은 자리의 점 (길이 0) 은 건너뜀
                start = i; acc = 0.0
                continue
            a, b = pts[start], pts[i]
            u, v = node_of(a[0], a[1], a[2]), node_of(b[0], b[1], b[2])
            if u != v:
                eu.append(u); ev.append(v); elen.append(acc); ecls.append(cls); ename.append(nmi)
                for p in pts[start:i + 1]:
                    glat.append(p[1]); glng.append(p[2])
                goff.append(len(glat))
                cls_count[CLASSES[cls]] += 1
            start = i; acc = 0.0
    E7 = 1e7
    arrays = {
        "node_lat": np.round(np.array(nlat) * E7).astype(np.int32), "node_lng": np.round(np.array(nlng) * E7).astype(np.int32),
        "edge_u": np.array(eu, dtype=np.int32), "edge_v": np.array(ev, dtype=np.int32),
        "edge_len": np.array(elen, dtype=np.float32), "edge_cls": np.array(ecls, dtype=np.uint8),
        "edge_name": np.array(ename, dtype=np.int32), "names": np.array(names, dtype=str),
        "geom_off": np.array(goff, dtype=np.int32),
        "geom_lat": np.round(np.array(glat) * E7).astype(np.int32), "geom_lng": np.round(np.array(glng) * E7).astype(np.int32),
    }
    meta = {"nodes": len(nlat), "edges": len(eu), "geom_points": len(glat), "ways": len(ways),
            "total_km": round(float(sum(elen)) / 1000.0, 1), "max_edge_m": round(float(max(elen)), 1) if elen else 0,
            "classes": CLASSES, "class_edges": dict(cls_count), "split_m": SPLIT_M, "bbox": BBOX,
            "named_roads": len(names) - 1, "named_edge_pct": round(sum(1 for x in ename if x) / max(len(ename), 1) * 100, 1),
            "osm_base": (js.get("osm3s") or {}).get("timestamp_osm_base"),
            "license": "© OpenStreetMap contributors, ODbL 1.0 (https://www.openstreetmap.org/copyright)"}
    return arrays, meta


def main():
    try:
        if len(sys.argv) > 1:
            js, src = json.load(open(sys.argv[1], encoding="utf-8")), sys.argv[1]
        else:
            js, src = fetch()
        arrays, meta = build(js)
        if meta["edges"] < 100 and len(sys.argv) <= 1:
            raise RuntimeError(f"도로가 너무 적어요 ({meta['edges']}개). 자료가 잘못 온 것 같아요.")
        meta["source"] = src
        meta["built_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        np.savez_compressed(OUT_NPZ, **arrays)
        meta["file_mb"] = round(os.path.getsize(OUT_NPZ) / 1e6, 2)
        json.dump(meta, open(OUT_META, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        if os.path.exists(OUT_ERR): os.remove(OUT_ERR)
        print("만들었어요:", json.dumps(meta, ensure_ascii=False))
    except Exception as e:
        # 깃허브 자동 실행에서는 기록을 바로 볼 수 없을 때가 있어, 실패 이유를 파일로 남김
        open(OUT_ERR, "w", encoding="utf-8").write(f"{datetime.now(timezone.utc).isoformat()} {type(e).__name__}: {e}\n")
        print("실패:", e)
        sys.exit(0 if os.environ.get("GITHUB_ACTIONS") else 1)


if __name__ == "__main__":
    main()
