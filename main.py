import os
import math
import sys
import re
import requests
import bus
import road_engine     # [2026-11-26] 자체 길찾기 엔진 (실험용, /api/navigate 의 lab 값으로만 켜짐)
import tourism_data      # [추가 2026-10-21] 제주관광빅데이터플랫폼 데이터 (동네별 관광 지표·밤 산책·무장애 장소)
from requests.adapters import HTTPAdapter
# [수정 2026-10-15 #40] 카카오·티맵 연결을 매번 새로 만들지 않고 다시 씀 (해외 서버에서 특히 빨라짐)
_HTTP = requests.Session()
_HTTP.mount("https://", HTTPAdapter(pool_connections=8, pool_maxsize=64))
import urllib.parse
import pandas as pd
import numpy as np
from datetime import datetime
from contextlib import asynccontextmanager
from scipy.spatial import cKDTree
from fastapi import FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from concurrent.futures import ThreadPoolExecutor, as_completed

# [수정 2026-10-15 #34] 서버에 올릴 때를 위해: 같은 폴더의 .env 파일이 있으면 읽음 (키를 코드·깃허브에 넣지 않기 위해)
def _load_dotenv(path=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")):
    if not os.path.exists(path): return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line: continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
_load_dotenv()

# API 키 설정 (환경 변수)
KAKAO_API_KEY = os.environ.get("KAKAO_API_KEY", "")
TMAP_API_KEY = os.environ.get("TMAP_API_KEY", "")
KAKAO_JS_KEY = os.environ.get("KAKAO_JS_KEY", "")   # [수정 2026-10-15] 웹 지도(카카오 지도)용 JavaScript 키
# [수정 2026-10-15 #34] 서버 설정 (내 PC에서는 그대로 두면 됨)
HOST = os.environ.get("HOST", "127.0.0.1")              # 서버에 올릴 땐 0.0.0.0
PORT = int(os.environ.get("PORT", "8000"))
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "").rstrip("/")   # 예: https://jeju119.example.com (지도 링크 주소)
MCP_HTTP = os.environ.get("MCP_HTTP", "0") == "1"        # 1이면 같은 서버의 /mcp 주소로 MCP(PlayMCP용)도 열기
TMAP_DAILY_LIMIT = int(os.environ.get("TMAP_DAILY_LIMIT", "0"))   # 0이면 제한 없음. 공개 서버에선 900 정도 권장

# 제주도 전체 읍면동 대표 중심 좌표 매핑 테이블
JEJU_EMD_COORDS = {
    "일도1동": (33.5125, 126.5262), "일도2동": (33.5061, 126.5385),
    "이도1동": (33.5032, 126.5269), "이도2동": (33.4925, 126.5323),
    "삼도1동": (33.5005, 126.5181), "삼도2동": (33.5130, 126.5215),
    "용담1동": (33.5080, 126.5125), "용담2동": (33.5110, 126.5050),
    "건입동": (33.5180, 126.5380), "화북동": (33.5220, 126.5650),
    "삼양동": (33.5230, 126.5850), "봉개동": (33.4880, 126.6020),
    "아라동": (33.4750, 126.5450), "오라동": (33.4900, 126.5150),
    "연동": (33.4900, 126.4900), "노형동": (33.4830, 126.4750),
    "외도동": (33.4900, 126.4350), "이호동": (33.4980, 126.4580),
    "도두동": (33.5080, 126.4680), "애월읍": (33.4610, 126.3280),
    "한림읍": (33.4130, 126.2650), "한경면": (33.3520, 126.1850),
    "조천읍": (33.5350, 126.6320), "구좌읍": (33.5240, 126.8520),
    "성산읍": (33.3850, 126.8800), "표선면": (33.3260, 126.8310),
    "남원읍": (33.2800, 126.7180), "정방동": (33.2450, 126.5650),
    "중앙동": (33.2480, 126.5620), "천지동": (33.2460, 126.5580),
    "효돈동": (33.2620, 126.6180), "영천동": (33.2750, 126.5980),
    "동홍동": (33.2580, 126.5680), "서홍동": (33.2580, 126.5520),
    "대륜동": (33.2450, 126.5120), "대천동": (33.2480, 126.4780),
    "중문동": (33.2520, 126.4320), "예래동": (33.2480, 126.3880),
    "대정읍": (33.2260, 126.2520), "안덕면": (33.2520, 126.3400),
    "추자면": (33.9620, 126.3300), "우도면": (33.5050, 126.9550)
}

# [수정사항 3] 임의 폴백 데이터(SAFE_PATH_HARDCODED_MAP) 원천 삭제

# [수정사항 8] 투영 좌표계 적용 (제주도 중심 위도 기준 근사 변환)
LAT_TO_M = 111195.0
LON_TO_M = 92766.0

def to_meters(lat, lon):
    return float(lat * LAT_TO_M), float(lon * LON_TO_M)

# 전역 공간 트리 및 통계 객체
light_tree = None
safe_path_tree = None
floating_pop_tree = None
bike_tree = None

total_lamps_count = 0
total_safe_paths_count = 0
total_floating_records_count = 0
total_bike_paths_count = 0
bus_routes_count = 0
accident_stats_summary = {}

domestic_population_stats = {}
safe_path_names = [] 
safe_path_coords = []

# [수정 2026-10-14 #16] 카카오에 없는 시설(버스정류장 등)을 공공데이터 파일로 불러와 두는 곳
# 예: LOCAL_POI["bus_stop"] = {"tree": cKDTree(미터 좌표), "items": [{"id","name","category","address","lat","lng"}, ...]}
LOCAL_POI = {}

# [수정 2026-10-14 #20] 공공데이터 파일로 쓸 수 있는 장소 종류
#  - file_keys: 폴더 안 파일 이름에 이 글자가 들어가면 그 종류로 읽음
#  - words: 사용자가 이렇게 말하면 이 종류로 봄
#  - 파일이 일부 지역만 있어도 됨 (예: 화장실은 제주시만). 경로 근처에 파일 데이터가 없으면 카카오 → 티맵으로 자동으로 넘어감
LOCAL_DATASETS = {
    "bus_stop": {"label": "버스정류장", "file_keys": ["정류소", "정류장"],
                 "words": {"정류장", "버스정류장", "정류소", "버스정류소", "버스", "버스정거장", "정거장"},
                 "name_cols": ["정류소명", "정류장명", "정류소 명", "명칭", "이름", "name", "station_nm"]},
    "toilet": {"label": "공중화장실", "file_keys": ["화장실"],
               "words": {"화장실", "공중화장실", "개방화장실", "공공화장실"},
               "name_cols": ["화장실명", "시설명", "명칭", "이름", "name"]},
    "outdoor_gym": {"label": "야외운동기구", "file_keys": ["운동기구"],
                    "words": {"운동기구", "야외운동기구", "운동시설", "야외운동시설"},
                    "name_cols": ["설치장소", "설치장소명", "시설명", "공원명", "명칭", "이름", "name"]},
}

# [수정 2026-10-14 #23] 위치 데이터가 없는 것은 '있을 가능성이 높은 곳'으로 대신 찾음 (안내 문구로 솔직하게 알려줌)
SUBSTITUTE_THEMES = {
    "벤치": ("공원", "벤치 위치 데이터는 없어서, 벤치가 있을 가능성이 높은 공원 기준으로 찾았습니다."),
    "의자": ("공원", "의자(벤치) 위치 데이터는 없어서, 벤치가 있을 가능성이 높은 공원 기준으로 찾았습니다."),
    "쉼터": ("공원", "쉼터 위치 데이터는 없어서, 쉬어 갈 수 있는 공원 기준으로 찾았습니다."),
    "쉴곳": ("공원", "쉴 곳 위치 데이터는 없어서, 쉬어 갈 수 있는 공원 기준으로 찾았습니다."),
    "앉을곳": ("공원", "앉을 곳 위치 데이터는 없어서, 벤치가 있을 가능성이 높은 공원 기준으로 찾았습니다."),
}

def local_dataset_for(word):
    for key, cfg in LOCAL_DATASETS.items():
        if word in cfg["words"] or word == cfg["label"]:
            return key
    return None

# (카카오·티맵 장소 검색 캐시는 요청마다 따로: 아래 _kcache())

def reset_domestic_population_stats():
    global domestic_population_stats
    domestic_population_stats = {
        "내국인-거주": {"records": 0, "total": 0.0, "min_month": None, "max_month": None, "by_month_time": {}},
        "내국인-근무": {"records": 0, "total": 0.0, "min_month": None, "max_month": None, "by_month_time": {}},
        "내국인-방문": {"records": 0, "total": 0.0, "min_month": None, "max_month": None, "by_month_time": {}}
    }

def safe_read_csv(file_path):
    ext = os.path.splitext(file_path)[1].lower()
    if ext in ('.xls', '.xlsx'):
        try:
            return pd.read_excel(file_path)
        except Exception:
            return None

    encodings = ['utf-8-sig', 'utf-8', 'cp949', 'euc-kr']
    for enc in encodings:
        try:
            df = pd.read_csv(file_path, encoding=enc, low_memory=False, on_bad_lines='skip')
            if df is not None and not df.empty:
                return df
        except Exception:
            continue
    return None

def normalize_col_name(col):
    return re.sub(r'[\s_\-\(\)\[\]\{\}:：./]', '', str(col).replace('\ufeff', '')).lower()

def normalize_columns(df):
    df = df.copy()
    df.columns = [str(c).replace('\ufeff', '').strip() for c in df.columns]
    return df

def first_matching_column(df, exact_names=None, contains=None):
    exact_names = exact_names or []
    contains = contains or []
    normalized = {c: normalize_col_name(c) for c in df.columns}

    for target in exact_names:
        nt = normalize_col_name(target)
        for c, nc in normalized.items():
            if nc == nt: return c

    for token in contains:
        nt = normalize_col_name(token)
        for c, nc in normalized.items():
            if nt in nc: return c
    return None

def _parse_coordinate_value(value):
    if pd.isna(value): return np.nan
    if isinstance(value, (int, float, np.integer, np.floating)): return float(value)

    text = str(value).strip().replace(',', '')
    if not text or text.lower() in {'nan', 'none', 'null', '-'}: return np.nan

    try: return float(text)
    except ValueError: pass

    m = re.search(r'([+-]?\d+(?:\.\d+)?)\s*[°도]\s*(\d+(?:\.\d+)?)?\s*[′\'분]?\s*(\d+(?:\.\d+)?)?\s*[″"초]?\s*([NSEW])?', text, flags=re.I)
    if m:
        deg = float(m.group(1))
        minute = float(m.group(2) or 0)
        second = float(m.group(3) or 0)
        val = abs(deg) + minute / 60.0 + second / 3600.0
        direction = (m.group(4) or '').upper()
        if direction in ('S', 'W') or deg < 0: val *= -1
        return val

    nums = re.findall(r'[+-]?\d+(?:\.\d+)?', text)
    if len(nums) == 1:
        try: return float(nums[0])
        except ValueError: pass

    return np.nan

def find_exact_lat_lon_cols(df):
    df = normalize_columns(df)
    lat_exact = ['위도', '위도정보', '위도값', 'lat', 'latitude', 'y좌표', 'ycoord', 'y']
    lon_exact = ['경도', '경도정보', '경도값', 'lon', 'lng', 'longitude', 'x좌표', 'xcoord', 'x']

    lat_col = first_matching_column(df, exact_names=lat_exact, contains=['위도', 'lat', 'y좌표', 'ycoord'])
    lon_col = first_matching_column(df, exact_names=lon_exact, contains=['경도', 'lon', 'lng', 'x좌표', 'xcoord'])

    if not lat_col or not lon_col:
        for c in df.columns:
            vals = df[c].map(_parse_coordinate_value).dropna()
            if len(vals) == 0: continue
            # [2026-11-02] 예전엔 120~140 사이 값만 골라 평균을 내서 위도(33~34) 열을 영영 못 찾았음
            lat_s, lon_s = vals[(vals > 32.5) & (vals < 35)], vals[(vals > 120) & (vals < 140)]
            if len(lat_s) >= len(vals) * 0.8 and 33.0 <= lat_s.mean() <= 34.5 and not lat_col: lat_col = c
            elif len(lon_s) >= len(vals) * 0.8 and 126.0 <= lon_s.mean() <= 127.5 and not lon_col: lon_col = c

    return lat_col, lon_col

def validate_jeju_coordinates(df, return_diagnostics=False):
    if df is None or df.empty:
        empty = pd.DataFrame(columns=['lat', 'lon'])
        return (empty, {'total': 0, 'missing': 0, 'swapped': 0, 'out_of_range': 0, 'valid': 0}) if return_diagnostics else empty

    out = df[['lat', 'lon']].copy()
    out['lat'] = out['lat'].map(_parse_coordinate_value)
    out['lon'] = out['lon'].map(_parse_coordinate_value)

    missing = out['lat'].isna() | out['lon'].isna()
    swapped = ~missing & out['lon'].between(33.0, 34.0, inclusive='neither') & out['lat'].between(126.0, 127.5, inclusive='neither')

    if swapped.any():
        out.loc[swapped, ['lat', 'lon']] = out.loc[swapped, ['lon', 'lat']].to_numpy()

    valid_mask = out['lat'].between(33.0, 34.0, inclusive='neither') & out['lon'].between(126.0, 127.5, inclusive='neither')
    valid = out[valid_mask].dropna().reset_index(drop=True)

    if return_diagnostics:
        return valid, {
            'total': len(out),
            'missing': int(missing.sum()),
            'swapped': int(swapped.sum()),
            'out_of_range': int((~missing & ~valid_mask).sum()),
            'valid': len(valid)
        }
    return valid

def clean_kakao_address_candidates(raw_text):
    raw = str(raw_text).replace('\ufeff', '').strip()
    if not raw: return []
    candidates = []

    def add(value):
        v = re.sub(r'\s+', ' ', str(value)).strip(' ,')
        if v and v not in candidates: candidates.append(v)

    add(raw)
    no_bracket = re.sub(r'\([^)]*\)|\[[^\]]*\]|\{[^}]*\}', ' ', raw)
    add(no_bracket)

    cleaned = re.sub(r'\b\d+(?:층|F|층)?\s*(?:\d+호)?\b', ' ', no_bracket, flags=re.I)
    cleaned = re.sub(r'(?:[가-힣A-Za-z0-9]+(?:빌딩|빌딩동|타워|센터|회관|상가|아파트|오피스텔|호텔|병원|학교|대학교|공원|마트|시장))', ' ', cleaned)
    cleaned = re.sub(r'[^가-힣A-Za-z0-9\s\-,\.]', ' ', cleaned)
    add(cleaned)

    tokens = cleaned.split()
    if len(tokens) >= 2: add(' '.join(tokens[:2]))
    if len(tokens) >= 3: add(' '.join(tokens[:3]))

    base_cands = list(candidates)
    for q in base_cands:
        if not q.startswith('제주'):
            add(f'제주특별자치도 {q}')
            add(f'제주 {q}')

    return candidates[:15]

def _kakao_search(url, headers, query):
    try:
        res = _HTTP.get(url, headers=headers, params={"query": query, "size": 15}, timeout=5)
        return res.json().get('documents', []) if res.status_code == 200 else []
    except Exception:
        return []

def _pick_best_kakao_document(documents):
    valid = []
    for doc in documents:
        try:
            lat, lon = float(doc.get('y')), float(doc.get('x'))
            if 33.0 < lat < 34.0 and 126.0 < lon < 127.5:
                valid.append(doc)
        except Exception:
            continue
    if not valid: return None
    valid.sort(key=lambda d: (0 if d.get('road_address_name') else 1, 0 if d.get('address_name') else 1))
    return valid[0]

def geocode_address_kakao_super(address_str):
    if not KAKAO_API_KEY or not address_str: return None
    raw_text = str(address_str).strip()

    # [수정사항 3] 하드코딩 폴백을 제거하고 순수하게 API를 통해 검증합니다.
    headers = {"Authorization": f"KakaoAK {KAKAO_API_KEY}"}
    address_url = "https://dapi.kakao.com/v2/local/search/address.json"
    keyword_url = "https://dapi.kakao.com/v2/local/search/keyword.json"

    candidates = clean_kakao_address_candidates(address_str)
    for query in candidates:
        docs = _kakao_search(address_url, headers, query)
        doc = _pick_best_kakao_document(docs)
        if doc: return float(doc['y']), float(doc['x'])

        docs = _kakao_search(keyword_url, headers, query)
        doc = _pick_best_kakao_document(docs)
        if doc: return float(doc['y']), float(doc['x'])

    return None

# ---------------------------------------------------------------------------
# [수정 2026-10-14 #2] 안심귀갓길 전용 지오코딩
# 기존에는 자전거도로용 주소 정리 함수(clean_kakao_address_candidates)를 같이 썼는데,
# 이 함수가 '아파트/학교/마트' 같은 건물 이름을 지워버려서
# "아라주공아파트 일대" → "일대" 처럼 의미 없는 검색어만 남고,
# 그 검색어로 제주 아무 곳의 좌표가 잡히는 문제가 있었음.
# → 건물 이름(랜드마크)은 그대로 살리고, '일대/소재/주변' 같은 군더더기만 지움.
# → 찾은 좌표가 주소 속 동 이름이나 관할 지구대에서 너무 멀면(5km 초과) 버림.
# ---------------------------------------------------------------------------
SAFE_PATH_FILLER_WORDS = ['일대', '소재', '주변', '부근', '인근', '일원']
SAFE_PATH_MAX_ANCHOR_DIST_M = 5000.0

def build_safe_path_queries(addr):
    raw = re.sub(r'\s+', ' ', str(addr)).strip()
    queries = []

    def add(q):
        q = re.sub(r'\s+', ' ', str(q)).strip(' ,-')
        # 너무 짧은 검색어(예: "일대", "동")는 엉뚱한 곳이 잡히므로 쓰지 않음
        if len(q.replace(' ', '')) >= 3 and q not in queries:
            queries.append(q)

    inner = re.findall(r'\(([^)]*)\)', raw)          # 괄호 안 랜드마크 (예: 조천초교)
    base = re.sub(r'\([^)]*\)', ' ', raw)
    for w in SAFE_PATH_FILLER_WORDS:
        base = base.replace(w, ' ')
    base = re.sub(r'\s+', ' ', base).strip()

    add(base)
    for t in inner:
        add(t)
    parts = [p for p in re.split(r'\s*-\s*', base) if p]   # "구좌농협하나로마트-구좌파출소"
    if len(parts) > 1:
        for p in parts:
            add(p)
    tokens = base.split()
    if len(tokens) >= 2:                                      # "이도2동 시청대학로" → "시청대학로"
        add(' '.join(tokens[1:]))
    return queries

def _pick_kakao_doc_near(documents, anchor=None, max_dist_m=SAFE_PATH_MAX_ANCHOR_DIST_M):
    for doc in documents:
        try:
            lat, lon = float(doc.get('y')), float(doc.get('x'))
        except Exception:
            continue
        if not (33.0 < lat < 34.0 and 126.0 < lon < 127.5):
            continue
        if anchor and haversine_distance(anchor[0], anchor[1], lat, lon) > max_dist_m:
            continue
        return lat, lon, doc.get('place_name') or doc.get('address_name') or ''
    return None

def geocode_safe_path(addr, station=None):
    """안심귀갓길 주소 1건을 좌표로 바꿈. 성공 시 (lat, lon, 매칭된 장소명, 사용한 검색어), 실패 시 None"""
    if not KAKAO_API_KEY or not addr:
        return None
    headers = {"Authorization": f"KakaoAK {KAKAO_API_KEY}"}
    address_url = "https://dapi.kakao.com/v2/local/search/address.json"
    keyword_url = "https://dapi.kakao.com/v2/local/search/keyword.json"

    # 기준점(anchor): 주소에 동 이름이 있으면 그 동 중심, 없으면 관할 지구대/파출소 위치
    anchor = None
    emd = extract_pure_emd_name(addr)
    if emd:
        anchor = JEJU_EMD_COORDS[emd]
    elif station:
        hit = _pick_kakao_doc_near(_kakao_search(keyword_url, headers, f"제주 {station}"))
        if hit:
            anchor = (hit[0], hit[1])

    for q in build_safe_path_queries(addr):
        for url, query in ((keyword_url, f"제주 {q}"), (address_url, q), (keyword_url, q)):
            hit = _pick_kakao_doc_near(_kakao_search(url, headers, query), anchor)
            if hit:
                return hit[0], hit[1], hit[2], query
    return None

def build_bike_address(addr, is_seogwipo):
    if pd.isna(addr): return ""
    address = re.sub(r"\s+", " ", str(addr)).strip()
    if not address: return ""
    if address.startswith(("제주특별자치도", "제주도")): return address
    city = "서귀포시" if is_seogwipo else "제주시"
    if address.startswith(city): return f"제주특별자치도 {address}"
    return f"제주특별자치도 {city} {address}"

def extract_pure_emd_name(raw_text):
    if pd.isna(raw_text): return None
    text = re.sub(r'\s+', ' ', str(raw_text).strip())
    if not text: return None

    for emd_key in sorted(JEJU_EMD_COORDS.keys(), key=len, reverse=True):
        if emd_key in text: return emd_key

    for token in text.split():
        token = re.sub(r'[,;|/]', '', token).strip()
        if token in JEJU_EMD_COORDS: return token
    return None

def find_emd_column(df):
    exact = ['admd_nm', 'adm_nm', 'emd_nm', '행정동명', '행정동', '읍면동명', '읍면동', '법정동명', '동명', '지역명']
    contains = ['admd_nm', 'adm_nm', 'emd_nm', '행정동', '읍면동', '법정동']
    col = first_matching_column(df, exact_names=exact, contains=contains)
    if col: return col

    best_col, best_score = None, 0
    for c in df.columns:
        sample = df[c].dropna().astype(str).head(2000)
        if sample.empty: continue
        score = sum(1 for v in sample if extract_pure_emd_name(v) is not None)
        if score > best_score: best_col, best_score = c, score
    return best_col

def find_population_value_column(df):
    exact = ['count', 'cnt', 'population', 'pop', '인구수', '유동인구수', '방문자수', '체류인구수', '근무인구수', '거주인구수', '수치']
    contains = ['count', 'cnt', 'population', 'pop', '인구', '방문자', '체류인구', '근무인구', '거주인구']
    return first_matching_column(df, exact_names=exact, contains=contains)

def find_domestic_population_value_column(df):
    exact_columns = ["residence_population_count", "work_population_count", "visit_population_count", "거주인구수", "근무인구수", "방문인구수", "유동인구수"]
    return first_matching_column(df, exact_names=exact_columns, contains=["residence_population_count", "work_population_count", "visit_population_count", "거주인구", "근무인구", "방문인구", "유동인구"])

def parse_population_month(value):
    if pd.isna(value): return None
    digits = re.sub(r"[^0-9]", "", str(value).strip())
    return digits[:6] if len(digits) >= 6 else None

def parse_population_hour(value):
    if pd.isna(value): return None
    match = re.search(r"(\d{1,2})", str(value).strip())
    if not match: return None
    hour = int(match.group(1))
    return f"{hour:02d}시" if 0 <= hour <= 24 else None

def classify_population_file(filename):
    name = filename.lower()
    if '내국인' in name:
        if '거주' in name: return '내국인-거주'
        if '근무' in name: return '내국인-근무'
        if '방문' in name: return '내국인-방문'
        return '내국인'
    if '외국인' in name:
        if '장기' in name: return '외국인-장기체류'
        if '단기' in name: return '외국인-단기체류'
        return '외국인'
    return '기타'

def load_domestic_whole_jeju_population(df, file_name, file_type, value_col):
    global domestic_population_stats
    if df is None or df.empty: return 0

    df = normalize_columns(df)
    month_col = first_matching_column(df, exact_names=["base_year_month", "기준년월"], contains=["base_year_month", "기준년월"])
    time_col = first_matching_column(df, exact_names=["time_range", "시간대"], contains=["time_range", "시간대"])

    if not month_col or not time_col or not value_col:
        print(f"  ⚠️ [내국인 유동인구] {file_name} 필수 컬럼을 찾지 못했습니다.")
        return 0

    work = pd.DataFrame({
        "month": df[month_col].map(parse_population_month),
        "time": df[time_col].map(parse_population_hour),
        "population": pd.to_numeric(df[value_col], errors="coerce")
    }).dropna(subset=["month", "time", "population"])

    if work.empty:
        print(f"  ⚠️ [내국인 유동인구] {file_name} 유효 데이터가 없습니다.")
        return 0

    grouped = work.groupby(["month", "time"], as_index=False)["population"].sum()
    stats = domestic_population_stats[file_type]

    stats["records"] = len(work)
    stats["total"] = float(work["population"].sum())
    stats["min_month"] = work["month"].min()
    stats["max_month"] = work["month"].max()
    stats["by_month_time"] = {}

    for _, row in grouped.iterrows():
        m, t, p = row["month"], row["time"], float(row["population"])
        if m not in stats["by_month_time"]: stats["by_month_time"][m] = {}
        stats["by_month_time"][m][t] = p

    print(f"  👥 [{file_type}] {file_name}: 원본 {len(df):,}행 / 유효 {len(work):,}행 / 합계 {stats['total']:,.1f}")
    return len(work)

def get_domestic_population_context():
    now = datetime.now()
    current_month = now.strftime("%Y%m")
    current_hour = now.hour

    result = {"source_is_realtime": False, "reference_month": None, "reference_time": None, "residence": 0.0, "work": 0.0, "visit": 0.0, "total": 0.0}

    available_months = set()
    for stats in domestic_population_stats.values():
        available_months.update(stats["by_month_time"].keys())

    if not available_months: return result

    reference_month = current_month if current_month in available_months else max(available_months)
    reference_hour = f"{current_hour:02d}시"

    available_times = set()
    for stats in domestic_population_stats.values():
        available_times.update(stats["by_month_time"].get(reference_month, {}).keys())

    if reference_hour not in available_times:
        numeric_times = []
        for time_value in available_times:
            try: numeric_times.append((abs(int(time_value.replace("시", "")) - current_hour), time_value))
            except: pass
        if numeric_times:
            numeric_times.sort()
            reference_hour = numeric_times[0][1]

    residence = domestic_population_stats["내국인-거주"]["by_month_time"].get(reference_month, {}).get(reference_hour, 0.0)
    work = domestic_population_stats["내국인-근무"]["by_month_time"].get(reference_month, {}).get(reference_hour, 0.0)
    visit = domestic_population_stats["내국인-방문"]["by_month_time"].get(reference_month, {}).get(reference_hour, 0.0)

    result.update({"reference_month": reference_month, "reference_time": reference_hour, "residence": float(residence), "work": float(work), "visit": float(visit), "total": float(residence + work + visit)})
    return result

def filter_pure_road_names(raw_name_list):
    clean_roads = []
    road_pattern = re.compile(r'([가-힣0-9A-Za-z]+(?:대로|번길|안길|로|길))$')
    exclude_keywords = ['출발지', '도착지', '보행로', '보행자도로', '길방향', '횡단보도', '육교', '지하도']

    for name in raw_name_list:
        n = str(name).strip()
        if not n or any(ex in n for ex in exclude_keywords): continue
        m = road_pattern.search(n)
        if m:
            clean_name = m.group(1)
            if clean_name not in clean_roads: clean_roads.append(clean_name)
    return clean_roads

def init_spatial_databases():
    global light_tree, safe_path_tree, floating_pop_tree, bike_tree
    global total_lamps_count, total_safe_paths_count, total_floating_records_count, total_bike_paths_count
    global bus_routes_count, accident_stats_summary, safe_path_names, safe_path_coords

    print("\n" + "="*70)
    print("🚀 [Jeju SAFE-119 Engine] 전수 정밀 로더 및 (미터 단위) 공간 DB 구축 중...")
    print("="*70)

    reset_domestic_population_stats()
    base_path = os.path.dirname(os.path.abspath(__file__))
    all_files = os.listdir(base_path)

    lamp_coords, safe_coords_list, bike_coords_list = [], [], []
    emd_counts = {emd: 0 for emd in JEJU_EMD_COORDS.keys()}
    safe_geocode_failed = 0

    for f_name in sorted(all_files):
        f_path = os.path.join(base_path, f_name)
        if not os.path.isfile(f_path) or f_name.startswith('.'): continue
        f_lower = f_name.lower()

        # 1. 가로등
        if any(k in f_lower for k in ['lamp', '가로등', '보안등']):
            df = safe_read_csv(f_path)
            if df is None or df.empty: continue
            lat_c, lon_c = find_exact_lat_lon_cols(df)
            if lat_c and lon_c:
                df_sub = df[[lat_c, lon_c]].copy()
                df_sub.columns = ['lat', 'lon']
                valid, diag = validate_jeju_coordinates(df_sub, return_diagnostics=True)
                print(f"  💡 [가로등] {f_name}: 유효 {len(valid):,}행")
                if not valid.empty: lamp_coords.append(valid)

        # 2. 안심귀갓길 [수정사항 3 반영] 
        elif any(k in f_name for k in ['경찰청', '여성', '안심', '귀갓길']):
            df = safe_read_csv(f_path)
            if df is None or df.empty: continue
            df = normalize_columns(df)
            addr_col = first_matching_column(df, exact_names=['주소', '도로명주소', '지번주소', '위치', '소재지'], contains=['주소', '소재지', '위치'])
            station_col = first_matching_column(df, exact_names=['지구대파출소'], contains=['지구대', '파출소'])
            print(f"  🛡️ [안심귀갓길] 정밀 지오코딩: {f_name}")

            if addr_col:
                # [수정 2026-10-14 #2] 이름과 좌표를 한 묶음(name, lat, lon)으로 관리해서
                # KDTree 순번과 거점 이름 순번이 절대 어긋나지 않게 함
                ok_rows, check_rows = [], []
                for _, row in df.iterrows():
                    addr = str(row[addr_col]).strip()
                    station = str(row[station_col]).strip() if station_col and pd.notna(row[station_col]) else None
                    hit = geocode_safe_path(addr, station)
                    if hit:
                        lat, lon, matched, used_q = hit
                        ok_rows.append((addr, lat, lon))
                        check_rows.append({"주소": addr, "관할": station, "위도": lat, "경도": lon, "매칭장소": matched, "검색어": used_q, "결과": "성공"})
                        print(f"     ✓ {addr} → {matched} ({lat:.5f}, {lon:.5f})")
                    else:
                        safe_geocode_failed += 1
                        check_rows.append({"주소": addr, "관할": station, "위도": None, "경도": None, "매칭장소": None, "검색어": None, "결과": "실패"})
                        print(f"     ✗ {addr} → 좌표를 못 찾아 제외")

                # [2026-11-02] 예전엔 확인용으로 결과(카카오가 준 좌표·장소 이름)를 CSV 파일로 저장했는데,
                #  카카오 검색 결과는 저장하지 않기로 해서 개수만 화면에 남김
                print(f"  🛡️ [안심귀갓길] 좌표 찾음 {len(ok_rows)}곳, 못 찾음 {len(check_rows) - len(ok_rows)}곳")

                if ok_rows:
                    valid_df = pd.DataFrame(ok_rows, columns=['name', 'lat', 'lon'])
                    valid_df = valid_df[valid_df['lat'].between(33.0, 34.0) & valid_df['lon'].between(126.0, 127.5)].reset_index(drop=True)
                    safe_coords_list.append(valid_df[['lat', 'lon']])
                    safe_path_names.extend(valid_df['name'].tolist())
                    safe_path_coords.extend(list(zip(valid_df['lat'], valid_df['lon'])))
                    print(f"  ✅ [안심귀갓길] 구축 완료: {len(valid_df)}개 거점 (매핑 실패: {safe_geocode_failed}건)")

        # 3. 자전거도로 
        elif '자전거' in f_name:
            df = safe_read_csv(f_path)
            if df is None or df.empty: continue
            df = normalize_columns(df)
            is_seogwipo = '서귀포시' in f_name
            lat_c, lon_c = find_exact_lat_lon_cols(df)
            start_col = first_matching_column(df, contains=['기점', '출발'])
            end_col = first_matching_column(df, contains=['종점', '도착'])
            geo_bike = []

            if lat_c and lon_c:
                df_sub = df[[lat_c, lon_c]].copy()
                df_sub.columns = ['lat', 'lon']
                valid = validate_jeju_coordinates(df_sub)
                if not valid.empty: geo_bike.extend(valid[['lat', 'lon']].values.tolist())

            if start_col:
                for _, row in df.iterrows():
                    addr = row.get(start_col)
                    address = build_bike_address(addr, is_seogwipo)
                    if address:
                        coords = geocode_address_kakao_super(address)
                        if coords: geo_bike.append(list(coords))

            if end_col:
                for addr in df[end_col].dropna():
                    address = build_bike_address(addr, is_seogwipo)
                    if address:
                        coords = geocode_address_kakao_super(address)
                        if coords: geo_bike.append(list(coords))

            if geo_bike:
                v_bike = pd.DataFrame(geo_bike, columns=['lat', 'lon'])
                v_bike = validate_jeju_coordinates(v_bike).drop_duplicates().reset_index(drop=True)
                if not v_bike.empty: bike_coords_list.append(v_bike)
                print(f"  🚲 [자전거도로] 공간 거점 {len(v_bike):,}개 로드 완료")

        # 3-1. [수정 2026-10-14 #16·#20] 공공데이터 장소 파일 (버스정류장, 공중화장실 …)
        elif any(any(k in f_name for k in cfg["file_keys"]) for cfg in LOCAL_DATASETS.values()):
            ds = next(k for k, cfg in LOCAL_DATASETS.items() if any(fk in f_name for fk in cfg["file_keys"]))
            cfg = LOCAL_DATASETS[ds]
            df = safe_read_csv(f_path)
            if df is None or df.empty: continue
            df = normalize_columns(df)
            lat_c, lon_c = find_exact_lat_lon_cols(df)
            name_c = first_matching_column(df, exact_names=cfg["name_cols"], contains=cfg["name_cols"])
            addr_c = first_matching_column(df, exact_names=['소재지도로명주소', '도로명주소', '소재지지번주소', '주소', '소재지'],
                                           contains=['도로명주소', '지번주소', '주소', '소재지'])
            if lat_c and lon_c:
                sub = df[[lat_c, lon_c]].copy(); sub.columns = ['lat', 'lon']
                sub['name'] = df[name_c].astype(str) if name_c else cfg["label"]
                sub['addr'] = df[addr_c].astype(str) if addr_c else ""
                sub['lat'] = sub['lat'].map(_parse_coordinate_value)
                sub['lon'] = sub['lon'].map(_parse_coordinate_value)
                sw = sub['lon'].between(33.0, 34.0) & sub['lat'].between(126.0, 127.5)
                if sw.any(): sub.loc[sw, ['lat', 'lon']] = sub.loc[sw, ['lon', 'lat']].to_numpy()
                sub = sub[sub['lat'].between(33.0, 34.0) & sub['lon'].between(126.0, 127.5)].reset_index(drop=True)
                if not sub.empty:
                    prev = LOCAL_POI.get(ds, {"items": []})["items"]
                    items = prev + [{"id": f"{ds}{len(prev) + i}", "name": r['name'], "category": cfg["label"],
                                     "address": "" if r['addr'] == "nan" else r['addr'],
                                     "lat": float(r['lat']), "lng": float(r['lon'])} for i, r in sub.iterrows()]
                    LOCAL_POI[ds] = {"items": items, "tree": cKDTree([to_meters(p['lat'], p['lng']) for p in items])}
                    print(f"  📌 [{cfg['label']}] {f_name}: {len(sub):,}곳 로드 (누적 {len(items):,}곳)")
            else:
                print(f"  ⚠️ [{cfg['label']}] {f_name}: 위도·경도 열을 찾지 못했습니다. (파일에 위도/경도 열이 있어야 합니다)")

        # 4. 시내버스
        elif '버스' in f_name:
            df = safe_read_csv(f_path)
            if df is not None and not df.empty: bus_routes_count = len(df)

        # 5. 교통사고
        elif any(k in f_name for k in ['교통사고', '교차로', '선형', '노인']):
            df = safe_read_csv(f_path)
            if df is not None and not df.empty:
                acc_cnt_col = first_matching_column(df, contains=['사고건수', '사고 건수', '사고'])
                total_accidents = pd.to_numeric(df[acc_cnt_col].astype(str).str.replace(',', '', regex=False), errors='coerce').sum() if acc_cnt_col else 0.0
                accident_stats_summary[f_name] = {"rows": len(df), "total_accidents": int(total_accidents) if math.isfinite(total_accidents) else 0}

        # 6. 유동인구 [수정사항 2 반영] (결측치 c_val=1.0 폴백 완전 제거)
        elif any(k in f_name for k in ['유동인구', '체류', '거주', '근무', '방문', '내국인', '외국인']):
            df = safe_read_csv(f_path)
            if df is None or df.empty: continue
            df = normalize_columns(df)
            emd_col = find_emd_column(df)
            cnt_col = find_population_value_column(df)
            file_type = classify_population_file(f_name)

            if not emd_col:
                if file_type in ["내국인-거주", "내국인-근무", "내국인-방문"]:
                    value_col = find_domestic_population_value_column(df)
                    if value_col:
                        load_domestic_whole_jeju_population(df, f_name, file_type, value_col)
                        total_floating_records_count += len(df)
                continue

            file_mapped_cnt = 0
            for _, row in df.iterrows():
                pure_emd = extract_pure_emd_name(row.get(emd_col))
                if pure_emd in emd_counts:
                    if cnt_col and pd.notnull(row.get(cnt_col)):
                        try:
                            v = float(str(row.get(cnt_col)).replace(',', '').strip())
                            if math.isfinite(v): 
                                emd_counts[pure_emd] += v
                                file_mapped_cnt += 1
                        except: pass

            total_floating_records_count += len(df)
            print(f"  👥 [유동인구] 읍면동 매핑 성공 {file_mapped_cnt:,}행")

    # 미터(Meters) 단위 공간 KDTree 빌드
    if lamp_coords:
        combined_lamp = pd.concat(lamp_coords, ignore_index=True)
        # [수정 2026-10-14 #21] 같은 가로등 파일이 두 번 들어가도(예: lamp1.csv 와 원본 파일) 두 번 세지 않도록 같은 위치는 하나만 남김
        before = len(combined_lamp)
        combined_lamp = combined_lamp.assign(_k1=combined_lamp['lat'].round(6), _k2=combined_lamp['lon'].round(6)) \
                                     .drop_duplicates(subset=['_k1', '_k2'])[['lat', 'lon']].reset_index(drop=True)
        if before != len(combined_lamp):
            print(f"  💡 가로등 중복 제거: {before:,}개 → {len(combined_lamp):,}개 (같은 위치 {before - len(combined_lamp):,}개)")
        meter_lamps = [to_meters(lat, lon) for lat, lon in zip(combined_lamp['lat'], combined_lamp['lon'])]
        light_tree = cKDTree(meter_lamps)
        total_lamps_count = len(combined_lamp)
        print(f"  💡 가로등 미터(m) 단위 KDTree 구축 완료: {total_lamps_count:,}개")

    if safe_coords_list:
        combined_safe = pd.concat(safe_coords_list, ignore_index=True)
        meter_safes = [to_meters(lat, lon) for lat, lon in zip(combined_safe['lat'], combined_safe['lon'])]
        safe_path_tree = cKDTree(meter_safes)
        total_safe_paths_count = len(combined_safe)
        print(f"  🛡️ 안심귀갓길 미터(m) 단위 KDTree 구축 완료: {total_safe_paths_count:,}개")

    if bike_coords_list:
        combined_bike = pd.concat(bike_coords_list, ignore_index=True)
        meter_bikes = [to_meters(lat, lon) for lat, lon in zip(combined_bike['lat'], combined_bike['lon'])]
        bike_tree = cKDTree(meter_bikes)
        total_bike_paths_count = len(combined_bike)
        print(f"  🚲 자전거 미터(m) 단위 KDTree 구축 완료")

    pop_node_coords = []
    emd_pop_stats = {}
    for emd, total_pop in emd_counts.items():
        if total_pop > 0:
            lat, lon = JEJU_EMD_COORDS[emd]
            pop_node_coords.append(to_meters(lat, lon))
            emd_pop_stats[emd] = total_pop

    if pop_node_coords:
        floating_pop_tree = cKDTree(np.array(pop_node_coords))
        print(f"  👥 유동인구 미터 단위 KDTree 맵핑 완료 (총 시계열 {total_floating_records_count:,}행 반영)")

    print("="*70 + "\n")


def _quiet_access_log():
    """[2026-11-27] 서버 접속 기록에서 주소의 물음표 뒤(사용자가 넣은 장소 이름·좌표)를 지움. 어떤 주소를 불렀는지와 결과 번호만 남음"""
    import logging

    class _NoQuery(logging.Filter):
        def filter(self, record):
            try:
                a = record.args
                if isinstance(a, tuple) and len(a) >= 3 and isinstance(a[2], str) and "?" in a[2]:
                    record.args = a[:2] + (a[2].split("?", 1)[0] + "?…",) + a[3:]
            except Exception:
                pass
            return True
    lg = logging.getLogger("uvicorn.access")
    if not any(type(f).__name__ == "_NoQuery" for f in lg.filters): lg.addFilter(_NoQuery())


@asynccontextmanager
async def lifespan(app: FastAPI):
    _quiet_access_log()
    if not KAKAO_API_KEY or not TMAP_API_KEY:
        print("\n❌ [보안 에러] API 키 환경 변수가 설정되지 않았습니다.")
        sys.exit(1)
    init_spatial_databases()
    load_dem()
    bus.load(background=True)        # 버스 노선은 뒤에서 받음 (서버는 바로 켜짐)
    # [2026-11-26] 자체 길찾기 엔진의 도로망을 뒤에서 읽음 (없거나 실패해도 서버는 그대로 켜짐)
    def _engine_boot():
        road_engine.ENGINE.load(light_tree, to_meters, LAT_TO_M, LON_TO_M)
        # [2026-11-26] 미리 한 번 계산해 둠 (서버를 켠 뒤 첫 '밝은 길' 요청만 4초 넘게 걸렸음 — 계산 도구를 처음 불러오는 시간)
        try: road_engine.ENGINE.route(33.499621, 126.531188, 33.5040, 126.5290, beta=1.0)
        except Exception as _ex: print(f"⚠️ [자체 길찾기] 미리 계산 실패: {_ex}")
    threading.Thread(target=_engine_boot, daemon=True).start()
    if _MCP_APP is not None:          # PlayMCP용 /mcp 를 같이 열었으면 MCP 세션 관리자도 함께 켬
        async with _MCP_SERVER.session_manager.run():
            print(f"📌 [MCP] {PUBLIC_BASE_URL or ''}/mcp 주소로 MCP(Streamable HTTP)를 열었어요")
            yield
    else:
        yield

# ---------------------------------------------------------------------------
# [2026-11-26] 서버 보호: 한 곳에서 너무 많이 부르는 것 막기 · 잘못된 방식(POST 등) 알려 주기 · 보안 머리말
#  - 횟수 제한: 길찾기처럼 바깥 서비스(티맵·카카오)를 부르는 주소만, 한 인터넷 주소(IP)에서 1분에 ROUTE_RATE_PER_MIN 번까지.
#    AI 도구(/mcp)와 서버 안에서 스스로 부르는 요청은 세지 않음 (카카오 PlayMCP 는 모든 사용자가 같은 주소로 들어옴).
#    기록은 서버 메모리에만 1분 동안 두고 파일·DB 에 남기지 않음
# ---------------------------------------------------------------------------
import json
import threading
ROUTE_RATE_PER_MIN = int(os.environ.get("ROUTE_RATE_PER_MIN", "60") or 60)
RATE_PATHS = {"/api/navigate", "/api/bus", "/api/trip", "/api/search", "/api/suggest", "/api/places"}
LAB_RATE_PER_MIN = int(os.environ.get("LAB_RATE_PER_MIN", "240") or 240)      # 자체 엔진만 쓰는 주소는 바깥 한도를 안 쓰므로 넉넉히 (밝기 조절 막대용)
MAX_QUERY_BYTES = 8000
# [2026-11-27] 보안 점검: 길찾기 말고도 바깥 서비스를 부르거나 숫자를 세는 주소가 제한 없이 열려 있었음
API_RATE_PER_MIN = int(os.environ.get("API_RATE_PER_MIN", "240") or 240)     # 그 밖의 /api/ 주소 전체 (한 곳에서 1분에)
TAP_RATE_PER_MIN = int(os.environ.get("TAP_RATE_PER_MIN", "60") or 60)       # 지도에서 가게 누르기 (누를 때마다 카카오 검색을 부름)
MCP_RATE_PER_MIN = int(os.environ.get("MCP_RATE_PER_MIN", "240") or 240)     # AI 도구 주소 (/mcp). 카카오 등 여러 사람이 한 주소로 들어오므로 넉넉히
API_MAX_BODY, MCP_MAX_BODY = 16 * 1024, 256 * 1024                           # 보내는 내용(몸통) 크기 한도
RATE_FREE_PATHS = {"/api/status", "/api/bus/status"}                         # 서버가 살아 있는지 보는 주소는 세지 않음
EMBED_OK_PATHS = {"/map", "/zh", "/trip", "/en"}                                             # 숙소·가게 홈페이지에 넣을 수 있다고 안내한 화면 (다른 사이트 안에 넣기 허용)
CSP_ALWAYS = "base-uri 'self'; object-src 'none'; form-action 'self'"
# 아래는 '지켜보기만' 하는 규칙 (막지는 않고 브라우저 개발자 도구에 어긋난 것을 적어 줌). 카카오 지도가 쓰는 주소를 다 확인한 뒤에 막는 규칙으로 올릴 예정
CSP_WATCH = ("default-src 'self'; script-src 'self' 'unsafe-inline' https://dapi.kakao.com https://*.daumcdn.net https://cdn.jsdelivr.net; "
             "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; font-src 'self' data: https://cdn.jsdelivr.net; "
             "img-src 'self' data: blob: https:; connect-src 'self' https://*.kakao.com https://*.daumcdn.net; worker-src 'self' blob:; frame-src 'none'")
_RATE_HITS, _RATE_LOCK = {}, threading.Lock()
# AI 도구(mcp_server.py)가 이 서버를 스스로 부를 때 붙이는 표시. 서버를 켤 때마다 새로 만들어 메모리에만 둠
import secrets
INTERNAL_TOKEN = os.environ.setdefault("INTERNAL_CALL_TOKEN", secrets.token_hex(16))


def _client_ip(headers, client_host=""):
    """요청을 보낸 곳의 주소. 클라우드플레어가 알려 주는 값이 있으면 그것을 씀 (x-forwarded-for 의 앞부분은 보내는 쪽이 지어낼 수 있음)"""
    return ((headers.get("cf-connecting-ip") or headers.get("true-client-ip") or "").strip()
            or (headers.get("x-forwarded-for") or "").split(",")[0].strip() or client_host or "")


def _rate_over(ip, limit=None, now=None):
    import time as _t
    limit = ROUTE_RATE_PER_MIN if limit is None else limit
    if limit <= 0: return False
    now = _t.time() if now is None else now
    with _RATE_LOCK:
        if len(_RATE_HITS) > 5000: _RATE_HITS.clear()
        hits = [t for t in _RATE_HITS.get(ip, ()) if now - t < 60.0]
        if len(hits) >= limit:
            _RATE_HITS[ip] = hits
            return True
        hits.append(now); _RATE_HITS[ip] = hits
        return False


class _Guard:
    def __init__(self, app):
        self.app = app
        self._routes = None

    def _allowed(self, path):
        """이 주소가 받는 방식들 (우리가 만든 주소가 아니면 None)"""
        if self._routes is None:
            self._routes = [(r.path_regex, set(r.methods or ())) for r in app.routes if getattr(r, "methods", None) and getattr(r, "path_regex", None)]
        out = set()
        for rx, ms in self._routes:
            if rx.match(path): out |= ms
        return out or None

    async def _json(self, send, status, body, extra=()):
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        await send({"type": "http.response.start", "status": status,
                    "headers": [(b"content-type", b"application/json; charset=utf-8"), (b"content-length", str(len(raw)).encode()),
                                (b"x-content-type-options", b"nosniff")] + list(extra)})
        await send({"type": "http.response.body", "body": raw})

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        path, method = scope.get("path", ""), scope.get("method", "GET")
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        if len(scope.get("query_string", b"")) > MAX_QUERY_BYTES:
            return await self._json(send, 414, {"success": False, "error": "입력이 너무 길어요. 장소 이름을 짧게 적어 주세요."})
        if method == "GET" and path in USE_PATHS:                # [2026-11-27] 기능별 하루 사용 횟수 (횟수만)
            _use_count(USE_PATHS[path])
        # /api/ 로 시작하는 우리 주소만 살핌 (/mcp 는 같은 주소에 GET 안내와 POST 본체가 따로 있어서 건드리면 안 됨)
        if path.startswith("/api/") and (method not in ("GET", "HEAD", "OPTIONS") or path == "/api/feedback"):
            allowed = self._allowed(path)
            if allowed and method not in allowed and method != "OPTIONS":      # 예전엔 '없는 주소(404)'라고 나왔음
                return await self._json(send, 405, {"success": False, "error": f"이 주소는 {', '.join(sorted(allowed))} 방식으로만 부를 수 있어요."},
                                        [(b"allow", ", ".join(sorted(allowed)).encode())])
        # [2026-11-27] 보내는 내용(몸통)이 너무 크면 받지 않음 (큰 덩어리를 계속 보내 서버 메모리를 채우는 것을 막음)
        if method in ("POST", "PUT", "PATCH"):
            body_max = MCP_MAX_BODY if path.startswith("/mcp") else API_MAX_BODY
            cl = headers.get("content-length", "")
            if cl.isdigit() and int(cl) > body_max:
                return await self._json(send, 413, {"success": False, "error": "보낸 내용이 너무 커요."})
            seen, inner_receive = [0], receive

            async def receive():
                m = await inner_receive()
                if m.get("type") == "http.request":
                    seen[0] += len(m.get("body", b""))
                    if seen[0] > body_max: return {"type": "http.disconnect"}
                return m
        # 횟수 제한: 길찾기(기존) · 밝기 실험 · 지도 누르기 · 그 밖의 /api/ · AI 도구(/mcp). (광고 눌림은 그 주소 안에서 따로 더 엄하게 셈)
        bucket = None
        if (path in RATE_PATHS or path == "/api/lab/route") and method == "GET":
            lab = path == "/api/lab/route"
            bucket = ("lab:" if lab else "", LAB_RATE_PER_MIN if lab else ROUTE_RATE_PER_MIN)
        elif path == "/api/place_at":
            bucket = ("tap:", TAP_RATE_PER_MIN)
        elif path.startswith("/api/") and path not in RATE_FREE_PATHS and method != "OPTIONS":
            bucket = ("api:", API_RATE_PER_MIN)
        elif path.startswith("/mcp") and method == "POST":
            bucket = ("mcp:", MCP_RATE_PER_MIN)
        if bucket:
            client_host = (scope.get("client") or ("", 0))[0]
            forwarded = headers.get("cf-connecting-ip") or headers.get("true-client-ip") or headers.get("x-forwarded-for")
            internal = ((not forwarded and client_host in ("127.0.0.1", "::1", "localhost", "testclient"))
                        or secrets.compare_digest(headers.get("x-internal-token", ""), INTERNAL_TOKEN))
            lim = bucket[1]
            if not internal and _rate_over(bucket[0] + _client_ip(headers, client_host), limit=lim):
                return await self._json(send, 429, {"success": False, "rate_limited": True,
                                                    "error": f"잠깐 사이에 너무 많이 요청했어요 (1분에 {lim}번까지). 1분쯤 뒤에 다시 해 주세요."},
                                        [(b"retry-after", b"60")])
        https = headers.get("x-forwarded-proto", scope.get("scheme", "")) == "https"

        async def snd(m):
            if m.get("type") == "http.response.start":
                hs = list(m.get("headers") or [])
                have = {k.lower() for k, _ in hs}
                for k, v in ((b"x-content-type-options", b"nosniff"), (b"referrer-policy", b"strict-origin-when-cross-origin"),
                             (b"permissions-policy", b"geolocation=(self), camera=(), microphone=(), payment=(), usb=()")):
                    if k not in have: hs.append((k, v))
                if https and b"strict-transport-security" not in have: hs.append((b"strict-transport-security", b"max-age=31536000"))
                # [2026-11-27] 보안 점검에서 빠져 있던 머리말들
                ctype = next((v for k, v in hs if k.lower() == b"content-type"), b"")
                if ctype.startswith(b"text/html"):
                    embed_ok = path in EMBED_OK_PATHS
                    if b"content-security-policy" not in have:        # 다른 사이트가 이 화면을 자기 화면 안에 몰래 끼워 넣는 것(클릭 가로채기)을 막음
                        hs.append((b"content-security-policy", (CSP_ALWAYS + ("" if embed_ok else "; frame-ancestors 'self'")).encode()))
                    if not embed_ok and b"x-frame-options" not in have: hs.append((b"x-frame-options", b"SAMEORIGIN"))
                    if path not in ("/docs", "/redoc") and b"content-security-policy-report-only" not in have:
                        hs.append((b"content-security-policy-report-only", CSP_WATCH.encode()))
                elif path.startswith("/api/") and b"cache-control" not in have:
                    hs.append((b"cache-control", b"no-store"))        # 길·장소 결과를 중간 서버나 브라우저가 붙잡아 두지 않게
                m = dict(m); m["headers"] = hs
            await send(m)
        return await self.app(scope, receive, snd)


app = FastAPI(title="Jeju SAFE-119 Spatial Engine", lifespan=lifespan)
app.add_middleware(_Guard)      # 횟수 제한·보안 머리말 (아래 CORS 가 그 바깥을 감쌈)
# [2026-11-26] allow_credentials 를 껐음: 로그인·쿠키를 쓰지 않는데 '모든 곳 허용 + 인증 정보 허용'으로 돼 있었음 (교과서에 나오는 잘못된 설정)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=False, allow_methods=["*"], allow_headers=["*"])


def haversine_distance(lat1, lon1, lat2, lon2):
    R = 6371000
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi, dlambda = math.radians(lat2 - lat1), math.radians(lon2 - lon1)
    a = math.sin(dphi / 2)**2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2)**2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

def resample_polyline_at_intervals(polyline, interval_m=20.0):
    """[수정사항 4] 누적 거리 기준 일정한 간격 좌표 보간"""
    if not polyline or len(polyline) < 2: return polyline
    dense = [polyline[0]]
    leftover = 0.0
    for i in range(len(polyline) - 1):
        p1, p2 = polyline[i], polyline[i+1]
        dist = haversine_distance(p1[0], p1[1], p2[0], p2[1])
        total_dist = leftover + dist
        while total_dist >= interval_m:
            travel = interval_m - leftover
            ratio = travel / dist if dist > 0 else 0
            lat = p1[0] + (p2[0]-p1[0]) * ratio
            lon = p1[1] + (p2[1]-p1[1]) * ratio
            dense.append([round(lat, 6), round(lon, 6)])
            p1 = [lat, lon]
            dist -= travel
            leftover = 0.0
            total_dist = dist
        leftover = total_dist
    if dense[-1] != polyline[-1]: dense.append(polyline[-1])
    return dense

# [수정 2026-10-14 #3] 요청마다 따로 Tmap 실패 이유를 기억 (동시에 여러 요청이 와도 섞이지 않게)
import threading
_tmap_state = threading.local()


def _set_tmap_error(msg):
    """티맵 실패 이유 저장. 병렬로 부른 경우(_parallel)에도 요청 쪽에서 읽을 수 있게 요청별 상자(_req_state.tmap_err)에도 넣음"""
    _tmap_state.last_error = msg
    box = getattr(_req_state, "tmap_err", None)
    if msg and isinstance(box, dict): box["last"] = msg


def _last_tmap_error():
    box = getattr(_req_state, "tmap_err", None)
    return (box or {}).get("last") or getattr(_tmap_state, "last_error", None)

# [수정 2026-10-15 #34] 티맵 무료 한도(하루 1,000건)를 넘기지 않게 하루 호출 수를 셈 (TMAP_DAILY_LIMIT)
_tmap_quota = {"day": None, "count": 0}
_TMAP_SLOTS = threading.BoundedSemaphore(int(os.environ.get("TMAP_CONCURRENCY", "8")))
_tmap_quota_lock = threading.Lock()
def _tmap_quota_ok():
    if TMAP_DAILY_LIMIT <= 0: return True
    today = datetime.now().strftime("%Y-%m-%d")
    with _tmap_quota_lock:
        if _tmap_quota["day"] != today:
            _tmap_quota.update(day=today, count=0)
        if _tmap_quota["count"] >= TMAP_DAILY_LIMIT:
            return False
        _tmap_quota["count"] += 1
        return True

# ───────── [2026-11-23] 걷는 길 예비: 카카오맵 '도보 경로 조회' (2026-07-21부터 열린 API, 심사 없이 하루 1,000건 무료) ─────────
#  티맵이 길을 주지 못할 때(하루 한도를 다 썼거나, 응답이 없거나, 오류)만 부름. 평소 결과는 그대로 티맵 것.
#  문서: GET https://dapi.kakao.com/v2/routing/walk  (start_x·start_y·end_x·end_y, via_x·via_y 는 쉼표로 5곳까지, route_mode)
#        응답 status == "OK" 일 때 route.properties.totalDistance/totalTime, route.legs[].steps[].path.points = [[x, y], …]
#  받은 길은 이 요청에서만 쓰고 저장하지 않음 (카카오 정책: 실시간 호출만 허용).
#  무료 한도를 넘겨 돈이 나가지 않게 하루 호출 수를 우리 쪽에서도 셈 (KAKAO_WALK_DAILY_LIMIT, 기본 900. 0이면 예비를 끔)
KAKAO_WALK_DAILY_LIMIT = int(os.environ.get("KAKAO_WALK_DAILY_LIMIT", "900"))
_kakao_walk_quota = {"day": None, "count": 0}
_kakao_walk_health = {"result": None, "at": 0.0}      # 마지막으로 불렀을 때 됐는지만 기억 (길 자체는 기억하지 않음). /api/status?check=walk 에서 봄
_KAKAO_WALK_SKIP = ("도로", "경로", "대로", "통로", "진로", "가로", "세로", "바로", "위로", "아래로", "뒤로", "앞으로",
                    "왼쪽길", "오른쪽길", "큰길", "골목길", "샛길", "갈림길", "지름길")
_KAKAO_ROAD_RE = re.compile(r"([가-힣0-9A-Za-z]{1,14}?(?:대로|번길|안길|로|길))(?=(?:을|를|로|으로|에서|에|과|와)?(?:[\s),.·]|$))")


def _kakao_walk_quota_ok():
    if KAKAO_WALK_DAILY_LIMIT <= 0: return False
    today = datetime.now().strftime("%Y-%m-%d")
    with _tmap_quota_lock:
        if _kakao_walk_quota["day"] != today:
            _kakao_walk_quota.update(day=today, count=0)
        if _kakao_walk_quota["count"] >= KAKAO_WALK_DAILY_LIMIT:
            return False
        _kakao_walk_quota["count"] += 1
        return True


def _kakao_walk_mark(result, about_input=False):
    """about_input=True: 카카오는 멀쩡한데 넣은 좌표에 길이 없다는 답(START_LINK_NOT_FOUND 등).
    [2026-11-26] 예전엔 이것도 상태에 그대로 적어서, 누가 바다를 찍으면 10분 동안 예비 길찾기가 고장난 것처럼 보였음"""
    import time as _t
    if about_input:
        _kakao_walk_health.update(last_no_route=str(result)[:80])
        if _kakao_walk_health.get("result") is None: _kakao_walk_health.update(result="OK", at=_t.time())      # 답은 왔으니 살아 있음
        return
    _kakao_walk_health.update(result=str(result)[:160], at=_t.time())


def _fetch_kakao_walk(s_lat, s_lng, e_lat, e_lng, search_option=0, pass_list=""):
    """카카오맵 도보 경로 조회. 티맵 함수와 같은 모양으로 돌려줌: (좌표줄, 거리 m, 시간 초, 도로 이름들, 단계 안내). 못 받으면 None"""
    if not KAKAO_API_KEY or not _kakao_walk_quota_ok(): return None
    # 티맵 옵션 → 카카오 옵션: 10(최단)·30(최단, 계단 제외)은 최단 경로, 나머지(0 추천·4 큰길 우선)는 넓은 길 우선
    params = {"start_x": f"{float(s_lng):.6f}", "start_y": f"{float(s_lat):.6f}", "end_x": f"{float(e_lng):.6f}", "end_y": f"{float(e_lat):.6f}",
              "route_mode": "SHORTEST" if int(search_option or 0) in (10, 30) else "BROAD_FIRST"}
    via = [q.split(",") for q in str(pass_list or "").split("_") if q.count(",") == 1][:5]      # 티맵 형식 "경도,위도_경도,위도"
    if via:
        params["via_x"] = ",".join(v[0].strip() for v in via); params["via_y"] = ",".join(v[1].strip() for v in via)
    try:
        r = _HTTP.get("https://dapi.kakao.com/v2/routing/walk", headers={"Authorization": f"KakaoAK {KAKAO_API_KEY}"}, params=params, timeout=4)
        if r.status_code != 200:
            print(f"⚠️ [걷는 길 예비] 카카오 도보 경로 응답 {r.status_code} {str(getattr(r, 'text', ''))[:120]}")
            _kakao_walk_mark(f"HTTP {r.status_code} {str(getattr(r, 'text', ''))[:120]}")
            return None
        js = r.json()
        if not isinstance(js, dict) or js.get("status") != "OK":
            print(f"⚠️ [걷는 길 예비] 카카오 도보 경로 결과 {js.get('status') if isinstance(js, dict) else type(js).__name__}")
            if isinstance(js, dict) and js.get("status"): _kakao_walk_mark(js.get("status"), about_input=True)
            else: _kakao_walk_mark("응답 모양이 다름")
            return None
        route = js.get("route") or {}
        props = route.get("properties") or {}
        poly, steps, names = [], [], []
        for leg in route.get("legs") or []:
            for st in leg.get("steps") or []:
                sp = st.get("properties") or {}
                pts = (st.get("path") or {}).get("points") or []
                for q in pts:
                    pt = [float(q[1]), float(q[0])]                      # [위도, 경도]
                    if not poly or poly[-1] != pt: poly.append(pt)
                g = str(sp.get("guidance") or "").strip()
                if g and (not steps or steps[-1]["text"] != g):
                    try: la, lo = float(sp.get("y")), float(sp.get("x"))
                    except (TypeError, ValueError): la, lo = (float(pts[0][1]), float(pts[0][0])) if pts else (None, None)
                    if la is not None: steps.append({"text": g, "lat": la, "lng": lo})
                    names += [m for m in _KAKAO_ROAD_RE.findall(g) if m not in _KAKAO_WALK_SKIP and not m.endswith("으로") and len(m) >= 3]
        if len(poly) < 2:
            _kakao_walk_mark("OK인데 길 좌표가 없음")
            return None
        _kakao_walk_mark("OK")
        # [2026-11-26] 카카오는 걷는 시간을 티맵보다 길게 잡아서(분당 약 61m), 카카오로 계산한 날은 '40분 산책'이 51분으로 나왔음
        #  → 같은 거리면 같은 시간이 나오도록 우리 기준 빠르기(분당 70m)로 계산
        _dist = int(props.get("totalDistance") or 0)
        return poly, _dist, int(round(_dist / WALK_SPEED_M_PER_MIN * 60.0)), filter_pure_road_names(names), steps
    except Exception as e:
        print(f"⚠️ [걷는 길 예비] 카카오 도보 경로를 받지 못했어요 ({type(e).__name__})")
        _kakao_walk_mark(f"오류 {type(e).__name__}")
        return None


def fetch_tmap_pedestrian_route_advanced(s_lat, s_lng, e_lat, e_lng, search_option=0, pass_list="", s_loose=False, e_loose=False):
    """걷는 길 한 개 받기: 티맵 먼저, 티맵이 못 주면 카카오맵 도보 경로로 한 번 더, 그래도 안 되면 자체 엔진.
    s_loose·e_loose = 출발·도착이 사람이 고른 곳이 아니라 우리가 찍은 점(산책 코스의 꼭짓점)이라, 길에서 멀어도 가까운 길로 옮겨도 됨"""
    got = _fetch_tmap_walk(s_lat, s_lng, e_lat, e_lng, search_option=search_option, pass_list=pass_list)
    if got and got[0]: return got
    alt = _fetch_kakao_walk(s_lat, s_lng, e_lat, e_lng, search_option=search_option, pass_list=pass_list)
    if alt:
        box = getattr(_req_state, "tmap_err", None)
        if isinstance(box, dict): box["kakao_walk"] = box.get("kakao_walk", 0) + 1      # 이 요청에서 카카오 길을 썼다는 표시 (안내문에 씀)
        return alt
    # [2026-11-26 밤] 카카오는 출발지·도착지·거쳐 가는 점이 길에서 조금만 떨어져 있어도 '길 없음'이라고 답함
    #  (티맵은 알아서 가까운 길에 붙여 줌). 그래서 성산일출봉에서 산책 코스를 못 만들었음.
    #  → 우리 도로망에서 가장 가까운 길 위의 점으로 옮겨서 카카오에 한 번 더 물어봄
    snapped = _snap_points_to_road(s_lat, s_lng, e_lat, e_lng, pass_list, s_loose=s_loose, e_loose=e_loose)
    if snapped:
        (sa, so), (ea, eo), pass_list2 = snapped
        alt = _fetch_kakao_walk(sa, so, ea, eo, search_option=search_option, pass_list=pass_list2)
        if alt:
            box = getattr(_req_state, "tmap_err", None)
            if isinstance(box, dict): box["kakao_walk"] = box.get("kakao_walk", 0) + 1
            return alt
    # [2026-11-26] 티맵도 카카오도 길을 못 주면(하루 한도를 다 썼거나 둘 다 멈췄을 때) 자체 길찾기 엔진으로 계산.
    #  엔진은 바깥 서비스를 부르지 않아서, 바깥 길찾기가 전부 멈춰도 길 안내가 끊기지 않음
    if snapped and (s_loose or e_loose):       # 우리가 찍은 점은 옮긴 자리에서, 사람이 고른 곳은 원래 자리에서 시작
        (sa, so), (ea, eo), _pl = snapped
        own = _fetch_engine_walk(sa if s_loose else s_lat, so if s_loose else s_lng, ea if e_loose else e_lat, eo if e_loose else e_lng, pass_list=_pl)
    else:
        own = _fetch_engine_walk(s_lat, s_lng, e_lat, e_lng, pass_list=(snapped[2] if snapped else pass_list))
    if own:
        box = getattr(_req_state, "tmap_err", None)
        if isinstance(box, dict): box["engine_walk"] = box.get("engine_walk", 0) + 1
        return own
    return got


VIA_SNAP_MAX_M = 1500.0      # 거쳐 가는 점(산책 코스의 꼭짓점 등)은 이 거리 안의 가장 가까운 길로 옮김 (바다·산 위에 찍힐 수 있어서)

def _snap_points_to_road(s_lat, s_lng, e_lat, e_lng, pass_list="", s_loose=False, e_loose=False):
    """출발지·도착지(300m 안)와 거쳐 가는 점(1.5km 안)을 우리 도로망의 가장 가까운 길 위로 옮김
    → ((출발 위도, 경도), (도착 위도, 경도), 거쳐 가는 점들). 옮길 것이 없거나 옮길 수 없으면 None"""
    eng = road_engine.ENGINE
    if not eng.ready: return None
    try:
        S = eng.nearest_road_point(float(s_lat), float(s_lng), VIA_SNAP_MAX_M if s_loose else road_engine.SNAP_MAX_M)
        E = eng.nearest_road_point(float(e_lat), float(e_lng), VIA_SNAP_MAX_M if e_loose else road_engine.SNAP_MAX_M)
        if not S or not E: return None
        vias = []
        for q in str(pass_list or "").split("_"):
            if q.count(",") != 1: continue
            x, y = q.split(",")
            p = eng.nearest_road_point(float(y), float(x), VIA_SNAP_MAX_M)
            if not p: return None
            vias.append(p)
        if max([S[2], E[2]] + [v[2] for v in vias]) < 20.0: return None      # 이미 다 길 위에 있음 → 다시 물어볼 필요 없음
        return (S[0], S[1]), (E[0], E[1]), "_".join(f"{v[1]:.6f},{v[0]:.6f}" for v in vias)
    except Exception:
        return None


def _fetch_engine_walk(s_lat, s_lng, e_lat, e_lng, pass_list=""):
    """자체 엔진으로 가장 짧은 길 (들를 곳이 있으면 차례로 이어 붙임). 티맵 함수와 같은 모양으로 돌려줌. 못 만들면 None"""
    eng = road_engine.ENGINE
    if not ENGINE_FALLBACK or not eng.ready: return None
    try:
        pts = [(float(s_lat), float(s_lng))]
        for q in str(pass_list or "").split("_"):
            if q.count(",") == 1:
                x, y = q.split(","); pts.append((float(y), float(x)))      # 티맵 형식은 "경도,위도"
        pts.append((float(e_lat), float(e_lng)))
        poly, dist, tsec, roads, steps = [], 0, 0, [], []
        for a, b in zip(pts, pts[1:]):
            if haversine_distance(a[0], a[1], b[0], b[1]) < 15: continue
            r = eng.route(a[0], a[1], b[0], b[1], beta=0.0)
            if not r: return None
            poly += r["coords"] if not poly else r["coords"][1:]
            dist += r["distance_m"]; tsec += r["time_sec"]
            roads += [x for x in (r.get("roads") or []) if x not in roads]; steps += r.get("steps") or []
        if len(poly) < 2: return None
        return poly, int(dist), int(tsec), filter_pure_road_names(roads), steps
    except Exception as e:
        print(f"⚠️ [걷는 길 예비] 자체 엔진으로도 만들지 못했어요 ({type(e).__name__}: {e})")
        return None


def _fetch_tmap_walk(s_lat, s_lng, e_lat, e_lng, search_option=0, pass_list=""):
    url = "https://apis.openapi.sk.com/tmap/routes/pedestrian?version=1"
    headers = {"appKey": TMAP_API_KEY, "Content-Type": "application/x-www-form-urlencoded"}
    payload = {
        "startX": str(s_lng), "startY": str(s_lat), "endX": str(e_lng), "endY": str(e_lat),
        "reqCoordType": "WGS84GEO", "resCoordType": "WGS84GEO", "searchOption": str(search_option),
        "startName": "출발", "endName": "도착"
    }
    if pass_list: payload["passList"] = pass_list

    _tmap_state.last_error = None
    if not _tmap_quota_ok():
        _set_tmap_error("오늘 사용할 수 있는 티맵 길찾기 횟수를 모두 썼어요. 내일 다시 시도해 주세요.")
        return None, 0, 0, [], []
    try:
        with _TMAP_SLOTS:      # 한 번에 너무 많이 보내지 않게 (동시에 최대 TMAP_CONCURRENCY개)
            res = _HTTP.post(url, headers=headers, data=payload, timeout=7).json()
        if "features" not in res:
            # [수정 2026-10-14 #3] Tmap이 알려준 실제 실패 이유를 저장 (예: 거리 초과, 키 오류)
            err = res.get("error") if isinstance(res, dict) else None
            msg = (err.get("message") or err.get("code")) if isinstance(err, dict) else None
            _set_tmap_error(msg or "Tmap 응답에 경로 정보가 없습니다.")
        if "features" in res:
            features = res["features"]
            total_dist = features[0]["properties"].get("totalDistance", 0)
            total_time = features[0]["properties"].get("totalTime", 0)
            
            polyline, raw_names, steps = [], [], []
            for f in features:
                geom, props = f.get("geometry", {}), f.get("properties", {})
                if props.get("name"): raw_names.append(props["name"].strip())
                coords = geom.get("coordinates", [])
                if geom.get("type") == "Point":
                    polyline.append([coords[1], coords[0]])
                    # [수정 2026-10-14 #6] Tmap 길안내 문장(예: "중앙로를 따라 120m 이동")을 버리지 않고 보관
                    desc = str(props.get("description") or "").strip()
                    if desc and (not steps or steps[-1]["text"] != desc):
                        steps.append({"text": desc, "lat": coords[1], "lng": coords[0]})
                elif geom.get("type") == "LineString":
                    for c in coords: polyline.append([c[1], c[0]])

            unique_poly = []
            for pt in polyline:
                if not unique_poly or unique_poly[-1] != pt: unique_poly.append(pt)

            return unique_poly, total_dist, total_time, filter_pure_road_names(raw_names), steps
    except requests.exceptions.Timeout:
        _set_tmap_error("Tmap 서버 응답 시간 초과")
        print("⚠️ [Tmap API] 시간 초과")
    except Exception as e:
        _set_tmap_error(f"Tmap 호출 중 오류 ({type(e).__name__})")
        print(f"⚠️ [Tmap API] 예외: {e}")
    return None, 0, 0, [], []

def get_unique_lamps_count(dense_nodes):
    """[수정사항 1] 가로등 고유 ID(인덱스) 기반 중복 집계 제거"""
    if not light_tree or not dense_nodes: return 0
    meter_nodes = [to_meters(lat, lng) for lat, lng in dense_nodes]
    unique_indices = set()
    for pt in meter_nodes:
        unique_indices.update(light_tree.query_ball_point(pt, r=50))
    return len(unique_indices)

# [수정 2026-10-14 #6] 경로를 200m씩 잘라서 가로등이 적은 '어두운 구간'을 찾음
DARK_WINDOW_M = 200.0
DARK_MIN_LAMPS = 5          # 200m 안에 가로등이 5개 미만이면 어두운 구간 (= km당 25개 미만)

def find_dark_sections(polyline, dist_m=None):
    """dist_m = 이 길의 전체 길이(티맵·엔진이 알려 준 값). 주면 어두운 구간의 위치·길이를 그 길이에 맞춤"""
    if not light_tree or not polyline or len(polyline) < 2: return []
    nodes = resample_polyline_at_intervals(polyline, interval_m=20.0)
    per_window = int(DARK_WINDOW_M // 20)
    # [수정 2026-10-16] 위치(출발 후 몇 m)는 점 개수×20m 가 아니라 실제 누적 거리로 (경로 길이보다 커지던 문제)
    cum = [0.0]
    for a, b in zip(nodes, nodes[1:]):
        cum.append(cum[-1] + haversine_distance(a[0], a[1], b[0], b[1]))
    # [2026-11-26] 길 전체 길이는 티맵이 준 숫자, 어두운 구간은 선을 따라 직접 잰 숫자라 서로 조금 달랐음
    #  (중문: 길 1,704m 인데 어두운 구간 1,715m). 같은 자로 맞추고, 길 전체 길이를 넘지 않게 함
    scale = (float(dist_m) / cum[-1]) if (dist_m and cum[-1] > 0) else 1.0
    total = int(dist_m) if dist_m else int(cum[-1])
    sections = []
    for i in range(0, len(nodes), per_window):
        chunk = nodes[i:i + per_window + 1]
        if len(chunk) < 3: continue
        j = min(i + per_window, len(nodes) - 1)
        idx = set()
        for lat, lng in chunk:
            idx.update(light_tree.query_ball_point(to_meters(lat, lng), r=30))
        # [2026-11-26] 200m 가 안 되는 조각(길의 끝부분, 아주 짧은 길)은 기준 가로등 수도 길이만큼 줄임
        #  (예전엔 40m 조각에도 '가로등 5개 미만이면 어둡다'를 그대로 써서, 42m 길이 '39m 어두움'으로 나왔음)
        chunk_m = cum[j] - cum[i]
        need = DARK_MIN_LAMPS if chunk_m >= DARK_WINDOW_M * 0.9 else max(1, int(math.ceil(DARK_MIN_LAMPS * chunk_m / DARK_WINDOW_M)))
        if len(idx) < need:
            start_m, end_m = min(total, int(cum[i] * scale)), min(total, int(cum[j] * scale))
            if sections and sections[-1]["end_m"] >= start_m:      # 붙어 있는 구간은 하나로 합침
                sections[-1]["end_m"] = end_m
                sections[-1]["lamps"] += len(idx)
                sections[-1]["coords"].extend([list(p) for p in chunk[1:]])
            else:
                sections.append({"start_m": start_m, "end_m": end_m, "lamps": len(idx), "coords": [list(p) for p in chunk]})
    return sections

def analyze_safe_paths_continuous(dense_nodes):
    """[수정사항 3] 안심귀갓길 평균/최소 거리 및 실제 이름 매핑 반환"""
    if not safe_path_tree or not dense_nodes:
        return 0, None, None, "데이터 미제공"
    
    meter_nodes = [to_meters(lat, lng) for lat, lng in dense_nodes]
    dists, indices = safe_path_tree.query(meter_nodes, k=1)
    
    mean_dist = float(np.mean(dists))
    min_dist = float(np.min(dists))
    nearest_idx = indices[np.argmin(dists)]
    nearest_name = safe_path_names[nearest_idx] if nearest_idx < len(safe_path_names) else "알 수 없는 거점"
    
    close_nodes_count = int(np.sum(dists <= 150.0))
    return close_nodes_count, mean_dist, min_dist, nearest_name

def is_in_jeju(lat, lng):
    return 33.0 <= lat <= 34.0 and 126.0 <= lng <= 127.0   # 추자도·우도 포함

ADDRESS_PATTERN = re.compile(r'(로|길|동|리)\s*\d+(-\d+)?|번지')

def _normalize_address_text(q):
    """'서광로 3길 26-2번지' → '서광로3길 26-2' 처럼 주소 검색이 잘 알아듣는 모양으로 정리"""
    t = re.sub(r'\s+', ' ', str(q)).strip()
    t = re.sub(r'번지$', '', t).strip()
    t = re.sub(r'(로|대로)\s+(\d+)\s*(번?길)', r'\1\2\3', t)      # 서광로 3길 → 서광로3길
    return t

def _kakao_address_lookup(query):
    """[수정 2026-10-14 #12] 도로명·지번 주소 검색 (카카오 '주소 검색' API)"""
    url = "https://dapi.kakao.com/v2/local/search/address.json"
    base = _normalize_address_text(query)
    tries = [base] if base.startswith("제주") else [f"제주특별자치도 제주시 {base}", f"제주특별자치도 서귀포시 {base}", f"제주 {base}", base]
    for q in tries:
        try:
            res = _HTTP.get(url, headers={"Authorization": f"KakaoAK {KAKAO_API_KEY}"}, params={"query": q}, timeout=3).json()
        except Exception:
            continue
        for doc in res.get('documents') or []:
            lat, lng = float(doc['y']), float(doc['x'])
            if is_in_jeju(lat, lng):
                road = (doc.get('road_address') or {}).get('address_name')
                return {"name": road or doc.get('address_name') or base, "lat": lat, "lng": lng}
    return None

def _name_score(query, name):
    """[2026-11-02] 검색 결과 이름이 입력한 말과 얼마나 맞는지 (4 같음 > 3 이름이 그 말로 끝남 > 1 그 말이 들어 있음 > 0).
    카카오 검색은 '추자항'에 '신양항'(같은 항구 분류)을 먼저 주기도 해서, 이름이 맞는 곳('상추자항')을 먼저 고르려고 씀.
    '제주공항렌트카'처럼 그 말로 '시작'하는 가게 이름은 낮게 봄 (3점 이상일 때만 카카오 순서보다 앞으로)"""
    q, n = re.sub(r"\s+", "", str(query or "")), re.sub(r"\s+", "", str(name or ""))
    if not q or not n: return 0
    if n == q: return 4
    if n.endswith(q): return 3
    if q in n: return 1
    return 0


VILLAGE_PATTERN = re.compile(r"[가-힣]{1,5}(리|동|읍|면)$")     # 예초리, 하효동, 성산읍 같은 마을·동네 이름


# [2026-11-28] 실제 사이트에서 사용자 100명 흉내를 내 보고 고친 것 (장소 이름 찾기)
#  ① '숙소', '맛집', '酒店', 이모지처럼 어디인지 알 수 없는 말을 넣어도 아무 호텔·식당이 잡혀 길이 나왔음 → 못 찾은 것으로 돌려 다시 적게 함
#  ② '오션스위츠 제주호텔'을 찾으면 호텔 안의 현금인출기(제주은행 365코너 …)가 호텔보다 먼저 잡혔음 → 은행·ATM을 찾는 게 아니면 뒤로
#  ③ '라마다프라자 제주'처럼 이미 '제주'가 든 말 앞에 '제주'를 또 붙여 찾으면 카카오가 아무것도 안 줌 → 못 찾았을 때만 붙이지 않고 한 번 더
_VAGUE_PLACE_WORDS = {"숙소", "호텔", "모텔", "펜션", "게스트하우스", "게하", "리조트", "에어비앤비", "맛집", "식당", "음식점", "밥집", "술집", "카페", "편의점",
                      "마트", "집", "우리집", "여기", "근처", "주변", "hotel", "myhotel", "hostel", "motel", "guesthouse", "resort", "airbnb", "restaurant",
                      "cafe", "home", "here", "酒店", "宾馆", "旅馆", "民宿", "饭店", "餐厅", "咖啡店", "便利店", "这里", "附近", "我的酒店"}

def _too_vague(query):
    """어디인지 알 수 없는 말인가: 글자가 하나도 없거나(이모지·기호뿐), '숙소'·'맛집'·'제주 호텔' 같은 종류 이름뿐"""
    q = re.sub(r"[\s·,.\-_/'\"]+", "", str(query or "")).lower()
    if not re.search(r"[0-9a-z가-힣\u4e00-\u9fff\u3040-\u30ff]", q): return True
    core = re.sub(r"^(제주도|제주시|서귀포시|제주|서귀포|济州岛|济州|jejuisland|jejudo|jeju)", "", q)
    return q in _VAGUE_PLACE_WORDS or (bool(core) and core in _VAGUE_PLACE_WORDS)

def _not_found_msg(role, name):
    """길찾기에서 출발지·도착지를 못 찾았을 때의 말. '숙소'·'맛집' 같은 종류 이름이면 무엇을 적어야 하는지 알려 줌"""
    if _too_vague(name) and re.search(r"[0-9A-Za-z가-힣\u4e00-\u9fff]", str(name or "")):
        return (f"{role} '{_short(name)}'만으로는 어디인지 알 수 없어요. 숙소나 가게의 이름(예: 롯데시티호텔 제주)을 적어 주세요. "
                "종류로 찾으려면 지도 위 검색창에 '시청 주변 카페'처럼 적어 주세요.")
    return f"{role} '{_short(name)}'의 위치를 찾을 수 없습니다. 장소 이름이나 도로명 주소를 더 정확히 입력해 주세요."

def _is_atm_doc(d):
    return "ATM" in (d.get("category_name") or "") or bool(re.search(r"ATM|365코너|365자동화|현금인출", d.get("place_name") or "", re.I))

def _kakao_keyword_docs(text):
    res = _HTTP.get("https://dapi.kakao.com/v2/local/search/keyword.json", headers={"Authorization": f"KakaoAK {KAKAO_API_KEY}"},
                    params={"query": text, "size": 15}, timeout=3).json()
    return res.get('documents') or []

def _kakao_keyword_lookup(query):
    if _too_vague(query): return None, None
    try:
        docs = _kakao_keyword_docs(f"제주 {query}")
        jeju = [d for d in docs if is_in_jeju(float(d['y']), float(d['x']))]
        if not jeju and "제주" in str(query):                    # ③
            docs2 = _kakao_keyword_docs(str(query))
            jeju = [d for d in docs2 if is_in_jeju(float(d['y']), float(d['x']))]
            if not docs: docs = docs2
    except Exception:
        return None, None
    if jeju and not re.search(r"atm|은행|365|현금|银行", str(query), re.I):     # ②
        jeju = [d for d in jeju if not _is_atm_doc(d)] or jeju
    if jeju:
        # [2026-11-02] 이름이 가장 잘 맞는 곳 (같은 점수면 카카오가 준 순서). 이름이 하나도 안 맞고
        #  마을 이름(○○리·○○동)이면, 그 마을 안 아무 관광지 대신 같은 이름 정류장이나 마을 주소로
        best = max(jeju, key=lambda d: _name_score(query, d['place_name']))
        if _name_score(query, best['place_name']) < 3: best = jeju[0]
        if _name_score(query, best['place_name']) == 0:
            q = str(query).strip()
            stop = bus.stop_by_name(q)
            if stop: return stop, None
            if VILLAGE_PATTERN.fullmatch(re.sub(r"\s+", "", q)):
                addr = _kakao_address_lookup(q)
                if addr: return addr, None
        return {"name": best['place_name'], "lat": float(best['y']), "lng": float(best['x'])}, None
    for doc in docs:
        lat, lng = float(doc['y']), float(doc['x'])
        if is_in_jeju(lat, lng):
            return {"name": doc['place_name'], "lat": lat, "lng": lng}, None
    if docs:
        doc = docs[0]
        return None, {"name": doc['place_name'], "lat": float(doc['y']), "lng": float(doc['x']), "out_of_jeju": True}
    return None, None

# [추가 2026-11-19] 사람들이 부르는 이름 → 카카오에 등록된 이름.
#   '제주시외버스터미널'로 찾으면 터미널 안의 ATM('하나은행365 제주 시외버스터미널')이 먼저 잡혔음 (등록 이름은 '제주시버스터미널')
KO_PLACE_ALIAS = {"제주시외버스터미널": "제주시버스터미널", "제주시외터미널": "제주시버스터미널",
                  "시외버스터미널": "제주시버스터미널", "제주터미널": "제주시버스터미널",
                  # [2026-11-30] 탑동의 라마다프라자 제주호텔은 2024-12-31 문을 닫고 고쳐 지은 뒤 '쉐라톤 제주호텔'로 바뀜 (탑동로 66).
                  #  옛 이름으로 찾는 사람이 많아서 새 이름으로 이어 줌 (카카오맵에는 새 이름만 있어 옛 이름으로는 아무것도 안 나옴)
                  "라마다프라자제주": "쉐라톤 제주호텔", "라마다프라자제주호텔": "쉐라톤 제주호텔", "라마다프라자": "쉐라톤 제주호텔",
                  "라마다프라자호텔": "쉐라톤 제주호텔", "제주라마다프라자": "쉐라톤 제주호텔", "제주라마다프라자호텔": "쉐라톤 제주호텔",
                  "탑동라마다": "쉐라톤 제주호텔", "탑동라마다호텔": "쉐라톤 제주호텔", "탑동라마다프라자": "쉐라톤 제주호텔"}

def _ko_alias(query):
    return KO_PLACE_ALIAS.get(re.sub(r"\s+", "", str(query or "")), query)


def _own_stop_place(query):
    """[2026-12-07] 우리 버스정류장 목록에서 이름이 똑같은 정류장 {name, lat, lng}. 없으면 None.
    왜: 지도의 '내 위치'는 가장 가까운 정류장 이름(예: '산천단 한국폴리텍대학[동]')을 출발지 칸에 넣는데,
        그 이름을 좌표 없이 받으면 카카오 장소 검색으로만 찾아서 "위치를 찾지 못했어요"가 나왔음 (카카오에는 그 이름이 없음).
        버스 찾기 화면과 AI 채팅에서 실제로 났던 문제. → 우리가 건넨 이름은 우리 목록에서 먼저 찾음"""
    q = re.sub(r"\s+", " ", str(query or "")).strip()
    q = re.sub(r"\s*정류장$", "", q)
    if len(q) < 2: return None
    try:
        key = re.sub(r"\s+", "", q)
        for p_ in _stop_items():
            if re.sub(r"\s+", "", str(p_.get("name") or "")) == key:
                return {"name": p_.get("name"), "lat": float(p_["lat"]), "lng": float(p_["lng"])}
        if bus.BUS.get("ready"):
            for v in bus.BUS["stops"].values():
                if re.sub(r"\s+", "", str(v.get("name") or "")) == key and v.get("lat") and v.get("lng"):
                    return {"name": v.get("name"), "lat": float(v["lat"]), "lng": float(v["lng"])}
    except Exception:
        pass
    return None


def _looks_like_stop_label(query):
    """'○○[동]', '○○(광양방면)'처럼 정류장 목록에서만 쓰는 꼴의 이름인가"""
    return bool(re.search(r"\[[^\]]{1,4}\]\s*$|\([^)]*방면\)\s*$", str(query or "").strip()))


def search_place_candidates(query: str, limit: int = 4):
    """[수정 2026-10-14 #17] 같은 이름의 다른 장소가 많아서, 후보를 여러 개 돌려줘 사용자에게 확인받을 수 있게 함"""
    out, seen = [], set()
    if _too_vague(query): return []         # [2026-11-28] '숙소'·'맛집'·이모지처럼 어디인지 알 수 없는 말
    query = _ko_place_query(query)          # [2026-11-02] 중국어 관광지·정류장 이름
    query = _ko_alias(query)
    def add(name, address, category, lat, lng, kind=None, url=None):
        key = (round(lat, 4), round(lng, 4))
        if key in seen or not is_in_jeju(lat, lng): return
        seen.add(key)
        out.append({"name": name, "address": address or "", "category": category or "", "lat": lat, "lng": lng,
                    "xy": f"{lat:.6f},{lng:.6f}", "kind": kind, "url": url})
    looks_like_address = bool(ADDRESS_PATTERN.search(str(query)))
    if _looks_like_stop_label(query):       # [2026-12-07] 우리가 건넨 정류장 이름은 우리 목록에서 먼저
        own = _own_stop_place(query)
        if own: add(own["name"], "", "버스 정류장", own["lat"], own["lng"])
    if looks_like_address:
        hit = _kakao_address_lookup(query)
        if hit: add(hit["name"], hit["name"], "주소", hit["lat"], hit["lng"])
    try:
        docs = _kakao_keyword_docs(f"제주 {query}")
        if not any(is_in_jeju(float(d['y']), float(d['x'])) for d in docs) and "제주" in str(query):
            docs = _kakao_keyword_docs(str(query)) or docs       # [2026-11-28] '제주'가 이미 든 말은 붙이지 않고 한 번 더
        # [2026-11-02] 이름이 맞는 곳을 앞으로 (카카오가 준 순서는 같은 점수 안에서 유지)
        docs = sorted(docs, key=lambda d: -(_name_score(query, d.get('place_name')) >= 3))
        if not re.search(r"atm|은행|365|현금|银行", str(query), re.I):
            docs = sorted(docs, key=_is_atm_doc)                 # [2026-11-28] 호텔 안 현금인출기가 호텔보다 먼저 나오지 않게 (같은 자리는 먼저 나온 것만 남기므로)
        if docs and _name_score(query, docs[0].get('place_name')) == 0:
            stop = bus.stop_by_name(query)          # 마을 이름이 정류장 이름과 같으면 그 정류장을 첫 후보로
            if stop: add(stop["name"], "", "버스 정류장", stop["lat"], stop["lng"])
        for d in docs:
            add(d.get('place_name'), d.get('road_address_name') or d.get('address_name'),
                (d.get('category_name') or '').split('>')[-1].strip(), float(d['y']), float(d['x']),
                _kind_path(d.get('category_name')), _place_link(d))
    except Exception:
        pass
    if not out and not looks_like_address:
        hit = _kakao_address_lookup(query)
        if hit: add(hit["name"], hit["name"], "주소", hit["lat"], hit["lng"])
    if not out:                             # [2026-12-07] 카카오에 없는 이름이 우리 정류장 이름과 같으면 그 정류장
        own = _own_stop_place(query)
        if own: add(own["name"], "", "버스 정류장", own["lat"], own["lng"])
    # [추가 2026-11-19] '용담'처럼 동네 이름만 쳤으면 그 동네 중심을 첫 후보로 (가게 '스테이용담'보다 먼저)
    dc = _dong_center(query)
    if dc and not any(haversine_distance(dc["lat"], dc["lng"], c["lat"], c["lng"]) < 150 for c in out):
        _town = re.sub(r"\s+", "", str(query or "")) in EUP_MYEON_CENTER
        out.insert(0, {"name": (dc["name"] if _town else f"{dc['name']} (동네 중심)"), "address": dc.get("address") or "",
                       "category": ("읍·면 중심" if _town else "행정동"),
                       "lat": dc["lat"], "lng": dc["lng"], "xy": f"{dc['lat']:.6f},{dc['lng']:.6f}",
                       "kind": None, "url": None})
    return out[:limit]

@app.get("/api/places")
def find_places(request: Request, start: str = Query(...), end: str = Query(None), stops: str = Query(None)):
    """[수정 2026-10-14 #17 / 2026-10-15 #29] 출발지·도착지·들를 곳 후보 (검색 결과는 저장하지 않음)"""
    _new_kcache()
    if is_here_word(start):      # [2026-11-05] '내 위치' → 채팅은 GPS를 못 읽으니 휴대폰 위치로 여는 지도 링크를 줌
        out = {"success": True, "start": {"query": start, "candidates": [], "need_gps": True,
                                          "gps_link": here_link(request, end=end)}}
        if end and end.strip():
            out["end"] = {"query": end, "candidates": search_place_candidates(end)}
        return out
    s_c = search_place_candidates(start)
    out = {"success": True, "start": {"query": start, "candidates": s_c}}
    if end and end.strip() and end.strip() != start.strip():
        out["end"] = {"query": end, "candidates": search_place_candidates(end)}
    if stops:
        out["stops"] = [{"query": nm, "candidates": search_place_candidates(nm)} for nm in
                        [x.strip() for x in str(stops).split(",") if x.strip()][:4]]
    return out

# [추가 2026-11-05] 지도 검색창: "시청 주변 카페"처럼 '어디 주변 무엇'을 찾아 지도에 보여 줌
#  - 카카오 장소 검색을 그때그때 씀 (결과는 저장하지 않음), 별점·리뷰는 쓰지 않고 '가까운 순'
#  - 화장실·정류장은 공공데이터 파일에서 찾음
SEARCH_KINDS = {
    "카페": ("category", "CE7"), "커피": ("category", "CE7"), "음식점": ("category", "FD6"), "식당": ("category", "FD6"),
    "맛집": ("category", "FD6"), "밥집": ("category", "FD6"), "편의점": ("category", "CS2"), "약국": ("category", "PM9"),
    "병원": ("category", "HP8"), "은행": ("category", "BK9"), "관광지": ("category", "AT4"), "주차장": ("category", "PK6"),
    "숙소": ("category", "AD5"), "호텔": ("category", "AD5"), "마트": ("category", "MT1"), "문화시설": ("category", "CT1"),
    "화장실": ("local", "toilet"), "공중화장실": ("local", "toilet"), "정류장": ("local", "bus_stop"), "버스정류장": ("local", "bus_stop"),
    # [2026-11-05] 중국어로 찾기 (중국인 관광객)
    "咖啡店": ("category", "CE7"), "咖啡厅": ("category", "CE7"), "咖啡馆": ("category", "CE7"), "咖啡": ("category", "CE7"),
    "餐厅": ("category", "FD6"), "饭店": ("category", "FD6"), "美食": ("category", "FD6"), "吃饭": ("category", "FD6"),
    "便利店": ("category", "CS2"), "药店": ("category", "PM9"), "药房": ("category", "PM9"), "医院": ("category", "HP8"),
    "银行": ("category", "BK9"), "景点": ("category", "AT4"), "停车场": ("category", "PK6"), "酒店": ("category", "AD5"),
    "住宿": ("category", "AD5"), "超市": ("category", "MT1"), "厕所": ("local", "toilet"), "公共厕所": ("local", "toilet"),
    "洗手间": ("local", "toilet"), "卫生间": ("local", "toilet"), "公交站": ("local", "bus_stop"), "车站": ("local", "bus_stop"),
    "便利商店": ("category", "CS2"), "药局": ("category", "PM9"), "咖啡厅": ("category", "CE7"),
}
SEARCH_KIND_KO = {"便利商店": "편의점", "药局": "약국", "咖啡店": "카페", "咖啡厅": "카페", "咖啡馆": "카페", "咖啡": "카페", "餐厅": "음식점", "饭店": "음식점", "美食": "음식점",
                  "吃饭": "음식점", "便利店": "편의점", "药店": "약국", "药房": "약국", "医院": "병원", "银行": "은행", "景点": "관광지",
                  "停车场": "주차장", "酒店": "숙소", "住宿": "숙소", "超市": "마트", "厕所": "화장실", "公共厕所": "화장실",
                  "洗手间": "화장실", "卫生间": "화장실", "公交站": "정류장", "车站": "정류장"}
_NEAR_SPLIT = re.compile(r"^(.*?)\s*(?:주변|근처|부근|앞|옆|인근|쪽|附近|周边|周围|旁边)(?:에|의|에서|的)?\s*(.+)$")

def _parse_search(q):
    """'시청 주변 카페' → ('시청', '카페'), '용두암 근처 편의점' → ('용두암', '편의점'), '시청 카페' → ('시청', '카페')"""
    q = re.sub(r"\s+", " ", str(q or "")).strip()
    q = re.sub(r"\s*(찾아줘|찾아 줘|알려줘|알려 줘|어디|있어\??|보여줘)$", "", q).strip()
    if not re.search(r"[가-힣]", q): q = zh_simplified(q)      # 번체로 적어도 (廁所 → 厕所)
    q = re.sub(r"^(在|找)\s*", "", q)
    q = re.sub(r"\s*(在哪里?|在哪儿|有吗|找一下)$", "", q).strip()
    m = _NEAR_SPLIT.match(q)
    if m and m.group(1).strip(): return m.group(1).strip(), m.group(2).strip()
    parts = q.rsplit(" ", 1)
    if len(parts) == 2 and any(k in parts[1] for k in SEARCH_KINDS): return parts[0], parts[1]
    if not re.search(r"[가-힣]", q):        # '济州市厅咖啡店'처럼 붙여 쓴 중국어 (한국어 '중앙병원' 같은 가게 이름은 그대로 이름 검색)
        for k in sorted(SEARCH_KINDS, key=len, reverse=True):
            if q.endswith(k) and len(q) > len(k) + 1: return q[: -len(k)].rstrip("的 ").strip(), k
    return None, q

# [추가 2026-11-09] 제휴(광고) 가게: partners.json 에 적은 가게만, '광고' 표시를 붙여 장소 찾기 결과 맨 위에 1곳
#  - 안전 점수·길 추천에는 절대 섞지 않음 (돈 낸 가게 쪽으로 길을 돌리지 않음)
#  - 카카오·Claude AI 답변에도 넣지 않음 (웹 지도에서만)
def _load_partners():
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "partners.json"), encoding="utf-8") as f:
            data = json.load(f)
        from datetime import timezone, timedelta
        today = datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d")      # 한국 날짜로 광고 기간 확인
        out = [p for p in (data.get("partners") or []) if p.get("name") and p.get("lat") and p.get("lng")
               and (not p.get("until") or str(p["until"]) >= today)]
        return out
    except Exception as e:
        print(f"ℹ️ [제휴] partners.json 을 읽지 못했어요: {e}")
        return []

# ---------------------------------------------------------------------------
# [2026-11-26] 광고가 몇 번 보였고 몇 번 눌렸는지 세기 — 광고주에게 알려 줄 숫자가 없었음.
#  세는 것: 날짜 · 가게 번호 · 보인 횟수 · 눌린 횟수. 누가 봤는지(IP·위치·검색어)는 적지 않음.
#  저장: Supabase 에 ad_stats 표가 있으면 거기에 1분에 한 번 모아서 적고, 없으면 서버 메모리에만 (서버가 다시 켜지면 0부터)
# ---------------------------------------------------------------------------
AD_STATS_TABLE = os.environ.get("AD_STATS_TABLE", "ad_stats")
ADS_STATS_KEY = os.environ.get("ADS_STATS_KEY", "").strip()       # 넣어 두면 /api/ads/stats 를 볼 때 ?key= 가 맞아야 함
_AD_MEM, _AD_PENDING, _AD_STATE = {}, {}, {"flush_at": 0.0, "db_off_until": 0.0, "since": None}
_AD_LOCK = threading.Lock()


def _kst_day():
    from datetime import timezone, timedelta
    return datetime.now(timezone(timedelta(hours=9))).strftime("%Y-%m-%d")


def _ad_db_headers():
    hd = {"apikey": SUPABASE_KEY, "Content-Type": "application/json", "Prefer": "return=minimal"}
    if not SUPABASE_KEY.startswith("sb_"): hd["Authorization"] = f"Bearer {SUPABASE_KEY}"
    return hd


def _ad_flush():
    import time as _t
    with _AD_LOCK:
        rows = [{"day": d, "partner_id": pid, "shown": v[0], "clicked": v[1]} for (d, pid), v in _AD_PENDING.items() if v[0] or v[1]]
        _AD_PENDING.clear()
    if not rows: return
    try:
        r = _HTTP.post(f"{SUPABASE_URL}/rest/v1/{AD_STATS_TABLE}", json=rows, timeout=4, headers=_ad_db_headers())
        if r.status_code in (200, 201, 204): return
        print(f"ℹ️ [광고 숫자] 저장소 응답 {r.status_code} (ad_stats 표가 없으면 메모리에만 셈) {str(getattr(r, 'text', ''))[:120]}")
    except Exception as e:
        print(f"ℹ️ [광고 숫자] 저장소에 못 적었어요 ({type(e).__name__})")
    with _AD_LOCK:                                   # 못 적은 것은 다시 대기 줄에 (1시간 동안은 다시 시도하지 않음)
        for row in rows:
            v = _AD_PENDING.setdefault((row["day"], row["partner_id"]), [0, 0]); v[0] += row["shown"]; v[1] += row["clicked"]
        _AD_STATE["db_off_until"] = _t.time() + 3600


def _ad_count(pid, field):
    """field = 'shown'(보임) 또는 'clicked'(눌림)"""
    import time as _t
    if not pid: return
    i = 0 if field == "shown" else 1
    key = (_kst_day(), str(pid)[:40])
    now = _t.time()
    with _AD_LOCK:
        if _AD_STATE["since"] is None: _AD_STATE["since"] = datetime.now().strftime("%Y-%m-%d %H:%M")
        _AD_MEM.setdefault(key, [0, 0])[i] += 1
        _AD_PENDING.setdefault(key, [0, 0])[i] += 1
        due = bool(SUPABASE_URL and SUPABASE_KEY) and now - _AD_STATE["flush_at"] > 60 and now > _AD_STATE["db_off_until"]
        if due: _AD_STATE["flush_at"] = now
    if due: threading.Thread(target=_ad_flush, daemon=True).start()


# [2026-11-27] 기능별 하루 사용 횟수 — "쓰는 사람이 있는지" 보여 줄 숫자가 없었음.
#  세는 것: 날짜 · 기능 이름 · 횟수뿐. 누가 썼는지(IP·위치·검색어)는 적지 않음. 광고 숫자와 같은 표(ad_stats)에 partner_id='_use:기능' 으로 적어
#  표를 새로 만들지 않아도 됨. 검색 로봇이 연 것도 섞여 있으니 '사람 수'가 아니라 '요청 수'로 읽을 것.
USE_PREFIX = "_use:"
USE_PATHS = {"/api/navigate": "길찾기", "/api/trip": "하루코스", "/api/suggest": "들를 곳 추천", "/api/bus/arrivals": "버스 도착",
             "/map": "화면 지도", "/zh": "화면 하루코스(중국어)", "/trip": "화면 하루코스(한국어)", "/en": "화면 하루코스(영어)",
             "/qr": "화면 QR 만들기", "/verify": "화면 데이터 검증"}


def _use_count(kind):
    try: _ad_count(USE_PREFIX + str(kind)[:34], "shown")
    except Exception: pass


def _partner_for(center, kind_ko, radius_m):
    """찾은 기준 위치 근처(반경 안)에 있고 종류가 맞는 제휴 가게 1곳 (가까운 순)"""
    best = None
    for p in _load_partners():
        kinds = p.get("kinds") or []
        if kind_ko and kinds and kind_ko not in kinds: continue
        d = haversine_distance(center["lat"], center["lng"], float(p["lat"]), float(p["lng"]))
        if d <= radius_m and (best is None or d < best[0]): best = (d, p)
    if not best: return None
    d, p = best
    keep = ("id", "name", "address", "intro", "intro_zh", "offer", "offer_zh", "logo", "url", "phone")
    return {**{k: p.get(k) for k in keep}, "lat": float(p["lat"]), "lng": float(p["lng"]), "dist_m": int(d), "label": "광고"}

# ── [2026-11-09] 지도에서 가게를 누르면 카카오맵·네이버 지도처럼 그 가게 정보 카드 ─────────
#  카카오 지도 바탕의 가게 이름은 눌러도 신호가 오지 않아서, 누른 자리 바로 근처(몇십 m)의 가게를
#  카카오 장소 검색으로 그때그때 찾아 가까운 순으로 돌려줌. 검색 결과는 저장하지 않음(링크만 넘김).
#  누른 자리는 지도 위의 점일 뿐 사용자의 위치(GPS)가 아님
TAP_CODES = (("FD6", "음식점"), ("CE7", "카페"), ("CS2", "편의점"), ("PM9", "약국"), ("MT1", "마트"), ("AD5", "숙박"),
             ("AT4", "관광명소"), ("CT1", "문화시설"), ("HP8", "병원"), ("BK9", "은행"),
             # [2026-11-09] 가게 말고도: 시청·주민센터·우체국 같은 공공기관, 학교, 학원, 주유소·충전소, 주차장
             ("PO3", "공공기관"), ("SC4", "학교"), ("AC5", "학원"), ("OL7", "주유소"), ("PK6", "주차장"))
TAP_BEHIND = {"PK6": 15}        # 주차장은 가게 바로 옆에 붙어 있는 일이 많아서, 비슷한 거리면 가게를 먼저 보여 줌

# [2026-11-09] 카카오가 따로 분류해 두지 않은 곳은 낱말로 찾고, 분류 이름으로 한 번 더 걸러 엉뚱한 곳을 뺌
#  (예: '노래'로 찾으면 '노래하는 식당'도 나올 수 있어서 분류에 '노래방'이 있는 곳만)
TAP_KEYWORDS = (
    # 쇼핑
    ("슈퍼", re.compile(r"슈퍼|마트|식료품|할인|상회|잡화")), ("마트", re.compile(r"슈퍼|마트|식료품|할인|상회|잡화")),
    ("의류", re.compile(r"패션|의류|옷|신발|잡화")), ("꽃집", re.compile(r"꽃|화원|플라워")), ("안경", re.compile(r"안경")),
    ("휴대폰", re.compile(r"휴대폰|통신|핸드폰")), ("정육점", re.compile(r"정육|축산")), ("문구", re.compile(r"문구|서점|팬시")),
    ("철물점", re.compile(r"철물|공구|인테리어")),
    # 생활 서비스
    ("미용실", re.compile(r"미용|헤어|네일|피부|이용")), ("세탁소", re.compile(r"세탁|빨래")), ("사진관", re.compile(r"사진")),
    ("동물병원", re.compile(r"동물|반려|애견|펫")), ("카센터", re.compile(r"정비|카센터|세차|자동차")), ("부동산", re.compile(r"부동산|중개")),
    # 운동·놀이
    ("헬스", re.compile(r"헬스|피트니스|필라테스|요가|체육")), ("노래방", re.compile(r"노래방")), ("PC방", re.compile(r"PC방|피씨방", re.I)),
    ("당구장", re.compile(r"당구")), ("골프", re.compile(r"골프")), ("목욕탕", re.compile(r"목욕|사우나|찜질")),
    # 종교
    ("교회", re.compile(r"교회|성당|사찰|종교")),
)

def _tap_kw(word, pat, lat, lng, r):
    try:
        res = _HTTP.get("https://dapi.kakao.com/v2/local/search/keyword.json",
                        headers={"Authorization": f"KakaoAK {KAKAO_API_KEY}"},
                        params={"query": word, "x": f"{lng:.6f}", "y": f"{lat:.6f}", "radius": r, "size": 5, "sort": "distance"},
                        timeout=2.5)
        if res.status_code != 200: return []
        return [d for d in (res.json().get("documents") or []) if pat.search(d.get("category_name") or "")]
    except Exception:
        return []

def _tap_addr(lat, lng, r):
    """[2026-11-09] 종류와 상관없이 '누른 자리 건물에 있는 곳'을 다 찾기: 누른 자리 주소 → 그 주소·길 이름·동 이름으로 가까운 순 검색
    (분류가 없는 작은 가게 — 동네 미니마트·상회·공방 등 — 도 같은 건물 주소로 잡힘)"""
    hdr = {"Authorization": f"KakaoAK {KAKAO_API_KEY}"}
    try:
        res = _HTTP.get("https://dapi.kakao.com/v2/local/geo/coord2address.json", headers=hdr,
                        params={"x": f"{lng:.6f}", "y": f"{lat:.6f}"}, timeout=1.2)
        doc = ((res.json().get("documents") or [{}])[0]) if res.status_code == 200 else {}
    except Exception:
        doc = {}
    road, jibun = doc.get("road_address") or {}, doc.get("address") or {}
    qs = [q for q in (road.get("address_name"), jibun.get("address_name"),
                      road.get("road_name"), jibun.get("region_3depth_name")) if q]
    out = []
    def one(q):
        try:
            rr = _HTTP.get("https://dapi.kakao.com/v2/local/search/keyword.json", headers=hdr,
                           params={"query": q, "x": f"{lng:.6f}", "y": f"{lat:.6f}", "radius": r, "size": 15, "sort": "distance"}, timeout=1.4)
            if rr.status_code != 200: return []
            return rr.json().get("documents") or []
        except Exception:
            return []
    if qs:
        with ThreadPoolExecutor(max_workers=len(qs)) as ex:
            for lst in ex.map(one, list(dict.fromkeys(qs))):
                out.extend(lst)
    return out

def _tap_one(code, lat, lng, r):
    try:
        res = _HTTP.get("https://dapi.kakao.com/v2/local/search/category.json",
                        headers={"Authorization": f"KakaoAK {KAKAO_API_KEY}"},
                        params={"category_group_code": code, "x": f"{lng:.6f}", "y": f"{lat:.6f}", "radius": r, "size": 5, "sort": "distance"},
                        timeout=2.5)
        if res.status_code != 200: return []
        return res.json().get("documents") or []
    except Exception:
        return []

@app.get("/api/place_at")
def place_at(request: Request, lat: float = Query(...), lng: float = Query(...), r: int = Query(30)):
    if not is_in_jeju(lat, lng):
        return {"success": False, "items": [], "error": "제주 안의 장소만 볼 수 있어요."}
    r = int(max(8, min(80, r)))
    calls = [(lambda c=c: [(c, x) for x in _tap_one(c, lat, lng, r)]) for c, _ in TAP_CODES]
    calls += [(lambda w=w, pt=pt: [("KW", x) for x in _tap_kw(w, pt, lat, lng, r)]) for w, pt in TAP_KEYWORDS]
    calls.append(lambda: [("ADDR", x) for x in _tap_addr(lat, lng, r)])
    docs = _parallel(calls, workers=len(calls), deadline=2.8, fail=[])
    seen, out = set(), []
    for code, d in (x for lst in docs if lst for x in lst):
        if d.get("id") in seen or _closed_name(d.get("place_name")): continue
        seen.add(d.get("id"))
        try: plat, plng = float(d["y"]), float(d["x"])
        except Exception: continue
        dist = haversine_distance(lat, lng, plat, plng)
        if dist > r: continue
        cat = d.get("category_name") or ""
        out.append({"name": d.get("place_name"), "category": cat.split(">")[-1].strip() or None, "kind": _kind_path(cat),
                    "address": d.get("road_address_name") or d.get("address_name") or None, "phone": d.get("phone") or None,
                    "url": _place_link(d), "lat": plat, "lng": plng, "dist_m": int(dist), "_rank": dist + TAP_BEHIND.get(code, 0)})
    # [2026-11-19] 지도 바탕의 버스 정류장 그림을 눌러도 정류장 이름이 나오게 (버스 안내용 정류장 자료에서 찾음.
    #  정류장 자료의 좌표가 지도 그림과 10~20m 어긋날 수 있어 조금 넓게 찾고, 비슷한 거리면 정류장을 먼저 보여 줌)
    try:
        if bus.BUS.get("ready"):
            for sid, dist in bus._near(lat, lng, max(r, 25))[:3]:
                s = bus.BUS["stops"][sid]
                m = re.search(r"\[(동|서|남|북)\]\s*$", s.get("name") or "")
                base = re.sub(r"\s*\[(동|서|남|북)\]\s*$", "", s.get("name") or "").strip()
                if not base: continue
                lm = bus.stop_landmark(sid)
                info = " · ".join(x for x in ((f"[{m.group(1)}] 쪽 정류장" if m else ""), (f"표시: {lm}" if lm else "")) if x)
                out.append({"name": f"{base} 정류장", "category": "버스정류장", "kind": "버스정류장", "address": info or None, "phone": None,
                            "url": None, "lat": float(s["lat"]), "lng": float(s["lng"]), "dist_m": int(dist), "_rank": dist - 5})
    except Exception:
        pass
    out.sort(key=lambda x: x.pop("_rank"))
    return {"success": True, "radius_m": r, "count": len(out), "items": out[:8],
            "source": "카카오 장소 검색 (저장하지 않음) · 버스 정류장은 제주 버스 정류장 자료"}

@app.get("/api/search")
def place_search(request: Request, q: str = Query(""), near: str = Query(None), near_xy: str = Query(None), what: str = Query(None),
                 radius_m: int = Query(700)):
    _new_kcache()
    _req_state.rules = {}
    n0, w0 = _parse_search(q)
    near, what = (near or n0), (what or w0)
    if not what:
        return {"success": False, "error": "무엇을 찾을지 적어 주세요. 예: 시청 주변 카페"}
    cxy = _parse_xy(near_xy) if near_xy else None
    key0 = next((k for k in sorted(SEARCH_KINDS, key=len, reverse=True) if k in what), None)
    if not key0 and (not near or (cxy and not n0)):
        # [2026-11-05] '서문시장'처럼 종류가 아니라 장소 이름이면 → 그 장소 자체를 찾음 (내 위치가 있으면 가까운 순)
        cands = search_place_candidates(what, limit=(15 if cxy else 8))
        out = [{"name": c["name"], "category": c.get("category") or None, "kind": c.get("kind"), "url": c.get("url"),
                "address": c.get("address") or None, "lat": c["lat"], "lng": c["lng"],
                "dist_m": (int(haversine_distance(cxy[0], cxy[1], c["lat"], c["lng"])) if cxy else None)} for c in cands]
        if cxy:      # [2026-11-28] 내 위치에서 '환전'·'免税店'을 찾으면 28km 떨어진 곳이 600m 떨어진 곳보다 먼저 나왔음 → 가까운 순으로
            out = sorted(out, key=lambda o: o["dist_m"])[:8]
        if not out:      # [2026-11-26] 0곳인데 '이름으로 찾은 장소예요'라고 나왔음
            return {"success": False, "not_found": True,
                    "error": f"'{_short(what)}'을(를) 제주에서 찾지 못했어요. 이름을 다시 확인하거나, '시청 주변 카페'처럼 '어디 주변 무엇'으로 적어 주세요."}
        return {"success": True, "kind": "name", "query": {"q": q, "near": near, "what": what, "radius_m": None},
                "center": ({"name": near or "내 위치 근처", "lat": cxy[0], "lng": cxy[1]} if cxy else None),
                "count": len(out), "items": out, "source": "kakao",
                "note": "이름으로 찾은 장소예요. 같은 이름이 여러 곳이면 주소를 보고 골라 주세요."}
    if not cxy and (not near or is_here_word(near)):
        return {"success": False, "need_near": True, "error": "어디 주변에서 찾을지 함께 적어 주세요. 예: '시청 주변 카페' (또는 📍 내 위치)"}
    center = {"name": near or "내 위치 근처", "lat": cxy[0], "lng": cxy[1]} if cxy else search_kakao_place(near)
    if not center:
        return {"success": False, "error": f"'{_short(near)}'을(를) 찾지 못했어요. 장소 이름이나 주소를 다시 적어 주세요."}
    if center.get("out_of_jeju") or not is_in_jeju(center["lat"], center["lng"]):
        return {"success": False, "error": f"'{near}'이(가) 제주 밖으로 찾아졌어요. 제주 안의 장소를 적어 주세요."}
    R = int(max(200, min(2000, radius_m or 700)))
    key = next((k for k in sorted(SEARCH_KINDS, key=len, reverse=True) if k in what), None)
    kind, code = SEARCH_KINDS.get(key, ("keyword", what))
    items, source = [], "kakao"
    if kind == "local":
        ds = LOCAL_POI.get(code)
        if ds:
            idx = ds["tree"].query_ball_point(to_meters(center["lat"], center["lng"]), r=R)
            items = [dict(ds["items"][i]) for i in idx]
        elif code == "bus_stop":
            items = [p for p in _stop_items() if haversine_distance(center["lat"], center["lng"], p["lat"], p["lng"]) <= R]
        source = "local"
    else:
        rule = {"type": "category", "code": code} if kind == "category" else {"type": "keyword", "query": code}
        if kind == "keyword" and _dish_word(what):      # [2026-11-30] '시청 주변 회' → 음식점 안에서만 ('○○협회'가 나오지 않게)
            rule["group"] = "FD6"
        items, _, ok = fetch_kakao_poi_worker(center["lat"], center["lng"], R, rule)
        if not ok:
            return {"success": False, "error": "장소 검색이 잠시 안 돼요. 조금 뒤 다시 해 주세요."}
        if kind == "keyword":       # [2026-11-30] 분류가 맞는 곳이 있으면 그것만 ('시장'을 찾는데 '도남시장점'이라는 휴대폰 가게가 섞이던 것)
            _sel, _mode = _pick_other(what, items)
            if _mode == "cat" and _sel: items = _sel
    seen, out = set(), []
    for p in items:
        k2 = (p.get("name"), round(p["lat"], 4), round(p["lng"], 4))
        if k2 in seen: continue
        seen.add(k2)
        if any(o["name"] == p.get("name") and haversine_distance(o["lat"], o["lng"], p["lat"], p["lng"]) < 120 for o in out):
            continue          # 길 건너 같은 이름 정류장 등은 하나만
        sv = lambda v: v if isinstance(v, str) and v.strip() and v.lower() != "nan" else None      # 공공데이터 빈칸(nan) 정리
        out.append({"name": sv(p.get("name")) or "이름 없음", "category": sv(p.get("category")), "kind": p.get("kind"), "url": p.get("url"),
                    "address": sv(p.get("address")),
                    "lat": p["lat"], "lng": p["lng"], "dist_m": int(haversine_distance(center["lat"], center["lng"], p["lat"], p["lng"]))})
    out.sort(key=lambda x: x["dist_m"])
    kind_ko = SEARCH_KIND_KO.get(key, key)
    ad = _partner_for(center, kind_ko, R)
    if ad:
        out = [o for o in out if o["name"] != ad["name"]]      # 같은 가게가 아래 목록에 또 나오지 않게
        _ad_count(ad.get("id"), "shown")
    return {"success": True, "ad": ad, "ad_slot": kind_ko in ("카페", "음식점", "편의점", "약국", "숙소", "관광지", "마트") if kind_ko else False,
            "query": {"q": q, "near": center["name"], "what": SEARCH_KIND_KO.get(key, key) or what, "what_zh": key if key in SEARCH_KIND_KO else None, "radius_m": R},
            "center": {"name": center["name"], "lat": center["lat"], "lng": center["lng"]},
            "count": len(out), "items": out[:20], "source": source,
            "note": "가까운 순이에요 (직선거리). 별점·리뷰는 쓰지 않아요. 영업 여부는 가기 전에 확인해 주세요."}


def _stop_items():
    """버스정류장 목록: 공공데이터 파일이 읽혀 있으면 그것, 아니면 버스 안내용 TAGO 정류장 자료"""
    ds = LOCAL_POI.get("bus_stop")
    if ds and ds.get("items"): return ds["items"]
    if bus.BUS.get("ready") and bus.BUS.get("stops"):
        return [{"name": v.get("name"), "lat": float(v["lat"]), "lng": float(v["lng"]), "category": "버스정류장", "address": None}
                for v in bus.BUS["stops"].values() if v.get("lat") and v.get("lng")]
    return []

@app.get("/api/landmarks")
def landmarks():
    """[2026-11-05] '내 위치에서 출발'용 공개 장소 목록(버스정류장 공공데이터). 휴대폰이 이 목록에서 가장 가까운 곳을 직접 골라
    그 정류장을 출발지로 보냄 → GPS 위치 자체는 서버로 보내지 않음 (위치정보법상 개인위치정보를 받지 않기 위해)"""
    items = _stop_items()
    seen, out = set(), []
    for p in items:
        k = (p.get("name"), round(p["lat"], 4), round(p["lng"], 4))
        if k in seen: continue
        seen.add(k); out.append([p.get("name") or "정류장", round(p["lat"], 5), round(p["lng"], 5)])
    return JSONResponse({"source": "제주특별자치도 버스정류소현황(공공데이터)", "items": out},
                        headers={"Cache-Control": "public, max-age=86400"})

HERE_WORDS = ("내 위치", "내위치", "현재 위치", "현재위치", "지금 위치", "지금위치", "여기", "여기서", "here", "my location", "current location", "我的位置", "当前位置")

def is_here_word(q):
    return str(q or "").strip().lower() in HERE_WORDS

def here_link(request, end=None, purpose=None):
    """휴대폰 GPS로 출발지를 잡는 지도 링크 (열면 브라우저가 위치를 묻고, 그 위치로 바로 길을 찾음. 위치는 저장하지 않음)"""
    q = {"start": "here"}
    if end and str(end).strip(): q["end"] = str(end).strip()
    if purpose and str(purpose).strip(): q["purpose"] = str(purpose).strip()
    return f"{PUBLIC_BASE_URL or str(request.base_url).rstrip('/')}/map?" + urllib.parse.urlencode(q)

def _parse_xy(xy):
    try:
        lat, lng = [float(v) for v in str(xy).split(",")]
        return (lat, lng) if is_in_jeju(lat, lng) else None
    except Exception:
        return None

# [2026-11-02] 중국어로 적은 대표 관광지 이름 → 한국어 (화면 index.html 의 ZH_PLACES 와 같은 목록).
#  카카오 검색은 중국어 이름을 못 찾아서, MCP·API 로 '东门市场' 같은 이름이 와도 찾을 수 있게 함
ZH_PLACE_ALIAS = {
    '济州国际机场': '제주국제공항', '济州机场': '제주국제공항', '济州市厅': '제주시청', '济州市外巴士客运站': '제주시외버스터미널',
    '东门市场': '제주동문시장', '东门传统市场': '제주동문시장', '塔洞广场': '탑동광장', '龙头岩': '용두암', '三姓穴': '삼성혈',
    '济州牧官衙': '제주목관아', '七星路': '칠성로', '莲洞': '연동', '老衡洞': '노형동', '道头洞彩虹海岸路': '도두동 무지개해안도로',
    '梨湖测雨海水浴场': '이호테우해수욕장', '咸德海水浴场': '함덕해수욕장', '挟才海水浴场': '협재해수욕장', '月汀里海水浴场': '월정리해수욕장',
    '涯月': '애월', '城山日出峰': '성산일출봉', '涉地可支': '섭지코지', '万丈窟': '만장굴', '汉拿树木园': '한라수목원',
    '西归浦每日偶来市场': '서귀포매일올레시장', '天地渊瀑布': '천지연폭포', '正房瀑布': '정방폭포', '中文旅游区': '중문관광단지',
    # [2026-11-28] 중국어로 적은 큰 호텔 이름 (济州梦想大厦 를 못 찾았음)
    '济州梦想大厦': '제주 드림타워', '济州梦想塔': '제주 드림타워', '梦想大厦': '제주 드림타워', '梦想塔': '제주 드림타워',
    '济州君悦酒店': '그랜드 하얏트 제주', '济州凯悦酒店': '그랜드 하얏트 제주', '君悦酒店': '그랜드 하얏트 제주',
    '济州新罗酒店': '제주신라호텔', '济州乐天酒店': '롯데호텔 제주', '济州新罗舒泰酒店': '신라스테이 제주',
    '济州喜来登酒店': '쉐라톤 제주호텔', '喜来登酒店': '쉐라톤 제주호텔', '济州华美达广场酒店': '쉐라톤 제주호텔', '华美达广场酒店': '쉐라톤 제주호텔',   # [2026-11-30]
}


# [2026-11-26] 영어로 적은 대표 장소 이름 → 한국어 (카카오 검색은 'Jeju City Hall'을 못 찾음). 띄어쓰기·기호·대소문자는 무시
EN_PLACE_ALIAS = {
    'jejucityhall': '제주시청', 'seogwipocityhall': '서귀포시청', 'jejuinternationalairport': '제주국제공항', 'jejuairport': '제주국제공항',
    'jejubusterminal': '제주시외버스터미널', 'jejuintercitybusterminal': '제주시외버스터미널',
    'ramadaplazajeju': '쉐라톤 제주호텔', 'ramadaplazajejuhotel': '쉐라톤 제주호텔', 'ramadaplazajejuoceanfront': '쉐라톤 제주호텔', 'ramadaplaza': '쉐라톤 제주호텔',
    'sheratonjeju': '쉐라톤 제주호텔', 'sheratonjejuhotel': '쉐라톤 제주호텔',      # [2026-11-30] 탑동 라마다프라자 → 쉐라톤 제주호텔
    'dongmunmarket': '제주동문시장', 'dongmuntraditionalmarket': '제주동문시장', 'jejudongmunmarket': '제주동문시장',
    'tapdong': '탑동광장', 'tapdongplaza': '탑동광장', 'yongduam': '용두암', 'yongduamrock': '용두암', 'dragonheadrock': '용두암',
    'samseonghyeol': '삼성혈', 'jejumokgwana': '제주목관아', 'chilseongro': '칠성로',
    'hamdeokbeach': '함덕해수욕장', 'hyeopjaebeach': '협재해수욕장', 'woljeongribeach': '월정리해수욕장', 'ihotewoobeach': '이호테우해수욕장',
    'aewol': '애월', 'seongsanilchulbong': '성산일출봉', 'seongsansunrisepeak': '성산일출봉', 'sunrisepeak': '성산일출봉',
    'seopjikoji': '섭지코지', 'manjanggul': '만장굴', 'manjanggulcave': '만장굴', 'hallaarboretum': '한라수목원', 'hallimpark': '한림공원',
    'seogwipoollemarket': '서귀포매일올레시장', 'seogwipomaeilollemarket': '서귀포매일올레시장',
    'cheonjiyeonfalls': '천지연폭포', 'cheonjiyeonwaterfall': '천지연폭포', 'jeongbangfalls': '정방폭포', 'jeongbangwaterfall': '정방폭포',
    'jungmun': '중문관광단지', 'jungmuntouristcomplex': '중문관광단지', 'jungmunresort': '중문관광단지',
    'jejunationaluniversity': '제주대학교', 'udo': '우도', 'udoisland': '우도', 'seongpanak': '성판악',
}

def en_place_alias(q):
    k = re.sub(r"[^a-z0-9]", "", str(q or "").lower())
    return EN_PLACE_ALIAS.get(k) or EN_PLACE_ALIAS.get(re.sub(r"^the", "", k))


# [2026-11-05] 사전에 없는 중국어 장소 이름: 한자를 한국어 소리로 읽어 봄 (西門公設市場 → 서문공설시장, 龍頭巖 → 용두암)
#  - 제주 지명·시장·해변 이름은 대부분 한자어라 잘 맞음. 번체(대만·홍콩)·간체 모두 받음
#  - 중국어로 뜻이 다른 낱말(机场=공항, 旅游区=관광단지 …)은 먼저 한국어 말로 바꿈
ZH_WORD_KO = [
              # [2026-11-26] 호텔 이름: 한자 소리로 읽으면 틀림 (城市酒店 → '성시 호텔', 神话世界 → '신화세계'). 중국어 페이지는 숙소 이름부터 넣는데 못 찾았음
              ("乐天城市酒店", "롯데시티호텔"), ("城市酒店", "시티호텔"), ("神话世界", "신화월드"), ("梦想塔", "드림타워"),
              ("新罗舒泰", "신라스테이"), ("君悦", "그랜드 하얏트"), ("凯悦", "하얏트"), ("华美达广场", "라마다프라자"), ("华美达", "라마다"),
              ("万豪", "메리어트"), ("希尔顿", "힐튼"), ("假日酒店", "홀리데이인"), ("宜必思", "이비스"), ("贝斯特韦斯特", "베스트웨스턴"),
              ("最佳西方", "베스트웨스턴"), ("海比奇", "해비치"), ("凤凰岛", "휘닉스 아일랜드"), ("百乐达斯", "파르나스"),
              ("东方酒店", "오리엔탈호텔"), ("太平洋酒店", "퍼시픽호텔"), ("皇家酒店", "로얄호텔"), ("海洋套房", "오션스위츠"),
              ("度假酒店", "리조트"), ("度假村", "리조트"), ("大酒店", "호텔"), ("大饭店", "호텔"), ("饭店", "호텔"), ("宾馆", "호텔"), ("旅馆", "호텔"),
              ("民宿", "게스트하우스"),
              ("国际机场", "국제공항"), ("机场", "공항"), ("旅游度假区", "관광단지"), ("旅游区", "관광단지"), ("度假区", "관광단지"),
              ("汉拿山", "한라산"), ("偶来", "올레"), ("客运站", "터미널"), ("巴士站", "정류장"), ("公交站", "정류장"), ("酒店", "호텔"),
              ("星巴克", "스타벅스"), ("乐天", "롯데"), ("便利店", "편의점"), ("免税店", "면세점"), ("博物馆", "박물관"), ("美术馆", "미술관"),
              ("海水浴场", "해수욕장"), ("海边", "해변"), ("海滩", "해변"),
              # 뜻으로 지은 중국어 이름·소리를 옮긴 이름 (한자 소리로 읽으면 틀리는 곳)
              ("龙头海岸", "용머리해안"), ("城邑民俗村", "성읍민속마을"), ("拒文岳", "거문오름"), ("思连伊林荫路", "사려니숲길"),
              ("思连伊林道", "사려니숲길"), ("思连伊", "사려니"), ("牛沼河口", "쇠소깍"), ("外突岩", "외돌개"), ("外石岩", "외돌개"),
              ("鸟岛", "새섬"), ("彩虹海岸路", "무지개해안도로"), ("泰迪熊博物馆", "테디베어뮤지엄"), ("火山口", "분화구"),
              ("多朗时岳", "다랑쉬오름"), ("龙眼伊岳", "용눈이오름"), ("龙眼岳", "용눈이오름"), ("白药伊岳", "백약이오름"),
              ("新昌风车海岸路", "신창풍차해안도로"), ("风车海岸路", "풍차해안도로"), ("雪绿茶博物馆", "오설록티뮤지엄"), ("雪绿", "오설록"),
              ("偶来小路", "올레길"), ("海女博物馆", "해녀박물관"), ("海女", "해녀"), ("油菜花", "유채꽃"), ("绿茶", "녹차"),
              ("一洞", "1洞"), ("二洞", "2洞"), ("三洞", "3洞"), ("一里", "1里"), ("二里", "2里"), ("三里", "3里")]
try:
    import opencc as _opencc, hanja as _hanja
    _T2S, _S2T = _opencc.OpenCC("t2s"), _opencc.OpenCC("s2t")
except Exception as _e:          # 패키지가 없으면 이 기능만 꺼짐
    print(f"ℹ️ [중국어 장소] 한자 읽기 기능을 쓸 수 없어요: {_e}")
    _T2S = _S2T = _hanja = None

def zh_simplified(q):
    """번체 → 간체 (대만·홍콩 관광객이 쓴 글자도 같은 사전으로 찾게)"""
    try: return _T2S.convert(q) if _T2S else q
    except Exception: return q

def zh_hanja_reading(q):
    """중국어 장소 이름을 한국어 한자 소리로 (못 읽으면 None)"""
    if not _hanja or not re.search(r"[\u4e00-\u9fff]", q or ""): return None
    try:
        t = zh_simplified(q)
        parts = []
        for zh, ko in sorted(ZH_WORD_KO, key=lambda x: -len(x[0])):      # 긴 말부터 (泰迪熊博物馆 이 博物馆 보다 먼저)
            t = t.replace(zh, f" {ko} ")
        for chunk in re.split(r"(\s+)", t):
            parts.append(_hanja.translate(_S2T.convert(chunk), "substitution") if re.search(r"[\u4e00-\u9fff]", chunk) else chunk)
        out = re.sub(r"\s+", " ", "".join(parts)).strip()
        return out if re.search(r"[가-힣]", out) and not re.search(r"[\u4e00-\u9fff]", out) else None
    except Exception:
        return None

def _ko_place_query(query):
    """한글이 없는 입력(중국어·영어)을 한국어 장소 이름으로 바꿀 수 있으면 바꿈 (대표 관광지 → 정류장 번역 → 한자 소리 순)"""
    q = str(query or "").strip()
    if not q or re.search(r"[가-힣]", q): return q
    s_ = zh_simplified(q)
    return (ZH_PLACE_ALIAS.get(q) or ZH_PLACE_ALIAS.get(s_) or en_place_alias(q) or bus.ko_from_foreign(q) or bus.ko_from_foreign(s_)
            or zh_hanja_reading(q) or q)


def search_kakao_place(query: str):
    """[2026-11-28] '숙소'·'맛집'·이모지처럼 어디인지 알 수 없는 말은 찾지 않음 (아무 곳이나 잡히던 것)
    [수정 2026-10-14 #3] 제주 안의 결과를 우선 고르고, 제주 밖 결과만 있으면 out_of_jeju 표시를 붙여 반환
    [수정 2026-10-14 #12] 예전엔 '장소 이름 검색'만 써서 도로명 주소(예: 서광로3길 26-2)를 못 찾았음.
    → 주소처럼 생긴 입력은 '주소 검색'을 먼저, 아니면 장소 검색 후 못 찾으면 주소 검색으로 한 번 더 찾음"""
    # [2026-10-30] 중국어·영어로 적은 정류장 이름(예: 济州国际机场（600路）)은 한국어 이름으로 바꿔서 찾음 (정류장 번역 자료)
    if _too_vague(query): return None
    if query and not re.search(r"[가-힣]", str(query)):
        qs = zh_simplified(str(query).strip())
        if str(query).strip() in ZH_PLACE_ALIAS or qs in ZH_PLACE_ALIAS:
            query = ZH_PLACE_ALIAS.get(str(query).strip()) or ZH_PLACE_ALIAS[qs]
        elif en_place_alias(query):
            query = en_place_alias(query)
        else:
            hit = bus.stop_from_foreign(query) or bus.stop_from_foreign(qs)
            if hit: return hit
            query = _ko_place_query(query)
    if _looks_like_stop_label(query):      # [2026-12-07] '산천단 한국폴리텍대학[동]'처럼 우리가 건넨 정류장 이름은 우리 목록에서 먼저
        own = _own_stop_place(query)
        if own: return own
    query0 = query
    # [추가 2026-11-19] '용담'처럼 동네 이름만 쳤으면 가게가 아니라 그 동네 중심으로
    dc = _dong_center(query)
    if dc: return dc
    query = _ko_alias(query)       # '제주시외버스터미널' → 등록 이름 '제주시버스터미널'
    looks_like_address = bool(ADDRESS_PATTERN.search(str(query)))
    if looks_like_address:
        hit = _kakao_address_lookup(query)
        if hit: return hit
    hit, outside = _kakao_keyword_lookup(query)
    if hit: return hit
    if not looks_like_address:
        hit = _kakao_address_lookup(query)
        if hit: return hit
    return _own_stop_place(query0) or outside      # [2026-12-07] 카카오에 없는 이름이 우리 정류장 이름과 같으면 그 정류장

# ---------------------------------------------------------------------------
# [수정 2026-10-14 #1] 테마별 장소 검색 규칙
# 기존에는 테마 글자("안심")를 그대로 카카오 '키워드 검색'에 넣어서
# "리얼안심탕수육", "제주안심공인중개사", "안심무인택배함"처럼
# 가게 이름에 '안심'이 들어간 곳이 안심 장소로 추천되는 문제가 있었음.
# → '안심' 테마는 카카오 '카테고리 검색'으로 바꿔서
#    실제로 밤길에 도움이 되는 업종(편의점, 경찰 지구대·파출소)만 찾도록 함.
# → 다른 테마(카페, 관광 등)는 기존처럼 키워드 검색을 그대로 사용.
# ---------------------------------------------------------------------------
BEACH_EXCLUDE_CATS = ("음식점", "카페", "편의점", "숙박", "부동산", "주거", "가정,생활", "쇼핑", "금융", "서비스,산업", "교육", "병원", "자동차")

THEME_POI_RULES = {
    "빠른길": [],   # 주변 장소를 찾지 않고 가장 빠른 길만 계산
    "안심": [
        {"type": "category", "code": "CS2", "label": "편의점"},
        # PO3(공공기관) 중 경찰 시설만 남김 (주민센터·우체국 등은 제외)
        {"type": "category", "code": "PO3", "require": ["경찰", "지구대", "파출소", "치안센터"]},
    ],
    # [수정 2026-10-14 #5] 정해진 테마만 받도록 목록화. 업종이 분명한 테마는 카테고리 검색 사용
    "음식점": [{"type": "category", "code": "FD6", "exclude_categories": ("술집",)}],   # [2026-11-02] 호프·주점은 음식점 길에서 뺌
    "카페": [{"type": "category", "code": "CE7"}],
    "관광지": [{"type": "category", "code": "AT4"}, {"type": "category", "code": "CT1"}],
    # 카카오에 '옷가게' 카테고리 코드가 없어서 키워드 검색 + 업종(패션·의류) 확인으로 거름
    "옷가게": [{"type": "keyword", "query": "옷가게", "require": ["패션", "의류"]}],
    # [수정 2026-10-15 #24] 바닷가 길: 해안선 데이터 대신 해변·포구·해안 장소를 기준으로 판단
    "바닷가": [{"type": "keyword", "query": q, "label": "바닷가",
                "require": ["해수욕장", "해변", "포구", "항구", "등대", "해안", "바다"],
                # [수정 2026-10-24] 'GS25 함덕해변점', '대명해변타운'처럼 이름에만 해변이 들어간 가게·아파트는 뺌
                "exclude_categories": BEACH_EXCLUDE_CATS} for q in ("해변", "포구", "해안")],
    # [수정 2026-10-15 #25] 새로운 길: 주변 장소가 아니라 '최단 경로와 얼마나 다른지'로 고름
    "새로운길": [],
    # [수정 2026-10-15 #30] 평지 길: 주변 장소가 아니라 '오르막이 얼마나 적은지'로 고름 (수치표고모델 필요)
    "평지": [],
    # [수정 2026-10-16] 언덕 길: 평지 길의 반대 — 오르막이 많은 길 (운동하고 싶을 때)
    "언덕": [],
}
POI_LESS_THEMES = {"빠른길", "안심", "새로운길", "평지", "언덕"}

# [수정 2026-10-20] 음식 종류로 고르기 — "뜨끈한 국물 요리", "고기 먹고 싶어", "회 먹을 데" 처럼 말해도
#  음식점 중에서 그 종류만 골라 냄 (카카오 음식점 분류나 가게 이름에 그 말이 있는 곳)
FOOD_GROUPS = {
    "국물요리": {"display": "국물 요리집이 많은 길",
               "triggers": ("국물", "국류", "국밥", "뜨끈", "뜨뜻", "따뜻한국", "따끈", "해장", "찌개", "곰탕", "갈비탕", "감자탕", "설렁탕", "국수", "몸국", "칼국수"),
               "words": ("해장국", "국밥", "곰탕", "설렁탕", "국수", "칼국수", "갈비탕", "감자탕", "순대국", "순댓국", "육개장", "몸국",
                         "수제비", "찌개", "전골", "매운탕", "추어탕", "삼계탕", "우동", "쌀국수", "짬뽕", "샤브샤브", "보말", "해물탕")},
    "고기집": {"display": "고기집이 많은 길",
             "triggers": ("고기", "흑돼지", "삼겹", "갈비", "구이", "돼지", "소고기", "곱창", "막창"),
             "words": ("육류,고기", "흑돼지", "삼겹살", "돼지고기", "갈비", "소고기", "곱창", "막창", "고깃집", "고기")},
    "해산물": {"display": "해산물집이 많은 길",
             "triggers": ("회먹", "회집", "해산물", "해물", "생선", "횟집", "갈치", "고등어", "전복", "초밥", "스시"),
             "words": ("해물,생선", "회", "해산물", "횟집", "생선", "갈치", "고등어", "전복", "초밥", "스시", "조개")},
    "면요리": {"display": "면 요리집이 많은 길",
             "triggers": ("면요리", "면집", "냉면", "라멘", "파스타", "짜장", "우동"),
             "words": ("국수", "칼국수", "냉면", "우동", "라멘", "쌀국수", "파스타", "짜장", "짬뽕", "소바")},
    "분식": {"display": "분식집이 많은 길", "triggers": ("분식", "떡볶이", "김밥"), "words": ("분식", "떡볶이", "김밥", "순대")},
}
for _k, _g in FOOD_GROUPS.items():
    THEME_POI_RULES[_k] = [{"type": "category", "code": "FD6", "require": list(_g["words"]), "require_in_category": False}]


def _theme_word(theme):
    """문장에 넣을 장소 이름 (예: '국물요리' → '국물 요리집', 'custom:약국' → '약국')"""
    if theme in FOOD_GROUPS:
        return re.sub(r"(이|가) 많은 길$", "", FOOD_GROUPS[theme]["display"])
    return theme.split(":", 1)[-1]


def _food_group_of(w0):
    """말 속에 음식 종류가 있으면 그 묶음 이름 (예: '뜨끈한국류위주의음식점' → '국물요리')"""
    if w0 in ("회", "회집", "횟집"): return "해산물"
    for k, g in FOOD_GROUPS.items():
        if any(t in w0 for t in g["triggers"]):
            return k
    return None     # 길 주변 장소 목록을 보여주지 않는 테마

# 사용자가 고르는 선택지 이름 → 내부 테마 이름
THEME_DISPLAY = {
    "빠른길": "빠른 길", "안심": "밝은 길", "옷가게": "옷가게가 많은 길",
    "음식점": "음식점이 많은 길", "관광지": "관광지가 많은 길", "카페": "카페가 많은 길",
    "바닷가": "바닷가 길", "새로운길": "새로운 길", "평지": "평지 길", "언덕": "언덕 길",
}
THEME_ALIASES = {
    "빠른길": "빠른길", "최단": "빠른길", "최단경로": "빠른길",
    "밝은길": "안심", "안심": "안심", "안전": "안심", "안심길": "안심",
    # [2026-11-26] '안전한 길로 가고 싶어'를 못 알아들었음 (앱의 핵심 낱말인데 '안전', '밝은길'만 됐음)
    "안전한": "안심", "안전한길": "안심", "밝은": "안심", "환한": "안심", "환한길": "안심", "안심되는": "안심", "무섭지않은": "안심",
    "덜무서운": "안심", "가로등많은": "안심", "가로등": "안심", "밤길": "안심", "야간": "안심",
    # 영어·중국어로 적은 길 종류 (띄어쓰기 없이, 소문자로 비교)
    "safe": "안심", "safest": "안심", "safety": "안심", "bright": "안심", "brightest": "안심", "welllit": "안심", "lit": "안심",
    "安全": "안심", "明亮": "안심", "亮": "안심",
    "fast": "빠른길", "fastest": "빠른길", "quick": "빠른길", "quickest": "빠른길", "short": "빠른길", "shortest": "빠른길", "最快": "빠른길", "最短": "빠른길",
    "flat": "평지", "easy": "평지", "平坦": "평지", "hill": "언덕", "hilly": "언덕", "uphill": "언덕",
    "cafe": "카페", "cafes": "카페", "coffee": "카페", "咖啡": "카페", "咖啡店": "카페",
    "food": "음식점", "restaurant": "음식점", "restaurants": "음식점", "美食": "음식점", "餐厅": "음식점",
    "sea": "바닷가", "seaside": "바닷가", "coast": "바닷가", "coastal": "바닷가", "beach": "바닷가", "ocean": "바닷가", "海边": "바닷가",
    "new": "새로운길", "different": "새로운길", "sightseeing": "관광지", "tourist": "관광지", "景点": "관광지", "shopping": "옷가게",
    "옷가게": "옷가게", "옷": "옷가게", "의류": "옷가게", "쇼핑": "옷가게",
    "음식점": "음식점", "식당": "음식점", "맛집": "음식점",
    "카페": "카페",
    "관광지": "관광지", "관광": "관광지",
    "바닷가": "바닷가", "바다": "바닷가", "해안": "바닷가", "해변": "바닷가", "해안길": "바닷가", "바닷길": "바닷가",
    "새로운길": "새로운길", "새길": "새로운길", "안가본길": "새로운길", "색다른길": "새로운길", "다른길": "새로운길",
    "처음가는길": "새로운길", "새로운": "새로운길",
    "평지": "평지", "평지길": "평지", "평탄": "평지", "평탄한": "평지", "완만한": "평지", "편한": "평지", "편한길": "평지",
    "힘들지않은": "평지", "오르막없는": "평지", "오르막적은": "평지", "언덕없는": "평지", "경사없는": "평지",
    "언덕": "언덕", "언덕길": "언덕", "오르막": "언덕", "오르막길": "언덕", "오르막많은": "언덕", "운동": "언덕", "운동길": "언덕",
    "경사있는": "언덕", "가파른": "언덕", "평지아닌": "언덕", "평지가아닌": "언덕", "평지말고": "언덕", "등산": "언덕",
}

def normalize_theme(purpose):
    """'옷가게가 많은 길', '밝은 길' 처럼 들어와도 내부 테마 이름으로 바꿈. 모르는 테마면 None"""
    p = _strip_theme_words(purpose)
    if p in THEME_ALIASES: return THEME_ALIASES[p]
    if p.endswith('길') and p[:-1] in THEME_ALIASES: return THEME_ALIASES[p[:-1]]
    # [2026-11-26] 영어·중국어: 'Bright route', 'safe way', '安全的路' → 뒤에 붙은 '길'이라는 말을 떼고 소문자로
    q = re.sub(r"(routes?|paths?|ways?|roads?|streets?|walks?|的路线|路线|的路|之路|路)$", "", p.lower())
    q = re.sub(r"^(the|a)", "", q) if q not in THEME_ALIASES else q
    if q and q in THEME_ALIASES: return THEME_ALIASES[q]
    return None

def theme_choices_text():
    return ", ".join(THEME_DISPLAY.values()) + ", 러닝 코스(달리기·마라톤, 5km 넘어도 됨), 그 외(원하는 장소를 직접 말하기)"

# ---------------------------------------------------------------------------
# [수정 2026-10-14 #7] '그 외' 테마: 목록에 없는 장소도 직접 말해서 찾을 수 있게 함
#  ① 카카오 업종 분류에 있는 말(약국, 병원, 은행 …) → 업종(카테고리)으로 정확히 검색
#  ② 업종 분류엔 없는 장소(꽃집, 공원, 서점 …) → 키워드 검색 후, 업종 설명에 그 말이 들어간 곳만 남김
#     (가게 '이름'에만 들어간 경우는 제외 → '안심탕수육' 같은 문제 방지)
#  ③ 장소가 아닌 조건(조용한 길, 오르막 없는 길 …) → 데이터가 없으므로 지원하지 않는다고 솔직히 안내
# ---------------------------------------------------------------------------
KAKAO_CATEGORY_WORDS = {
    "편의점": "CS2", "약국": "PM9", "병원": "HP8", "은행": "BK9", "주차장": "PK6",
    "숙박": "AD5", "숙소": "AD5", "호텔": "AD5", "문화시설": "CT1", "박물관": "CT1", "미술관": "CT1",
    "마트": "MT1", "대형마트": "MT1", "학교": "SC4", "학원": "AC5", "주유소": "OL7",
    "어린이집": "PS3", "유치원": "PS3", "공공기관": "PO3", "부동산": "AG2",
}

UNSUPPORTED_CONDITIONS = {
    "조용": "소음 데이터가 없어", "한적": "유동인구를 경로에 반영하지 못해", "사람": "유동인구를 경로에 반영하지 못해",
    "경치": "경치 데이터가 없어", "풍경": "경치 데이터가 없어",
    "오르막": "높낮이(경사) 데이터가 없어", "언덕": "높낮이(경사) 데이터가 없어", "경사": "높낮이(경사) 데이터가 없어",
    "평지": "높낮이(경사) 데이터가 없어", "계단": "계단 데이터가 없어", "휠체어": "보행 약자용 도로 데이터가 없어",
    "유모차": "보행 약자용 도로 데이터가 없어", "그늘": "그늘 데이터가 없어", "시원": "그늘 데이터가 없어",
    # [2026-11-26] '가장 예쁜 길'을 '가장 예쁜'이라는 장소가 많은 길로 알아듣던 것 고침
    "예쁜": "'예쁜 정도'를 잴 수 있는 자료가 없어", "이쁜": "'예쁜 정도'를 잴 수 있는 자료가 없어", "아름다": "'아름다운 정도'를 잴 수 있는 자료가 없어",
    "멋진": "'멋진 정도'를 잴 수 있는 자료가 없어",
}

SLOPE_WORDS = ("오르막", "언덕", "경사", "평지", "평탄", "완만", "비탈", "내리막")

def _strip_theme_words(purpose):
    p = re.sub(r'\s+', '', str(purpose or ''))
    p = re.sub(r'^(그외|기타|직접입력)[:：\-]?', '', p)
    p = re.sub(r'(이|가)?(많은|있는)길$', '', p)
    p = re.sub(r'(이|가)?많은$', '', p)
    return p

def _has_batchim(word):
    """마지막 글자에 받침이 있나 (한글·숫자·영어 끝 글자까지 처리, 예: GS25 → '오' → 받침 없음)"""
    ch = str(word or '').strip()[-1:] or ''
    if '가' <= ch <= '힣': return (ord(ch) - 0xAC00) % 28 != 0
    if ch.isdigit(): return ch in "013678"          # 영·일·삼·육·칠·팔 = 받침 있음
    if ch.isalpha(): return ch.lower() in "lmnr"    # 엘·엠·엔·알
    return None

def _josa_iga(word):
    b = _has_batchim(word)
    return '이(가)' if b is None else ('이' if b else '가')

def _josa_eulreul(word):
    b = _has_batchim(word)
    return '을(를)' if b is None else ('을' if b else '를')

def resolve_theme(purpose):
    """반환: (내부 테마 키, 화면 표시 이름, 오류 dict 또는 None)"""
    _req_state.substitute_note = None
    theme = normalize_theme(purpose)
    w0 = _strip_theme_words(purpose)
    # [수정 2026-10-15 #30] 오르막·평지 관련 말은 높낮이 데이터(DEM)가 있을 때만 받음
    if theme in ("평지", "언덕") or any(k in w0 for k in SLOPE_WORDS):
        if DEM is None:
            return None, None, {"success": False, "unsupported_theme": True,
                                "error": f"'{_short(purpose)}'은(는) 아직 지원하지 않습니다. 높낮이(경사) 데이터가 아직 연결되지 않았어요. "
                                         f"대신 고를 수 있는 경로: {', '.join(v for k, v in THEME_DISPLAY.items() if k not in ('평지', '언덕'))}, 그 외"}
        # '평지가 아닌 길', '평지 말고', '오르막 많은', '운동' → 언덕 길 / '오르막 없는', '평지' → 평지 길
        if theme == "언덕" or (any(k in w0 for k in ("평지", "평탄", "완만")) and any(n in w0 for n in ("아닌", "말고", "싫", "빼", "말구"))) \
                or any(k in w0 for k in ("많", "있는", "운동", "가파", "등산", "힘든")):
            return "언덕", THEME_DISPLAY["언덕"], None
        if theme == "평지" or any(k in w0 for k in ("평지", "평탄", "완만")) or any(n in w0 for n in ("없", "적", "덜", "안", "싫", "피", "낮", "말고")):
            return "평지", THEME_DISPLAY["평지"], None
        return "언덕", THEME_DISPLAY["언덕"], None
    fg = _food_group_of(w0) if theme in (None, "음식점") and not any(k in w0 for k in ("카페", "커피")) else None
    if fg:
        return fg, FOOD_GROUPS[fg]["display"], None
    if theme:
        return theme, THEME_DISPLAY[theme], None
    if any(k in w0 for k in ("바다", "해안", "해변", "바닷")):      # '바다가 보이는 길', '해안 따라' 등
        return "바닷가", THEME_DISPLAY["바닷가"], None
    if w0 in SUBSTITUTE_THEMES:
        target, note = SUBSTITUTE_THEMES[w0]
        _req_state.substitute_note = note
        return f"custom:{target}", f"{target}{_josa_iga(target)} 많은 길 ({w0} 대신)", None

    word = _strip_theme_words(purpose)
    if not word:
        return None, None, {"success": False, "need_theme": True,
                            "error": f"어떤 경로로 가고 싶은지 골라 주세요: {theme_choices_text()}"}

    # [수정 2026-10-14 #16] 버스정류장: 카카오 장소 검색에는 정류장이 없어서, 공공데이터 파일이 있을 때만 지원
    ds = local_dataset_for(word)
    if ds:
        lab = LOCAL_DATASETS[ds]["label"]
        return f"custom:{lab}", f"{lab}{_josa_iga(lab)} 많은 길", None

    for key, why in UNSUPPORTED_CONDITIONS.items():
        if key in word:
            return None, None, {"success": False, "unsupported_theme": True,
                                "error": f"'{_short(purpose)}'은(는) 아직 지원하지 않습니다. 현재 {why} 이 조건을 판단할 수 없습니다. "
                                         f"대신 고를 수 있는 경로: {theme_choices_text()}"}

    if len(word) < 2 or len(word) > 10:
        return None, None, {"success": False, "need_theme": True,
                            "error": f"'{purpose}'을(를) 이해하지 못했습니다. 다음 중에서 고르거나 원하는 장소 종류(예: 약국, 꽃집)를 말해 주세요: {theme_choices_text()}"}

    return f"custom:{word}", f"{word}{_josa_iga(word)} 많은 길", None

# ---------------------------------------------------------------------------
# [수정 2026-10-15 #32] 여러 경로 종류 함께 고르기 (예: "밝은 길 + 평지 길")
#  - '+', ',', '&', '/' 로 이어서 최대 3개
#  - '장소가 많은 길'(음식점·카페·바닷가·그 외 등)은 한 번에 하나만 (장소 검색을 여러 번 하면 느려지고 비교가 흐려짐)
# ---------------------------------------------------------------------------
MULTI_THEME_MAX = 3
_THEME_SPLIT = re.compile(r'\s*[+,&/＋]\s*')

def is_place_theme(t):
    return t not in POI_LESS_THEMES

def resolve_themes(purpose):
    """반환: (테마 목록, 화면 표시 이름, 오류 또는 None)"""
    parts = [x for x in _THEME_SPLIT.split(str(purpose or "")) if x.strip()]
    if len(parts) <= 1:
        t, name, err = resolve_theme(purpose)
        return ([t] if t else []), name, err
    themes, names, note = [], [], None
    for part in parts:
        t, name, err = resolve_theme(part)
        if err:
            return [], None, err
        note = note or getattr(_req_state, "substitute_note", None)
        if t not in themes:
            themes.append(t); names.append(name)
    _req_state.substitute_note = note
    if len(themes) > MULTI_THEME_MAX:
        return [], None, {"success": False, "need_theme": True,
                          "error": f"경로 종류는 한 번에 {MULTI_THEME_MAX}개까지 고를 수 있어요. 가장 중요한 것만 골라 주세요."}
    if "평지" in themes and "언덕" in themes:
        return [], None, {"success": False, "need_theme": True, "error": "평지 길과 언덕 길은 반대라서 함께 고를 수 없어요. 하나만 골라 주세요."}
    places = [n for t, n in zip(themes, names) if is_place_theme(t)]
    if len(places) > 1:
        return [], None, {"success": False, "need_theme": True,
                          "error": f"'장소가 많은 길'은 한 번에 하나만 고를 수 있어요 ({', '.join(places)} 중 하나). "
                                   f"밝은 길·평지 길·새로운 길·빠른 길과는 함께 고를 수 있어요."}
    return themes, " + ".join(names), None

def primary_theme(themes):
    """장소 검색·지도 표시에 쓸 대표 테마: 장소 테마가 있으면 그것, 없으면 밝은 길, 그것도 없으면 첫 번째"""
    for t in themes:
        if is_place_theme(t): return t
    return "안심" if "안심" in themes else themes[0]

def theme_value(c, t, ctx):
    """후보 길 c 가 테마 t 를 얼마나 잘 만족하는지 (클수록 좋음, 테마마다 단위가 달라서 나중에 0~1로 맞춤)"""
    if t == "빠른길": return -c["distance_m"]
    if t == "안심": return c["score"]
    if t == "평지": return -flat_effort(c, ctx.get("d_ref", 0)) if c.get("slope") else None
    if t == "언덕": return hill_gain(c, ctx.get("d_ref", 0)) if c.get("slope") else None
    if t == "새로운길": return -c.get("overlap", 1.0)
    d_ref = ctx.get("d_ref") or c["distance_m"]
    if t == "바닷가" and c.get("coast_pct") is not None:      # [2026-11-05] 바다에서 가까운 비율로
        detour = max(0.0, (c["distance_m"] - d_ref) / max(d_ref, 1.0) * 100.0)
        return c["coast_pct"] * 100.0 - detour * 0.3
    detour = max(0.0, (c["distance_m"] - d_ref) / max(d_ref, 1.0) * 100.0)
    return c["pois_per_km"] - detour * 0.1

def multi_theme_scores(cands, themes, ctx):
    """테마별 점수를 후보끼리 비교해 0~1로 맞춘 뒤 평균 → 여러 조건을 '함께' 가장 잘 맞추는 길"""
    for c in cands: c["multi_parts"] = {}
    for t in themes:
        vals = [theme_value(c, t, ctx) for c in cands]
        ok = [v for v in vals if v is not None]
        lo, hi = (min(ok), max(ok)) if ok else (0, 0)
        for c, v in zip(cands, vals):
            c["multi_parts"][t] = 0.0 if v is None else (1.0 if hi - lo < 1e-9 else (v - lo) / (hi - lo))
    for c in cands:
        c["multi_score"] = round(sum(c["multi_parts"].values()) / len(themes), 3)

def multi_theme_detail(best, base, themes):
    """고른 길이 각 조건에서 어떤지 한 줄씩 (최단 경로와 비교)"""
    out = []
    for t in themes:
        if t == "안심":
            out.append(f"안전 점수 {best['score']}점" + (f"(최단 경로 {base['score']}점)" if base is not best else ""))
        elif t in ("평지", "언덕"):
            bs, ss = best.get("slope"), base.get("slope")
            if bs: out.append(f"오르막 총 {bs['ascent_m']:.0f}m" + (f"(최단 경로 {ss['ascent_m']:.0f}m)" if ss and base is not best else ""))
        elif t == "새로운길":
            out.append(f"최단 경로와 겹치는 구간 {int(best.get('overlap', 1.0) * 100)}%")
        elif t == "빠른길":
            out.append(f"거리 {best['distance_m']:,}m")
        elif t == "바닷가" and best.get("coast_pct") is not None:
            out.append(f"길의 {int(round(best['coast_pct'] * 100))}%가 바다 옆" +
                       (f"(최단 경로 {int(round((base.get('coast_pct') or 0) * 100))}%)" if base is not best else ""))
        else:
            w = t.split(":", 1)[-1]
            out.append(f"길 주변 {w} {len(best['pois'])}곳" + (f"(최단 경로 {len(base['pois'])}곳)" if base is not best else ""))
    return ", ".join(out)

# ---------------------------------------------------------------------------
# [수정 2026-10-14 #18] 여러 곳에서 장소 찾기 (카카오 → 티맵)
#  - 카카오에 없는 종류(버스정류장 등)도 찾을 수 있도록 티맵 장소 검색을 두 번째로 사용
#  - 이름이 딱 맞지 않아도 찾을 수 있도록, 검색 결과에서 '가장 많이 나온 업종'을 그 장소 종류로 인정
#    (예: '빵집' 검색 → 대부분 '제과,베이커리' → 베이커리를 빵집으로 인정 / '꽃집식당' 같은 소수는 제외)
# ---------------------------------------------------------------------------
_req_state = threading.local()          # 요청마다 따로 쓰는 임시 규칙 (동시에 여러 요청이 와도 섞이지 않게)


def _kcache():
    """[2026-11-02] 카카오·티맵 장소 검색 결과를 '이 요청 안에서만' 다시 쓰는 캐시.
    예전엔 모든 요청이 전역 캐시 하나를 같이 쓰고 요청마다 비워서, 동시에 들어온 다른 요청의 캐시를 지우거나
    지우는 순간 오류가 나 결과를 버리는 일이 있었음. 이제 요청마다 새 상자를 만들고(_new_kcache),
    _parallel 이 일하는 스레드에 같은 상자를 넘겨 줌"""
    c = getattr(_req_state, "kcache", None)
    if c is None:
        c = _req_state.kcache = {}
    return c


def _new_kcache():
    _req_state.kcache = {}


def _kcache_put(key, value):
    c = _kcache()
    if len(c) > 1000:
        try: c.pop(next(iter(c)))
        except (StopIteration, KeyError, RuntimeError): pass
    c[key] = value

# [수정 2026-10-15 #40] 속도 개선: 서로 상관없는 티맵·카카오 요청을 한꺼번에 보냄
#  (예전엔 하나 끝나면 다음 것을 보내서, 들를 곳이 있으면 결과까지 20~30초 걸렸음)
#  요청마다 따로 쓰는 정보(_req_state)도 일하는 쪽에 그대로 넘겨 줌
PARALLEL_WORKERS = int(os.environ.get("PARALLEL_WORKERS", "8"))
POI_WORKERS = int(os.environ.get("POI_WORKERS", "24"))
def _mark(step):
    """단계별로 걸린 시간 기록 (결과의 timing 항목 — 어디서 느린지 확인용)"""
    lst = getattr(_req_state, "timing", None)
    if lst is not None:
        lst.append((step, datetime.now()))
def _parallel(calls, workers=None, deadline=None, fail=None, min_done=0):
    """calls = [함수, …] → 결과를 같은 순서로 돌려줌"""
    calls = list(calls)
    if len(calls) <= 1: return [c() for c in calls]
    st = dict(_req_state.__dict__)
    def run(fn):
        _req_state.__dict__.update(st)
        return fn()
    if deadline is None:
        with ThreadPoolExecutor(max_workers=min(len(calls), workers or PARALLEL_WORKERS)) as ex:
            return list(ex.map(run, calls))
    # [수정 2026-10-24] PlayMCP 가이드(응답 3초 안): 정해진 시간 안에 끝난 것만 쓰고, 늦은 것은 fail 값으로 둠
    from concurrent.futures import wait
    ex = ThreadPoolExecutor(max_workers=min(len(calls), workers or PARALLEL_WORKERS))
    futs = [ex.submit(run, c) for c in calls]
    wait(futs, timeout=max(0.1, deadline))
    from concurrent.futures import FIRST_COMPLETED
    while min_done and sum(1 for f in futs if f.done()) < min_done and not all(f.done() for f in futs):
        wait([f for f in futs if not f.done()], timeout=30, return_when=FIRST_COMPLETED)   # 하나도 안 끝났으면 첫 결과까지는 기다림
    ex.shutdown(wait=False, cancel_futures=True)
    out = []
    for f in futs:
        try:
            out.append(f.result() if f.done() and not f.cancelled() and f.exception() is None else fail)
        except Exception:
            out.append(fail)
    late = sum(1 for f in futs if not f.done())
    if late:
        _req_state.__dict__.setdefault("late_calls", 0)
        _req_state.late_calls = getattr(_req_state, "late_calls", 0) + late
    return out
PROBE_RADIUS_M = 5000                   # '이 근처에 이런 장소가 있긴 한가?'를 확인할 범위
DOMINANT_SHARE = 0.4                    # 검색 결과의 40% 이상이 같은 업종이면 그 업종을 인정

def _accepted_categories(word, items):
    """검색 결과 → 인정할 업종 집합
    ① 업종 이름에 그 단어가 들어간 업종 (예: '꽃집' → '꽃집,꽃배달')
    ② 결과의 40% 이상을 차지하는 업종. 단, 그 업종 가게들이 대부분 '이름'에 단어가 들어가서 걸린 경우는 제외
       (예: '빵집' → 이름에 빵집이 없는 파리바게뜨 등이 대부분 → '제과,베이커리' 인정
            '정류장' → '정류장카페' 같은 가게만 걸림 → 카페는 인정하지 않음)"""
    from collections import Counter
    cats = [p.get("category") for p in items]
    core = word[-3:] if len(word) >= 4 else word
    # [수정 2026-10-14 #22] 업종 이름이 단어 안에 들어 있어도 인정 (예: '공중화장실' 검색 → 업종 '화장실' 인정)
    acc = {c for c in cats if c and (word in c or core in c or (len(c) >= 2 and c in word))}
    if cats:
        top, n = Counter(cats).most_common(1)[0]
        if top and n >= 3 and n / len(cats) >= DOMINANT_SHARE:     # 결과가 1~2개뿐이면 우연일 수 있어 인정하지 않음
            members = [p for p in items if p.get("category") == top]
            name_hit = sum(1 for p in members if core in (p.get("name") or "")) / max(len(members), 1)
            if name_hit < 0.5:
                acc.add(top)
    return acc

def _tmap_poi_search(word, lat, lng, radius_km=1, count=200):
    """티맵 장소(POI) 통합 검색 — 거리순. 결과를 카카오와 같은 모양으로 바꿔서 돌려줌"""
    url = "https://apis.openapi.sk.com/tmap/pois"
    params = {"version": 1, "searchKeyword": word, "searchtypCd": "R", "centerLat": lat, "centerLon": lng,
              "radius": int(max(1, min(33, radius_km))), "count": count,
              "reqCoordType": "WGS84GEO", "resCoordType": "WGS84GEO"}
    try:
        res = _HTTP.get(url, headers={"appKey": TMAP_API_KEY}, params=params, timeout=4)
        if res.status_code == 204:          # 결과 없음
            return [], True
        if res.status_code != 200:
            return [], False
        pois = (((res.json() or {}).get("searchPoiInfo") or {}).get("pois") or {}).get("poi") or []
    except Exception:
        return [], False
    out = []
    for p in pois:
        try:
            plat = float(p.get("noorLat") or p.get("frontLat"))
            plng = float(p.get("noorLon") or p.get("frontLon"))
        except Exception:
            continue
        if _closed_name(p.get("name")): continue
        cat = (p.get("lowerBizName") or p.get("middleBizName") or p.get("upperBizName") or p.get("detailBizName") or "").strip()
        full_cat = " > ".join([x for x in (p.get("upperBizName"), p.get("middleBizName"), p.get("lowerBizName"), p.get("detailBizName")) if x])
        addr = " ".join([x for x in (p.get("upperAddrName"), p.get("middleAddrName"), p.get("lowerAddrName"),
                                     p.get("roadName"), p.get("firstBuildNo")) if x])
        out.append({"id": f"tmap{p.get('id') or p.get('pkey') or (round(plat, 6), round(plng, 6))}", "poi_id": p.get("id"),
                    "name": p.get("name") or word, "category": cat, "full_category": full_cat, "kind": _kind_path(full_cat),
                    "address": addr, "lat": plat, "lng": plng})
    return out, True

def _closed_name(name):
    """가게 이름에 휴업·폐업 표시가 붙어 있으면 True (카카오 장소 이름에 '(휴업중)'처럼 붙어 나옴)"""
    return bool(re.search(r"휴업|폐업|폐점|영업\s*종료", str(name or "")))


def _kakao_keyword_wide(word, lat, lng, radius_m=PROBE_RADIUS_M, code=None):
    """code 를 주면 카카오 분류 묶음 안에서만 찾음 (예: 'FD6' = 음식점만. '회'를 찾는데 '○○협회'가 나오지 않게)"""
    url = "https://dapi.kakao.com/v2/local/search/keyword.json"
    out = []
    for page in (1, 2, 3):
        try:
            res = _HTTP.get(url, headers={"Authorization": f"KakaoAK {KAKAO_API_KEY}"},
                               params={"query": word, "x": str(lng), "y": str(lat), "radius": radius_m, "size": 15,
                                       "page": page, "sort": "distance", **({"category_group_code": code} if code else {})}, timeout=3)
            if res.status_code != 200: break
            data = res.json()
        except Exception:
            break
        for d in data.get("documents", []):
            cat_full = d.get("category_name", "")
            if _closed_name(d.get("place_name")): continue
            out.append({"id": d.get("id"), "name": d.get("place_name"), "category": cat_full.split(">")[-1].strip(),
                        "full_category": cat_full, "kind": _kind_path(cat_full), "url": _place_link(d),
                        "address": d.get("road_address_name") or d.get("address_name"),
                        "lat": float(d["y"]), "lng": float(d["x"])})
        if data.get("meta", {}).get("is_end", True): break
    return out

def _filter_by_accepted(word, items, acc):
    return [p for p in items if p.get("category") in acc or word in (p.get("full_category") or "")]

def probe_custom_sources(word, lat, lng):
    """'word' 장소를 어디서 찾을 수 있는지 확인.
    반환: (규칙 목록, 출처 'kakao'/'tmap'/None, 근처에서 찾은 장소 목록, 기록용 정보)"""
    info = {}
    k_items = _kakao_keyword_wide(word, lat, lng)
    k_acc = _accepted_categories(word, k_items)
    k_ok = _filter_by_accepted(word, k_items, k_acc)
    info["kakao"] = {"raw": len(k_items), "matched": len(k_ok), "accepted": sorted(k_acc)}
    if k_ok:
        return [{"type": "keyword", "query": word, "accept_categories": sorted(k_acc), "accept_word": word}], "kakao", k_ok, info

    t_items, _ = _tmap_poi_search(word, lat, lng, radius_km=PROBE_RADIUS_M / 1000)
    t_acc = _accepted_categories(word, t_items)
    t_ok = [p for p in t_items if p.get("category") in t_acc or word in (p.get("full_category") or "")]
    info["tmap"] = {"raw": len(t_items), "matched": len(t_ok), "accepted": sorted(t_acc)}
    if t_ok:
        return [{"type": "tmap", "query": word, "accept_categories": sorted(t_acc), "accept_word": word}], "tmap", t_ok, info
    return [], None, [], info

def _tmap_poi_worker(lat, lng, radius_m, rule):
    cache_key = (round(lat, 4), round(lng, 4), ("tmap", rule.get("query"), tuple(sorted(rule.get("accept_categories") or ())), rule.get("accept_word")), radius_m)
    _hit = _kcache().get(cache_key)
    if _hit is not None: return _hit
    items, ok = _tmap_poi_search(rule.get("query", ""), lat, lng, radius_km=max(1, math.ceil(radius_m / 1000)))
    if not ok: return ([], False, False)
    acc, word = set(rule.get("accept_categories") or []), rule.get("accept_word") or ""
    items = [p for p in items if (p.get("category") in acc or (word and word in (p.get("full_category") or "")))
             and haversine_distance(lat, lng, p["lat"], p["lng"]) <= radius_m]
    result = (items, len(items) >= 200, True)
    _kcache_put(cache_key, result)
    return result

def get_theme_poi_rules(purpose):
    p = (purpose or "").strip()
    dyn = getattr(_req_state, "rules", {}) or {}
    if p in dyn:
        return dyn[p]
    if p in THEME_POI_RULES:
        return THEME_POI_RULES[p]
    if p.startswith("custom:"):
        word = p[len("custom:"):]
        if word in KAKAO_CATEGORY_WORDS:
            return [{"type": "category", "code": KAKAO_CATEGORY_WORDS[word]}]
        return [{"type": "keyword", "query": word, "require": [word], "require_in_category": True}]
    return [{"type": "keyword", "query": p}] if p else []

def _kind_path(cat_name):
    """[2026-11-09] 가게 종류를 '음식점 › 한식 › 국수'처럼 (카카오 분류 그대로, 저장하지 않고 보여 주기만)"""
    parts = [x.strip() for x in str(cat_name or "").split(">") if x.strip()]
    return " › ".join(parts) or None

def _place_link(doc):
    """[2026-11-09] 카카오맵 가게 정보 주소 (메뉴·영업시간은 카카오맵에서 직접 보게 링크만 줌)"""
    u = str(doc.get("place_url") or "").strip()
    return u.replace("http://", "https://", 1) if u.startswith("http") else None

def fetch_kakao_poi_worker(lat, lng, radius_m, rule):
    """[수정사항 6] 캐시 크기 제한(1000개) 및 예외 처리(빈 목록과 실패 구분)
    [수정 2026-10-14 #1] 키워드 검색 / 카테고리 검색을 규칙(rule)에 따라 골라서 사용"""
    if rule.get("type") == "local":
        ds = LOCAL_POI.get(rule.get("dataset"))
        if not ds: return ([], False, True)
        idx = ds["tree"].query_ball_point(to_meters(lat, lng), r=radius_m)
        return ([dict(ds["items"][i]) for i in idx], False, True)

    if rule.get("type") == "tmap":
        return _tmap_poi_worker(lat, lng, radius_m, rule)

    # [수정 2026-10-16] 같은 카테고리라도 이름표(label)·조건이 다르면 따로 저장 (편의점 길 + 안전 점수가 섞여 편의점이 파출소로 세지던 문제)
    rule_id = (rule.get("type"), rule.get("code") or rule.get("query"), rule.get("label"), tuple(rule.get("require") or ()), rule.get("group"))
    cache_key = (round(lat, 4), round(lng, 4), rule_id, radius_m)
    _hit = _kcache().get(cache_key)
    if _hit is not None: return _hit

    if rule.get("type") == "category":
        url = "https://dapi.kakao.com/v2/local/search/category.json"
        params = {"category_group_code": rule["code"], "x": str(lng), "y": str(lat), "radius": radius_m, "size": 15}
        target_keyword = ""
    else:
        url = "https://dapi.kakao.com/v2/local/search/keyword.json"
        target_keyword = rule.get("query", "")
        params = {"query": target_keyword, "x": str(lng), "y": str(lat), "radius": radius_m, "size": 15}
        if rule.get("group"): params["category_group_code"] = rule["group"]      # [2026-11-30] 예: 음식점 안에서만 찾기
    require_words = rule.get("require") or []
    fixed_label = rule.get("label")
    try:
        # [수정 2026-10-14 #9] 한 페이지(15곳)만 보던 것을 최대 3페이지(45곳)까지 확인
        docs, is_end = [], True
        for page in (1, 2, 3):
            params["page"] = page
            res = _HTTP.get(url, headers={"Authorization": f"KakaoAK {KAKAO_API_KEY}"}, params=params, timeout=3)
            if res.status_code != 200:
                if page == 1: return ([], False, False)
                break
            data = res.json()
            docs.extend(data.get('documents', []))
            is_end = data.get('meta', {}).get('is_end', True)
            if is_end: break
        
        valid_pois = []
        exclude_kw = ["제과", "베이커리", "카페", "주점", "술집", "바", "호프"]
        is_food = any(k in target_keyword for k in ["음식점", "식당"])
        
        for doc in docs:
            cat_name = doc.get('category_name', '')
            if _closed_name(doc.get('place_name')): continue      # [2026-11-02] '매거진 (휴업중)' 같은 쉬는 가게는 추천하지 않음
            if is_food and any(ex in cat_name for ex in exclude_kw): continue
            if rule.get("accept_categories") is not None:
                last = cat_name.split('>')[-1].strip()
                if last not in rule["accept_categories"] and rule.get("accept_word", "") not in cat_name: continue
            if rule.get("exclude_categories") and any(w in cat_name for w in rule["exclude_categories"]): continue
            if require_words:
                if rule.get("require_in_category"):
                    if not any(w in cat_name for w in require_words): continue
                elif not any(w in cat_name or w in (doc.get('place_name') or '') for w in require_words): continue

            valid_pois.append({
                "id": doc.get('id'), "name": doc.get('place_name'),
                "category": fixed_label or cat_name.split('>')[-1].strip(),
                "kind": _kind_path(cat_name), "url": _place_link(doc),
                "address": doc.get('road_address_name') or doc.get('address_name'),
                "lat": float(doc['y']), "lng": float(doc['x'])
            })
            
        result = (valid_pois, not is_end, True)
        _kcache_put(cache_key, result)
        return result
    except:
        return ([], False, False)

def fetch_time_aware_active_pois_parallel(polyline, target_keyword: str, radius_m: int = 150, sample_m: float = 200.0):
    """[수정사항 4, 6] 누적 거리 샘플링 및 병렬 검색 공정성 확보"""
    rules = get_theme_poi_rules(target_keyword)
    if not rules or not polyline or len(polyline) < 2: return [], False
    sample_nodes = resample_polyline_at_intervals(polyline, interval_m=sample_m)

    found_places = {}
    is_lower_bound = False

    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {executor.submit(fetch_kakao_poi_worker, lat, lng, radius_m, rule): i
                   for i, (lat, lng) in enumerate(sample_nodes) for rule in rules}
        for future in as_completed(futures):
            order_idx = futures[future]
            pois, over_limit, success = future.result()
            if success and over_limit: is_lower_bound = True
            for poi in pois:
                if poi["id"] not in found_places:
                    q = dict(poi); q["_order"] = order_idx      # [수정 2026-10-14 #9] 캐시 원본을 건드리지 않게 복사
                    found_places[poi["id"]] = q

    result_list = list(found_places.values())
    for poi in result_list:
        poi['_dist'] = min([haversine_distance(poi['lat'], poi['lng'], p[0], p[1]) for p in sample_nodes])
        
    return sorted(result_list, key=lambda x: (x['_order'], x['_dist'], x['id'])), is_lower_bound

def calculate_comprehensive_safety_score(lamps_per_km, mean_safe_dist):
    """(예전 점수 방식 — 2026-10-14부터 calculate_safety_score로 대체, 비교용으로만 남겨둠)"""
    lamp_score = min(100.0, (lamps_per_km / 150.0) * 100.0)
    if mean_safe_dist is not None and mean_safe_dist < float('inf'):
        safe_score = max(0.0, 100.0 - (mean_safe_dist / 5.0))
    else:
        safe_score = 0.0
    total = (lamp_score * 0.6) + (safe_score * 0.4)
    return round(total, 1), {"lamp_score": round(lamp_score, 1), "safe_score": round(safe_score, 1)}

# ---------------------------------------------------------------------------
# [수정 2026-10-14 #13·#15] 안전 점수 (100점 만점 = 가로등 50점 + 안전시설 50점)
#
#  ① 가로등 점수 (최대 50점) = 밝기 30점 + 끊김 없음 20점
#     - 밝기(30점): 1km당 가로등 수. 1km당 110개면 만점
#         (제주 경로 10여 개를 실제로 재보니 시내 최고가 약 100개/km, 읍면은 25~60개/km 였음.
#          최고 수준보다 조금 위에 만점을 두어 '시내면 다 만점'이 되지 않게 함)
#     - 끊김 없음(20점): 경로 중 '어두운 구간'(200m 안에 가로등 5개 미만) 비율만큼 감점
#         평균이 밝아도 중간에 캄캄한 구간이 있으면 그 길은 위험하다는 생각(가장 약한 곳이 안전을 결정)
#         어두운 구간 0% = 20점, 50% 이상 = 0점
#
#  ② 안전시설 점수 (최대 50점): 경로 가까이 있는 시설이 많을수록 점수가 올라감
#         지구대·파출소 1곳 = 5점 (경로에서 100m 안)
#         여성안심귀갓길 거점 1곳 = 3점 (경로에서 150m 안)
#         편의점 1곳 = 1점 (경로에서 100m 안)
#     - 1km당 합계로 계산. 1km당 20점이면 만점
#
#  숫자는 아래 SAFETY_SCORE 에서 바꾸면 전체에 바로 적용됨
# ---------------------------------------------------------------------------
SAFETY_SCORE = {
    "lamp_full_per_km": 110.0,     # 1km당 가로등 이만큼이면 밝기 점수 만점
    "lamp_density_max": 30.0,
    "lamp_continuity_max": 20.0,
    "dark_ratio_zero": 0.5,        # 어두운 구간이 경로의 이 비율 이상이면 끊김 없음 점수 0점
    "police_pt": 5.0,              # 지구대·파출소 1곳
    "safe_path_pt": 3.0,           # 여성안심귀갓길 거점 1곳
    "store_pt": 1.0,               # 편의점 1곳
    "facility_full_per_km": 20.0,  # 1km당 시설 점수 합이 이만큼이면 시설 점수 만점
    "facility_max": 50.0,
    "facility_near_m": 100.0,      # 편의점·파출소를 '경로 가까이'로 볼 거리
    "safe_path_near_m": 150.0,     # 안심귀갓길 거점을 '경로 가까이'로 볼 거리
}

def safe_paths_near_route(dense_nodes, r=None):
    """경로에서 r(m) 안에 있는 안심귀갓길 거점 목록 [(이름, lat, lng)]"""
    r = r or SAFETY_SCORE["safe_path_near_m"]
    if not safe_path_tree or not dense_nodes: return []
    idx = set()
    for lat, lng in dense_nodes:
        idx.update(safe_path_tree.query_ball_point(to_meters(lat, lng), r=r))
    out = []
    for i in sorted(idx):
        if i < len(safe_path_coords):
            name = safe_path_names[i] if i < len(safe_path_names) else "안심귀갓길"
            out.append({"name": name, "lat": float(safe_path_coords[i][0]), "lng": float(safe_path_coords[i][1])})
    return out

def calculate_safety_score(dist_m, lamp_count, safety_pois, safe_path_list, dark_m=0.0):
    S = SAFETY_SCORE
    km = max(dist_m / 1000.0, 0.05)
    lamps_per_km = lamp_count / km
    density_score = min(S["lamp_density_max"], lamps_per_km * S["lamp_density_max"] / S["lamp_full_per_km"])
    dark_ratio = min(1.0, max(0.0, dark_m / max(dist_m, 1.0)))
    continuity_score = S["lamp_continuity_max"] * max(0.0, 1.0 - dark_ratio / S["dark_ratio_zero"])
    lamp_score = density_score + continuity_score
    lamp_max = S["lamp_density_max"] + S["lamp_continuity_max"]

    police = [p for p in safety_pois if p.get("category") != "편의점"]
    stores = [p for p in safety_pois if p.get("category") == "편의점"]
    n_safe = len(safe_path_list)
    facility_pts = len(police) * S["police_pt"] + n_safe * S["safe_path_pt"] + len(stores) * S["store_pt"]
    facility_per_km = facility_pts / km
    facility_score = min(S["facility_max"], facility_per_km * S["facility_max"] / S["facility_full_per_km"])

    total = round(lamp_score + facility_score, 1)
    return total, {
        "lamp_score": round(lamp_score, 1), "lamp_max": lamp_max, "lamp_count": int(lamp_count),
        "lamps_per_km": round(lamps_per_km, 1),
        "lamp_density_score": round(density_score, 1), "lamp_density_max": S["lamp_density_max"],
        "lamp_continuity_score": round(continuity_score, 1), "lamp_continuity_max": S["lamp_continuity_max"],
        "dark_m": int(dark_m), "dark_ratio_pct": round(dark_ratio * 100, 1),
        "facility_score": round(facility_score, 1), "facility_max": S["facility_max"],
        "police": len(police), "stores": len(stores), "safe_paths": n_safe,
        "facility_points": facility_pts, "facility_points_per_km": round(facility_per_km, 1),
        "rule": (f"가로등 = 밝기(1km당 {S['lamp_full_per_km']:.0f}개면 {S['lamp_density_max']:.0f}점) + "
                 f"끊김 없음(어두운 구간 0%면 {S['lamp_continuity_max']:.0f}점, {S['dark_ratio_zero']*100:.0f}% 이상이면 0점) / "
                 f"안전시설 = 파출소 {S['police_pt']:.0f}점·안심귀갓길 {S['safe_path_pt']:.0f}점·편의점 {S['store_pt']:.0f}점, "
                 f"1km당 {S['facility_full_per_km']:.0f}점이면 {S['facility_max']:.0f}점")
    }

# ---------------------------------------------------------------------------
# [수정 2026-10-14 #14] 지도 페이지용 경로 저장소
# 경로를 계산할 때마다 지도에 그릴 정보(선 좌표, 어두운 구간, 시설 위치 등)를 잠깐 저장해 두고
# /map?id=... 페이지가 /api/route/{id} 로 불러가서 그림. 서버를 끄면 사라짐 (최근 300개까지 보관)
# ---------------------------------------------------------------------------
from collections import OrderedDict, Counter
import uuid
from fastapi import Request
from fastapi.responses import FileResponse, JSONResponse, Response

_ROUTE_STORE = OrderedDict()

def save_route_for_map(data):
    rid = uuid.uuid4().hex[:10]
    _ROUTE_STORE[rid] = data
    while len(_ROUTE_STORE) > 300:
        _ROUTE_STORE.popitem(last=False)
    return rid

def _index_html_path():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")

@app.api_route("/", methods=["GET", "HEAD"])   # HEAD: Render 같은 서버가 살아있는지 확인할 때 씀
def page_root():
    return FileResponse(_index_html_path(), headers={"Cache-Control": "no-cache"})

@app.get("/map")
def page_map():
    # [2026-11-05] 새로 올린 화면이 바로 보이게: 휴대폰 브라우저가 예전 지도 화면을 붙잡고 있지 않도록 매번 확인하게 함
    return FileResponse(_index_html_path(), headers={"Cache-Control": "no-cache"})

# [수정 2026-10-15 #39] Claude 커넥터 목록(디렉터리) 등록에 필요한 안내 페이지: 사용 안내, 개인정보 처리방침
def _static_page(name):
    from fastapi.responses import HTMLResponse
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "pages", name), encoding="utf-8") as f:
        html = f.read()
    contact = os.environ.get("SUPPORT_EMAIL", "").strip()
    html = html.replace("{{CONTACT}}", f'<a href="mailto:{contact}">{contact}</a>' if contact else "(연락처 준비 중)")
    html = html.replace("{{BASE}}", PUBLIC_BASE_URL or "")
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})

@app.get("/guide")
def page_guide():
    return _static_page("guide.html")

@app.get("/analysis")
def page_analysis():
    """[추가 2026-10-24] 데이터 분석 탭: 동네별 관광객 수 vs 가로등·보안등 수
    - 관광객: 최근 1년(2025.9~2026.8) 방문 패턴 보고서 12개월치 월평균 (data/tourism/visitors_monthly.csv)
    - 가로등: data/tourism/lamps_vs_tourists.csv
    - 용담2동(공항)은 넣은 결과·뺀 결과를 둘 다 보여 줌, 계절별 결과도 같이
    - [2026-11-11] 동네 넓이(면적_km2)를 넣어, 넓이가 비슷한 동네끼리 비교한 결과를 중심으로 보여 줌"""
    import csv, html as _h
    from fastapi.responses import HTMLResponse
    base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "tourism")
    with open(os.path.join(base, "lamps_vs_tourists.csv"), encoding="utf-8-sig") as f:
        info = {r["행정동"]: r for r in csv.DictReader(f)}
    with open(os.path.join(base, "visitors_monthly.csv"), encoding="utf-8-sig") as f:
        monthly = list(csv.DictReader(f))
    yms = sorted({m["분석월"] for m in monthly})
    lamps = {k: int(v["가로등_보안등"]) for k, v in info.items()}
    night = {k: (int(v["야간도착_순위_18_21"]) if v.get("야간도착_순위_18_21") else None) for k, v in info.items()}
    def avg(months):
        t = {}
        for m in monthly:
            if m["분석월"] in months: t[m["행정동"]] = t.get(m["행정동"], 0) + int(m["관광객_방문"])
        return {k: v / len(months) for k, v in t.items()}
    EXCLUDED = {"용담2동"}    # 용두암 등 관광지도 있지만 제주국제공항 이용객이 섞여 실제 관광객만 셀 수 없음
    def summ(t, excl):
        names = [k for k in sorted(t, key=lambda k: -t[k]) if not (excl and k in EXCLUDED)]
        top = names[:10]
        A, B = sum(t[k] for k in names), sum(lamps[k] for k in names)
        C, D = sum(t[k] for k in top), sum(lamps[k] for k in top)
        return {"top": top, "names": names, "ts": C / A * 100, "ls": D / B * 100, "pt": D / C * 1e4,
                "pr": (B - D) / (A - C) * 1e4, "rest_n": len(names) - 10}
    # [2026-11-11] 동네 넓이 반영 (교수님 조언): 가로등 수는 동네가 넓을수록 많아서, 넓이가 비슷한 동네끼리 비교
    area = {k: float(v["면적_km2"]) for k, v in info.items()}
    def size_groups(names):
        """넓이 순으로 줄 세워 작은·중간·큰 3묶음으로 나눔"""
        o = sorted(names, key=lambda k: area[k]); n = len(o)
        return {k: min(2, i * 3 // n) for i, k in enumerate(o)}
    def matched(t, names, group, key):
        """group 동네의 관광객 1만 명당 가로등이, 같은 묶음 안 나머지 동네와 비교해 몇 %인지"""
        got = exp = 0.0
        for b in set(key.values()):
            g = [k for k in names if key[k] == b and k in group]
            r = [k for k in names if key[k] == b and k not in group]
            if not g: continue
            if not r: return None
            got += sum(lamps[k] for k in g)
            exp += sum(t[k] for k in g) * sum(lamps[k] for k in r) / sum(t[k] for k in r)
        return got / exp * 100 if exp else None
    def by_type(names):
        return {k: 1 if k.endswith(("읍", "면")) else 0 for k in names}
    def fit(t, names):
        """log(가로등) = a + b·log(넓이) + c·log(관광객) → 넓이로 설명되는 몫, 넓이가 같을 때 관광객 2배면 가로등 몇 배"""
        import numpy as np
        y = np.log([lamps[k] for k in names]); la = np.log([area[k] for k in names]); lv = np.log([t[k] for k in names])
        def r2(X):
            X = np.column_stack([np.ones(len(y))] + X); c = np.linalg.lstsq(X, y, rcond=None)[0]
            return 1 - ((y - X @ c) ** 2).sum() / ((y - y.mean()) ** 2).sum(), c
        ra, _ = r2([la]); rv, _ = r2([lv]); _, c = r2([la, lv])
        return {"r2_area": ra * 100, "r2_vis": rv * 100, "x2": 2 ** c[2]}
    def dens(names):
        return sum(lamps[k] for k in names) / sum(area[k] for k in names)
    year = avg(yms)
    rank_all = {k: i + 1 for i, k in enumerate(sorted(year, key=lambda k: -year[k]))}
    s_all, s_ex = summ(year, False), summ(year, True)
    per = {k: lamps[k] / year[k] * 1e4 for k in year}
    used = s_ex["names"]; top10 = set(s_ex["top"])
    m_size = matched(year, used, top10, size_groups(used))
    m_all = matched(year, s_all["names"], set(s_all["top"]), size_groups(s_all["names"]))
    tk = by_type(used)
    m_eup = matched(year, [k for k in used if tk[k]], top10, {k: 0 for k in used if tk[k]})
    m_dong = matched(year, [k for k in used if not tk[k]], top10, {k: 0 for k in used if not tk[k]})
    d_eup = dens([k for k in used if tk[k] and k in top10]) / dens([k for k in used if tk[k] and k not in top10]) * 100
    d_dong = dens([k for k in used if not tk[k] and k in top10]) / dens([k for k in used if not tk[k] and k not in top10]) * 100
    fx = fit(year, used)
    night_set = {k for k in used if night.get(k)}
    dis_rank = {k: (int(v["장애인관광객_순위"]) if v.get("장애인관광객_순위") else None) for k, v in info.items()}
    dis_set = {k for k in used if dis_rank.get(k) and dis_rank[k] <= 10}
    sg = size_groups(used)
    m_night, m_dis = matched(year, used, night_set, sg), matched(year, used, dis_set, sg)
    mon = [matched(avg([m]), used, top10, sg) for m in yms]
    tiles = (f'<div class="tile"><span>동네마다 가로등 수가 다른 이유 중 동네 넓이로 설명되는 몫</span><b>{fx["r2_area"]:.0f}%</b></div>'
             f'<div class="tile"><span>넓이가 같을 때, 관광객이 2배인 동네의 가로등</span><b>{fx["x2"]:.2f}배</b></div>'
             f'<div class="tile"><span>넓이가 비슷한 동네끼리 비교한 관광객 1만 명당 가로등 (10개 동네 ÷ 나머지)</span><b>{m_size:.0f}%</b></div>')
    area_tbl = ("<tr><th>비교 방법</th><th class=n>관광객 1만 명당 가로등<br><span class=mu>나머지 = 100%</span></th><th class=n>1km²당 가로등<br><span class=mu>나머지 = 100%</span></th></tr>"
                f"<tr><td>읍·면끼리 (관광객 많은 {sum(1 for k in top10 if tk[k])}곳 vs 나머지 {sum(1 for k in used if tk[k] and k not in top10)}곳)</td><td class=n>{m_eup:.0f}%</td><td class=n>{d_eup:.0f}%</td></tr>"
                f"<tr><td>시내 동끼리 (관광객 많은 {sum(1 for k in top10 if not tk[k])}곳 vs 나머지 {sum(1 for k in used if not tk[k] and k not in top10)}곳)</td><td class=n>{m_dong:.0f}%</td><td class=n>{d_dong:.0f}%</td></tr>"
                f"<tr class=top><td>넓이 순 작은·중간·큰 3묶음 안에서 비교</td><td class=n>{m_size:.0f}%</td><td class=n>–</td></tr>")
    group_tbl = ("<tr><th>동네 묶음</th><th class=n>동네 수</th><th class=n>관광객 1만 명당 가로등<br><span class=mu>넓이 비슷한 나머지 = 100%</span></th></tr>"
                 f"<tr><td>관광객이 가장 많은 동네</td><td class=n>{len(top10)}</td><td class=n>{m_size:.0f}%</td></tr>"
                 f"<tr><td>저녁 6~9시 도착이 많은 동네 (티맵)</td><td class=n>{len(night_set)}</td><td class=n>{m_night:.0f}%</td></tr>"
                 f"<tr><td>장애인 관광객이 많은 동네</td><td class=n>{len(dis_set)}</td><td class=n>{m_dis:.0f}%</td></tr>"
                 f"<tr><td>12개월 달마다 따로 계산</td><td class=n>{len(top10)}</td><td class=n>{min(mon):.0f}~{max(mon):.0f}%</td></tr>")
    top = s_ex["top"]
    vmax = max([per[k] for k in top] + [s_ex["pr"]]) * 1.08
    pct = lambda v: f"{v / vmax * 100:.1f}%"
    bars = []
    for k in top:
        v = per[k]
        nt = f'<span class="mu"> · 밤 도착 {night[k]}위</span>' if night.get(k) else ""
        bars.append(f'<div class="row" title="{_h.escape(k)}: 관광객 월평균 {round(year[k]):,}명, 가로등 {lamps[k]:,}개 → 1만 명당 {v:.1f}개">'
                    f'<div class="lab">{_h.escape(k)} <span class="mu">({rank_all[k]}위)</span></div>'
                    f'<div class="track"><div class="bar" style="width:{pct(v)}"></div><span class="ref" style="left:{pct(s_ex["pr"])}"></span></div>'
                    f'<div class="val"><b>{v:.1f}</b>{nt}</div></div>')
    chart = (f'<div class="chart" role="img" aria-label="관광객 방문 상위 10개 동네의 관광객 1만 명당 가로등 수">{"".join(bars)}'
             f'<div class="row"><div class="lab"></div><div class="track legend">'
             f'<span class="rf" style="left:{pct(s_ex["pr"])}">나머지 {s_ex["rest_n"]}개 동네 평균 {s_ex["pr"]:.1f}</span></div><div class="val"></div></div></div>')
    compare = ("<tr><td></td><th class=n>용담2동 포함<br><span class=mu>43개 동네, 공항 이용객 섞임</span></th><th class=n>용담2동 제외<br><span class=mu>42개 동네</span></th></tr>"
               f"<tr><td>상위 10개 동네에 몰린 관광객</td><td class=n>{s_all['ts']:.0f}%</td><td class=n>{s_ex['ts']:.0f}%</td></tr>"
               f"<tr><td>같은 동네의 가로등·보안등</td><td class=n>{s_all['ls']:.0f}%</td><td class=n>{s_ex['ls']:.0f}%</td></tr>"
               f"<tr><td>관광객 1만 명당 가로등 (상위 10개 동네)</td><td class=n>{s_all['pt']:.1f}</td><td class=n>{s_ex['pt']:.1f}</td></tr>"
               f"<tr><td>관광객 1만 명당 가로등 (나머지 동네)</td><td class=n>{s_all['pr']:.1f}</td><td class=n>{s_ex['pr']:.1f}</td></tr>"
               f"<tr><td>상위 10개 동네가 나머지의 몇 % (넓이 보정 전)</td><td class=n>{s_all['pt'] / s_all['pr'] * 100:.0f}%</td><td class=n>{s_ex['pt'] / s_ex['pr'] * 100:.0f}%</td></tr>"
               f"<tr class=top><td>넓이가 비슷한 동네끼리 비교하면 몇 %</td><td class=n>{m_all:.0f}%</td><td class=n>{m_size:.0f}%</td></tr>")
    seasons = [("가을", "9~11월", ["2025-09", "2025-10", "2025-11"]), ("겨울", "12~2월", ["2025-12", "2026-01", "2026-02"]),
               ("봄", "3~5월", ["2026-03", "2026-04", "2026-05"]), ("여름", "6~8월", ["2026-06", "2026-07", "2026-08"]),
               ("1년 전체", "2025.9~2026.8", yms)]
    srows = []
    for nm, rng, ms in seasons:
        ms = [m for m in ms if m in yms]
        if not ms: continue
        t = avg(ms); b = summ(t, True)
        srows.append(f'<tr{" class=top" if nm == "1년 전체" else ""}><td>{nm} <span class=mu>({rng})</span></td>'
                     f'<td class=n>{matched(t, b["names"], set(b["top"]), size_groups(b["names"])):.0f}%</td><td class=n>{b["pt"] / b["pr"] * 100:.0f}%</td>'
                     f'<td style="white-space:normal">{_h.escape(", ".join(b["top"][:5]))} …</td></tr>')
    season_tbl = ("<tr><th>기간</th><th class=n>넓이 비슷한 동네끼리</th><th class=n>넓이 보정 전</th><th>관광객 많은 동네 (1~5위)</th></tr>" + "".join(srows))
    order = sorted(year, key=lambda k: rank_all[k])
    table = "".join(
        f'<tr{" class=top" if k in top else (" class=ex" if k in EXCLUDED else "")}><td>{_h.escape(k)}{" *" if k in EXCLUDED else ""}</td>'
        f'<td>{_h.escape(info[k]["시"])}</td><td class="n">{rank_all[k]}</td><td class="n">{round(year[k]):,}</td><td class="n">{lamps[k]:,}</td>'
        f'<td class="n">{area[k]:.1f}</td><td class="n">{per[k]:.1f}</td><td class="n">{lamps[k] / area[k]:.0f}</td><td class="n">{night[k] or "–"}</td></tr>' for k in order)
    below = sum(1 for k in top if per[k] < s_ex["pr"])
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "pages", "analysis.html"), encoding="utf-8") as f:
        page = f.read()
    rep = {"{{TILES}}": tiles, "{{CHART}}": chart, "{{AREA_TBL}}": area_tbl, "{{GROUP_TBL}}": group_tbl,
           "{{R2_AREA}}": f"{fx['r2_area']:.0f}", "{{R2_VIS}}": f"{fx['r2_vis']:.0f}", "{{X2}}": f"{fx['x2']:.2f}",
           "{{X2_PCT}}": f"{(fx['x2'] - 1) * 100:.0f}", "{{M_SIZE}}": f"{m_size:.0f}", "{{RAW_PCT}}": f"{s_ex['pt'] / s_ex['pr'] * 100:.0f}", "{{TABLE}}": table, "{{COMPARE}}": compare, "{{SEASONS}}": season_tbl,
           "{{N_REGIONS}}": str(len(year)), "{{N_USED}}": str(len(s_ex["names"])), "{{N_LAMPS}}": f"{sum(lamps.values()):,}",
           "{{N_MONTHS}}": str(len(yms)), "{{PERIOD}}": f"{yms[0][:4]}년 {int(yms[0][5:])}월 ~ {yms[-1][:4]}년 {int(yms[-1][5:])}월",
           "{{AVG}}": f"{s_ex['pr']:.1f}", "{{BELOW}}": str(below), "{{REST_N}}": str(s_ex["rest_n"])}
    for k in ("예래동", "애월읍", "표선면"):
        rep["{{V_" + k + "}}"] = f"{per[k]:.1f}"
        rep["{{N_" + k + "}}"] = str(night.get(k) or "–")
    for a, b in rep.items():
        page = page.replace(a, b)
    return HTMLResponse(page)

@app.get("/verify")
def page_verify():
    """[추가 2026-11-27] 데이터 검증 탭: 제주 도로 6,000구간 무작위 표본의 밝기 분포와, 그중 60곳을 로드뷰로 본 결과.
    쓰는 것은 공공 가로등 자료와 OSM 도로(우리 계산)뿐이고, 카카오 로드뷰는 링크로만 연결함(사진·검색 결과 저장 안 함)."""
    return _static_page("verify.html")

@app.get("/sources")
def page_sources():
    """[추가 2026-10-24] 데이터 출처 탭 (가로등·안전시설·높낮이·버스·관광 데이터)"""
    return _static_page("sources.html")

@app.get("/ads")
def page_ads():
    return _static_page("ads.html")


@app.get("/about")
def page_about():
    return _static_page("about.html")


@app.post("/api/ad/click")
async def ad_click(request: Request):
    """광고 칸의 버튼(길 찾기·가게 정보)을 눌렀을 때 화면이 알려 줌. 가게 번호만 받음"""
    ip = _client_ip(request.headers, request.client.host if request.client else "")
    if _rate_over("ad:" + ip, limit=30):
        return JSONResponse({"success": False, "error": "너무 많이 보냈어요."}, status_code=429)
    try:
        raw = await request.body()
        pid = str((json.loads(raw.decode("utf-8")) if len(raw) <= 300 else {}).get("id") or "")
    except Exception:
        pid = ""
    if not pid or pid not in {str(p.get("id")) for p in _load_partners()}:
        return JSONResponse({"success": False, "error": "모르는 가게예요."}, status_code=400)
    _ad_count(pid, "clicked")
    return {"success": True}


@app.get("/api/usage")
def usage_stats(days: int = Query(14), key: str = Query(None)):
    """[2026-11-27] 기능별로 며칠 동안 몇 번 쓰였는지 (날짜·기능·횟수만). 광고 숫자와 같은 열쇠로 봄"""
    if ADS_STATS_KEY and not secrets.compare_digest(str(key or ""), ADS_STATS_KEY):
        return JSONResponse({"success": False, "error": "열쇠(key)가 맞지 않아요."}, status_code=403)
    days = int(max(1, min(365, days or 14)))
    from datetime import timezone, timedelta
    since = (datetime.now(timezone(timedelta(hours=9))) - timedelta(days=days - 1)).strftime("%Y-%m-%d")
    rows, stored = None, "memory"
    if SUPABASE_URL and SUPABASE_KEY:
        try:
            r = _HTTP.get(f"{SUPABASE_URL}/rest/v1/{AD_STATS_TABLE}", timeout=4, headers=_ad_db_headers(),
                          params={"select": "day,partner_id,shown", "day": f"gte.{since}", "partner_id": f"like.{USE_PREFIX}*", "limit": "20000"})
            js = r.json() if r.status_code == 200 else None
            if isinstance(js, list): rows, stored = js, "db"
        except Exception:
            rows = None
    with _AD_LOCK:
        mem = [{"day": d, "partner_id": pid, "shown": v[0]} for (d, pid), v in (_AD_PENDING if rows is not None else _AD_MEM).items()]
    tot, by_day = {}, {}
    for row in (rows or []) + mem:
        pid = str(row.get("partner_id"))
        if not pid.startswith(USE_PREFIX) or str(row.get("day")) < since: continue
        k, n = pid[len(USE_PREFIX):], int(row.get("shown") or 0)
        tot[k] = tot.get(k, 0) + n
        by_day.setdefault(str(row.get("day")), {})[k] = by_day.get(str(row.get("day")), {}).get(k, 0) + n
    return {"success": True, "stored": stored, "days": days, "from": since, "total": dict(sorted(tot.items(), key=lambda kv: -kv[1])),
            "by_day": [{"day": d, **v} for d, v in sorted(by_day.items())],
            "note": "날짜·기능별 요청 횟수만 세요. 누가 썼는지는 적지 않아요. 검색 로봇이 연 것도 섞여 있어 '사람 수'가 아니에요."
                    + ("" if stored == "db" else " 지금은 서버 메모리에만 있어 서버가 다시 켜지면 0부터 세요.")}


@app.get("/status")
def page_status():
    """[2026-11-27] 발표·시연 전에 한눈에 보는 점검 화면 (서버·길찾기 계산·버스 자료가 준비됐는지)"""
    return _static_page("status.html")


@app.get("/api/ads/stats")
def ads_stats(days: int = Query(30), key: str = Query(None)):
    """광고가 며칠 동안 몇 번 보이고 눌렸는지 (가게별·날짜별 숫자만)"""
    if ADS_STATS_KEY and not secrets.compare_digest(str(key or ""), ADS_STATS_KEY):
        return JSONResponse({"success": False, "error": "열쇠(key)가 맞지 않아요."}, status_code=403)
    days = int(max(1, min(365, days or 30)))
    from datetime import timezone, timedelta
    since = (datetime.now(timezone(timedelta(hours=9))) - timedelta(days=days - 1)).strftime("%Y-%m-%d")
    rows, stored = None, "memory"
    if SUPABASE_URL and SUPABASE_KEY:
        try:
            r = _HTTP.get(f"{SUPABASE_URL}/rest/v1/{AD_STATS_TABLE}", timeout=4, headers=_ad_db_headers(),
                          params={"select": "day,partner_id,shown,clicked", "day": f"gte.{since}", "limit": "20000"})
            js = r.json() if r.status_code == 200 else None
            if isinstance(js, list): rows, stored = js, "db"
        except Exception:
            rows = None
    with _AD_LOCK:
        mem = [{"day": d, "partner_id": pid, "shown": v[0], "clicked": v[1]} for (d, pid), v in (_AD_PENDING if rows is not None else _AD_MEM).items()]
        mem_since = _AD_STATE["since"]
    names = {str(p.get("id")): p.get("name") for p in _load_partners()}
    tot, by_day = {}, {}
    for row in (rows or []) + mem:
        if str(row.get("day")) < since: continue
        pid = str(row.get("partner_id")); sh, ck = int(row.get("shown") or 0), int(row.get("clicked") or 0)
        if pid.startswith(USE_PREFIX): continue                  # 기능 사용 횟수는 /api/usage 에서 따로 보여 줌
        t = tot.setdefault(pid, [0, 0]); t[0] += sh; t[1] += ck
        b = by_day.setdefault((str(row.get("day")), pid), [0, 0]); b[0] += sh; b[1] += ck
    return {"success": True, "stored": stored, "days": days, "from": since,
            "partners": [{"id": pid, "name": names.get(pid), "shown": v[0], "clicked": v[1],
                          "click_pct": round(v[1] / v[0] * 100, 1) if v[0] else None} for pid, v in sorted(tot.items())],
            "by_day": [{"day": d, "id": pid, "shown": v[0], "clicked": v[1]} for (d, pid), v in sorted(by_day.items())],
            "note": ("날짜·가게별 숫자만 세요. 누가 봤는지는 적지 않아요." +
                     ("" if stored == "db" else f" 지금은 서버 메모리에만 세고 있어서({mem_since or '아직 없음'}부터), 서버가 다시 켜지면 0부터 다시 세요."))}

@app.get("/privacy")
def page_privacy():
    return _static_page("privacy.html")

@app.get("/api/config")
def read_config():
    """지도 페이지가 카카오 지도를 띄울 때 쓰는 JavaScript 키.
    (JavaScript 키는 원래 웹페이지에 공개되는 키라 내보내도 됨. 등록한 도메인에서만 동작함)"""
    return {"kakao_js_key": KAKAO_JS_KEY, "contact": os.environ.get("SUPPORT_EMAIL", "").strip() or None}

# ───────────────────────── [2026-11-22] 길 평가(피드백) 받기 ─────────────────────────
#  웹 지도에서 "이 길 어땠나요?"에 사용자가 직접 고른 답만 받음 (회원가입·이름 없음).
#  저장하는 것: 좋아요/별로예요, 고른 이유, 길 종류, 우리가 계산한 안전 점수.
#  저장하지 않는 것: 출발지·도착지, 걸은 길 좌표(티맵에서 받은 것), 장소 검색 결과(카카오에서 받은 것),
#   지도에서 누른 자리의 좌표(카카오 지도에서 얻은 것 — 2026-11-23부터 받지 않음), 접속 주소(IP), 기기 번호.
#   → 카카오·티맵에서 받은 것은 저장하지 않는다는 원칙 그대로.
#  저장 위치: SUPABASE_URL·SUPABASE_KEY 가 있으면 그 표(route_feedback)에, 없으면 서버의 임시 파일(서버가 다시 켜지면 사라짐).
#  지금은 모으기만 함 — 추천 점수에 반영하는 것은 평가가 충분히 쌓인 뒤에.
#  저장소에 만들어 둘 표 (Supabase SQL 편집기에 그대로 붙여 넣기):
#    create table route_feedback (
#      id bigint generated always as identity primary key,
#      created_at timestamptz not null, day date not null, rating text not null, reasons text,
#      spot_lat double precision, spot_lng double precision, themes text, mode text, score real, lang text);
#    alter table route_feedback enable row level security;   -- 정책을 만들지 않으면 서버용 비밀 키로만 읽고 쓸 수 있음
import asyncio
import json
import time as _fb_time
from datetime import timezone, timedelta
FEEDBACK_REASONS = {"dark": "어두워요", "blocked": "길이 막혔어요·없어요", "steep": "가팔라요·계단이 많아요", "detour": "너무 돌아가요",
                    "cars": "차가 많아요·인도가 없어요", "data": "가로등·정보가 실제와 달라요", "other": "그 밖에"}
FEEDBACK_FILE = os.environ.get("FEEDBACK_FILE", "/tmp/jeju119_feedback.jsonl")
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "").strip()
FEEDBACK_TABLE = os.environ.get("FEEDBACK_TABLE", "route_feedback").strip() or "route_feedback"
_FB_LOCK = threading.Lock()
_FB_HITS = {}                 # 접속 주소별 최근 보낸 시각 (도배 막기용. 메모리에만 두고 저장하지 않음)
FEEDBACK_PER_HOUR = 20


def _fb_too_many(ip):
    now = _fb_time.time()
    with _FB_LOCK:
        if len(_FB_HITS) > 5000: _FB_HITS.clear()
        hits = [t for t in _FB_HITS.get(ip, []) if now - t < 3600]
        if len(hits) >= FEEDBACK_PER_HOUR:
            _FB_HITS[ip] = hits
            return True
        hits.append(now); _FB_HITS[ip] = hits
        return False


def _fb_clean(body):
    """보낸 내용에서 정해진 항목만 골라 담음 (그 밖의 것은 버림). 잘못됐으면 (None, 까닭)"""
    if not isinstance(body, dict): return None, "형식이 올바르지 않아요."
    rating = str(body.get("rating") or "")
    if rating not in ("up", "down"): return None, "좋았는지 별로였는지 골라 주세요."
    reasons = [r for r in (body.get("reasons") or []) if isinstance(r, str) and r in FEEDBACK_REASONS] if isinstance(body.get("reasons"), list) else []
    reasons = sorted(set(reasons)) if rating == "down" else []
    # [2026-11-23] 지도에서 누른 자리(좌표)는 받지도 저장하지도 않음.
    #  카카오 개발자 포럼에서 카카오 지도 담당 계정이 "사용자가 지도에서 직접 지정한 좌표의 DB 저장 및 활용은 불가"라고 답한 것을 확인함
    #  (devtalk.kakao.com/t/topic/151842, 2026-09-27). 보내와도 버리고, 표의 spot_lat·spot_lng 칸은 항상 비워 둠.
    lat = lng = None
    themes = re.sub(r"[^0-9A-Za-z가-힣 +·]", "", str(body.get("themes") or ""))[:60].strip() or None
    mode = str(body.get("mode") or "")
    mode = mode if mode in ("route", "loop", "run", "trip") else None      # trip = 중국어 하루 동선 페이지(/zh)
    try:
        score = float(body.get("score")); score = round(score, 1) if 0 <= score <= 100 else None
    except (TypeError, ValueError):
        score = None
    lang = "zh" if str(body.get("lang") or "") == "zh" else "ko"
    now = datetime.now(timezone.utc)
    return {"created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "day": (now + timedelta(hours=9)).strftime("%Y-%m-%d"),
            "rating": rating, "reasons": ",".join(reasons) or None, "spot_lat": lat, "spot_lng": lng,
            "themes": themes, "mode": mode, "score": score, "lang": lang}, None


def _fb_store(rec):
    """→ "db"(계속 남음) 또는 "temp"(서버가 다시 켜지면 사라짐)"""
    if SUPABASE_URL and SUPABASE_KEY:
        try:
            # Supabase 문서: 새 방식 키(sb_secret_…)는 apikey 머리말에만 넣음. 예전 방식 키(JWT)는 Authorization 에도 넣어야 함
            hd = {"apikey": SUPABASE_KEY, "Content-Type": "application/json", "Prefer": "return=minimal"}
            if not SUPABASE_KEY.startswith("sb_"): hd["Authorization"] = f"Bearer {SUPABASE_KEY}"
            r = _HTTP.post(f"{SUPABASE_URL}/rest/v1/{FEEDBACK_TABLE}", json=rec, timeout=4, headers=hd)
            if r.status_code in (200, 201, 204): return "db"
            print(f"⚠️ [길 평가] 저장소 응답 {r.status_code} {str(getattr(r, 'text', ''))[:200]} → 임시 파일에 적어요")
        except Exception as e:
            print(f"⚠️ [길 평가] 저장소에 못 적어 임시 파일에 적어요 ({type(e).__name__})")
    with _FB_LOCK:
        with open(FEEDBACK_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return "temp"


@app.post("/api/feedback")
async def post_feedback(request: Request):
    ip = _client_ip(request.headers, request.client.host if request.client else "")
    if _fb_too_many(ip):
        return JSONResponse({"success": False, "error": "평가를 너무 많이 보냈어요. 잠시 뒤에 다시 보내 주세요."}, status_code=429)
    try:
        raw = await request.body()
        if len(raw) > 2000: raise ValueError("too big")
        body = json.loads(raw.decode("utf-8"))
    except Exception:
        return JSONResponse({"success": False, "error": "형식이 올바르지 않아요."}, status_code=400)
    rec, err = _fb_clean(body)
    if err: return JSONResponse({"success": False, "error": err}, status_code=400)
    try:
        where = await asyncio.to_thread(_fb_store, rec)
    except Exception as e:
        print(f"⚠️ [길 평가] 저장하지 못했어요 ({type(e).__name__}: {e})")
        return JSONResponse({"success": False, "error": "지금은 평가를 저장하지 못했어요. 잠시 뒤에 다시 보내 주세요."}, status_code=503)
    return {"success": True, "stored": where}


_FAVICON_SVG = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="14" fill="#1f3a5f"/>'
                '<circle cx="32" cy="24" r="11" fill="#ffd35a"/><rect x="29" y="34" width="6" height="18" rx="3" fill="#e9eef5"/></svg>')


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    """[2026-11-26] 주소창 옆 작은 그림 (없어서 화면을 열 때마다 '없는 주소' 오류가 났음). 가로등 모양"""
    return Response(_FAVICON_SVG, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=604800"})


@app.get("/icon.png", include_in_schema=False)
def icon_png():
    """[2026-12-15] 서비스 로고 그림 (PNG, 512x512). 위 가로등 그림과 같은 모양.
    Claude 커넥터 목록 심사에서 '로고를 찾지 못했다'고 나와서 추가: 주소창 그림(/favicon.ico)은 SVG라 밖에서 읽어 가지 못하는 곳이 있어,
    어디서나 읽히는 PNG를 따로 둠. 목록의 Icon URL 칸에 이 주소를 적음"""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pages", "icon.png")
    return FileResponse(path, media_type="image/png", headers={"Cache-Control": "public, max-age=604800"})


@app.get("/robots.txt", include_in_schema=False)
def robots():
    return Response("User-agent: *\nAllow: /\nDisallow: /api/\nDisallow: /mcp\n", media_type="text/plain; charset=utf-8",
                    headers={"Cache-Control": "public, max-age=86400"})


@app.get("/.well-known/security.txt", include_in_schema=False)
def security_txt():
    """[2026-11-27] 보안 문제를 발견한 사람이 어디로 알리면 되는지 (보안 업계의 약속된 자리)"""
    from datetime import timezone, timedelta
    contact = os.environ.get("SUPPORT_EMAIL", "").strip()
    exp = (datetime.now(timezone.utc) + timedelta(days=180)).strftime("%Y-%m-%dT00:00:00Z")
    lines = ([f"Contact: mailto:{contact}"] if contact else [f"Contact: {(PUBLIC_BASE_URL or '').rstrip('/')}/about"]) + \
            [f"Expires: {exp}", "Preferred-Languages: ko, en", f"Policy: {(PUBLIC_BASE_URL or '').rstrip('/')}/privacy"]
    return Response("\n".join(lines) + "\n", media_type="text/plain; charset=utf-8", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/feedback/reasons")
def feedback_reasons():
    return {"reasons": FEEDBACK_REASONS}


LAB_ERRORS = {
    "bad_xy": "좌표를 '위도,경도' 모양으로 넣어 주세요 (예: 33.4996,126.5312).",
    "out_of_jeju": "제주도 밖의 좌표예요.",
    "too_far": "두 곳이 직선으로 8km 넘게 떨어져 있어요. 더 가까운 두 곳으로 해 주세요.",
    "start_off_road": "출발지 근처(300m 안)에 걸을 수 있는 길이 없어요.",
    "end_off_road": "도착지 근처(300m 안)에 걸을 수 있는 길이 없어요.",
    "not_connected": "출발지 근처의 길과 도착지 근처의 길이 지도 자료에서 서로 이어져 있지 않아요.",
    "same_point": "출발지와 도착지가 같은 곳이에요.",
    "no_route": "두 곳을 잇는 길을 찾지 못했어요.",
}


@app.get("/api/lab/route")
def lab_route(start_xy: str = Query(...), end_xy: str = Query(...), beta: float = Query(2.0), raw: int = Query(0)):
    """[2026-11-26] 실험용: 자체 길찾기 엔진만으로 계산한 길. 티맵·카카오를 부르지 않아 한도를 쓰지 않음.
    beta = 어두움 벌점 (0 이면 가장 짧은 길, 클수록 어두운 구간을 더 돌아서 피함).
    기본은 '화면과 같은 자로 다시 골라 주는' 방식(route_ranked), raw=1 이면 엔진이 그 beta 로 바로 계산한 길"""
    def fail(code):
        return {"success": False, "code": code, "error": LAB_ERRORS.get(code, "길을 계산하지 못했어요.")}
    eng = road_engine.ENGINE
    if not eng.ready:
        return {"success": False, "code": "engine_not_ready", "error": "길찾기 엔진이 아직 준비 중이에요. 잠시 뒤 다시 해 주세요.", "detail": eng.error}
    def _two(xy):
        try:
            a, b = [float(v) for v in str(xy).split(",")]
            return (a, b) if math.isfinite(a) and math.isfinite(b) else None
        except Exception:
            return None
    s, e = _two(start_xy), _two(end_xy)
    if not s or not e: return fail("bad_xy")
    if not (is_in_jeju(s[0], s[1]) and is_in_jeju(e[0], e[1])): return fail("out_of_jeju")
    if haversine_distance(s[0], s[1], e[0], e[1]) > 8000: return fail("too_far")
    if not math.isfinite(beta): beta = 2.0       # nan·inf 는 기본값으로 (예전엔 20 으로 계산됐음)
    beta = max(0.0, min(20.0, float(beta)))
    _dark_m = lambda coords, dist: sum(d["end_m"] - d["start_m"] for d in find_dark_sections(coords, dist))
    r = eng.route(s[0], s[1], e[0], e[1], beta=beta) if raw else eng.route_ranked(s[0], s[1], e[0], e[1], beta, _dark_m)
    if not r:
        why = eng.last_fail or "no_path"
        return fail({"start_off_road": "start_off_road", "end_off_road": "end_off_road", "not_connected": "not_connected",
                     "same_point": "same_point"}.get(why, "no_route"))
    darks = find_dark_sections(r["coords"], r.get("distance_m"))            # 기존 서비스와 같은 '어두운 구간' 판정 (200m 안 가로등 5개 미만)
    lamps = get_unique_lamps_count(resample_polyline_at_intervals(r["coords"], 20.0))
    return {"success": True, "beta": beta, "method": "raw" if raw else "ladder+rerank", "ranked_from": r.get("ranked_from"),
            "snap_warning": (f"출발지·도착지에서 가장 가까운 길까지 {max(r['snap_m'])}m 는 길 자료가 없어 직선으로 이었어요." if max(r["snap_m"]) > ENGINE_SNAP_OK_M else None),
            "distance_m": r["distance_m"], "time_min": int(math.ceil(r["time_sec"] / 60.0)),
            "dark_m": int(sum(d["end_m"] - d["start_m"] for d in darks)), "unlit_m": r["dark_m"], "steps_m": r["steps_m"],
            "lamps_per_km": round(lamps / max(r["distance_m"] / 1000.0, 0.05), 1),
            "dark_sections": [{"start_m": d["start_m"], "end_m": d["end_m"], "coords": [[round(c[0], 6), round(c[1], 6)] for c in d["coords"]]} for d in darks],
            "coords": [[round(c[0], 6), round(c[1], 6)] for c in r["coords"]], "engine_ms": r["ms"], "snap_m": r["snap_m"],
            "roads": filter_pure_road_names(r.get("roads") or []), "steps": [st["text"] for st in tidy_steps(r.get("steps") or [])],
            "source": "도로망 © OpenStreetMap contributors (ODbL) · 가로등: 제주시·서귀포시 공공데이터"}


@app.api_route("/api/status", methods=["GET", "HEAD"])
def read_status(check: str = ""):
    out = {"status": "ok", "engine": "Jeju SAFE-119 Ready", "elevation": DEM is not None, "bus": bus.status().get("ready", False)}
    if check == "engine":
        # [2026-11-26] 자체 길찾기 엔진이 준비됐는지. ('engine' 은 원래 서버 상태 글자라 덮어쓰지 않고 따로 둠. 예전 이름도 당분간 같이 줌)
        out["road_engine"] = road_engine.ENGINE.status()
        out["engine"] = out["road_engine"]
    if check == "walk":
        # [2026-11-23] 걷는 길 예비(카카오맵 도보 경로)가 실제로 되는지 확인. 10분에 한 번만 진짜로 불러 봄 (무료 횟수를 아끼려고)
        import time as _t
        if _t.time() - _kakao_walk_health["at"] > 600:
            _fetch_kakao_walk(33.499534, 126.531171, 33.497537, 126.529572)      # 제주시청 → 300m쯤 떨어진 곳
        out["walk_backup"] = {"result": _kakao_walk_health["result"] or ("꺼짐" if KAKAO_WALK_DAILY_LIMIT <= 0 else "아직 불러 보지 않음"),
                              "checked_sec_ago": int(_t.time() - _kakao_walk_health["at"]) if _kakao_walk_health["at"] else None,
                              "used_today": _kakao_walk_quota["count"], "limit": KAKAO_WALK_DAILY_LIMIT,
                              "tmap_used_today": _tmap_quota["count"], "tmap_limit": TMAP_DAILY_LIMIT}
    return out

@app.get("/api/route/{rid}")
def get_saved_route(rid: str):
    data = _ROUTE_STORE.get(rid)
    if not data:
        return JSONResponse({"success": False, "error": "예전 방식의 지도 링크입니다. 경로를 다시 검색해 주세요."}, status_code=404)
    return {"success": True, **data}


# [수정 2026-10-14 #4] 걷기 거리 기준 (교수님과 정한 뒤 숫자만 바꾸면 됨)
WALK_WARN_M = 3000.0   # 이보다 길면 "걷기엔 먼 편" 안내를 붙임
WALK_MAX_M = 5000.0    # 이보다 길면 도보 경로 대신 대중교통 안내
SHORT_ROUTE_M = 150.0       # [2026-11-26] 이보다 짧은 길은 '점수는 참고만' 안내를 붙임
STOP_ROUTE_MAX_M = 7500.0   # [2026-11-26] 들를 곳을 넣은 길은 조금 더 길어도 되지만 이보다 길면 안내하지 않음

def _route(s_info, e_info, search_option=0, pass_list=""):
    return fetch_tmap_pedestrian_route_advanced(s_info['lat'], s_info['lng'], e_info['lat'], e_info['lng'], search_option=search_option, pass_list=pass_list)

def _pick_theme_waypoints(p_short, theme):
    """[수정 2026-10-14 #9] 최단 경로에서 조금 떨어진(120~400m) 곳 중
    같은 종류 장소가 '몰려 있는' 곳(먹자골목, 카페거리 등)을 경유지로 고름.
    경로 앞쪽 절반, 뒤쪽 절반에서 하나씩 (예전엔 그냥 첫 번째 장소를 골라서 오히려 장소가 적은 길이 나왔음)"""
    wide, _ = fetch_time_aware_active_pois_parallel(p_short, theme, radius_m=400, sample_m=400.0)
    # [2026-11-02] '_dist'는 400m 간격 검색 지점까지의 거리라, 길 위에 있는 가게도 200m 떨어진 것처럼 보였음
    #  → 촘촘히(20m) 나눈 길까지의 실제 거리로 다시 잼
    if wide:
        dense = resample_polyline_at_intervals(p_short, interval_m=20.0)
        line_tree = cKDTree(np.array([to_meters(a, b) for a, b in dense]))
        for p in wide:
            p['_line_dist'] = float(line_tree.query(to_meters(p['lat'], p['lng']))[0])
    off = [p for p in wide if 120.0 <= p.get('_line_dist', p['_dist']) <= 400.0]
    if not off: return []
    pts = np.array([to_meters(p['lat'], p['lng']) for p in off])
    tree = cKDTree(pts)
    for i, p in enumerate(off):
        p['_cluster'] = len(tree.query_ball_point(pts[i], r=150))
    max_order = max(p['_order'] for p in off) or 1
    halves = ([p for p in off if p['_order'] <= max_order / 2], [p for p in off if p['_order'] > max_order / 2])
    picks = []
    for grp in halves:
        if grp:
            grp.sort(key=lambda p: (-p['_cluster'], p['_dist']))
            picks.append(grp[0])
    return picks

def _pick_bright_waypoints(p_short, max_points=2):
    """[수정 2026-10-14 #9] '밝은 길'용 경유지: 경로의 30%, 50%, 70% 지점에서 좌우로 200m, 350m 떨어진 곳 중
    가로등이 경로 위보다 확실히 많은 곳을 골라, 그쪽으로 돌아가는 길을 만들어 봄"""
    if not light_tree: return []
    dense = resample_polyline_at_intervals(p_short, interval_m=20.0)
    if len(dense) < 10: return []

    def lamps_at(lat, lng, r=120):
        return len(light_tree.query_ball_point(to_meters(lat, lng), r=r))

    cands = []
    for f in (0.3, 0.5, 0.7):
        i = int(len(dense) * f)
        a, b = dense[max(i - 3, 0)], dense[min(i + 3, len(dense) - 1)]
        ay, ax = to_meters(*a)
        by, bx = to_meters(*b)
        dy, dx = by - ay, bx - ax
        norm = math.hypot(dy, dx) or 1.0
        py, px = -dx / norm, dy / norm           # 진행 방향에 수직인 방향
        cy, cx = to_meters(*dense[i])
        base = lamps_at(*dense[i])
        for off in (200.0, -200.0, 350.0, -350.0):
            lat, lng = (cy + py * off) / LAT_TO_M, (cx + px * off) / LON_TO_M
            n = lamps_at(lat, lng)
            if n >= 8 and n > base * 1.2:
                cands.append((n - base, lat, lng))
    cands.sort(reverse=True)
    picks = []
    for _, lat, lng in cands:
        if all(haversine_distance(lat, lng, p[0], p[1]) > 300 for p in picks):
            picks.append((lat, lng))
        if len(picks) >= max_points: break
    return picks

# [2026-11-26] 성능 시험(도심 40쌍)에서 드러난 문제: 위 함수는 경로의 30·50·70% 지점만 봐서,
#  어두운 구간이 그 지점과 겹치지 않으면 그 구간을 피하는 후보가 아예 안 만들어졌음 (어두운 구간이 있던 16쌍 중 8쌍이 그대로).
#  → 기준 길의 '어두운 구간' 가운데에서 좌우로 비켜난 곳 중 가로등이 확실히 많은 곳을 경유지로 추가
DARK_BYPASS_MIN_M = 100.0          # 이보다 짧은 어두운 구간은 비켜 갈 후보를 만들지 않음 (끝자락 자투리)
DARK_BYPASS_OFFSETS_M = (150.0, -150.0, 250.0, -250.0, 400.0, -400.0)

def _pick_dark_bypass_waypoints(p_short, taken=(), max_points=2):
    """기준 길의 긴 어두운 구간부터, 그 옆의 밝은 곳(120m 안 가로등 8개 이상이고 구간 가운데보다 1.2배 넘게 많은 곳)을 하나씩 고름.
    taken = 이미 다른 후보가 쓰는 경유지 [(lat, lng), …] — 그와 200m 안이면 같은 길이 나오므로 건너뜀"""
    if not light_tree: return []
    darks = [d for d in find_dark_sections(p_short) if d["end_m"] - d["start_m"] >= DARK_BYPASS_MIN_M and len(d.get("coords") or []) >= 3]
    if not darks: return []

    def lamps_at(lat, lng, r=120):
        return len(light_tree.query_ball_point(to_meters(lat, lng), r=r))

    picks = []
    for d in sorted(darks, key=lambda d: d["end_m"] - d["start_m"], reverse=True):
        cs = d["coords"]
        mid = cs[len(cs) // 2]
        ay, ax = to_meters(*cs[0][:2])
        by, bx = to_meters(*cs[-1][:2])
        dy, dx = by - ay, bx - ax
        norm = math.hypot(dy, dx)
        if norm < 1.0: continue
        py, px = -dx / norm, dy / norm           # 진행 방향에 수직인 방향
        cy, cx = to_meters(*mid[:2])
        here = lamps_at(mid[0], mid[1])
        best = None
        for off in DARK_BYPASS_OFFSETS_M:
            lat, lng = (cy + py * off) / LAT_TO_M, (cx + px * off) / LON_TO_M
            n = lamps_at(lat, lng)
            if n >= 8 and n > here * 1.2 and (best is None or n > best[0]):
                best = (n, lat, lng)
        if not best: continue
        _, lat, lng = best
        if any(haversine_distance(lat, lng, q[0], q[1]) <= 200 for q in list(taken) + picks): continue
        picks.append((lat, lng))
        if len(picks) >= max_points: break
    return picks


# [2026-11-26] 밝은 길 고르기 규칙 두 가지 (성능 시험에서 드러난 문제를 바로잡음)
BRIGHT_DARK_TOL_M = 20             # 밝은 길 후보의 어두운 구간이 기준 길보다 이만큼 넘게 길면 후보에서 뺌
SHORTEST_SWAP_MIN_M = 10           # 티맵 '최단'보다 이만큼 넘게 짧은 후보가 있으면 그 길을 '최단 경로'(비교 기준)로 삼음

def _bright_no_darker(allowed, base):
    """밝은 길은 '안전 점수가 가장 높은 길'로 고르는데, 점수의 절반이 편의점·파출소 같은 시설이라
    시설이 많은 길이 어두운 구간이 더 길어도 뽑히는 일이 있었음 (40쌍 중 3쌍).
    → 기준 길보다 어두운 구간이 늘어나는 후보는 뺌. 다 빠지면 원래 목록 그대로"""
    limit = (base.get("sub_scores") or {}).get("dark_m", 0) + BRIGHT_DARK_TOL_M
    keep = [c for c in allowed if c is base or (c.get("sub_scores") or {}).get("dark_m", 0) <= limit]
    return keep or allowed

def _true_shortest(evals, base):
    """티맵이 '최단'으로 준 길(base)보다 더 짧은 후보가 있으면 그 후보를 돌려줌 (없으면 base 그대로).
    티맵 최단 탐색은 한 번의 결과라, 우리가 경유지를 넣어 만든 후보가 더 짧을 때가 있음 (40쌍 중 2쌍)"""
    sh = min(evals, key=lambda c: c["distance_m"])
    return sh if (sh is not base and sh["distance_m"] <= base["distance_m"] - SHORTEST_SWAP_MIN_M) else base


# [수정 2026-10-14 #9] 공정한 장소 수 비교
# 예전: 경로마다 따로 검색 → 한 지점에서 최대 15곳까지만 세서, 장소가 많은 동네는 어느 길이든 숫자가 비슷하게 잘림
# 지금: 모든 후보 경로 주변을 한 번에 검색해 '장소 모음'을 만들고, 각 경로에서 100m 안에 있는 장소를 똑같은 기준으로 셈
POI_NEAR_ROUTE_M = 100.0

POI_GRID_M = 400.0        # [2026-11-26] 안전시설(편의점·파출소)을 찾는 고정 칸 한 변의 길이
POI_GRID_REACH_M = 150.0  # 길에서 이 거리 안의 시설을 점수에 셈 (pois_near_route 의 max_m 과 같아야 함)

def _poi_grid_cells(poly, reach_m=POI_GRID_REACH_M, grid_m=POI_GRID_M):
    """이 길에서 reach_m 안의 모든 곳을 덮는 '고정 칸(바둑판)' 번호들 (길을 따라 처음 닿는 순서).
    칸은 지도 위에 고정돼 있어서, 같은 길은 언제 계산해도 같은 칸이 나옴"""
    step = grid_m / 5.0
    pad = reach_m + step / 2.0 + 1.0          # 점과 점 사이(최대 step/2)에 있는 길까지 덮도록
    cells, seen = [], set()
    for lat, lng in resample_polyline_at_intervals(poly, interval_m=step):
        x, y = to_meters(lat, lng)
        for ix in range(int(math.floor((x - pad) / grid_m)), int(math.floor((x + pad) / grid_m)) + 1):
            for iy in range(int(math.floor((y - pad) / grid_m)), int(math.floor((y + pad) / grid_m)) + 1):
                if (ix, iy) in seen: continue
                # 이 점에서 그 칸(네모)까지의 가장 가까운 거리가 pad 안일 때만
                dx = max(ix * grid_m - x, 0.0, x - (ix + 1) * grid_m)
                dy = max(iy * grid_m - y, 0.0, y - (iy + 1) * grid_m)
                if dx * dx + dy * dy <= pad * pad:
                    seen.add((ix, iy)); cells.append((ix, iy))
    return cells


def _build_safety_pool_grid(polylines, rules):
    """[2026-11-26] 같은 길인데 점수가 달라지던 문제(제주시청→탑동 최단 길 53.7점 ↔ 54.6점)를 고침.
    예전: 후보 길 위의 점들에서 반경 150m 씩 검색 → 후보가 하나 더 끼면 검색하는 점의 자리가 달라져, 길 가장자리 가게가 잡혔다 안 잡혔다 함.
    지금: 지도 위에 고정된 칸의 가운데에서, 그 칸을 다 덮는 반경으로 검색 → 길에서 150m 안의 시설은 빠짐없이, 다른 후보와 상관없이 같게 잡힘."""
    from itertools import zip_longest
    per_poly = [_poi_grid_cells(poly) for poly in polylines if poly and len(poly) >= 2]
    cells, seen = [], set()
    for group in zip_longest(*per_poly):          # 후보들을 번갈아 가며 (시간이 모자라 일부만 받아도 고르게)
        for c in group:
            if c is None or c in seen: continue
            seen.add(c); cells.append(c)
    r_q = int(math.ceil(POI_GRID_M * math.sqrt(2) / 2.0)) + 2      # 칸의 가운데에서 모서리까지
    centers = [((ix + 0.5) * POI_GRID_M / LAT_TO_M, (iy + 0.5) * POI_GRID_M / LON_TO_M) for ix, iy in cells]
    pool, lower, missed = {}, False, 0
    jobs = [(lambda lat=lat, lng=lng, rule=rule: fetch_kakao_poi_worker(lat, lng, r_q, rule)) for lat, lng in centers for rule in rules]
    for pois, over, ok in _parallel(jobs, workers=POI_WORKERS, deadline=_pool_deadline(), fail=([], False, False)):
        if not ok: missed += 1
        if ok and over: lower = True
        for p in pois:
            pool.setdefault(p['id'], dict(p))
    if missed:      # 시간 안에 못 받은 칸이 있으면 점수가 실제보다 낮을 수 있음 → 결과에 표시
        _req_state.pool_missed = (getattr(_req_state, "pool_missed", 0) or 0) + missed
    return list(pool.values()), lower


def build_poi_pool(polylines, theme, radius_m=150, sample_m=200.0):
    rules = get_theme_poi_rules(theme)
    if not rules: return [], False
    if theme == "안심" and radius_m == 150 and sample_m == 200.0 and not any(r.get("type") == "tmap" for r in rules):
        return _build_safety_pool_grid(polylines, rules)
    if any(r.get("type") == "tmap" for r in rules):
        radius_m, sample_m = 1000, 1000.0     # 티맵은 최소 반경이 1km라 1km 간격으로 한 번씩만 검색
    from itertools import zip_longest
    per_poly = [resample_polyline_at_intervals(poly, interval_m=sample_m) for poly in polylines if poly and len(poly) >= 2]
    nodes, seen = [], set()
    # [수정 2026-10-24] 후보 경로들을 번갈아 가며 검색 지점을 줄 세움 → 시간이 모자라 일부만 받아도 모든 후보에 고르게 반영
    for group in zip_longest(*per_poly):
        for pt in group:
            if pt is None: continue
            lat, lng = pt
            key = (round(lat * 900), round(lng * 750))      # 약 120m 격자: 겹치는 검색 지점은 한 번만
            if key in seen: continue
            seen.add(key)
            nodes.append((lat, lng))
    pool, lower = {}, False
    # [수정 2026-10-15 #40] 해외 서버에서 카카오까지 오가는 시간이 길어서, 한 번에 보내는 요청 수를 늘림 (POI_WORKERS)
    # [수정 2026-10-24] PlayMCP 응답 시간 기준(3초) 때문에 목표 시간까지 받은 것만 씀
    jobs = [(lambda lat=lat, lng=lng, rule=rule: fetch_kakao_poi_worker(lat, lng, radius_m, rule)) for lat, lng in nodes for rule in rules]
    for pois, over, ok in _parallel(jobs, workers=POI_WORKERS, deadline=_pool_deadline(), fail=([], False, False)):
        if ok and over: lower = True
        for p in pois:
            pool.setdefault(p['id'], dict(p))
    return list(pool.values()), lower

POOL_MIN_WAIT_S = 1.2       # 주변 장소 검색은 아무리 늦어도 이만큼은 기다림

def _pool_deadline():
    """이 요청이 시작된 뒤 지난 시간을 보고, 주변 장소 검색에 쓸 수 있는 남은 초"""
    lst = getattr(_req_state, "timing", None)
    if not lst: return 6.0          # 길찾기 밖(버스 안내의 걷는 구간 등)에서 부르면 넉넉히
    used = (datetime.now() - lst[0][1]).total_seconds()
    if used > 60: return 6.0        # 예전 요청이 남긴 기록이면 무시
    budget = getattr(_req_state, "budget_s", None) or ROUTE_BUDGET_S      # [2026-11-05] 러닝 코스는 넉넉히
    return max(POOL_MIN_WAIT_S, budget - 0.3 - used)

def pois_near_route(poly, pool, max_m=POI_NEAR_ROUTE_M):
    if not pool or not poly or len(poly) < 2: return []
    dense = resample_polyline_at_intervals(poly, interval_m=20.0)
    tree = cKDTree([to_meters(a, b) for a, b in dense])
    out = []
    for p in pool:
        d, i = tree.query(to_meters(p['lat'], p['lng']))
        if d <= max_m:
            q = dict(p); q['_order'] = int(i); q['_dist'] = float(d)
            out.append(q)
    out.sort(key=lambda x: (x['_order'], x['_dist']))
    return out

def tidy_steps(steps, min_m=40, max_chain=3):
    """[수정 2026-10-14 #10] Tmap 길안내 정리: 40m 미만의 짧은 이동(횡단보도, 잠깐 직진 등)은
    따로 한 줄로 쓰지 않고 다음 단계 앞에 '→'로 붙임. 단, 한 줄에 동작이 너무 많아지지 않게
    짧은 동작이 3개 쌓이면 그 자리에서 한 줄로 끊음. '경유지' 같은 내부 표현도 지움."""
    out, pending, pending_m = [], [], 0
    for s in steps:
        t = str(s.get("text", "")).strip()
        t = re.sub(r'^경유지\s*(후|에서)?\s*', '', t).replace('경유지 후 ', '').strip()
        if not t: continue
        m = re.search(r'(\d+)m 이동$', t)
        dist = int(m.group(1)) if m else None
        if dist is not None and dist < min_m:
            action = re.sub(r'\s*(후)?\s*(?:\S+(?:를|을) 따라 )?\d+m 이동$', '', t).strip()
            action = re.sub(r'\s*후$', '', action)
            if action and action != '직진' and (not pending or pending[-1] != action):
                pending.append(action)
            if pending: pending_m += dist      # [2026-11-02] 붙일 동작이 생긴 뒤의 거리만 셈 (앞의 짧은 직진 거리가 섞이던 문제)
            if len(pending) >= max_chain:
                out.append(dict(s, text=' → '.join(pending) + f" (약 {pending_m}m)"))
                pending, pending_m = [], 0
            continue
        if pending:
            t = ' → '.join(pending) + ' → ' + t
        pending, pending_m = [], 0
        out.append(dict(s, text=t))
    if pending:
        out.append({"text": ' → '.join(pending)})
    if out and re.match(r'^\d+m 이동$', out[0]["text"]):
        out[0]["text"] = "출발해서 " + out[0]["text"]
    return out

# ===========================================================================
# [수정 2026-10-15] 경로 계산 정리
#   - 일반 길안내(출발 → 도착)와 산책(한 바퀴 돌아오기)을 같은 방식으로 평가
#   - 들를 곳(여러 곳, 순서 자동) / 새로운 길 / 바닷가 길 / 피하고 싶은 도로
#   - 카카오 이용 규칙: 검색 결과를 요청이 끝난 뒤에 남겨두지 않음 (캐시는 요청마다 비움, 지도용 저장 없음)
# ===========================================================================
import json
from itertools import permutations

WALK_SPEED_M_PER_MIN = 70.0       # 걷는 속도 (티맵 결과 기준 약 분당 70m)
LOOP_DEFAULT_MIN = 30             # 산책 시간을 말하지 않으면 30분
LOOP_MIN_MIN, LOOP_MAX_MIN = 10, 120
NEW_ROAD_MAX_OVERLAP = 0.7        # 새로운 길: 최단 경로와 70% 넘게 겹치면 '새로운 길'로 보지 않음
DIRECTION_NAMES = ["북쪽", "북동쪽", "동쪽", "남동쪽", "남쪽", "남서쪽", "서쪽", "북서쪽"]
LOOP_BEARING_SETS = [(0, 60, 120), (180, 240, 300), (90, 150, 210), (270, 330, 30)]   # '다른 코스' 요청마다 다른 방향

def _dir_name(bearing):
    return DIRECTION_NAMES[int(((bearing % 360) + 22.5) // 45) % 8]

def _offset_point(lat, lng, bearing_deg, dist_m):
    y, x = to_meters(lat, lng)
    r = math.radians(bearing_deg)
    return (y + math.cos(r) * dist_m) / LAT_TO_M, (x + math.sin(r) * dist_m) / LON_TO_M

def _bearing(a, b):
    ay, ax = to_meters(*a); by, bx = to_meters(*b)
    return math.degrees(math.atan2(bx - ax, by - ay)) % 360

def _route_points(points, search_option=0):
    """points = [출발, (경유지…), 도착]. 출발과 도착이 같으면(한 바퀴) 두 구간으로 나눠 받아서 이어 붙임"""
    s, e, vias = points[0], points[-1], points[1:-1]

    def call(a, b, mids, s_loose=False, e_loose=False):
        pl = "_".join(f"{m[1]},{m[0]}" for m in mids)
        return fetch_tmap_pedestrian_route_advanced(a[0], a[1], b[0], b[1], search_option=search_option, pass_list=pl,
                                                    s_loose=s_loose, e_loose=e_loose)

    if haversine_distance(s[0], s[1], e[0], e[1]) >= 30 or not vias:
        return call(s, e, vias)
    # 한 바퀴: 마지막 꼭짓점에서 둘로 나눔. 그 꼭짓점은 우리가 찍은 점이라 길에서 멀 수 있음(바다·산) → 가까운 길로 옮겨도 된다고 알려 줌
    p1, p2 = _parallel([lambda: call(s, vias[-1], vias[:-1], e_loose=True), lambda: call(vias[-1], e, [], s_loose=True)])
    if not p1[0]: return p1
    if not p2[0]: return p2
    roads = p1[3] + [r for r in p2[3] if r not in p1[3]]
    return p1[0] + p2[0][1:], p1[1] + p2[1], p1[2] + p2[2], roads, p1[4] + p2[4]

def _overlap_ratio(poly, base_poly, tol_m=25.0):
    """poly 중 base_poly 와 겹치는(25m 안) 비율"""
    if not poly or not base_poly or len(poly) < 2 or len(base_poly) < 2: return 0.0
    a = resample_polyline_at_intervals(poly, 20.0)
    b = resample_polyline_at_intervals(base_poly, 20.0)
    d, _ = cKDTree([to_meters(*p) for p in b]).query([to_meters(*p) for p in a])
    return float(np.mean(d <= tol_m))

def _retrace_ratio(poly, tol_m=20.0):
    """한 바퀴 코스에서 '갔던 길로 그대로 돌아오는' 비율 (출발점 근처 80m는 제외)"""
    nodes = resample_polyline_at_intervals(poly, 20.0)
    n = len(nodes)
    if n < 10: return 0.0
    first, second = nodes[:n // 2], nodes[n // 2:]
    d, _ = cKDTree([to_meters(*p) for p in first]).query([to_meters(*p) for p in second])
    s0 = nodes[0]
    vals = [dd <= tol_m for dd, p in zip(d, second) if haversine_distance(p[0], p[1], s0[0], s0[1]) > 80]
    return float(np.mean(vals)) if vals else 0.0

def _split_route_at(poly, pts):
    """경로(poly)를 들를 곳 위치에서 잘라 구간별로 돌려줌: [(구간 번호, 구간 좌표들), …]
    pts = [출발, 들를 곳…, 도착]"""
    if not poly or len(pts) < 3: return [(0, poly)]
    arr = np.array([to_meters(p[0], p[1]) for p in poly])
    cut, start = [0], 0
    for q in pts[1:-1]:
        d = np.hypot(*(arr[start:] - np.array(to_meters(q[0], q[1]))).T)
        start = start + int(np.argmin(d)); cut.append(start)
    cut.append(len(poly) - 1)
    return [(i, poly[cut[i]:cut[i + 1] + 1]) for i in range(len(cut) - 1)]

def _order_stops(start, stops, end):
    """들를 곳이 여러 개면, 직선거리 기준으로 가장 덜 돌아가는 순서를 고름 (최대 4곳)"""
    if len(stops) <= 1: return stops
    best, best_d = stops, float("inf")
    for perm in permutations(stops):
        pts = [start] + [(p["lat"], p["lng"]) for p in perm] + [end]
        d = sum(haversine_distance(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]) for i in range(len(pts) - 1))
        if d < best_d: best, best_d = list(perm), d
    return best

def _pick_uphill_waypoints(p_short, k=2):
    """언덕 길용: 최단 경로 옆 300~600m 지점 중 땅이 가장 높은 곳 (그쪽으로 올라갔다 오는 길을 만들어 봄)"""
    dense = resample_polyline_at_intervals(p_short, 20.0)
    if len(dense) < 10 or DEM is None: return []
    pts = []
    for f in (0.3, 0.5, 0.7):
        i = int(len(dense) * f)
        a, b = dense[max(i - 3, 0)], dense[min(i + 3, len(dense) - 1)]
        br = _bearing(a, b)
        for off in (300.0, -300.0, 600.0, -600.0):
            pts.append(_offset_point(dense[i][0], dense[i][1], br + 90, off))
    z = elevations([p[0] for p in pts], [p[1] for p in pts])
    base = float(np.nanmax(elevations([p[0] for p in dense], [p[1] for p in dense])))
    good = sorted([(zz, p) for zz, p in zip(z, pts) if not np.isnan(zz) and zz > base + 5], key=lambda x: -x[0])
    out = []
    for zz, p in good:
        if all(haversine_distance(p[0], p[1], q[0], q[1]) > 250 for q in out): out.append(p)
        if len(out) >= k: break
    return out


def _pick_detour_waypoints(p_short):
    """새로운 길용: 최단 경로에서 옆으로 250~400m 비켜난 지점들 (그쪽 골목으로 돌아가는 길을 만들어 봄)"""
    dense = resample_polyline_at_intervals(p_short, 20.0)
    if len(dense) < 10: return []
    out = []
    for f, off in ((0.5, 250.0), (0.5, -250.0), (0.35, 400.0), (0.65, -400.0)):
        i = int(len(dense) * f)
        a, b = dense[max(i - 3, 0)], dense[min(i + 3, len(dense) - 1)]
        br = _bearing(a, b)
        out.append(_offset_point(dense[i][0], dense[i][1], br + 90, off))
    return out

def tmap_poi_hours(name, lat, lng):
    """[수정 2026-10-15 #27] 티맵 장소 상세 정보에서 영업시간처럼 보이는 내용을 찾아봄.
    (티맵 문서에 응답 항목이 공개돼 있지 않아서, 받은 항목 이름은 기록 파일에 남겨 확인할 수 있게 함)"""
    try:
        items, _ = _tmap_poi_search(name, lat, lng, radius_km=1, count=5)
        items = [p for p in items if p.get("poi_id")]
        if not items: return None, []
        items.sort(key=lambda p: haversine_distance(lat, lng, p["lat"], p["lng"]))
        res = _HTTP.get(f"https://apis.openapi.sk.com/tmap/pois/{items[0]['poi_id']}",
                           headers={"appKey": TMAP_API_KEY}, params={"version": 1, "resCoordType": "WGS84GEO"}, timeout=4)
        if res.status_code != 200: return None, []
        info = (res.json() or {}).get("poiDetailInfo") or {}
    except Exception:
        return None, []
    found = []
    time_pat = re.compile(r'\d{1,2}:\d{2}\s*[~\-]\s*\d{1,2}:\d{2}')
    for k, v in info.items():
        if not isinstance(v, str) or not v.strip(): continue
        key_hit = any(t in k.lower() for t in ("time", "hour", "open", "close", "holiday"))
        val_hit = any(t in v for t in ("영업", "운영시간", "휴무", "휴일")) or time_pat.search(v)
        if key_hit or val_hit:
            found.append(v.strip()[:120])
    return (_clean_hours(" / ".join(dict.fromkeys(found))) or None), sorted(info.keys())


def _clean_hours(text):
    """[2026-11-26] 티맵이 주는 글자를 그대로 내보내서 '[영업시간]매일 06:00~22:00;[좌석수]40;'처럼 보였음 → 영업시간·쉬는 날만 골라 줌"""
    t = str(text or "").strip()
    if not t: return ""
    if "[" in t and "]" in t:
        keep = []
        for tag, val in re.findall(r"\[([^\]]+)\]([^\[]*)", t):
            val = val.strip(" ;/")
            if val and any(w in tag for w in ("영업", "운영", "휴무", "휴일", "쉬는", "브레이크")):
                keep.append(val if "영업" in tag or "운영" in tag else f"{tag} {val}")
        if keep: return " · ".join(dict.fromkeys(keep))[:120]
        t = re.sub(r"\[[^\]]+\][^\[]*", lambda m: m.group(0) if re.search(r"\d{1,2}:\d{2}", m.group(0)) else "", t)
    return re.sub(r"\s*;\s*", " · ", t).strip(" ·/;")[:120]

def _prepare_custom_theme(theme, lat, lng):
    """'그 외' 장소의 검색 출처 결정: 공공데이터 파일 → 카카오 → 티맵. 반환 (출처, 근처 장소들, 기록, 오류)"""
    if not theme.startswith("custom:"): return None, [], {}, None
    word = theme.split(":", 1)[1]
    ds = local_dataset_for(word)
    local_idx = []
    if ds and ds in LOCAL_POI:
        local_idx = LOCAL_POI[ds]["tree"].query_ball_point(to_meters(lat, lng), r=PROBE_RADIUS_M)
    if local_idx:
        _req_state.rules = {theme: [{"type": "local", "dataset": ds, "label": LOCAL_DATASETS[ds]["label"]}]}
        return "local", [dict(LOCAL_POI[ds]["items"][i]) for i in local_idx], {"local": {"dataset": ds, "near": len(local_idx)}}, None
    if word in KAKAO_CATEGORY_WORDS:
        return None, [], {}, None
    tries = [word] + (sorted(LOCAL_DATASETS[ds]["words"] - {word}, key=len) if ds else [])
    for w in tries[:4]:
        rules, src, items, info = probe_custom_sources(w, lat, lng)
        if src:
            info["word"] = w
            _req_state.rules = {theme: rules}
            return src, items, info, None
    return None, [], {}, {"success": False, "unsupported_theme": True, "no_data": True,
                          "error": (f"카카오와 티맵 장소 검색 모두에서 이 근처(5km 안)에 '{word}'{_josa_iga(word)} 나오지 않습니다. "
                                    f"검색할 수 있는 데이터가 없는 종류이거나, 다른 이름으로 불리는 곳일 수 있습니다. "
                                    f"비슷한 다른 말로 다시 찾거나 다음 중에서 골라 주세요: {theme_choices_text()}")}

# ---------------------------------------------------------------------------
# [수정 2026-10-15 #30] 높낮이(오르막·내리막) 계산 — 국토지리정보원 수치표고모델(DEM)
#  - dem_prepare.py 로 내 컴퓨터에서 만든 jeju_dem.npz 를 읽음 (원본은 해외 반출 금지라 이 컴퓨터 밖으로 안 나감)
#  - 경로를 10m마다 나눠 높이를 읽고, 오르막 총합·내리막 총합·가장 가파른 곳(30m 구간 기준)을 계산
#  - 파일이 없으면 이 기능만 꺼지고 나머지는 그대로 동작
# ---------------------------------------------------------------------------
DEM = None
DEM_FILE = "jeju_dem.npz"
SLOPE_RULE = {
    "sample_m": 10.0,       # 10m마다 높이 읽기
    "window_m": 30.0,       # 경사는 30m 구간으로 계산 (짧은 잡음 줄이기)
    "steep_pct": 8.0,       # 이보다 가파르면 '가파른 구간' (휠체어 경사로 기준이 약 8%)
    "flat_pct": 3.0,        # 이보다 완만하면 '평지'
    "flat_climb_weight": 15.0,   # 평지 길: 오르막 1m = 15m 더 걷는 것만큼 힘들다고 봄
    "flat_steep_weight": 3.0,    # 평지 길: 가파른 구간 1m = 3m 더 걷는 것만큼
}

def load_dem():
    """jeju_dem.npz 읽기 (환경변수 JEJU_DEM_PATH 로 다른 위치 지정 가능)"""
    global DEM
    path = os.environ.get("JEJU_DEM_PATH") or os.path.join(os.path.dirname(os.path.abspath(__file__)), DEM_FILE)
    if not os.path.exists(path):
        print(f"ℹ️ [높낮이] {DEM_FILE} 이 없어서 오르막/평지 기능은 꺼져 있어요 (dem_prepare.py 로 만들 수 있음)")
        DEM = None
        return
    try:
        d = np.load(path, allow_pickle=False)
        z = d["z"]
        DEM = {"z": z, "lat0": float(d["lat0"]), "lon0": float(d["lon0"]), "dlat": float(d["dlat"]),
               "dlon": float(d["dlon"]), "nodata": int(d["nodata"]),
               "src_res_m": float(d["src_res_m"]) if "src_res_m" in d.files else None,
               "source": str(d["source"]) if "source" in d.files else "국토지리정보원 수치표고모델(DEM)"}
        rows, cols = z.shape
        _build_coast_from_dem()
        print(f"📌 [높낮이] {DEM['source']} 불러옴 (원본 {DEM['src_res_m'] or '?'}m 칸): {cols}x{rows}칸, 위도 {DEM['lat0'] - rows * DEM['dlat']:.3f}~{DEM['lat0']:.3f}, "
              f"경도 {DEM['lon0']:.3f}~{DEM['lon0'] + cols * DEM['dlon']:.3f}")
    except Exception as e:
        print(f"⚠️ [높낮이] {DEM_FILE} 을 읽지 못했어요: {e}")
        DEM = None

# [추가 2026-11-05] 진짜 해안선: 높이 자료에서 '바다(자료 없음) 칸 중 바로 옆이 땅인 칸'을 해안으로 봄
#  - 바닷가 길을 '해변·포구 장소 개수' 대신 '길이 바다에서 얼마나 가까운지'로 고르려고 씀
#  - 예전 방식은 용두암처럼 바로 바닷가인데도 '해변'으로 분류된 장소가 없으면 0곳으로 나왔음
COAST_TREE, COAST_PTS = None, None
COAST_NEAR_M = 120.0          # 바다에서 이 거리 안이면 '바닷가'로 봄

def _build_coast_from_dem():
    global COAST_TREE, COAST_PTS
    COAST_TREE = COAST_PTS = None
    try:
        z, nd = DEM["z"], DEM["nodata"]
        sea = (z == nd)
        if not sea.any() or sea.all(): return
        land = ~sea
        nb = np.zeros_like(land)
        nb[1:, :] |= land[:-1, :]; nb[:-1, :] |= land[1:, :]; nb[:, 1:] |= land[:, :-1]; nb[:, :-1] |= land[:, 1:]
        r, c = np.nonzero(sea & nb)
        if len(r) < 50: return
        lat = DEM["lat0"] - r * DEM["dlat"]; lng = DEM["lon0"] + c * DEM["dlon"]
        COAST_PTS = np.column_stack([lat, lng])
        COAST_TREE = cKDTree(np.column_stack([lat * LAT_TO_M, lng * LON_TO_M]))
        print(f"🌊 [해안선] 높이 자료에서 해안 칸 {len(r):,}개를 찾았어요 (바닷가 길·러닝 코스에 씀)")
    except Exception as e:
        print(f"⚠️ [해안선] 만들지 못했어요: {e}")
        COAST_TREE = COAST_PTS = None

def coast_share(poly, near_m=COAST_NEAR_M):
    """경로 중 바다에서 near_m 안인 비율 (0~1). 해안 자료가 없으면 None"""
    if COAST_TREE is None or not poly or len(poly) < 2: return None
    dense = resample_polyline_at_intervals(poly, 20.0)
    d, _ = COAST_TREE.query(np.array([to_meters(a, b) for a, b in dense]))
    return float((d <= near_m).mean())

def coast_near(lat, lng, max_m):
    """(lat, lng)에서 가장 가까운 해안 지점 (max_m 안에 없으면 None)"""
    if COAST_TREE is None: return None
    d, i = COAST_TREE.query(to_meters(lat, lng))
    return (float(COAST_PTS[i][0]), float(COAST_PTS[i][1]), float(d)) if d <= max_m else None

def coast_ring_points(lat, lng, r_in, r_out):
    """(lat, lng)에서 r_in~r_out 떨어진 해안 지점들 [(lat, lng, 방향)]"""
    if COAST_TREE is None: return []
    idx = COAST_TREE.query_ball_point(to_meters(lat, lng), r=r_out)
    out = []
    for i in idx[:: max(1, len(idx) // 400)]:
        p = (float(COAST_PTS[i][0]), float(COAST_PTS[i][1]))
        d = haversine_distance(lat, lng, p[0], p[1])
        if d >= r_in: out.append((p[0], p[1], _bearing((lat, lng), p)))
    return out

def elevations(lats, lngs):
    """여러 지점의 높이(m). 자료가 없는 곳은 nan. 주변 4칸을 섞어서(이중선형) 부드럽게 읽음"""
    lats, lngs = np.asarray(lats, dtype=float), np.asarray(lngs, dtype=float)
    out = np.full(lats.shape, np.nan)
    if DEM is None or lats.size == 0: return out
    z, nd = DEM["z"], DEM["nodata"]
    fr = (DEM["lat0"] - lats) / DEM["dlat"]
    fc = (lngs - DEM["lon0"]) / DEM["dlon"]
    r0, c0 = np.floor(fr).astype(int), np.floor(fc).astype(int)
    ok = (r0 >= 0) & (c0 >= 0) & (r0 + 1 < z.shape[0]) & (c0 + 1 < z.shape[1])
    if not ok.any(): return out
    r, c, wr, wc = r0[ok], c0[ok], (fr - r0)[ok], (fc - c0)[ok]
    q = [z[r, c], z[r, c + 1], z[r + 1, c], z[r + 1, c + 1]]
    bad = (q[0] == nd) | (q[1] == nd) | (q[2] == nd) | (q[3] == nd)
    v = (q[0] * (1 - wr) * (1 - wc) + q[1] * (1 - wr) * wc + q[2] * wr * (1 - wc) + q[3] * wr * wc) / 10.0
    v = np.where(bad, np.nan, v)
    out[ok] = v
    return out

def _sample_route(poly, step_m):
    """경로를 step_m 간격으로 나눈 지점들과 출발점부터의 거리"""
    p = np.asarray(poly, dtype=float)
    if len(p) < 2: return p[:, 0], p[:, 1], np.zeros(len(p))
    seg = np.hypot(np.diff(p[:, 0]) * LAT_TO_M, np.diff(p[:, 1]) * LON_TO_M)
    cum = np.concatenate([[0.0], np.cumsum(seg)])
    d = np.arange(0.0, cum[-1], step_m)
    d = np.append(d, cum[-1])
    return np.interp(d, cum, p[:, 0]), np.interp(d, cum, p[:, 1]), d

def route_slope(poly):
    """경로의 높낮이 정보. 높이 자료가 경로의 70% 이상 덮을 때만 계산"""
    if DEM is None or not poly or len(poly) < 2: return None
    step, win = SLOPE_RULE["sample_m"], SLOPE_RULE["window_m"]
    la, lo, d = _sample_route(poly, step)
    z = elevations(la, lo)
    okm = ~np.isnan(z)
    if okm.mean() < 0.7: return None
    z = np.interp(d, d[okm], z[okm])                            # 빈 곳은 앞뒤 값으로 채움
    if len(z) >= 3:                                            # 높이 잡음 줄이기 (앞뒤 1칸 평균)
        z = np.convolve(np.pad(z, 1, mode="edge"), np.ones(3) / 3, mode="valid")
    dz = np.diff(z)
    up, down = float(dz[dz > 0].sum()), float(-dz[dz < 0].sum())
    k = max(1, int(round(win / step)))
    if len(z) > k:
        g = (z[k:] - z[:-k]) / np.maximum(d[k:] - d[:-k], 1.0) * 100.0      # 30m 구간 경사(%) — 앞으로 가는 방향 기준
    else:
        g = np.array([(z[-1] - z[0]) / max(d[-1], 1.0) * 100.0])
    seg_len = float(d[-1]) / max(len(g), 1)
    steep_up = float((g >= SLOPE_RULE["steep_pct"]).sum() * seg_len)
    steep_down = float((g <= -SLOPE_RULE["steep_pct"]).sum() * seg_len)
    flat_ratio = float((np.abs(g) < SLOPE_RULE["flat_pct"]).mean())
    km = max(float(d[-1]) / 1000.0, 0.05)
    max_up, max_down = float(max(g.max(), 0.0)), float(max(-g.min(), 0.0))
    if up / km < 8 and max_up < SLOPE_RULE["flat_pct"] + 2:
        level = "거의 평지"
    elif max_up < SLOPE_RULE["steep_pct"] and steep_up < 30:
        level = "완만한 오르막" if up / km >= 15 else "완만한 편"
    else:
        level = "가파른 오르막 있음"
    # 지도에 그릴 높이 그래프 (최대 120개 점)
    idx = np.unique(np.linspace(0, len(z) - 1, min(len(z), 120)).round().astype(int))
    return {"ascent_m": round(up, 1), "descent_m": round(down, 1),
            "start_elev_m": round(float(z[0]), 1), "end_elev_m": round(float(z[-1]), 1),
            "min_elev_m": round(float(z.min()), 1), "max_elev_m": round(float(z.max()), 1),
            "max_up_pct": round(max_up, 1), "max_down_pct": round(max_down, 1),
            "steep_up_m": int(round(steep_up)), "steep_down_m": int(round(steep_down)),
            "flat_pct_of_route": int(round(flat_ratio * 100)), "ascent_per_km": round(up / km, 1),
            "level": level, "dem_res_m": DEM.get("src_res_m"), "dem_source": DEM.get("source"), "profile": [[int(d[i]), round(float(z[i]), 1)] for i in idx]}

def slope_text(s):
    """채팅·지도에 보여줄 한 줄 설명"""
    if not s: return None
    t = f"{s['level']} · 오르막 총 {s['ascent_m']:.0f}m, 내리막 총 {s['descent_m']:.0f}m"
    net = s["end_elev_m"] - s["start_elev_m"]
    if abs(net) >= 15:
        t += f" (도착지가 출발지보다 {abs(net):.0f}m {'높아요' if net > 0 else '낮아요'})"
    if s["max_up_pct"] >= SLOPE_RULE["flat_pct"]:
        t += f" · 가장 가파른 오르막 {s['max_up_pct']:.0f}%"
    if s["steep_up_m"] >= 10:
        t += f" (가파른 오르막 약 {s['steep_up_m']}m)"
    if (s.get("dem_res_m") or 0) > 35:
        t += f" ※ {s['dem_res_m']:.0f}m 간격 높이 자료라 짧은 언덕은 덜 잡힐 수 있어요"
    return t

FLAT_MIN_GAIN_M = 5.0        # [2026-11-26] 평지 길: 오르막이 이만큼(m)도 안 줄면 돌아가지 않음
FLAT_MIN_STEEP_M = 20.0      #   (가파른 구간이 이만큼(m) 줄면 오르막 합이 비슷해도 돌아갈 만함)

def flat_effort(c, d_ref):
    """평지 길 점수용 '힘든 정도' = 걷는 거리 + 오르막·가파른 구간을 거리로 바꾼 값 (작을수록 편한 길)"""
    s = c.get("slope") or {}
    return (c["distance_m"] + SLOPE_RULE["flat_climb_weight"] * s.get("ascent_m", 0.0)
            + SLOPE_RULE["flat_steep_weight"] * (s.get("steep_up_m", 0) + s.get("steep_down_m", 0) * 0.5))

def hill_gain(c, d_ref):
    """[2026-10-16] 언덕 길: 오르막이 많을수록 좋음 (가파른 구간은 더 쳐줌). 너무 돌아가면 조금 깎음"""
    sl = c.get("slope") or {}
    extra = max(0.0, c["distance_m"] - d_ref)
    return sl.get("ascent_m", 0.0) + 0.3 * sl.get("steep_up_m", 0) - 0.02 * extra


def contour_bearing(lat, lng, radius_m):
    """출발지 주변에서 '높이가 거의 안 바뀌는 방향'(등고선 방향). 평지 산책 코스 방향을 잡을 때 씀"""
    if DEM is None: return None
    bs = np.arange(0, 360, 45)
    pts = [_offset_point(lat, lng, b, radius_m) for b in bs]
    z = elevations([p[0] for p in pts], [p[1] for p in pts])
    if np.isnan(z).sum() > 3: return None
    z = np.where(np.isnan(z), np.nanmean(z), z)
    gx, gy = float((z * np.sin(np.radians(bs))).sum()), float((z * np.cos(np.radians(bs))).sum())
    if math.hypot(gx, gy) < 1e-6: return None
    uphill = math.degrees(math.atan2(gx, gy)) % 360
    return (uphill + 90) % 360


def _clean_name(text, n=80):
    """[2026-11-27] 좌표와 함께 받은 장소 이름은 검색 없이 그대로 화면·AI 답에 실림 → 줄바꿈·보이지 않는 글자를 지우고 길이를 자름
    (긴 지시문을 이름 자리에 넣어 AI가 따르게 하려는 시도를 줄임)"""
    t = re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\u2028-\u202f\u2060-\u206f\ufeff]+", " ", str(text or ""))
    t = re.sub(r"\s+", " ", t).strip()
    return t if len(t) <= n else t[:n].rstrip() + "…"


def _short(text, n=40):
    """오류 문장에 사용자가 넣은 말을 되돌려 줄 때 너무 길면 줄임 (5,000자를 넣으면 5,000자가 그대로 돌아갔음)"""
    t = str(text or "")
    return t if len(t) <= n else t[:n] + "…"


def _bright_gain_text(best, base):
    """[2026-11-26] 밝은 길이 최단 경로보다 무엇이 나아졌는지. 안전 점수는 가로등 수 + 어두운 구간 + 안전시설을 합친 것인데,
    예전 문구는 가로등 수만 보여 줘서 '점수는 높은데 가로등은 -5.1개'처럼 앞뒤가 안 맞게 보였음"""
    bs, ss = best.get("sub_scores") or {}, base.get("sub_scores") or {}
    good, bad = [], []
    b_dark, s_dark = int(bs.get("dark_m") or 0), int(ss.get("dark_m") or 0)
    if s_dark - b_dark >= 20: good.append(f"어두운 구간 {s_dark:,}m → {b_dark:,}m")
    dl = (best.get("lamps_per_km") or 0) - (base.get("lamps_per_km") or 0)
    if dl >= 1: good.append(f"가로등 km당 {dl:.1f}개 더")
    elif dl <= -1: bad.append(f"가로등 수는 km당 {-dl:.1f}개 적어요")
    n_fac = lambda x: int((x.get("police") or 0) + (x.get("stores") or 0) + (x.get("safe_paths") or 0))
    df = n_fac(bs) - n_fac(ss)
    if df >= 1: good.append(f"편의점·파출소·안심귀갓길 {df}곳 더")
    elif df <= -1: bad.append(f"편의점·파출소는 {-df}곳 적어요")
    txt = ", ".join(good) if good else "가로등·어두운 구간·안전시설을 합친 점수 기준"
    return txt + (f". 대신 {', '.join(bad)}" if (good and bad) else "")

def _diff_text(diff):
    """최단 경로와의 거리 차이를 말로 (티맵 '최단'은 큰길 위주라 다른 후보가 더 짧을 때가 있음)"""
    return f"최단 경로보다 {diff:,}m 더 걸어요" if diff >= 0 else f"티맵 최단 경로보다 오히려 {-diff:,}m 짧아요"

def _evaluate(cands, theme):
    """후보 경로들을 같은 기준으로 평가 (가로등·어두운 구간·안전시설·테마 장소)"""
    polys = [c["poly"] for c in cands]
    if theme == "안심":
        poi_pool, pool_lower = build_poi_pool(polys, theme)
        safety_pool = poi_pool
    else:
        (poi_pool, pool_lower), (safety_pool, _) = _parallel([lambda: build_poi_pool(polys, theme),
                                                              lambda: build_poi_pool(polys, "안심")])
    _mark("후보 평가-주변 장소 모으기")
    out = []
    for c in cands:
        poly, dist = c["poly"], c["dist"]
        dense = resample_polyline_at_intervals(poly, 20.0)
        l_cnt = get_unique_lamps_count(dense)
        darks = find_dark_sections(poly, dist)
        sp = pois_near_route(poly, safety_pool, max_m=SAFETY_SCORE["facility_near_m"])
        sps = safe_paths_near_route(dense)
        score, sub = calculate_safety_score(dist, l_cnt, sp, sps, sum(d["end_m"] - d["start_m"] for d in darks))
        pois = pois_near_route(poly, poi_pool)
        _, mean_safe, min_safe, safe_name = analyze_safe_paths_continuous(dense)
        out.append({**{k: v for k, v in c.items() if k not in ("poly", "dist", "time")},
                    "polyline": poly, "distance_m": dist, "time_min": int(math.ceil(c["time"] / 60.0)),
                    "lamps_per_km": round(l_cnt / max(dist / 1000.0, 0.05), 1),
                    "pois": pois, "pois_per_km": round(len(pois) / max(dist / 1000.0, 0.05), 2), "is_poi_lower_bound": pool_lower,
                    "mean_safe_dist": mean_safe, "min_safe_dist": min_safe, "safe_name": safe_name,
                    "score": score, "sub_scores": sub, "safety_pois": sp, "safe_paths": sps, "dark_sections": darks,
                    "slope": route_slope(poly), "coast_pct": coast_share(poly)})
    return out

ENGINE_FALLBACK = os.environ.get("ENGINE_FALLBACK", "1") != "0"      # 티맵·카카오가 모두 길을 못 주면 자체 엔진으로 (0 이면 끔)
ENGINE_SNAP_OK_M = 150.0      # [2026-11-26] 엔진의 길을 후보로 쓸 때, 출발지·도착지에서 길까지 직선으로 이어도 되는 가장 먼 거리
LAB_BETAS_DEFAULT = (1.0, 3.0)
ENGINE_HYBRID = os.environ.get("ENGINE_HYBRID", "1") != "0"      # 밝은 길에 자체 엔진의 길을 후보로 넣을지 (기본 켬)
ENGINE_NOTE = "이 길은 자체 길찾기 엔진이 도로망에서 직접 계산했어요 (도로망 © OpenStreetMap). 횡단보도·인도는 현장에서 확인해 주세요."

def _lab_betas():
    """실험용 어두움 벌점 목록 (요청의 beta 값 "1,3" → [1.0, 3.0], 없으면 기본값). 0~20 사이 4개까지"""
    out = []
    for x in str(getattr(_req_state, "lab_betas", None) or "").split(","):
        try:
            v = float(x)
            if 0 <= v <= 20 and v not in out: out.append(v)
        except ValueError:
            pass
    return out[:4] or list(LAB_BETAS_DEFAULT)

def _cand(name, r, **extra):
    poly, dist, tsec, roads, steps = r
    return {"name": name, "poly": poly, "dist": dist, "time": tsec, "road_names": roads, "steps": steps, **extra}

def _avoids(c, avoid):
    return bool(avoid) and any(a in rn for a in avoid for rn in (c.get("road_names") or []))

def _norm_place_name(x):
    x = re.sub(r'\(.*?\)|\[.*?\]', '', str(x or ''))
    x = re.sub(r'[\s·\-_.,]', '', x)
    return re.sub(r'^제주(특별자치도)?', '', x)

def _name_match_score(query, name):
    """사용자가 말한 이름과 장소 이름이 얼마나 맞는지: 3 똑같음 / 2 그 이름이 통째로 들어 있음 / 1 앞부분이 같음 / 0 다름"""
    q, n = _norm_place_name(query), _norm_place_name(name)
    if not q or not n: return 0
    if q == n: return 3
    if q in n or n in q: return 2
    if n.startswith(q[:max(2, len(q) - 2)]): return 1
    return 0

STOP_KIND_WORDS = {"편의점": "CS2", "약국": "PM9", "카페": "CE7", "커피": "CE7", "커피숍": "CE7", "은행": "BK9", "마트": "MT1", "병원": "HP8",
                   "주유소": "OL7", "便利店": "CS2", "药店": "PM9", "咖啡店": "CE7", "convenience store": "CS2", "pharmacy": "PM9", "cafe": "CE7"}


STOP_KIND_ALIASES = {"빵집": ("제과", "베이커리"), "atm": ("ATM",), "현금인출기": ("ATM",), "술집": ("술집", "주점", "호프"), "서점": ("서점", "도서"),
                     "책방": ("서점", "도서"), "빨래방": ("빨래방", "세탁"), "세탁소": ("세탁",), "옷가게": ("의류",), "슈퍼": ("슈퍼마켓",),
                     "pc방": ("PC방",), "피시방": ("PC방",), "목욕탕": ("목욕탕", "사우나")}

def _stop_by_kind(word, S, E):
    """[2026-11-26] '편의점 들렀다 가고 싶어' → 가는 길에서 가장 덜 돌아가는 편의점 한 곳.
    예전엔 '편의점'을 가게 이름으로 검색해서 5km 떨어진 '목화휴게소편의점'이 잡히고 '너무 멀어요'라고 나왔음"""
    key = re.sub(r"\s+", " ", str(word or "").strip().lower())
    code = STOP_KIND_WORDS.get(key) or STOP_KIND_WORDS.get(key.replace(" ", ""))
    ds = None if code else local_dataset_for(key)
    if code:
        rule = {"type": "category", "code": code}
    elif ds and ds in LOCAL_POI:
        rule = {"type": "local", "dataset": ds}
    else:
        # [2026-11-30] 목록에 없는 종류·체인점 이름('꽃집', '빵집', 'ATM', '다이소', '스타벅스')도 가는 길에서 찾음.
        #  예전엔 제주 전체에서 이름으로 찾아서, 길과 상관없는 먼 지점이 잡히거나 '너무 멀어요'가 나왔음.
        #  카카오 분류에 그 말이 든 곳만 받으므로('우진해장국' 같은 가게 이름은 분류에 없음) 가게 이름은 예전처럼 이름으로 찾음
        raw = str(word or "").strip()
        if _too_vague(raw) or not (2 <= len(raw) <= 12) or ADDRESS_PATTERN.search(raw): return None
        rule = {"type": "keyword", "query": raw, "require": list(STOP_KIND_ALIASES.get(key, (raw,))), "require_in_category": True}
    span = haversine_distance(S[0], S[1], E[0], E[1])
    r = int(max(400, min(1200, span / 2 + 300)))
    pts = [S] if span < 60 else [S, ((S[0] + E[0]) / 2, (S[1] + E[1]) / 2), E]
    got = _parallel([(lambda p=p: fetch_kakao_poi_worker(p[0], p[1], r, rule)) for p in pts])
    # [2026-11-26 밤] 실서버에서 '편의점'이 600m 돌아가는 곳으로 잡혔음: 직선에서 가까운 곳을 골랐는데 실제 길은 직선이 아니라서.
    #  → 자체 엔진으로 가장 짧은 길을 먼저 그려 보고(바깥 서비스를 안 부름), 그 길에 가장 가까운 곳을 고름. 엔진이 못 그리면 예전처럼 직선 기준
    line_tree = None
    try:
        if span >= 60 and road_engine.ENGINE.ready:
            er = road_engine.ENGINE.route(S[0], S[1], E[0], E[1], beta=0.0)
            if er:
                line_tree = cKDTree(np.array([to_meters(a, b) for a, b in resample_polyline_at_intervals(er["coords"], interval_m=20.0)]))
    except Exception:
        line_tree = None
    best = None
    for pois, _over, ok in got:
        for q in (pois or []):
            extra = haversine_distance(S[0], S[1], q["lat"], q["lng"]) + haversine_distance(q["lat"], q["lng"], E[0], E[1]) - span
            off = float(line_tree.query(to_meters(q["lat"], q["lng"]))[0]) if line_tree is not None else extra
            key = (round(off / 25.0), extra)          # 길에서 25m 단위로 가까운 순, 같으면 덜 돌아가는 순
            if best is None or key < best[0]: best = (key, q)
    if not best: return None
    q = best[1]
    return {"name": q.get("name") or word, "lat": q["lat"], "lng": q["lng"], "address": q.get("address"), "query": word, "exact": False,
            "picked": "가는 길에서 가장 덜 돌아가는 곳"}


def _resolve_stops(via_xy, via_name, stops, near, far=None):
    """들를 곳: 확인된 좌표(via_xy, '|'로 여러 개) 또는 이름(stops, ','로 여러 개)"""
    out = []
    if via_xy:
        names = (via_name or "").split("|")
        for i, xy in enumerate(str(via_xy).split("|")):
            p = _parse_xy(xy)
            nm = names[i] if i < len(names) and names[i] else f"들를 곳 {i + 1}"
            if p: out.append({"name": nm, "lat": p[0], "lng": p[1]})
            else: out.append({"name": nm, "missing": True})     # [2026-11-02] 좌표가 틀렸거나 제주 밖이면 조용히 빼지 않고 알림
    elif stops:
        names = [x.strip() for x in str(stops).split(",") if x.strip()][:4]
        kinds = [_stop_by_kind(nm, near, far or near) for nm in names]
        found = _parallel([(lambda q=nm, k=k: None if k else search_place_candidates(q, limit=5)) for nm, k in zip(names, kinds)])
        for nm, c, k in zip(names, found, kinds):
            if k:
                out.append(k)
            elif c:
                # [수정 2026-10-15 #35] 이름이 정확히 맞는 곳을 먼저 고르고, 이름이 비슷한 곳끼리만 가까운 곳을 고름
                #  (예: '제주중앙중학교' → 더 가까운 '제주중앙여자중학교'가 아니라 이름이 똑같은 곳)
                #  (체인점처럼 이름이 다 같으면 출발지에서 가까운 지점)
                c.sort(key=lambda p: (-_name_match_score(nm, p.get("name")),
                                      haversine_distance(near[0], near[1], p["lat"], p["lng"])))
                out.append({"name": c[0]["name"], "lat": c[0]["lat"], "lng": c[0]["lng"], "address": c[0].get("address"),
                            "query": nm, "exact": _name_match_score(nm, c[0]["name"]) >= 3})
            else:
                out.append({"name": nm, "missing": True})
    return out[:4]


@app.get("/api/navigate")
def navigate(request: Request, start: str = Query(...), end: str = Query(None), purpose: str = Query(None),
             start_xy: str = Query(None), end_xy: str = Query(None),
             via_xy: str = Query(None), via_name: str = Query(None), stops: str = Query(None),
             loop_minutes: int = Query(None), variant: int = Query(0), avoid_roads: str = Query(None),
             include_map: int = Query(0), lab: str = Query(None), beta: str = Query(None)):
    # [수정 2026-10-15 #26] 카카오 검색 결과는 이 요청 안에서만 쓰고 끝나면 지움
    _new_kcache()
    _req_state.tmap_err = {}
    # [2026-11-26] 실험용: lab=add 는 자체 길찾기 엔진의 길을 후보에 더하고, lab=only 는 (티맵 최단 + 엔진의 길)만 비교.
    #  beta 는 어두움 벌점 "1,3" 처럼 쉼표로.
    #  [2026-11-26 저녁] 40쌍 시험에서 '티맵 후보 + 엔진의 길을 함께 비교'가 가장 좋아 밝은 길의 기본 동작으로 켬 (ENGINE_HYBRID=0 이면 끔)
    _req_state.lab = lab if lab in ("add", "only", "off") else None      # off = 엔진 없이(예전 방식) — 비교 실험용
    _req_state.lab_betas = beta
    _req_state.pool_missed = 0
    try:
        res = _navigate_impl(request, start, end, purpose, start_xy, end_xy, via_xy, via_name, stops,
                             loop_minutes, variant, avoid_roads, include_map)
        # [2026-11-26] 편의점·파출소 검색을 시간 안에 다 받지 못했으면 그렇다고 표시 (점수가 실제보다 낮을 수 있음)
        if isinstance(res, dict) and res.get("success") and (getattr(_req_state, "pool_missed", 0) or 0) > 0:
            res["safety_partial"] = True
            res["safety_partial_note"] = "주변 편의점·파출소 검색 중 일부를 시간 안에 받지 못해, 안전시설 점수가 실제보다 낮을 수 있어요. 다시 찾으면 달라질 수 있어요."
        return res
    finally:
        _req_state.pool_missed = 0
        _req_state.lab = None            # 같은 작업 스레드를 쓰는 다음 요청(버스·AI 도구 등)에 실험 설정이 남지 않게
        _req_state.lab_betas = None
        _new_kcache()


# ---------------------------------------------------------------------------
# [수정 2026-10-15 #41] 버스 + 걷기 안내
#  - 걷기엔 먼 곳: 출발지 근처 정류장까지 걷기 → 버스(환승 없이) → 내릴 정류장에서 목적지까지 걷기
#  - "○○번 타고 노형 가요": 그 번호 버스 정류장 중 목적지에서 가장 가까운 곳 + 거기서 목적지까지 걷는 길
#  - 걷는 구간은 고른 경로 종류(밝은 길·평지 길 등)로 찾음
# ---------------------------------------------------------------------------
def _walk_leg(request, a, b, purpose):
    """a, b = {'name','lat','lng'} → 걷는 구간 요약 (가까우면 계산 생략)"""
    d = haversine_distance(a["lat"], a["lng"], b["lat"], b["lng"])
    if d < 60:
        return {"from": a["name"], "to": b["name"], "distance_m": int(d), "time_min": 1, "skipped": True,
                "note": "바로 앞이에요"}
    r = _navigate_impl(request, a["name"], b["name"], purpose or "빠른 길",
                       f"{a['lat']:.6f},{a['lng']:.6f}", f"{b['lat']:.6f},{b['lng']:.6f}",
                       None, None, None, None, 0, None, 1)
    if not r.get("success"):
        return {"from": a["name"], "to": b["name"], "distance_m": int(d * 1.3), "time_min": max(1, int(d * 1.3 / 67)),
                "error": r.get("error")}
    rec, st = r.get("recommended_route", {}), r.get("spatial_stats", {})
    # [2026-11-19] 버스 지도 한 화면에 걷는 길도 바로 그리도록 좌표를 같이 줌 (예전엔 '걷는 길 보기'를 눌러 다른 지도로 가야 했음)
    try: wcoords = [[round(float(c[0]), 6), round(float(c[1]), 6)] for c in ((r.get("map_data") or {}).get("route") or {}).get("coords") or []]
    except Exception: wcoords = []
    return {"from": a["name"], "to": b["name"], "distance_m": rec.get("distance_m"), "time_min": rec.get("time_min"),
            "coords": wcoords or None,
            "roads": rec.get("main_roads"), "safety_score": st.get("safety_total_score"),
            "dark_sections": len(rec.get("dark_sections") or []), "reason": r.get("selection_reason"),
            "elevation": (r.get("elevation") or {}).get("summary") if isinstance(r.get("elevation"), dict) else None,
            "map_url": r.get("map_url")}


def _places_near_end(purpose, alight, e_info, k=6):
    """[2026-10-20] 버스로 갈 때: 고른 장소 종류(예: 국물 요리집)를 '내린 정류장 ~ 목적지' 근처에서 추천"""
    if not purpose: return None
    themes, name, err = resolve_themes(purpose)
    place = next((t for t in themes if is_place_theme(t)), None) if not err else None
    if not place: return None
    rules = get_theme_poi_rules(place)
    if not rules: return None
    pts = [(e_info["lat"], e_info["lng"]), (alight["lat"], alight["lng"])]
    got = _parallel([(lambda p=p, r=r: fetch_kakao_poi_worker(p[0], p[1], 500, r)) for p in pts for r in rules])
    pool = {}
    for pois, _, ok in got:
        for p in pois: pool.setdefault(p["id"], p)
    items = sorted(pool.values(), key=lambda p: haversine_distance(e_info["lat"], e_info["lng"], p["lat"], p["lng"]))[:k]
    label = (name or "").split(" + ")
    label = next((x for x in label if "많은 길" in x), label[0] if label else "")
    label = re.sub(r"(이|가|이\(가\)) 많은 길$", "", label)
    return {"label": label, "count": len(pool),
            "items": [{"name": p["name"], "category": p.get("category"), "address": p.get("address"), "lat": p["lat"], "lng": p["lng"],
                       "from_end_m": int(haversine_distance(e_info["lat"], e_info["lng"], p["lat"], p["lng"]))} for p in items]}


def _bus_stats_for(o):
    """노선 정보(배차·첫차·막차). 시간표가 있는 노선은 '이 정류장·이 방향'의 첫 버스·마지막 버스 시각으로 바꿈
    ([2026-11-02] 예전엔 양쪽 방향 출발 시각을 섞어 막차를 실제보다 늦게 알려 주는 경우가 있었음)"""
    st = dict(bus.route_stats(o["route"]["no"]))
    tt = o.get("timetable")
    if tt and tt.get("times"):
        ts = [t[:5] for t in tt["times"]]
        st["first"], st["last"] = ts[0], ts[-1]
        st["first_last_at_stop"] = True
    return st


# [2026-11-19] 버스가 가는 길을 지도에 그리기: 타는 곳~내리는 곳 사이 정류장을 순서대로 잇고, 될 때는 도로를 따라 그림
#  (예전엔 타는 곳과 내리는 곳을 곧은 선 하나로만 이었음). 받은 길은 이 요청에서만 쓰고 저장하지 않음
def _bus_leg_stops(o):
    st = (o.get("route") or {}).get("stops") or []
    n = int(o.get("n_stops") or 0)
    for same in (lambda x, y: x is y, lambda x, y: x.get("id") is not None and x.get("id") == y.get("id")):
        for i, s in enumerate(st):
            if n > 0 and i + n < len(st) and same(s, o["board"]) and same(st[i + n], o["alight"]):
                return st[i:i + n + 1]
    return [o["board"], o["alight"]]


def _poly_len(pts):
    return sum(haversine_distance(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]) for i in range(len(pts) - 1))


def _pt_seg_m(p, a, b):
    """점 p 에서 선분 a-b 까지 거리(m). 좌표는 (위도, 경도)"""
    ky, kx = 111195.0, 111195.0 * math.cos(math.radians(p[0]))
    ax, ay, bx, by = (a[1] - p[1]) * kx, (a[0] - p[0]) * ky, (b[1] - p[1]) * kx, (b[0] - p[0]) * ky
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 <= 0 else max(0.0, min(1.0, -(ax * dx + ay * dy) / L2))
    return math.hypot(ax + t * dx, ay + t * dy)


def _far_from_line(pts, poly):
    """정류장들 가운데 선에서 가장 멀리 떨어진 거리(m)"""
    return max(min(_pt_seg_m(p, poly[i], poly[i + 1]) for i in range(len(poly) - 1)) for p in pts)


def _car_path_ok(pts, poly, info):
    """받은 찻길이 버스 길로 쓸 만한지: 정류장을 곧게 이은 길이의 0.8~1.5배 안, 양 끝과 모든 정류장이 선 근처. → 안 되면 까닭, 되면 None"""
    base, got = _poly_len(pts), _poly_len(poly)
    if not (0.8 * base - 100 <= got <= 1.5 * base + 300): return f"길이가 안 맞음 (정류장 {int(base)}m, 찻길 {int(got)}m; {info})"
    d0 = haversine_distance(poly[0][0], poly[0][1], pts[0][0], pts[0][1])
    d1 = haversine_distance(poly[-1][0], poly[-1][1], pts[-1][0], pts[-1][1])
    if d0 > 300 or d1 > 300: return f"끝점이 정류장에서 멂 ({int(d0)}m, {int(d1)}m; {info})"
    far = _far_from_line(pts, poly)
    if far > 250: return f"선이 정류장을 지나지 않음 (가장 먼 정류장 {int(far)}m; {info})"
    return None


# [2026-11-23] 버스가 가는 길은 카카오모빌리티 '다중 경유지 길찾기'를 먼저 씀 (자동차 길찾기 — 걷는 길용 API는 카카오모빌리티에 없음)
#  · 경유지를 30곳까지 넣을 수 있어 정류장을 거의 다 지나게 그릴 수 있음 (티맵은 5곳까지라 정류장을 띄엄띄엄 골라야 했음)
#  · 무료 한도가 하루 5,000건이고, 티맵 한도를 걷는 길 찾기에 온전히 남겨 둘 수 있음
#  · 지금 쓰는 카카오 REST 키 그대로 씀. 안 되면(권한·한도·엉뚱한 길) 예전처럼 티맵 → 정류장을 이은 선 순서로 넘어감
#  문서: POST https://apis-navi.kakaomobility.com/v1/waypoints/directions, 좌표는 x=경도 y=위도,
#        응답 routes[0].sections[].roads[].vertexes = [x1, y1, x2, y2, …]
KAKAO_NAVI_WAYPOINTS_MAX = 30


def _kakao_car_path(pts, why=None):
    """pts = [(위도, 경도), …] 정류장을 차례로 지나는 찻길 (카카오모빌리티 다중 경유지 길찾기). 못 받으면 None"""
    tag = "[카카오 길찾기] "
    def no(msg):
        if why is not None: why.append(tag + msg)
        return None
    if not KAKAO_API_KEY or len(pts) < 2: return None
    via = list(pts[1:-1])
    if len(via) > KAKAO_NAVI_WAYPOINTS_MAX:
        n = KAKAO_NAVI_WAYPOINTS_MAX
        via = [via[int(round(i * (len(via) - 1) / (n - 1.0)))] for i in range(n)]
    body = {"origin": {"x": round(pts[0][1], 6), "y": round(pts[0][0], 6)},
            "destination": {"x": round(pts[-1][1], 6), "y": round(pts[-1][0], 6)},
            "waypoints": [{"x": round(q[1], 6), "y": round(q[0], 6)} for q in via],
            "priority": "RECOMMEND", "summary": False, "alternatives": False, "road_details": False}
    try:
        rr = _HTTP.post("https://apis-navi.kakaomobility.com/v1/waypoints/directions", json=body, timeout=3.5,
                        headers={"Authorization": f"KakaoAK {KAKAO_API_KEY}", "Content-Type": "application/json"})
        if rr.status_code != 200:
            try:
                ej = rr.json(); em = str(ej.get("msg") or ej.get("message") or ej.get("code") or "")[:80] if isinstance(ej, dict) else ""
            except Exception: em = ""
            print(f"⚠️ [버스 길] 카카오 길찾기 응답 {rr.status_code} → 티맵으로 넘어가요")
            return no(f"응답 {rr.status_code}" + (f" ({em})" if em else ""))
        res = rr.json()
        routes = (res.get("routes") or []) if isinstance(res, dict) else []
        if not routes: return no("경로 없음")
        r0 = routes[0]
        if r0.get("result_code") not in (0, None):
            return no(f"길찾기 결과 {r0.get('result_code')} ({str(r0.get('result_msg') or '')[:60]})")
        poly, n_road = [], 0
        for sec in r0.get("sections") or []:
            for road in sec.get("roads") or []:
                v = road.get("vertexes") or []
                n_road += 1
                for i in range(0, len(v) - 1, 2):
                    pt = [round(float(v[i + 1]), 5), round(float(v[i]), 5)]      # [위도, 경도]
                    if not poly or poly[-1] != pt: poly.append(pt)
        if len(poly) < 2: return no("길 좌표 없음")
        try: total = int(((r0.get("summary") or {}).get("distance")) or 0)
        except Exception: total = 0
        bad = _car_path_ok(pts, poly, f"도로 {n_road}개, 카카오 거리 {total}m, 경유 {len(via)}곳")
        return no(bad) if bad else poly
    except requests.exceptions.Timeout:
        return no("응답 시간 초과")
    except Exception as e:
        print(f"⚠️ [버스 길] 카카오 길찾기를 받지 못했어요 ({type(e).__name__})")
        return no(f"오류 {type(e).__name__}")


def _tmap_car_once(pts, via, option, why):
    """티맵 자동차 길찾기 한 번. → 선 좌표 또는 None (까닭은 why 에 적음. 키 같은 비밀은 넣지 않음)"""
    tag = f"[옵션 {option}, 경유 {len(via)}곳] "
    def no(msg):
        if why is not None: why.append(tag + msg)
        return None
    if not _tmap_quota_ok(): return no("오늘 티맵 한도 다 씀")
    # 티맵 '자동차 경로안내' 문서 기준: POST /tmap/routes?version=1, 본문은 JSON, passList 는 "경도,위도_경도,위도"(5곳까지)
    payload = {"startX": round(pts[0][1], 6), "startY": round(pts[0][0], 6), "endX": round(pts[-1][1], 6), "endY": round(pts[-1][0], 6),
               "reqCoordType": "WGS84GEO", "resCoordType": "WGS84GEO", "searchOption": str(option), "trafficInfo": "N", "totalValue": 1}
    if via: payload["passList"] = "_".join(f"{p[1]:.6f},{p[0]:.6f}" for p in via)
    url = "https://apis.openapi.sk.com/tmap/routes?version=1"
    try:
        with _TMAP_SLOTS:
            rr = _HTTP.post(url, headers={"appKey": TMAP_API_KEY, "Content-Type": "application/json", "Accept": "application/json"},
                            json=payload, timeout=3.5)
            if rr.status_code in (400, 415):      # 본문 형식을 못 읽었다고 하면, 걷는 길 찾기와 같은 방식(form)으로 한 번 더
                rr = _HTTP.post(url, headers={"appKey": TMAP_API_KEY, "Content-Type": "application/x-www-form-urlencoded"},
                                data={k: str(v) for k, v in payload.items()}, timeout=3.5)
        if rr.status_code != 200:
            print(f"⚠️ [버스 길] 티맵 자동차 길찾기 응답 {rr.status_code} → 정류장을 이은 선으로 그려요")
            try:
                ej = rr.json(); er = ej.get("error") if isinstance(ej, dict) else None
                em = str((er or {}).get("code") or (er or {}).get("message") or "")[:60] if isinstance(er, dict) else ""
            except Exception: em = ""
            return no(f"티맵 응답 {rr.status_code}" + (f" ({em})" if em else ""))
        res = rr.json()
        feats = (res.get("features") or []) if isinstance(res, dict) else []
        try: total = float(((feats[0].get("properties") or {}).get("totalDistance")) or 0) if feats else 0.0
        except Exception: total = 0.0
        # 선 조각을 차례로 이음. 같은 조각이 두 번 들어 있으면 한 번만 쓰고, 티맵이 알려 준 전체 거리만큼 이으면 멈춤
        #  (실제로 받아 보니 선 길이가 전체 거리의 딱 두 배로 나와서, 조각이 겹쳐 들어오는 것으로 보고 막음)
        poly, seen, n_line, n_dup, acc = [], set(), 0, 0, 0.0
        for f in feats:
            g = f.get("geometry") or {}
            if g.get("type") != "LineString": continue
            cs = [[round(float(c[1]), 5), round(float(c[0]), 5)] for c in (g.get("coordinates") or [])]
            if len(cs) < 2: continue
            n_line += 1
            sig = (tuple(cs[0]), tuple(cs[-1]), len(cs))
            if sig in seen: n_dup += 1; continue
            seen.add(sig)
            if total > 0 and acc >= total * 1.03: n_dup += 1; continue
            # 이어지는 조각은 앞 조각이 끝난 곳에서 시작함. 멀리 떨어진 데서 다시 시작하는 조각(처음부터 한 번 더 들어온 것)은 뺌
            if poly and haversine_distance(poly[-1][0], poly[-1][1], cs[0][0], cs[0][1]) > 80: n_dup += 1; continue
            acc += _poly_len(cs)
            for pt in cs:
                if not poly or poly[-1] != pt: poly.append(pt)
        if len(poly) < 2:
            keys = ",".join(sorted(res.keys())[:5]) if isinstance(res, dict) else type(res).__name__
            return no(f"길 좌표 없음 (받은 항목: {keys})")
        info = f"선 조각 {n_line}개(겹침 {n_dup}개 뺌), 티맵 거리 {int(total)}m"
        # 엉뚱하게 돌아가는 길(유턴·먼 우회)이면 쓰지 않음
        bad = _car_path_ok(pts, poly, info)
        return no(bad) if bad else poly
    except requests.exceptions.Timeout:
        return no("티맵 응답 시간 초과")
    except Exception as e:
        print(f"⚠️ [버스 길] 찻길을 받지 못해 정류장을 이은 선으로 그려요 ({type(e).__name__})")
        return no(f"오류 {type(e).__name__}")


def _tmap_car_path(pts, why=None, max_tries=3):
    """pts = [(위도, 경도), …] 정류장을 차례로 지나는 찻길 (티맵 자동차 길찾기, 경유지는 5곳까지). 못 받으면 None
    why: 못 받은 까닭을 적어 둘 목록 — 왜 정류장을 이은 선으로 그렸는지 확인하려고"""
    if not TMAP_API_KEY:
        if why is not None: why.append("티맵 키 없음")
        return None
    if len(pts) < 2: return None
    via = list(pts[1:-1])
    if len(via) > 5:
        via = [via[int(round(i * (len(via) - 1) / 4.0))] for i in range(5)]
    # ① 정류장을 경유지로, 큰길 위주(추천) → ② 같은 경유지로 가장 짧은 길 → ③ 경유지 없이 가장 짧은 길(정류장을 다 지날 때만 씀)
    tries = [(0, via), (10, via)] + ([(10, [])] if via else [])
    for option, v in tries[:max_tries]:
        got = _tmap_car_once(pts, v, option, why)
        if got: return got
        if why and any(k in why[-1] for k in ("한도", "응답 4", "응답 5", "시간 초과")): break      # 키·한도·서버 문제면 다시 불러도 같음
    return None


def _split_pts(pts, max_hops, max_chunks):
    """정류장 줄을 max_hops 칸 이하 조각으로 고르게 나눔 (조각끼리 끝 정류장을 하나씩 겹침)"""
    hops = len(pts) - 1
    k = max(1, min(max_chunks, -(-hops // max_hops)))
    cut = [round(i * hops / k) for i in range(k + 1)]
    return [pts[cut[i]:cut[i + 1] + 1] for i in range(k)]


def _bus_ride_path(o):
    """→ {"coords": [[위도, 경도], …], "kind": "road"(도로 따라)/"stops"(정류장을 곧게 이음), "src": 길을 받은 곳, "stops": [지나는 정류장 …]}"""
    try:
        stops = _bus_leg_stops(o)
        pts = [(float(s["lat"]), float(s["lng"])) for s in stops]
        why = []
        # ① 카카오모빌리티: 한 번에 경유지 30곳까지 → 정류장 31칸마다 한 조각 (많아도 3번 부름)
        chunks = _split_pts(pts, KAKAO_NAVI_WAYPOINTS_MAX + 1, 3)
        got = _parallel([(lambda c=c: _kakao_car_path(c, why)) for c in chunks])
        src = "kakao"
        if not all(got):
            # ② 티맵 자동차 길찾기: 한 번에 경유지 5곳까지라 12칸마다 한 조각 (많아도 4번, 긴 노선은 조각마다 두 번까지만 시도)
            chunks = _split_pts(pts, 12, 4)
            got = _parallel([(lambda c=c: _tmap_car_path(c, why, 3 if len(chunks) == 1 else 2)) for c in chunks])
            src = "tmap" if any(got) else None
        coords = []
        for c, g in zip(chunks, got):
            for pt in (g or [[round(a, 5), round(b, 5)] for a, b in c]):
                if not coords or coords[-1] != pt: coords.append(pt)
        return {"coords": coords, "kind": "road" if all(got) else ("mixed" if any(got) else "stops"), "src": src,
                "why_not_road": (sorted(set(why)) or None),      # 도로를 따라 그리지 못한(또는 다른 곳으로 넘어간) 까닭 (확인용, 화면에는 안 씀)
                "stops": [{"name": s.get("name"), "lat": float(s["lat"]), "lng": float(s["lng"])} for s in stops]}
    except Exception as e:
        print(f"⚠️ [버스 길] 버스가 가는 길을 만들지 못했어요 ({type(e).__name__}: {e})")
        return None


def _xy(info):
    try: return [round(float(info["lat"]), 6), round(float(info["lng"]), 6)]
    except Exception: return None


def _bus_fare(kind):
    """[2026-11-26] 버스 요금(어른). 중국어 하루 코스에만 있던 것을 버스 안내에도 넣음. 종류를 모르면 None"""
    try:
        import trip_zh
        f = trip_zh.BUS_FARE.get(kind)
        if not f: return None
        lo, hi = f
        return {"won_min": lo, "won_max": hi, "text": f"{lo:,}원" if lo == hi else f"{lo:,}~{hi:,}원",
                "asof": trip_zh.BUS_FARE_ASOF, "basis": "어른 요금. 급행·공항리무진은 타는 거리에 따라 달라요"}
    except Exception:
        return None


def _bus_option_brief(o):
    return {"route_no": o["route"]["no"], "route_id": o["route"]["id"], "fare": _bus_fare(o.get("kind")),
            # TAGO 종류 표시는 제주에서 틀려서 번호로 고침. 번호로도 모르면 비워 둠
            "route_type": (o["kind"] + "버스") if o.get("kind") else (None if "kind" in o else o["route"].get("type")),
            "direction": f"{o['route'].get('start')} → {o['route'].get('end')}",
            "board_stop": {"id": o["board"].get("id"), "name": o["board"]["name"], "no": o["board"].get("no"), "lat": o["board"]["lat"], "lng": o["board"]["lng"],
                           "names": bus.stop_names(o["board"].get("id")),
                           "landmark": bus.stop_landmark(o["board"]["id"])},
            "alight_stop": {"name": o["alight"]["name"], "no": o["alight"].get("no"), "lat": o["alight"]["lat"], "lng": o["alight"]["lng"],
                            "names": bus.stop_names(o["alight"].get("id")),
                            "landmark": bus.stop_landmark(o["alight"]["id"])},
            "n_stops": o["n_stops"], "ride_m": o["ride_m"], "ride_min": o["ride_min"],
            "ride_min_range": o.get("ride_min_range"), "wait_min": o.get("wait_min"), "interval_text": o.get("interval_text"),
            "walk_to_stop_m": o["walk1_m"], "walk_from_stop_m": o["walk2_m"],
            "total_min_est": int(round(o["cost"])), "stats": _bus_stats_for(o),
            "off_hours": bool(o.get("off_hours")),      # [2026-11-02] 지금(갈아타는 버스는 도착할 무렵)이 첫차~막차 밖이면 True
            "timetable": o.get("timetable")}            # [2026-11-02] 노선별 시간표가 있으면: 이 정류장 출발 시각·다음 버스


def _bus_live(route_id):
    info = bus.route_live_info(route_id)
    def hhmm(v):
        v = str(v or "").zfill(4)
        return f"{v[:2]}:{v[2:]}" if v.strip("0") else None
    return {"first": hhmm(info.get("startvehicletime")), "last": hhmm(info.get("endvehicletime")),
            "interval_min": info.get("intervaltime"), "interval_sat_min": info.get("intervalsattime"),
            "interval_sun_min": info.get("intervalsuntime")} if info else {}


def _bus_transfer_brief(x):
    return {"legs": [_bus_option_brief(l) for l in x["legs"]], "xfer_walk_m": x["xfer_walk_m"],
            "total_min_est": int(round(x["cost"]))}


def _bus_map_url(request, s_name, e_name):
    """[추가 2026-11-19] 걷기 + 버스 + 걷기를 한 화면에 보여 주는 웹 지도 링크 (/map?mode=bus).
    예전엔 걷는 구간마다 지도 링크가 따로 나가서, 채팅에서는 '내려서 걷는 길' 지도만 보이는 일이 있었음"""
    if not s_name or not e_name or is_here_word(s_name):
        return None
    return (f"{PUBLIC_BASE_URL or str(request.base_url).rstrip('/')}/map?"
            + urllib.parse.urlencode({"mode": "bus", "start": s_name, "end": e_name}))


def _bus_transfer_result(request, s_info, e_info, xfers, purpose, t0):
    """[2026-10-30] 한 번 갈아타기 안내 결과"""
    best = xfers[0]
    l1, l2 = best["legs"]
    got = _parallel([
        lambda: _walk_leg(request, {"name": s_info["name"], "lat": s_info["lat"], "lng": s_info["lng"]},
                          {"name": f"{l1['board']['name']} 정류장", "lat": l1["board"]["lat"], "lng": l1["board"]["lng"]}, purpose),
        lambda: _walk_leg(request, {"name": f"{l2['alight']['name']} 정류장", "lat": l2["alight"]["lat"], "lng": l2["alight"]["lng"]},
                          {"name": e_info["name"], "lat": e_info["lat"], "lng": e_info["lng"]}, purpose),
        lambda: bus.arrivals(l1["board"].get("id")),
        lambda: _bus_live(l1["route"]["id"]),
        lambda: _bus_live(l2["route"]["id"]),
        lambda: _bus_ride_path(l1),
        lambda: _bus_ride_path(l2)])
    b = _bus_transfer_brief(best)
    b["legs"][0]["live"], b["legs"][1]["live"] = got[3], got[4]
    b["legs"][0]["ride"], b["legs"][1]["ride"] = got[5], got[6]
    return {"success": True, "mode": "bus_transfer", "start": s_info["name"], "end": e_info["name"],
            "start_xy": _xy(s_info), "end_xy": _xy(e_info),
            "map_url": _bus_map_url(request, s_info["name"], e_info["name"]),
            "direct_m": int(haversine_distance(s_info["lat"], s_info["lng"], e_info["lat"], e_info["lng"])),
            "purpose": purpose or "빠른 길", "purpose_chosen": bool(purpose), "best": b,
            "walk_to_stop": got[0], "walk_from_stop": got[1], "arrivals": got[2],
            "other_options": [_bus_transfer_brief(x) for x in xfers[1:]],
            "note": "한 번에 가는 버스가 없어서 한 번 갈아타는 길을 찾았어요. 시간은 버스 종류별 평균 속도와 배차 간격으로 어림한 값이에요 (실제 도착 시간은 정류장 안내판이나 버스 정보 앱으로 확인).",
            "processing_time_sec": round((datetime.now() - t0).total_seconds(), 2)}


BUS_TOO_CLOSE_M = 300.0        # [2026-11-26] 출발지와 목적지가 이보다 가까우면 버스 안내 대신 '걸어가세요'
BUS_SLOW_MIN = 30.0            # [2026-12-23] 바로 가는 버스가 이 시간(분)보다 오래 걸리면 다른 방법(갈아타기·다른 버스·택시·걷기)도 함께 보여 줌
BUS_WIDE_STOP_M = 1300         # 그때 '조금 더 걸어서 타는 다른 버스'를 찾는 거리
BUS_XFER_CHECK_MIN = 30.0      # 바로 가는 버스가 이 시간(분)보다 오래 걸릴 때만 '갈아타는 방법'도 계산 ([2026-12-23] 35 → 30: 오래 걸릴 때 갈아타기도 보여 주려고)
BUS_ALT_PLACE_M = 8000.0       # 찾은 장소 근처에 정류장이 없을 때, 같은 이름의 다른 후보를 이 거리 안에서 다시 찾아봄
# 배를 타야 가는 섬 (버스만으로는 못 감): 이름, (남, 북, 서, 동), 배 타는 곳
FERRY_ISLANDS = [
    ("우도", (33.490, 33.530, 126.935, 126.975), "성산포항 종합여객터미널(성산항) 또는 종달항"),
    ("가파도", (33.158, 33.180, 126.260, 126.287), "모슬포 운진항"),
    ("마라도", (33.110, 33.130, 126.260, 126.277), "모슬포 운진항"),
    ("추자도", (33.900, 34.000, 126.200, 126.450), "제주항 연안여객터미널"),
]

def _island_of(lat, lng):
    for nm, (s_, n_, w_, e_), port in FERRY_ISLANDS:
        if s_ <= lat <= n_ and w_ <= lng <= e_: return nm, port
    return None, None


@app.get("/api/bus")
def bus_trip(request: Request, end: str = Query(...), start: str = Query(None), route_no: str = Query(None),
             purpose: str = Query(None), start_xy: str = Query(None), end_xy: str = Query(None)):
    """출발지 → 버스 → 목적지 안내. start 가 없으면 '그 번호 버스에서 어디서 내리면 되는지'만 안내"""
    _new_kcache()
    _req_state.rules = {}          # [2026-11-02] 앞 요청이 같은 스레드에 남긴 장소 규칙을 쓰지 않게
    route_no = route_no.replace("번", "").strip() if route_no else route_no
    try:
        t0 = datetime.now()
        if not bus.BUS.get("ready"):
            st = bus.status()
            return {"success": False, "bus_unavailable": True,
                    "error": ("버스 노선 자료를 아직 불러오는 중이에요. 1~2분 뒤 다시 시도해 주세요." if st.get("loading")
                              else st.get("error") or "버스 안내 기능이 꺼져 있어요.")}
        exy, sxy = (_parse_xy(end_xy) if end_xy else None), (_parse_xy(start_xy) if start_xy else None)
        calls = [lambda: ({"name": end, "lat": exy[0], "lng": exy[1]} if exy else search_kakao_place(end))]
        if start: calls.append(lambda: ({"name": start, "lat": sxy[0], "lng": sxy[1]} if sxy else search_kakao_place(start)))
        found = _parallel(calls)
        e_info, s_info = found[0], (found[1] if start else None)
        if not e_info:
            return {"success": False, "error": f"목적지 '{_short(end)}'의 위치를 찾지 못했어요."}
        if start and not s_info:
            return {"success": False, "error": f"출발지 '{_short(start)}'의 위치를 찾지 못했어요."}
        # [2026-11-02] 제주 밖으로 찾아진 곳(예: 서울역)은 버스 안내를 하지 않음
        for nm_, info_ in (("목적지", e_info), ("출발지", s_info)):
            if info_ and (info_.get("out_of_jeju") or not is_in_jeju(info_["lat"], info_["lng"])):
                return {"success": False, "error": f"{nm_} '{info_.get('name')}'은(는) 제주 밖이라 버스 안내를 할 수 없어요. 제주 안의 장소를 알려 주세요."}
        if route_no and route_no in bus.DISCONTINUED:
            return {"success": False, "error": f"{route_no}번은 지금 운행을 멈춘 노선이에요 (시티투어 운행 중단). 다른 버스로 안내할게요 — 버스 번호 없이 다시 물어봐 주세요."}
        if route_no and route_no.replace("번", "").strip() not in {n.replace("번", "") for n in bus.route_numbers()}:
            return {"success": False, "error": f"제주 버스 노선에서 '{route_no}'번을 찾지 못했어요. 번호를 다시 확인해 주세요."}

        # [2026-11-26] 섬(우도·가파도·마라도·추자도)은 배를 타야 함 → 버스를 못 찾았다고만 하지 않고 배 타는 곳을 알려 줌
        if s_info:
            (isl_s, _), (isl_e, port_e) = _island_of(s_info["lat"], s_info["lng"]), _island_of(e_info["lat"], e_info["lng"])
            if isl_s != isl_e:
                isl, port = (isl_e, port_e) if isl_e else (isl_s, _island_of(s_info["lat"], s_info["lng"])[1])
                return {"success": False, "need_ferry": True, "island": isl, "port": port,
                        "error": (f"{isl}는 섬이라 버스만으로는 갈 수 없어요. {port}에서 배를 타야 해요. "
                                  f"{'먼저 배 타는 곳까지 버스 안내를 받아 보세요' if isl_e else '배에서 내린 항구부터 버스 안내를 받아 보세요'} "
                                  "(배 시간과 운항 여부는 날씨에 따라 바뀌니 선사에 확인해 주세요).")}
            # [2026-11-26] 출발지와 목적지가 거의 같은 곳이면 버스를 찾지 않음
            #  (예전엔 같은 곳을 넣어도 '1분 탑승' 버스를 추천했고, 갈아타는 방법까지 계산하느라 24초가 걸렸음)
            direct0 = haversine_distance(s_info["lat"], s_info["lng"], e_info["lat"], e_info["lng"])
            if direct0 < BUS_TOO_CLOSE_M:
                return {"success": False, "walk_better": True, "direct_m": int(direct0), "start_xy": _xy(s_info), "end_xy": _xy(e_info),
                        "error": ("출발지와 목적지가 같은 곳이에요. 목적지를 다시 알려 주세요." if direct0 < 30 else
                                  f"출발지와 목적지가 직선으로 {int(direct0)}m밖에 안 떨어져 있어요. 걸어서 약 {max(1, int(round(direct0 * 1.3 / 67.0)))}분이면 가니까 "
                                  "버스보다 걷는 게 빨라요. 걷는 길 안내를 받아 보세요.")}

        # ① 출발지 없이 '○○번 타고 가요' → 내릴 정류장만
        if not s_info:
            near = bus.stops_of_route_near(route_no, e_info["lat"], e_info["lng"]) if route_no else []
            if not near:
                return {"success": False, "need_start": True,
                        "error": "어느 버스를 타는지(번호)나 출발지를 알려 주세요."}
            top = near[0]
            stop = {"name": f"{top['name']} 정류장", "lat": top["lat"], "lng": top["lng"]}
            walk = _walk_leg(request, stop, {"name": e_info["name"], "lat": e_info["lat"], "lng": e_info["lng"]}, purpose)
            return {"success": True, "mode": "alight_only", "route_no": route_no, "end": e_info["name"],
                    "alight_stop": {"name": top["name"], "no": top.get("no"), "dist_m": top["dist_m"], "landmark": bus.stop_landmark(top["id"]),
                                    "directions": top.get("directions", [])},
                    "other_stops": [{"name": s["name"], "dist_m": s["dist_m"]} for s in near[1:]],
                    "walk_from_stop": walk, "live": _bus_live(top["route"]["id"]), "stats": bus.route_stats(route_no),
                    "processing_time_sec": round((datetime.now() - t0).total_seconds(), 2)}

        # ② 출발지 → 버스 → 목적지
        def _plan(si, ei):
            o = bus.plan(si["lat"], si["lng"], ei["lat"], ei["lng"], route_no=route_no)
            # [2026-10-30] 한 번에 가는 버스가 없으면 한 번 갈아타는 길 (번호를 정해 준 경우는 그 버스만)
            # [2026-11-26] 바로 가는 버스가 금방 가면 갈아타는 방법은 계산하지 않음 (어차피 20분 넘게 빠를 때만 보여 주는데, 이 계산이 가장 오래 걸렸음)
            need = (not route_no) and (not o or o[0].get("off_hours") or o[0]["cost"] >= BUS_XFER_CHECK_MIN)
            return o, (bus.plan_transfer(si["lat"], si["lng"], ei["lat"], ei["lng"]) if need else [])
        opts, xfers = _plan(s_info, e_info)
        place_note = None
        if not opts and not xfers:
            # [2026-11-26] 찾은 장소 근처에 정류장이 없으면, 같은 이름으로 찾은 다른 후보로 다시 찾아봄
            #  (예: '성판악'의 첫 검색 결과가 산속 등산로 한가운데라 버스를 못 찾았음 → 정류장 옆 '성판악 주차장'으로)
            for which, typed, fixed in (("end", end, exy), ("start", start, sxy)):
                if fixed or not typed or is_here_word(typed): continue
                cur = e_info if which == "end" else s_info
                alts = [bus.stop_by_name(typed)] + list(search_place_candidates(typed, limit=5) or [])
                for c in alts:
                    if not c or not is_in_jeju(c["lat"], c["lng"]): continue
                    d_alt = haversine_distance(cur["lat"], cur["lng"], c["lat"], c["lng"])
                    if d_alt < 150 or d_alt > BUS_ALT_PLACE_M: continue
                    cand = {"name": c["name"], "lat": c["lat"], "lng": c["lng"]}
                    o2, x2 = _plan(s_info if which == "end" else cand, cand if which == "end" else e_info)
                    if o2 or x2:
                        place_note = (f"'{typed}'(으)로 처음 찾은 곳({cur['name']}) 근처에는 버스 정류장이 없어서, "
                                      f"같은 이름으로 찾은 '{c['name']}' 기준으로 안내했어요.")
                        opts, xfers = o2, x2
                        if which == "end": e_info = cand
                        else: s_info = cand
                        break
                if place_note: break
        # [2026-11-02] 바로 가는 버스가 지금 운행 시간이 아니고(안내책자 첫차·막차 기준) 갈아타는 길은 다니면 그쪽을 먼저
        if xfers and (not opts or (opts[0].get("off_hours") and xfers[0]["rank"] < opts[0]["rank"])):
            _xr = _bus_transfer_result(request, s_info, e_info, xfers, purpose, t0)
            if place_note: _xr["place_note"] = place_note; _xr["note"] = f"{place_note} {_xr.get('note') or ''}".strip()
            return _xr
        faster_xfer = [x for x in xfers if opts and x["rank"] + 20 < opts[0]["rank"]][:2]   # 갈아타면 20분 넘게 빠를 때만 같이 알려 줌
        # [2026-12-23] 버스가 오래 걸리면(드물게 다니는 버스 등) 네이버 지도처럼 다른 방법도 같이 보여 줌
        #  왜: 헤리스가든 → 제주대에서 하루 11회 다니는 473번 하나만 안내해서 '기다리는 시간 약 44분 포함 61분'만 나왔음.
        #  → 갈아타는 방법은 조금이라도 빠르면 보여 주고, 조금 더 걸어서 타는 다른 버스와 택시·걷기 어림값도 함께
        slow = bool(opts) and not route_no and opts[0]["cost"] >= BUS_SLOW_MIN
        alt_ways = []
        if slow:
            seen_no = {o["route"]["no"] for o in opts}
            try:
                wide = bus.plan(s_info["lat"], s_info["lng"], e_info["lat"], e_info["lng"], radii=(BUS_WIDE_STOP_M,), max_options=6)
            except Exception:
                wide = []
            for o in wide:
                if o["route"]["no"] not in seen_no and o["cost"] + 5 < opts[0]["cost"] and len(opts) < 6:
                    opts.append(o); seen_no.add(o["route"]["no"])
            # 더 걸어서 타는 버스가 훨씬 빠르면 그 버스를 먼저 안내하고, 30분 넘게 더 걸리는 버스는 빼서 목록을 짧게
            opts.sort(key=lambda o: o["rank"])
            opts = [opts[0]] + [o for o in opts[1:] if o["cost"] <= opts[0]["cost"] + 30][:3]
            slow = opts[0]["cost"] >= BUS_SLOW_MIN
            faster_xfer = ([x for x in xfers if x["rank"] < opts[0]["rank"]] if slow
                           else [x for x in xfers if x["rank"] + 20 < opts[0]["rank"]])[:2]
        if slow:
            try:
                import trip_zh
                road_m = haversine_distance(s_info["lat"], s_info["lng"], e_info["lat"], e_info["lng"]) * 1.3
                lo, hi, night = trip_zh.taxi_fare(road_m, datetime.now(timezone(timedelta(hours=9))).hour)
                alt_ways.append({"kind": "taxi", "min": max(3, int(round(road_m / 1000.0 / (25.0 if road_m < 5000 else 35.0) * 60))), "km": round(road_m / 1000.0, 1),
                                 "fare_lo": lo, "fare_hi": hi, "night": night})
            except Exception as e_:
                print(f"⚠️ [버스] 택시 어림 실패: {e_}")
        if not opts:
            msg = (f"{route_no}번 버스로 갈아타지 않고 가는 방법을 찾지 못했어요." if route_no else
                   "출발지와 목적지 근처(약 900m 안)를 함께 지나는 버스를 찾지 못했어요. 갈아타야 하는 거리일 수 있어요.")
            return {"success": False, "no_direct_bus": True, "error": msg}
        best = opts[0]
        legs = _parallel([
            lambda: _walk_leg(request, {"name": s_info["name"], "lat": s_info["lat"], "lng": s_info["lng"]},
                              {"name": f"{best['board']['name']} 정류장", "lat": best["board"]["lat"], "lng": best["board"]["lng"]}, purpose),
            lambda: _walk_leg(request, {"name": f"{best['alight']['name']} 정류장", "lat": best["alight"]["lat"], "lng": best["alight"]["lng"]},
                              {"name": e_info["name"], "lat": e_info["lat"], "lng": e_info["lng"]}, purpose),
            lambda: _bus_live(best["route"]["id"]),
            lambda: _places_near_end(purpose, best["alight"], e_info),
            lambda: bus.arrivals(best["board"].get("id")),
            lambda: _bus_ride_path(best)])
        best_brief = _bus_option_brief(best)
        best_brief["ride"] = legs[5]           # [2026-11-19] 버스가 가는 길(지도에 그릴 선)과 지나는 정류장
        # [2026-11-26] 걸어가는 것과 비교: 걷는 게 더 빠르거나 비슷하면 그렇다고 알려 줌 (예전엔 걸어서 7분 거리에도 '1분 탑승' 버스만 안내)
        _direct = haversine_distance(s_info["lat"], s_info["lng"], e_info["lat"], e_info["lng"])
        _walk_min = max(1, int(round(_direct * 1.3 / 67.0)))
        _walk_faster = _direct <= WALK_MAX_M and _walk_min <= int(round(best["cost"]))
        _note = "버스 타는 시간은 버스 종류별 평균 속도로 어림한 값이고, 기다리는 시간은 배차 간격의 절반으로 잡았어요 (실제 도착 시간은 정류장 안내판이나 버스 정보 앱으로 확인)."
        if _walk_faster:
            _note = (f"걸어가면 약 {_walk_min}분(어림)이라, 기다리는 시간까지 약 {int(round(best['cost']))}분 걸리는 버스보다 걷는 게 빠를 수 있어요. " + _note)
        if slow and _direct <= WALK_MAX_M:
            alt_ways.append({"kind": "walk", "min": _walk_min, "km": round(_direct * 1.3 / 1000.0, 1)})
        if place_note: _note = f"{place_note} {_note}"
        return {"success": True, "mode": "bus", "start": s_info["name"], "end": e_info["name"],
                "walk_est_min": _walk_min, "walk_faster": _walk_faster, "place_note": place_note,
                "start_xy": _xy(s_info), "end_xy": _xy(e_info),
                # 버스 번호를 정해 준 경우는 웹 지도가 다른 버스를 고를 수 있어 전체 지도 링크를 주지 않음
                "map_url": (None if route_no else _bus_map_url(request, s_info["name"], e_info["name"])),
                # [2026-10-30] 출발지~목적지 직선거리: 가까우면 화면에서 '걸어가는 게 빠를 수 있어요' 안내
                "direct_m": int(_direct),
                "places_near_end": legs[3],
                "purpose": purpose or "빠른 길", "purpose_chosen": bool(purpose), "best": best_brief, "live": legs[2],
                "walk_to_stop": legs[0], "walk_from_stop": legs[1],
                "arrivals": legs[4],       # [2026-10-30] 탈 정류장에 지금 오는 버스 (TAGO 실시간)
                "transfer_options": [_bus_transfer_brief(x) for x in faster_xfer],
                "other_options": [_bus_option_brief(o) for o in opts[1:]],
                "slow": slow, "alt_ways": alt_ways,     # [2026-12-23] 오래 걸릴 때 택시·걷기 어림값
                "note": _note,
                "processing_time_sec": round((datetime.now() - t0).total_seconds(), 2)}
    finally:
        _new_kcache()


@app.get("/api/bus/arrivals")
def bus_arrivals(node_id: str = Query(...)):
    """[2026-10-30] 정류장 실시간 도착 정보 (화면의 '새로고침' 버튼용)"""
    if not re.match(r"^[A-Za-z0-9_]{4,30}$", node_id or ""):
        return {"ok": False, "reason": "정류장 ID 형식 오류"}
    return bus.arrivals(node_id)


@app.get("/api/bus/status")
def bus_status():
    return bus.status()


# ---------------------------------------------------------------------------
# [수정 2026-10-15 #42] 애매한 목적지 대응 — "제주대에서 주변 바다", "애월 쪽 맛집", "숙소 근처 먹을 데"
#  - 바다·관광지: 가까운 순 후보
#  - 음식점·카페: 가게 하나가 아니라 '음식점이 몰려 있는 거리'를 찾아 줌 (별점 없이, 모여 있는 정도로 판단)
#  - 후보마다 걸어갈지 버스를 탈지(가능하면 버스 번호까지) 같이 알려 줌
#  - 카카오 검색 결과는 이 요청 안에서만 쓰고 저장하지 않음
# ---------------------------------------------------------------------------
SUGGEST_WALK_M = 2500          # 이보다 가까우면 '걸어서', 멀면 버스 안내
WANT_WORDS = {
    # [추가 2026-10-21] 제주관광빅데이터플랫폼 자료로 고르는 후보 (먼저 검사해야 '밤바다'가 '바다'로 빠지지 않음)
    "밤산책": ("밤 산책", "밤산책", "밤바다", "야경", "야간", "야시장", "밤에 걷", "밤에 산책", "밤 나들이", "밤마실", "저녁 산책"),
    "무장애": ("무장애", "휠체어", "유모차", "어르신", "노약자", "관광약자", "장애인", "부모님", "배리어프리", "걷기 편한", "편하게 갈"),
    "바다":("바다", "해변", "해수욕장", "바닷가", "해안", "포구", "물놀이"),
    "음식점": ("맛집", "음식점", "식당", "밥", "먹을", "먹자", "저녁", "점심", "아침", "밥집", "횟집", "고기"),
    "카페": ("카페", "커피", "디저트", "빵"),
    "관광지": ("관광지", "볼거리", "구경", "가볼", "놀러", "명소", "오름", "공원"),
}
MEAL_TIME_WORDS = ("저녁", "점심", "아침")   # 밥 먹는 때이기도 하지만 산책 시간을 말할 때도 씀
SEA_WORDS = ("해수욕장", "해변", "포구", "해안", "등대", "바다", "항구")

# [추가 2026-11-19] 출발지 근처 '바닷가·야경·밤 산책' 명소 좌표를 내장.
#   왜: 보고서(제주관광공사 야간관광 도착 순위)는 '섬 전체에서 유명한 해변'이라, 시내(시청·공항)에서
#   "밤바다"·"바다"를 부르면 바로 앞 탑동·용두암·용연을 빼놓고 함덕·이호테우(버스 50~60분)만 나왔음.
#   카카오 '해수욕장/해변' 키워드 검색도 탑동광장·용두암(분류가 '관광명소')을 걸러내서 같은 문제가 있었음.
#   → 가까운 해안 명소를 거리순으로 함께 보여 주기 위한 기준 좌표. (name, lat, lng, 행정동/리, 야경_좋음, 바다_앞)
COAST_SPOTS = [
    ("탑동광장",            33.51804, 126.52653, "건입동", True,  True),
    ("용두암",              33.51576, 126.51163, "용담2동", True,  True),
    ("용연구름다리",         33.51486, 126.51445, "용담2동", True,  True),
    ("사라봉공원",           33.51774, 126.54491, "건입동", True,  False),
    ("별도봉 산책로",         33.51877, 126.54841, "화북동", True,  False),
    ("도두봉",              33.50810, 126.46859, "도두동", True,  False),
    ("이호테우해변",          33.49793, 126.45316, "이호동", False, True),
    ("삼양검은모래해변",       33.52601, 126.58639, "삼양동", False, True),
    ("함덕해수욕장",          33.54272, 126.66924, "조천읍", False, True),
    ("김녕해안",             33.55787, 126.74886, "구좌읍", False, True),
    ("월정리해변",           33.55597, 126.79617, "구좌읍", False, True),
    ("애월 한담해안산책로",     33.45913, 126.31038, "애월읍", False, True),
    ("곽지해수욕장",          33.45064, 126.30468, "애월읍", False, True),
    ("협재해수욕장",          33.39429, 126.23988, "한림읍", False, True),
    ("새연교",              33.23827, 126.55917, "서귀동", True,  True),
    ("외돌개",              33.23911, 126.54483, "서홍동", False, True),
    ("중문색달해수욕장",       33.24520, 126.41119, "색달동", False, True),
]


def _coast_near(c_lat, c_lng, R):
    """내장한 해안 명소 중 반경 R 안을 가까운 순으로. (d, name, lat, lng, region, 야경, 바다앞)"""
    out = []
    for nm, la, ln, region, view, sea in COAST_SPOTS:
        d = haversine_distance(c_lat, c_lng, la, ln)
        if d <= R:
            out.append((d, nm, la, ln, region, view, sea))
    out.sort(key=lambda x: x[0])
    return out


# [추가 2026-11-19] '관광지' 요청 때 쓸 제주 주요 관광지 좌표.
#   왜: 카카오 키워드('공원','오름')가 '오름유통(정육점)'·동네 어린이공원을 관광지로 올려서,
#   시청에서 '관광지'를 부르면 진짜 명소(삼성혈·박물관·목관아)가 하나도 안 나왔음.
ATTRACTION_SPOTS = [
    ("삼성혈",             33.50415, 126.52899, "이도1동"),
    ("제주민속자연사박물관",  33.50651, 126.53162, "일도2동"),
    ("국립제주박물관",       33.51342, 126.54872, "건입동"),
    ("제주목관아",          33.51362, 126.52203, "삼도2동"),
    ("관덕정",             33.51335, 126.52153, "삼도2동"),
    ("동문재래시장",         33.51278, 126.52830, "일도1동"),
    ("사라봉공원",          33.51774, 126.54491, "건입동"),
    ("탑동광장",            33.51804, 126.52653, "건입동"),
    ("용두암",             33.51576, 126.51163, "용담2동"),
    ("도두봉",             33.50810, 126.46859, "도두동"),
    ("천지연폭포",          33.24694, 126.55442, "서홍동"),
    ("정방폭포",           33.24486, 126.57158, "동홍동"),
    ("이중섭거리",          33.24490, 126.56446, "서귀동"),
    ("새연교",             33.23827, 126.55917, "서귀동"),
    ("외돌개",             33.23911, 126.54483, "서홍동"),
]


# [추가 2026-11-19] '공원' 요청 때 쓸 제주 주요 공원 좌표.
#   왜: 카카오 '공원' 검색이 가까운 순 45곳이라, 시청 주변은 '32호어린이공원' 같은 번호 붙은 놀이터로 다 채워졌음.
PARK_SPOTS = [
    ("신산공원",        33.50593, 126.53298, "일도2동"),
    ("사라봉공원",       33.51774, 126.54491, "건입동"),
    ("삼무공원",        33.49182, 126.49173, "연동"),
    ("한라수목원",       33.46993, 126.49324, "연동"),
    ("탑동광장",        33.51804, 126.52653, "건입동"),
    ("걸매생태공원",      33.24999, 126.55515, "서홍동"),
    ("칠십리시공원",      33.24709, 126.55326, "천지동"),
]


def _attr_near(c_lat, c_lng, R, spots=None):
    """내장한 주요 관광지(또는 spots) 중 반경 R 안을 가까운 순으로. (d, name, lat, lng, region)"""
    out = []
    for nm, la, ln, region in (spots or ATTRACTION_SPOTS):
        d = haversine_distance(c_lat, c_lng, la, ln)
        if d <= R:
            out.append((d, nm, la, ln, region))
    out.sort(key=lambda x: x[0])
    return out


def _resolve_area(q):
    """'애월', '함덕' 같은 동네 이름 → 그 동네 가운데 (가게 이름이 아니라 읍·면·동 주소로 먼저 찾음)"""
    q = q.replace("제주도", "").strip()
    tries = [q] if re.search(r"(읍|면|동|리)$", q) else [q + "읍", q + "면", q + "동", q + "리"]
    for t in tries:
        hit = _kakao_address_lookup(t)
        if hit:
            hit["name"] = t
            return hit
    return search_kakao_place(q if "제주" in q else f"제주 {q}")


# [추가 2026-11-19] '용담'처럼 번호·접미사 없이 동네 이름만 쳤을 때, 가게('스테이용담')가 아니라
#   그 행정동 중심을 쓰도록. 아는 제주시 동 이름일 때만 작동해서 '함덕'(해수욕장) 같은 건 안 건드림.
#   (주소 검색만 써서 search_kakao_place 와 서로 부르는 무한 반복을 피함)
DONG_STEMS = ("용담", "노형", "연동", "아라", "오라", "외도", "도남", "이도", "일도", "삼도", "건입", "봉개", "화북")

# [추가 2026-11-19] '애월'처럼 읍·면 이름만 쳤을 때는 읍내 중심(읍·면사무소)으로.
#   ('애월'이 올레길 16코스 시작점(안쪽 수산리)으로 잡혀서, 공항→애월 버스가 엉뚱한 동네로 안내됐음)
EUP_MYEON_CENTER = {"애월": "애월읍사무소", "한림": "한림읍사무소", "구좌": "구좌읍사무소", "조천": "조천읍사무소",
                    "한경": "한경면사무소", "표선": "표선면사무소", "남원": "남원읍사무소", "안덕": "안덕면사무소", "대정": "대정읍사무소"}

def _dong_center(query):
    q = re.sub(r"\s+", "", str(query or ""))
    if q in EUP_MYEON_CENTER:
        try:
            hit, _outside = _kakao_keyword_lookup(EUP_MYEON_CENTER[q])
        except Exception:
            hit = None
        return hit if (hit and is_in_jeju(hit["lat"], hit["lng"])) else None
    # [2026-11-26] '노형동'처럼 '동'을 붙여 적어도 같은 동네로 (예전엔 '노형'만 됐고 '노형동'은 가게 검색으로 넘어가 '신비의도로'가 잡혔음).
    #  '연동'은 이름 자체가 '동'으로 끝나서 '연동동'이라고 나오던 것도 고침
    stem = q if q in DONG_STEMS else (q[:-1] if q.endswith("동") and q[:-1] in DONG_STEMS else None)
    if not stem:
        return None
    label = stem if stem.endswith("동") else stem + "동"
    for t in ((label,) if stem.endswith("동") else (label, stem + "1동", stem + "2동")):
        hit = _kakao_address_lookup(t)
        if hit and is_in_jeju(hit["lat"], hit["lng"]):
            hit = dict(hit)
            hit["name"] = label
            return hit
    return None


# [추가 2026-11-30] 숙소 찾기 ("함덕 쪽 숙소 추천해 줘")
#  왜: 숙소는 종류가 따로 없어서 '기타'로 떨어졌는데, '기타'는 관광지를 찾을 때 섞여 나오는 가게를 빼려고
#      분류가 숙박·음식점·카페인 곳을 전부 버림 → '숙소'는 한 곳도 안 나오고, '호텔'은 이름에만 호텔이 든
#      전기차 충전소·사우나가 나왔음 (AI 채팅에서 실제로 겪음)
#  이제: 숙소를 찾는 말이면 카카오 분류 '숙박'(AD5)만, 가까운 순으로. 가격·후기·빈방은 없다고 그대로 알림
LODGING_WORDS = ("숙소", "숙박", "호텔", "펜션", "게스트하우스", "게하", "리조트", "콘도", "모텔", "민박", "호스텔", "풀빌라",
                 "묵을", "잘 곳", "잘곳", "잘 데", "머물", "hotel", "hostel", "guesthouse", "guest house", "accommodation",
                 "lodging", "resort", "motel", "place to stay", "where to stay")
# '숙소 근처 먹을 데', '호텔에서 가까운 바다'처럼 숙소 뒤에 이런 말이 오면 숙소는 '찾는 것'이 아니라 '기준점'
_LODGING_REF = re.compile(r"(근처|주변|부근|인근|앞|옆|에서|부터|출발|까지|가는|돌아|near|from|around)")
LODGING_GROUPS = (("호텔", ("호텔", "hotel")), ("리조트", ("리조트", "콘도", "resort")), ("펜션", ("펜션", "풀빌라", "pension")),
                  ("게스트하우스", ("게스트하우스", "게하", "호스텔", "guesthouse", "guest house", "hostel")),
                  ("모텔", ("모텔", "여관", "motel")), ("민박", ("민박",)))

def _wants_lodging(want):
    w = str(want or "").lower()
    pos = max((w.rfind(x) + len(x) for x in LODGING_WORDS if x in w), default=-1)
    return pos >= 0 and not _LODGING_REF.search(w[pos:])

def _lodging_group(p):
    cat = (p.get("full_category") or "")
    return next((g for g, ws in LODGING_GROUPS if any(x in cat for x in ws)), "숙소")

def _kakao_lodging(lat, lng, radius_m):
    """[2026-11-30] 가운데와 동서남북 다섯 곳에서 찾아 합침. 카카오는 한 번에 45곳까지만 줘서, 함덕처럼 숙소가 많은 동네는
    가운데에서 가까운 민박·펜션 45곳만 나오고 바닷가 큰 호텔이 빠졌음 (실제 사이트에서 '함덕 호텔'이 2곳뿐이었음)"""
    pts = [(lat, lng)] + [_offset_point(lat, lng, b, radius_m * 0.55) for b in (0, 90, 180, 270)]
    got = _parallel([(lambda p=p: _kakao_lodging_one(p[0], p[1], radius_m * (1.0 if i == 0 else 0.6))) for i, p in enumerate(pts)],
                    fail=([], False))
    seen, out = set(), []
    for rows, _ok in got:
        for p in rows:
            key = (p.get("name"), round(p["lat"], 5), round(p["lng"], 5))
            if key in seen or haversine_distance(lat, lng, p["lat"], p["lng"]) > radius_m: continue
            seen.add(key)
            out.append(p)
    return out, any(ok for _rows, ok in got)

def _kakao_lodging_one(lat, lng, radius_m):
    """카카오 분류 '숙박'(AD5)을 가까운 순으로 최대 45곳. (목록, 검색이 됐는지). 결과는 저장하지 않고 이 요청에서만 씀"""
    url, out = "https://dapi.kakao.com/v2/local/search/category.json", []
    for page in (1, 2, 3):
        try:
            res = _HTTP.get(url, headers={"Authorization": f"KakaoAK {KAKAO_API_KEY}"},
                            params={"category_group_code": "AD5", "x": str(lng), "y": str(lat), "radius": int(min(20000, radius_m)),
                                    "size": 15, "page": page, "sort": "distance"}, timeout=3)
            if res.status_code != 200:
                if page == 1: return [], False
                break
            data = res.json()
        except Exception:
            if page == 1: return [], False
            break
        for d in data.get("documents", []):
            cat_full = d.get("category_name", "")
            if _closed_name(d.get("place_name")) or "숙박" not in cat_full: continue
            out.append({"name": d.get("place_name"), "full_category": cat_full, "url": _place_link(d),
                        "address": d.get("road_address_name") or d.get("address_name"), "lat": float(d["y"]), "lng": float(d["x"])})
        if data.get("meta", {}).get("is_end", True): break
    return out, True

def _lodging_candidates(want, c_lat, c_lng, radius_m, k, ref_name):
    """숙소 후보와 안내 말. 종류를 콕 집으면(펜션·게스트하우스 등) 그 종류만, 아니면 종류별로 가까운 곳을 섞어서"""
    rows, ok = _kakao_lodging(c_lat, c_lng, radius_m)
    if not ok:
        return [], "숙소 검색이 잠시 안 돼요. 조금 뒤 다시 해 주세요."
    wl = str(want or "").lower()
    asked = [g for g, ws in LODGING_GROUPS if any(x in wl for x in ws)]
    uniq = []
    for p in rows:
        p["_g"], p["_d"] = _lodging_group(p), haversine_distance(c_lat, c_lng, p["lat"], p["lng"])
        nm = re.sub(r"\s+", "", str(p.get("name") or ""))
        if any(nm == q["_n"] or haversine_distance(p["lat"], p["lng"], q["lat"], q["lng"]) < 15 for q in uniq): continue
        p["_n"] = nm
        uniq.append(p)
    uniq.sort(key=lambda p: p["_d"])
    n = max(1, min(int(k or 4), 8))
    if "호텔" in asked and "리조트" not in asked: asked = asked + ["리조트"]      # 소노벨 같은 큰 리조트는 분류가 '콘도,리조트'
    only = [p for p in uniq if p["_g"] in asked] if asked else []
    if only:
        picked = only[:n]
    else:           # 종류별로 가장 가까운 곳부터 한 곳씩 돌아가며 (호텔만 4곳, 펜션만 4곳이 되지 않게)
        buckets = {}
        for p in uniq: buckets.setdefault(p["_g"], []).append(p)
        picked = []
        while len(picked) < n and any(buckets.values()):
            for g in sorted(buckets, key=lambda g: buckets[g][0]["_d"] if buckets[g] else 9e9):
                if buckets[g] and len(picked) < n: picked.append(buckets[g].pop(0))
        picked.sort(key=lambda p: p["_d"])
    if not picked:
        return [], f"{ref_name} 반경 {radius_m / 1000:.1f}km 안에서 숙소를 찾지 못했어요. 동네 이름을 바꾸거나 범위를 넓혀 보세요."
    cands = [{"name": p["name"], "type": p["_g"], "address": p.get("address"), "lat": p["lat"], "lng": p["lng"], "url": p.get("url"),
              "why": f"{ref_name}에서 직선 약 {int(round(p['_d'], -1)):,}m"} for p in picked]
    note = ("카카오맵에 '숙박'으로 등록된 곳을 " + ("가까운 순서로" if only else "종류별로 가까운 곳부터 섞어서") + f" 골랐어요 (찾은 숙소 {len(uniq)}곳 중 {len(cands)}곳). "
            "가격·후기·빈방은 여기서 알 수 없어요. 예약 사이트에서 확인해 주세요. "
            "숙소를 정하면 그 숙소에서 해변·식당까지 밝은 길, 밤 산책 코스, 근처 음식점 거리를 찾아 드릴 수 있어요.")
    if asked and not only:
        note = f"이 근처에는 '{asked[0]}'(으)로 등록된 곳이 없어서 다른 종류의 숙소를 보여 드려요. " + note
    return cands, note


# [추가 2026-11-30] '기타'로 떨어지는 말들(편의점·약국·술집·해장국·시장 …)을 제대로 고르기
#  실제 사이트에 65가지 말을 넣어 보니: 약국·병원·술집·해장국은 0곳, 편의점은 슈퍼만, 흑돼지는 정육점만,
#  '회'는 ○○협회, '시장'은 '도남시장점'이라는 휴대폰 가게가 나왔음. 까닭은 두 가지:
#   ① 찾는 종류 자체를 잡음으로 보고 버림(숙소와 같은 문제)  ② 분류는 다른데 이름에 그 글자만 든 곳을 그대로 보여 줌
#  이제: 카카오 분류에 그 말이 든 곳이 있으면 그것만 → 없으면, 한 분류가 절반을 넘을 때 그 분류를 찾는 것으로 봄
#        → 그것도 아니면 예전처럼 잡음을 빼고, '이름에만 든 곳'이라고 알림
OTHER_NOISE = ("음식점", "카페", "편의점", "주차장", "부동산", "숙박", "학원", "병원", "약국")
OTHER_ALIASES = {"마트": ("마트", "슈퍼마켓"), "슈퍼": ("슈퍼마켓", "마트"), "서점": ("서점", "도서"), "책방": ("서점", "도서"),
                 "렌터카": ("렌터카", "렌트카"), "렌트카": ("렌터카", "렌트카"), "목욕탕": ("목욕탕", "사우나"), "빨래방": ("빨래방", "세탁"),
                 "옷가게": ("의류",), "꽃집": ("꽃집",), "피시방": ("PC방",), "pc방": ("PC방",), "술집": ("술집", "주점", "호프")}
OTHER_DROP = {"은행": ("ATM",), "충전소": ()}      # 은행을 찾는데 ATM 이 줄줄이 나오지 않게
_OTHER_FILLER = re.compile(r"(근처|주변|부근|추천|해\s?줘|알려\s?줘|찾아\s?줘|갈\s?만한|갈만한|괜찮은|좋은|유명한|가까운|있는|어디|있어\??)")

def _other_word(want):
    w = re.sub(r"\s+", " ", _OTHER_FILLER.sub(" ", str(want or ""))).strip()
    w = re.sub(r"\s*(곳|데|집)$", "", w).strip() if len(w) > 3 else w
    if re.search(r"(^|\s)술(\s|$)|술\s?한\s?잔|술\s?마실|술\s?먹", str(want or "")): return "술집"
    return w

def _cat_segments(p):
    return [x.strip() for x in re.split(r"[>›,]", str(p.get("full_category") or p.get("kind") or p.get("category") or "")) if x.strip()]

def _pick_other(want, rows):
    """찾는 말에 맞는 곳만 고름. (고른 목록, 방식) — 방식: 'cat' 분류가 맞음 / 'majority' 한 분류가 대부분 / 'name' 이름에만 있음"""
    w = _other_word(want)
    if not w or not rows: return [], "name"
    al = OTHER_ALIASES.get(w.lower(), (w,))
    drop = OTHER_DROP.get(w, ())
    def hit(p):
        segs = _cat_segments(p)
        if any(d in s for d in drop for s in segs): return False
        return any(s == a or (len(a) >= 2 and a.lower() in s.lower()) for a in al for s in segs)
    cm = [p for p in rows if hit(p)]
    if cm:
        food = sum(1 for p in cm if _cat_segments(p)[:1] == ["음식점"]) * 2 >= len(cm)
        if food:      # 음식이면 '만성복해장국(분류: 복어)'처럼 이름에 그 말이 든 음식점도 함께
            cm = [p for p in rows if hit(p) or (_cat_segments(p)[:1] == ["음식점"] and w in str(p.get("name") or ""))]
        return cm, "cat"
    def noise(p):
        cat = str(p.get("full_category") or p.get("kind") or "")
        return next((n for n in OTHER_NOISE if n in cat), None)
    cnt = Counter(n for n in map(noise, rows) if n)
    if cnt:
        top, n = cnt.most_common(1)[0]
        if n >= 3 and n * 2 >= len(rows):
            return [p for p in rows if noise(p) == top], "majority"
    return [p for p in rows if not noise(p)], "name"


# [추가 2026-11-30] 음식 종류를 콕 집은 말(해장국·흑돼지·회 …) → 그 음식을 파는 가게를 가까운 순으로 (별점은 쓰지 않음)
_DISH_FILLER = ("맛집", "음식점", "식당", "먹을 곳", "먹을 데", "먹을곳", "먹을데", "먹자골목", "추천", "근처", "주변", "유명한", "좋은",
                "괜찮은", "갈 만한", "갈만한", "가까운", "저녁", "점심", "아침", "식사", "먹을", "먹고", "먹자", "싶어", "싶은", "파는", "하는")

def _dish_word(want):
    w = str(want or "").replace("고깃집", "고기집")
    for g in sorted(_DISH_FILLER, key=len, reverse=True): w = w.replace(g, " ")
    w = re.sub(r"\s*(곳|데)$", "", re.sub(r"\s+", " ", w).strip()).strip()
    if w.endswith("집") and len(w) > 2 and _food_group_of(w[:-1]) and w not in ("횟집", "회집", "고깃집"): w = w[:-1]
    if not w or len(w) > 8 or "물고기" in w: return None
    return w if (w == "회" or _food_group_of(w.replace(" ", ""))) else None

def _dish_shops(dish, c_lat, c_lng, radius_m, k, ref_name):
    rows = _kakao_keyword_wide(dish, c_lat, c_lng, radius_m=int(min(20000, radius_m)), code="FD6")
    rows = [p for p in rows if "음식점" in str(p.get("full_category") or "") and "카페" not in str(p.get("full_category") or "")]
    dk = "회" if dish in ("횟집", "회집") else dish
    def _direct(p):      # 이름이나 분류에 그 음식이 든 집 (차림표에만 있는 집보다 먼저)
        segs = _cat_segments(p)[1:]
        return dk in str(p.get("name") or "") or any(s == dk or (len(s) >= 2 and (s in dk or dk in s)) for s in segs)
    rows.sort(key=lambda p: (0 if _direct(p) else 1, haversine_distance(c_lat, c_lng, p["lat"], p["lng"])))
    picked = []
    for p in rows:
        if any(haversine_distance(p["lat"], p["lng"], q["lat"], q["lng"]) < 60 for q in picked): continue
        picked.append(p)
        if len(picked) >= max(1, min(int(k or 4), 8)): break
    if not picked: return [], None
    cands = [{"name": p["name"], "type": p.get("category") or "음식점", "address": p.get("address"), "lat": p["lat"], "lng": p["lng"], "url": p.get("url"),
              "why": f"{ref_name}에서 직선 약 {int(round(haversine_distance(c_lat, c_lng, p['lat'], p['lng']), -1)):,}m"} for p in picked]
    return cands, (f"'{dish}'(으)로 찾은 음식점 {len(rows)}곳 가운데, 이름이나 분류에 그 음식이 든 집을 먼저, 가까운 순서로 골랐어요. 별점이나 후기로 고른 것이 아니에요. "
                   "맛·평·영업시간은 카카오맵 링크에서 직접 확인해 주세요.")


SUN_WORDS = ("노을", "일몰", "석양", "해넘이", "일출", "해돋이", "해 지는", "해지는", "해 뜨는", "해뜨는")

# [추가 2026-11-30] 넓은 말('실내 데이트', '아이랑 갈 곳', '비 올 때') — 가게 종류가 아니라 분위기·상황을 뜻해서 지도 분류로는 못 찾음
#  예전: '실내' → 실내포장마차, '데이트' → 근처 식당 아무 곳, '아이랑 갈 곳' → 못 찾음
#  이제: ① AI에게 "웹에서 찾아 장소 이름을 골라 오라"고 안내 → ② AI가 '확인: 이름1, 이름2'로 다시 부르면 지도에서 실제로 있는지 확인
#        → ③ 확인된 곳만, 왜 골랐는지(글·링크)와 함께 추천. 우리 서버는 블로그를 직접 검색하지 않음
#        (카카오 답변: 다음 검색 결과를 외부 AI로 보내는 것은 제한 — devtalk 151770, 2026-09-21)
BROAD_WORDS = ("데이트", "실내", "아이랑", "아이와", "아이들", "아기랑", "애기랑", "애들", "비 올", "비올", "비 오는", "비오는", "비 와", "비와도",
               "조용", "한적", "힐링", "이색", "핫플", "인생샷", "놀거리", "놀 거리", "커플", "혼자", "친구랑", "친구들", "가족", "분위기", "감성")
_BROAD_STOP = {"갈", "곳", "데", "때", "한", "할", "만한", "좋은", "수", "있는", "볼", "놀", "쉴", "거", "것", "뭐", "어디", "추천", "장소", "코스", "스팟",
               "하기", "하는", "가기", "갈만한", "가볼", "가볼만한", "이랑", "에서", "뭐가", "있어", "있을까", "해줘", "알려줘", "즐길", "거리", "즐길거리",
               "할만한", "같이", "함께", "하기에", "하기좋은", "갈까", "어때", "제주", "제주도"}

def _broad_rest(want):
    """(넓은 말이 들어 있었는지, 넓은 말을 빼고 남는 구체적인 말). 예: '아이랑 갈 키즈카페' → (True, '키즈카페'), '실내 데이트' → (True, '')"""
    w = str(want or "")
    if not any(b in w for b in BROAD_WORDS): return False, w
    for b in sorted(BROAD_WORDS, key=len, reverse=True): w = w.replace(b, " ")
    toks = [t for t in re.split(r"\s+", _OTHER_FILLER.sub(" ", w)) if len(t) >= 2 and t not in _BROAD_STOP]
    return True, " ".join(toks)

def _web_hint(want, s_info, area_q):
    region = area_q or ("서귀포" if s_info["lat"] < 33.37 else "제주시")
    return {"query": f"{region} {str(want).strip()}" if region.startswith("제주") else f"제주 {region} {str(want).strip()}",
            "verify": "확인: 이름1, 이름2, 이름3"}

_VERIFY_RE = re.compile(r"^\s*(확인|검증|verify|确认)\s*[:：]\s*(.+)$", re.I | re.S)

def _verify_places(names, c_lat, c_lng):
    """AI가 웹에서 찾아 온 장소 이름을 지도에서 확인. (확인된 후보, 못 찾은 이름, 보낸 이름 수)
    이름이 통째로 맞는 곳만 받음 — AI가 지어낸 이름이나 문 닫은 곳이 추천으로 나가지 않게"""
    names = [n.strip() for n in re.split(r"[,，、|/\n]", str(names or "")) if n.strip()][:6]
    found = _parallel([(lambda q=n: search_place_candidates(q, limit=5)) for n in names])
    cands, missing = [], []
    for nm, lst in zip(names, found):
        lst = [c for c in (lst or []) if c.get("category") not in ("주소", "버스 정류장")]
        lst.sort(key=lambda c: (-_name_match_score(nm, c.get("name")), haversine_distance(c_lat, c_lng, c["lat"], c["lng"])))
        if not lst or _name_match_score(nm, lst[0].get("name")) < 2:
            missing.append(nm)
            continue
        c = lst[0]
        if any(haversine_distance(c["lat"], c["lng"], q["lat"], q["lng"]) < 30 for q in cands): continue
        cands.append({"name": c["name"], "type": c.get("category") or "장소", "address": c.get("address"), "lat": c["lat"], "lng": c["lng"],
                      "url": c.get("url"), "asked": nm, "why": f"'{nm}'(으)로 찾아 지도에서 확인한 곳이에요"})
    return cands, missing, len(names)

def _want_kind(want):
    w = str(want or "")
    if _wants_lodging(w): return "숙소"
    if "키즈" in w: return "기타"                  # '키즈카페'는 커피 마시는 카페가 아니라 놀이 시설
    # 노을·일출: 자료가 따로 없어서 가까운 바닷가로 (먹을 곳·카페를 함께 말했으면 그쪽이 먼저)
    if any(x in w for x in SUN_WORDS) and not any(x in w for x in WANT_WORDS["카페"]) \
            and not any(x in w for x in WANT_WORDS["음식점"] if x not in MEAL_TIME_WORDS):
        return "바다"
    w = w.replace("물고기", "")                    # '물고기 구경'의 '고기' 때문에 음식점으로 가던 것
    for k, words in WANT_WORDS.items():
        if any(x in w for x in words):
            if k == "음식점" and "산책" in w and not any(x in w for x in words if x not in MEAL_TIME_WORDS):
                continue          # "아침 산책 할 곳"은 밥집이 아님
            # "어르신이랑 밥 먹을 곳", "야시장 근처 카페"처럼 먹을 곳·카페를 찾는 말이면 그쪽이 먼저
            # [수정 2026-10-24] "저녁 산책"·"아침 산책"은 산책이지 밥이 아님 → 저녁·점심·아침 같은 때를 뜻하는 말은 빼고 봄
            if k in ("밤산책", "무장애") and "산책" not in w and "야시장" not in w:
                for k2 in ("음식점", "카페"):
                    if any(x in w for x in WANT_WORDS[k2] if x not in MEAL_TIME_WORDS): return k2
            return k
    return "기타"


def _road_of(addr):
    """도로명 주소에서 길 이름만 (예: '제주시 애월읍 애월해안로 272' → '애월해안로')"""
    toks = str(addr or "").split()
    for i, t in enumerate(toks):
        if re.search(r"(로|길)$", t) and not re.match(r"^\d", t):
            nxt = toks[i + 1] if i + 1 < len(toks) else ""
            return t + (" " + nxt if re.match(r"^\d+[번]?길$", nxt) else "")
    return None


# [수정 2026-10-16] 거리 이름에 쓸 '누구나 아는 기준점'만 고름 (치과·통신사 대리점 같은 가게 이름은 빼기)
LANDMARK_RULES = (   # (카카오 분류 코드, 거리 가중치, 이름에 이 말이 있어야 함)
    ("PO3", 0.8, ("시청", "도청", "청사", "법원", "주민센터", "우체국", "경찰서", "소방서", "도서관", "교육청", "검찰", "세무서",
                  "보건소", "문화예술회관", "체육관", "행정복지센터", "읍사무소", "면사무소")),
    ("SC4", 1.0, ("초등학교", "중학교", "고등학교", "대학교")),
    ("AT4", 1.0, ()),
    ("MT1", 1.1, ("이마트", "롯데마트", "홈플러스", "하나로마트", "메가마트", "탐라도서관")),
)
LANDMARK_SKIP = ("주차장", "화장실", "ATM", "정류장", "출장소", "분소", "민원", "무인", "자동화기기", "충전소", "창고", "후문", "정문", "원외재판부", "지원)")


def _landmarks_near(lat, lng, radius=350):
    """사람들이 아는 기준점(시청·학교·법원·사거리·큰 마트 등)을 가까운 순으로"""
    url_c = "https://dapi.kakao.com/v2/local/search/category.json"
    url_k = "https://dapi.kakao.com/v2/local/search/keyword.json"
    hdr = {"Authorization": f"KakaoAK {KAKAO_API_KEY}"}
    def cat(code, w, must):
        try:
            docs = _HTTP.get(url_c, headers=hdr, params={"category_group_code": code, "x": lng, "y": lat, "radius": radius,
                                                        "sort": "distance", "size": 15}, timeout=3).json().get("documents", [])
        except Exception:
            return []
        return [(int(d.get("distance") or 9999) * w, d.get("place_name")) for d in docs
                if not must or any(m in (d.get("place_name") or "") for m in must)]
    def cross():      # 이름이 아니라 '분류'가 교차로인 것만 (예: '광양사거리')
        try:
            docs = _HTTP.get(url_k, headers=hdr, params={"query": "사거리", "x": lng, "y": lat, "radius": radius,
                                                        "sort": "distance", "size": 10}, timeout=3).json().get("documents", [])
        except Exception:
            return []
        return [(int(d.get("distance") or 9999) * 0.9, d.get("place_name")) for d in docs
                if "교차로" in (d.get("category_name") or "")]
    got = _parallel([(lambda c=c, w=w, m=m: cat(c, w, m)) for c, w, m in LANDMARK_RULES] + [cross])
    out = sorted((x for lst in got for x in lst if x[1] and not any(k in x[1] for k in LANDMARK_SKIP)), key=lambda x: x[0])
    return [nm for _, nm in out]


def _how_to_get(s_lat, s_lng, lat, lng):
    d = haversine_distance(s_lat, s_lng, lat, lng)
    if d <= SUGGEST_WALK_M:
        return {"mode": "walk", "dist_m": int(d), "text": f"걸어서 약 {max(1, int(d * 1.25 / 67))}분"}
    out = {"mode": "bus", "dist_m": int(d), "text": f"직선 {d / 1000:.1f}km — 버스 추천"}
    if bus.BUS.get("ready"):
        opts = bus.plan(s_lat, s_lng, lat, lng, max_options=1)
        if opts:
            o = opts[0]
            out["text"] = f"{o['route']['no']}번 버스로 약 {int(round(o['cost']))}분 (걷기 포함)"
            out["bus_no"] = o["route"]["no"]
        else:
            out["text"] = f"직선 {d / 1000:.1f}km — 한 번에 가는 버스 없음(갈아타야 할 수 있음)"
    return out


SUGGEST_POI_BUDGET_S = float(os.environ.get("SUGGEST_POI_BUDGET_S", "2.0"))   # [추가 2026-10-24] 음식점 거리 찾기 검색 시간 한도

def _food_streets(c_lat, c_lng, radius_m, code="FD6", k=3, only=None, budget=None):
    """반경 안을 촘촘히 훑어서 음식점(카페)이 가장 많이 모인 곳 k군데
    [2026-11-30] only = 가게 하나를 받아 True/False 를 돌려주는 함수. 주면 그 조건에 맞는 가게만 세어 모인 곳을 찾음 (하루 코스의 '한식만')
    budget = 가게 찾기를 기다리는 시간(초). 안 주면 AI 도구용 한도(SUGGEST_POI_BUDGET_S). 늦게 온 조각은 버리므로, 한도가 짧으면 결과가 그때그때 달라질 수 있음"""
    step, r = 420.0, 300
    pts = []
    n = int(radius_m // step)
    for i in range(-n, n + 1):
        for j in range(-n, n + 1):
            if math.hypot(i * step, j * step) <= radius_m + 1:
                pts.append(_offset_point(c_lat, c_lng, 0, i * step)[0:1] + _offset_point(c_lat, c_lng, 90, j * step)[1:2])
    rule = {"type": "category", "code": code}
    pts.sort(key=lambda p: haversine_distance(c_lat, c_lng, p[0], p[1]))     # 가까운 곳부터 (시간이 모자라면 먼 곳을 버림)
    got = _parallel([(lambda p=p: fetch_kakao_poi_worker(p[0], p[1], r, rule)) for p in pts], workers=POI_WORKERS,
                    deadline=(budget or SUGGEST_POI_BUDGET_S), fail=([], False, False))
    places = {}
    for pois, _, ok in got:
        for p in pois:
            places.setdefault(p["id"], p)
    items = [p for p in places.values() if haversine_distance(c_lat, c_lng, p["lat"], p["lng"]) <= radius_m + 300]
    if only: items = [p for p in items if only(p)]
    if len(items) < 5: return [], len(items)
    xy = np.array([to_meters(p["lat"], p["lng"]) for p in items])
    tree = cKDTree(xy)
    counts = np.array([len(x) for x in tree.query_ball_point(xy, r=150)])
    order = np.argsort(-counts)
    picked = []
    for i in order:
        if counts[i] < 5 or len(picked) >= k: break
        if all(np.hypot(*(xy[i] - xy[j])) >= 500 for j in picked):
            picked.append(i)
    out, used = [], set()
    marks = _parallel([(lambda j=i: _landmarks_near(*[float(v) for v in
                         (np.mean([p["lat"] for p in [items[m] for m in tree.query_ball_point(xy[j], r=200)]]),
                          np.mean([p["lng"] for p in [items[m] for m in tree.query_ball_point(xy[j], r=200)]]))]))
                       for i in picked])
    for i, mk in zip(picked, marks):
        mem = [items[m] for m in tree.query_ball_point(xy[i], r=200)]
        lat = float(np.mean([p["lat"] for p in mem])); lng = float(np.mean([p["lng"] for p in mem]))
        roads = Counter(r for r in (_road_of(p.get("address")) for p in mem) if r)
        kinds = Counter(p.get("category") for p in mem if p.get("category"))
        road = roads.most_common(1)[0][0] if roads else None
        mem.sort(key=lambda p: haversine_distance(lat, lng, p["lat"], p["lng"]))
        # [수정 2026-10-16] 이름은 '가까운 기준점' 위주로 (예: '제주시청 근처'). 도로명은 길어서 헷갈림
        #  (제주 '중앙로'는 원도심에서 법원 쪽까지 이어져서, 시청 뒤 골목도 '중앙로 일대'로 나왔었음)
        land = next((m for m in mk if m not in used), None)
        if land:
            used.add(land)
            nm = f"{land} 근처"
        else:
            nm = f"{road} 일대" if road else f"{mem[0]['name']} 주변"
            if any(o["name"].startswith(nm) for o in out):      # 같은 길 이름이 또 나오면 근처 가게 이름으로 구분
                nm = f"{nm} ({mem[0]['name']} 근처)"
        out.append({"name": nm, "road": road, "landmark": land,
                    "lat": lat, "lng": lng, "count_200m": len(mem),
                    "kinds": [f"{k}({v})" for k, v in kinds.most_common(3)],
                    "examples": [p["name"] for p in mem[:4]]})
    return out, len(items)


def _spot_xy(query):
    """[수정 2026-10-24] 보고서 장소 이름 → 좌표. 카카오 약관대로 서버에 오래 기억하지 않고
    매 요청마다 찾음 (같은 요청 안에서는 _kcache() 로 한 번만 찾고, 요청이 끝나면 지움)"""
    hit = search_kakao_place(query)
    if not hit or hit.get("out_of_jeju"):
        return None
    return hit


def _data_spots(kind, c_lat, c_lng, s_info, area_q, radius_m, k, want=""):
    """[추가 2026-10-21] 제주관광빅데이터플랫폼 보고서에 나온 장소 중 가까운 곳
    - 밤산책: 2024년 여름 저녁 6~9시 관광객이 내비로 많이 간 해변·관광지·시장 (야간관광 패턴 분석)
    - 무장애: 관광약자가 많이 찾는 무장애 관광지 (관광약자 제주관광현황 분석)"""
    spec = tourism_data.spot_list("night_walk" if kind == "밤산책" else "barrier_free")
    items = spec.get("items") or []
    if not items:
        return [], "관광 데이터 파일을 읽지 못해 이 기능을 쓸 수 없어요."
    if kind == "밤산책" and want:     # "밤바다" → 해변만, "야시장" → 시장만
        if any(w in want for w in ("바다", "해변", "해수욕장")):
            items = [it for it in items if it.get("kind") == "해변"] or items
        elif any(w in want for w in ("시장", "쇼핑")):
            items = [it for it in items if "시장" in (it.get("kind") or "")] or items
    found = _parallel([(lambda it=it: _spot_xy(it["query"])) for it in items])
    R = radius_m or (25000 if not area_q else 10000)
    rows = []
    for it, hit in zip(items, found):
        if not hit:
            continue
        d = haversine_distance(c_lat, c_lng, hit["lat"], hit["lng"])
        if d <= R:
            rows.append((d, it, hit))
    rows.sort(key=lambda x: x[0])
    limit = max(1, min(int(k or 4), 8))
    cands = []
    # 밤산책은 아래에서 '가까운 곳 먼저 + 먼 곳은 도착 순위순'으로 다시 줄 세우므로 여기서는 자르지 않음
    for d, it, hit in (rows if kind == "밤산책" else rows[:limit]):
        region = tourism_data.region_of(hit["lat"], hit["lng"])
        if kind == "밤산책":
            why = (f"2024년 여름 저녁 6~9시 관광객 {'쇼핑' if it.get('rank_group') == '쇼핑' else '관광지'} 도착 {it['rank']}위"
                   + (f"({it['visits']:,}건)" if it.get("visits") else "") + " — 제주관광공사 야간관광 패턴 분석")
        else:
            why = (f"무장애 관광지(휠체어·유모차로 다니기 편하게 만든 곳) 인기 {it['rank']}위 "
                   "(비짓제주 #무장애관광) — 제주관광공사 관광약자 분석")
        facts = tourism_data.region_facts(region)[:2] if region else []
        if facts:
            why += f"\n   {region}: " + ", ".join(facts)
        cands.append({"name": it["name"], "type": it.get("kind") or ("무장애 관광지 · 휠체어·유모차 편한 곳" if kind == "무장애" else "밤 산책"),
                      "address": hit.get("address"), "lat": hit["lat"], "lng": hit["lng"], "why": why, "region": region,
                      "_d": d, "_rank": it.get("rank") or 99})
    # [추가 2026-11-19] 밤산책: 출발지 근처 바닷가·야경 명소(탑동·용두암·용연 등)를 거리순으로 함께.
    #   보고서 해변은 섬에서 유명한 곳이라 시내에서 부르면 멀게만 나왔음 → 가까운 해안 명소를 빠뜨리지 않도록.
    coast_added = False
    if kind == "밤산책" and not any(w in want for w in ("시장", "쇼핑", "야시장")):
        want_view = "야경" in want
        want_sea = any(w in want for w in ("바다", "해변", "해수욕장", "바닷가", "해안"))
        exist = [(c["lat"], c["lng"]) for c in cands]
        for d, nm, la, ln, region, view, sea in _coast_near(c_lat, c_lng, R):
            if want_view and not view:
                continue
            if want_sea and not sea:
                continue
            if d < 150:          # 이미 그곳에 있으면(출발지가 탑동광장 등) 다시 추천하지 않음
                continue
            if any(haversine_distance(la, ln, a, b) < 500 for a, b in exist):
                continue
            facts = tourism_data.region_facts(region)[:2] if region else []
            why = "밤에 걷기 좋은 가까운 바닷가·야경 명소"
            if facts:
                why += f"\n   {region}: " + ", ".join(facts)
            cands.append({"name": nm, "type": ("밤바다·야경 명소" if view else "밤 바닷가 산책"),
                          "address": None, "lat": la, "lng": ln, "why": why, "region": region, "_coast": True, "_d": d})
            exist.append((la, ln))
    if kind == "밤산책":
        # [수정 2026-11-19] 줄 세우기: ① 걸어갈 만한 곳(5km 안)은 가까운 순 ② 그보다 먼 곳은 관광 데이터의 '도착 순위'가 높고
        #   가까운 곳부터(순위 + 거리 3km마다 1칸) ③ 순위 자료가 없는 먼 명소는 맨 뒤.
        #   (전부 거리순으로 하면 도착 2위 함덕이 잘려서 근거로 삼는 순위와 어긋났고, 순위만 보면 섬 반대편이 앞에 왔음)
        near = sorted((c for c in cands if c["_d"] <= WALK_MAX_M), key=lambda c: c["_d"])
        far_data = sorted((c for c in cands if c["_d"] > WALK_MAX_M and not c.get("_coast")),
                          key=lambda c: c.get("_rank", 99) + c["_d"] / 3000.0)
        far_coast = sorted((c for c in cands if c["_d"] > WALK_MAX_M and c.get("_coast")), key=lambda c: c["_d"])
        cands = (near + far_data + far_coast)[:limit]
        coast_added = any(c.get("_coast") for c in cands)
    for c in cands:
        for _key in ("_coast", "_d", "_rank"):
            c.pop(_key, None)
    if not cands:
        return [], f"출발지에서 {R / 1000:.0f}km 안에는 보고서에 나온 {'밤 산책' if kind == '밤산책' else '무장애(휠체어·유모차로 다니기 편한)'} 장소가 없어요."
    if kind == "밤산책" and coast_added:
        note = ("걸어갈 만한 가까운 바닷가·야경 명소를 먼저, 그 밖에는 저녁 6~9시에 관광객이 실제로 많이 도착한 곳"
                "(내비 도착 순위가 높고 가까운 곳부터)을 골랐어요. 어떤 길로 갈지(빠른 길·밝은 길·바닷가 길 등)는 선택지를 모두 보여 주고 "
                f"사용자가 고르게 하세요. (출처: 제주 주요 해안·야경 명소 + {spec.get('source')})")
    elif kind == "밤산책":
        note = ("저녁 6~9시에 관광객이 실제로 많이 도착한 곳(내비 도착 순위)이에요. "
                "어떤 길로 갈지(빠른 길·밝은 길·바닷가 길 등)는 선택지를 모두 보여 주고 사용자가 고르게 하세요. "
                f"(출처: {spec.get('source')})")
    else:
        s = tourism_data.fact("survey_2025")
        note = ("휠체어·유모차로 다니기 편한 곳으로 알려진 관광지예요. 길 자체의 턱·계단 정보는 없어서 현장 확인이 필요해요. "
                "어떤 길로 갈지는 선택지를 모두 보여 주고 사용자가 고르게 하세요 (오르막이 적은 '평지 길'도 선택지에 있어요). "
                "멀어서 버스로 가면 저상버스 정보도 함께 나와요. "
                + (f"제주 관광객 {s['with_vulnerable_companion_pct']:g}%가 유아·고령자·장애인과 함께 여행해요(2025 방문관광객 실태조사). "
                   if s.get("with_vulnerable_companion_pct") else "")
                + f"(출처: {spec.get('source')})")
        # [추가 2026-11-19] 보고서의 무장애 관광지 10곳은 모두 시내 밖이라, 시내에서 부르면 버스 1시간 넘는 곳만 나옴.
        #   확인 안 된 '가까운 무장애 장소'를 지어내면 휠체어 이용자를 잘못 안내할 수 있어서 넣지 않고, 솔직하게 알려 줌.
        if all(haversine_distance(s_info["lat"], s_info["lng"], c["lat"], c["lng"]) > SUGGEST_WALK_M for c in cands):
            note += (" 참고: 보고서에 나온 무장애 관광지는 모두 시내에서 먼 곳이라 버스(저상버스 안내 가능)로 가야 해요. "
                     "출발지 근처를 걷고 싶다면, 오르막이 가장 적은 '평지 길' 산책 코스를 만들 수 있다고 함께 알려 주세요.")
    return cands, note


@app.get("/api/suggest")
def suggest(start: str = Query(...), want: str = Query(...), area: str = Query(None), start_xy: str = Query(None),
            radius_m: int = Query(None), end: str = Query(None), end_xy: str = Query(None), k: int = Query(4)):
    """애매한 목적지 → 후보 몇 곳 (가는 방법 포함)"""
    _new_kcache()
    _req_state.rules = {}
    try:
        t0 = datetime.now()
        sxy = _parse_xy(start_xy) if start_xy else None
        area_q = re.sub(r"\s*(쪽|근처|주변|부근|일대|방면|에서)$", "", str(area or "").strip())
        calls = [lambda: ({"name": start, "lat": sxy[0], "lng": sxy[1]} if sxy else search_kakao_place(start))]
        if area_q: calls.append(lambda: _resolve_area(area_q))
        found = _parallel(calls)
        s_info = found[0]
        if not s_info:
            return {"success": False, "error": f"출발지 '{_short(start)}'의 위치를 찾지 못했어요."}
        c_info = found[1] if area_q else s_info
        if area_q and not c_info:
            return {"success": False, "error": f"'{_short(area)}' 지역을 찾지 못했어요. 동네 이름을 다시 알려 주세요."}
        # [2026-11-02] 제주 밖으로 찾아진 출발지·지역(예: 강남역)은 받지 않음
        for nm_, info_ in ((f"출발지 '{start}'", s_info), (f"'{area}' 지역", c_info if area_q else None)):
            if info_ and (info_.get("out_of_jeju") or not is_in_jeju(info_["lat"], info_["lng"])):
                return {"success": False, "error": f"{nm_}이(가) 제주 밖으로 찾아졌어요. 제주 안의 장소를 알려 주세요."}
        # [추가 2026-11-19] 중국어로 원하는 것을 말하면(예: 咖啡) 한국어 종류로 바꿔서 찾음
        #   (예전엔 '咖啡'를 그대로 카카오에 넣어서 '찾지 못했어요'가 나왔음)
        if want and not re.search(r"[가-힣]", str(want)):
            _ws = zh_simplified(str(want).strip())
            _zh = {**SEARCH_KIND_KO, "海边": "바다", "大海": "바다", "海滩": "바다", "海": "바다",
                   "夜景": "야경", "夜市": "야시장", "散步": "밤 산책", "轮椅": "무장애", "无障碍": "무장애",
                   "景点": "관광지", "公园": "공원", "民宿": "숙소", "宾馆": "숙소", "旅馆": "숙소", "旅店": "숙소"}
            for _k in sorted(_zh, key=len, reverse=True):
                if _k in _ws:
                    want = _zh[_k]
                    break
        kind = _want_kind(want)
        c_lat, c_lng = c_info["lat"], c_info["lng"]
        cands, note = [], None
        # [2026-11-30] '확인: 이름1, 이름2' → AI가 웹에서 찾아 온 이름을 지도에서 확인만 함
        _vm = _VERIFY_RE.match(str(want or ""))
        # 넓은 말: 구체적인 말이 함께 있으면 그 말로 찾고('아이랑 갈 키즈카페' → 키즈카페), 없으면 웹에서 찾아 오라고 안내
        _orig_want, _hint, _broad_only = want, None, False
        if kind == "기타" and not _vm and not end_xy:
            _had, _rest = _broad_rest(want)
            if _had and _rest: want = _rest
            elif _had: _broad_only = True

        _dish = _dish_word(want) if (kind in ("음식점", "기타") and not end_xy and not _vm and not _broad_only) else None
        _dish_out = _dish_shops(_dish, c_lat, c_lng, radius_m or (3000 if not area_q else 4000), k,
                                (c_info["name"] if area_q else "출발지")) if _dish else ([], None)
        if _vm:
            kind = "확인"
            cands, _missing, _sent = _verify_places(_vm.group(2), c_lat, c_lng)
            note = f"보낸 이름 {_sent}개 가운데 {len(cands)}개를 지도에서 확인했어요."
            if _missing:
                note += (f" 찾지 못한 이름: {', '.join(_short(m) for m in _missing)} — 이름이 다르거나 문을 닫았을 수 있어요. "
                         "확인되지 않은 곳은 추천하지 마세요.")
        elif _broad_only:
            _hint = _web_hint(_orig_want, s_info, area_q)
            note = (f"'{_short(want)}'처럼 분위기나 상황을 뜻하는 넓은 말은 지도 분류로 찾을 수 없어요. "
                    "'박물관', '카페', '공원', '바다'처럼 장소 종류로 말해 주세요.")
        elif kind in ("밤산책", "무장애"):
            cands, note = _data_spots(kind, c_lat, c_lng, s_info, area_q, radius_m, k, want=str(want))
        elif kind == "숙소":       # [2026-11-30] 숙소 찾기 (가격·후기 없이 위치·종류만)
            _R = int(radius_m or (2000 if area_q else 1500))
            # 동네를 말했어도 출발지가 그 동네 안이면(예: 함덕해수욕장 + 함덕) 출발지에서 가까운 순으로. 동네 주소의 가운데는 마을 안쪽이라 바닷가 숙소가 뒤로 밀렸음
            _in_area = bool(area_q) and haversine_distance(s_info["lat"], s_info["lng"], c_lat, c_lng) <= _R
            _ref = s_info if (not area_q or _in_area) else c_info
            cands, note = _lodging_candidates(want, _ref["lat"], _ref["lng"], _R, k,
                                              (s_info["name"] if _in_area else (c_info["name"] if area_q else "출발지")))
        elif _dish and _dish_out[0]:      # [2026-11-30] 해장국·흑돼지·회처럼 음식 종류를 콕 집었을 때
            cands, note = _dish_out
            kind = "음식종류"
        elif kind in ("음식점", "카페"):
            R = radius_m or (1200 if not area_q else 2000)     # 숙소·출발지 주변이면 걸어갈 만한 1.2km
            streets, total = _food_streets(c_lat, c_lng, R, code=("FD6" if kind == "음식점" else "CE7"))
            for s in streets:
                cands.append({**s, "type": f"{kind} 거리",
                              "why": f"반경 200m 안에 {kind} {s['count_200m']}곳이 모여 있어요 ({', '.join(s['kinds'])})"
                                     + (f" · 주소상 {s['road']}" if s.get("landmark") and s.get("road") else "")})
            if not cands:
                note = f"이 근처(반경 {R / 1000:.1f}km)에는 {kind}이 몰려 있는 거리가 없어요 (전체 {total}곳)."
            else:
                note = "별점이 아니라 '가게가 얼마나 모여 있는지'로 고른 곳이에요. 가게마다 맛·평은 직접 확인해 보세요."
                fnb = tourism_data.fact("fnb_2025")
                if kind == "음식점" and fnb.get("takeout_reason_on_way_to_lodging_pct") and not area_q:
                    note += (f" (숙소 근처 음식점 거리를 먼저 보여 주는 이유: 제주 관광객이 포장 주문을 한 이유 1위가 "
                             f"'숙소 가는 길에 식당이 있어서'({'~'.join(f'{v:g}' for v in sorted(fnb['takeout_reason_on_way_to_lodging_pct']))}%) — "
                             f"제주관광빅데이터플랫폼 F&B 소비 분석)")
        else:
            rad = radius_m or ((15000 if kind == "바다" else 8000) if not area_q else 5000)
            # [수정 2026-10-16] '공원', '오름', '박물관'처럼 종류를 콕 집으면 그 말로만 찾고, 분류(카테고리)에 그 말이 있는 곳만
            exact = next((w for w in ("공원", "오름", "박물관", "미술관", "도서관", "놀이터", "숲", "올레") if w in str(want)), None)
            words = ((exact,) if exact else
                     {"바다": ("해수욕장", "해변", "포구"), "관광지": ("관광명소", "오름", "공원")}.get(kind, (str(want),)))
            # 도착지를 주면 '가는 길에 들를 만한 곳' (돌아가는 거리가 적은 순)
            exy2 = _parse_xy(end_xy) if end_xy else None
            if exy2:
                c_lat, c_lng = (s_info["lat"] + exy2[0]) / 2, (s_info["lng"] + exy2[1]) / 2
                rad = int(haversine_distance(s_info["lat"], s_info["lng"], exy2[0], exy2[1]) / 2 + 600)
            if kind == "기타" and not exact:      # '근처 약국 추천해줘' → '약국'. 여러 낱말로 된 말('사진 찍기 좋은 곳')은 그대로 찾음
                _ow = _other_word(want)
                words = (_ow if (_ow and " " not in _ow) else str(want),)
            res = _parallel([(lambda w=w: _kakao_keyword_wide(w, c_lat, c_lng, radius_m=min(20000, rad))) for w in words])
            seen = []
            # [2026-11-30] '기타': 찾는 종류를 잡음으로 버리지 않게, 맞는 곳을 먼저 고름 (_pick_other)
            _allow, _mode = None, None
            if kind == "기타" and not exact:
                _sel, _mode = _pick_other(want, [p for lst in res for p in lst])
                _allow = {id(p) for p in _sel}
            _gap = 80 if _mode in ("cat", "majority") else 300      # 가게를 찾을 땐 가까이 붙은 다른 가게도 보여 줌
            def _detour(p):
                return (haversine_distance(s_info["lat"], s_info["lng"], p["lat"], p["lng"]) +
                        haversine_distance(p["lat"], p["lng"], exy2[0], exy2[1]) -
                        haversine_distance(s_info["lat"], s_info["lng"], exy2[0], exy2[1]))
            def _rank(p):     # 바다는 해수욕장·해변을 포구보다 먼저 (포구는 1.6배 멀게 침)
                d = _detour(p) if exy2 else haversine_distance(c_lat, c_lng, p["lat"], p["lng"])
                txt = (p.get("full_category") or "") + (p.get("name") or "")
                return d * (1.0 if (kind != "바다" or any(w in txt for w in ("해수욕장", "해변"))) else 1.6)
            for p in sorted([p for lst in res for p in lst], key=_rank):
                txt = (p.get("full_category") or "") + (p.get("name") or "")
                cat = p.get("full_category") or ""
                if kind == "바다" and not (any(w in cat for w in ("해수욕장", "해변")) or
                                          ("관광,명소" in cat and any(w in (p.get("name") or "") for w in SEA_WORDS))): continue
                if kind == "바다" and any(w in txt for w in ("횟집", "식당", "카페", "펜션", "호텔", "주차장", "수산", "부두",
                                                              "항만", "터미널", "선착장", "여객", "물류", "공사",
                                                              "상황실", "샤워", "화장실", "탈의", "안내소", "센터")): continue
                if exact and exact not in cat and not (exact in (p.get("name") or "") and "관광,명소" in cat): continue
                if _allow is not None:
                    if id(p) not in _allow: continue
                elif kind != "바다" and any(w in cat for w in OTHER_NOISE): continue
                # [추가 2026-11-19] 관광지: '노무법인오름(노무사)'·'오름유통(정육점)'처럼 이름만 걸린 가게,
                #   동네 하천·샘터·광장·어린이공원은 관광지가 아님 → 카카오 분류가 '관광,명소'·'문화,예술'인 것만 받음
                if kind == "관광지" and not exact:
                    if not any(w in cat for w in ("관광,명소", "문화,예술")): continue
                    if any(w in cat for w in ("광장", "하천", "샘터", "약수터", "근린공원", "어린이공원")): continue
                if exy2 and _detour(p) > 900: continue
                if any(haversine_distance(p["lat"], p["lng"], q["lat"], q["lng"]) < _gap for q in seen): continue
                seen.append(p)
                if len(seen) >= max(1, min(int(k or 4), 8)): break
            for p in seen:
                cands.append({"name": p["name"], "type": p.get("category"), "address": p.get("address"),
                              "lat": p["lat"], "lng": p["lng"], **({"detour_m": int(_detour(p) * 1.3)} if exy2 else {}),
                              **({"url": p["url"]} if (_mode in ("cat", "majority") and p.get("url")) else {})})
            if _mode == "name" and cands:
                note = (f"'{_other_word(want)}'(으)로 분류된 곳은 따로 없어서, 그 말로 검색된 곳을 가까운 순서로 보여 드려요. "
                        "찾는 곳이 맞는지 확인해 주세요.")
            elif _mode in ("cat", "majority") and cands:
                note = "가까운 순서로 골랐어요. 별점이나 후기로 고른 것이 아니에요."
            # [추가 2026-11-19] 바다: 출발지 근처 해안 명소(탑동·용두암·용연 등)를 함께.
            #   카카오 '해수욕장/해변' 검색만으로는 분류가 '관광명소'인 탑동·용두암을 걸러내서
            #   시내 바로 앞 바다를 빼놓고 섬 반대편 해수욕장만 나왔음.
            if kind == "바다" and not exy2:
                exist = [(c["lat"], c["lng"]) for c in cands]
                for d, nm, la, ln, region, view, sea in _coast_near(c_lat, c_lng, rad):
                    if not sea:
                        continue
                    if any(haversine_distance(la, ln, a, b) < 300 for a, b in exist):
                        continue
                    cands.append({"name": nm, "type": "바닷가 명소", "address": None, "lat": la, "lng": ln})
                    exist.append((la, ln))
                cands.sort(key=lambda c: haversine_distance(c_lat, c_lng, c["lat"], c["lng"]))
                cands = cands[:max(1, min(int(k or 4), 8))]
            # [추가 2026-11-19] 관광지: 제주 주요 관광지(삼성혈·박물관·목관아 등)를 가까운 순으로 '먼저' 세우고,
            #   남는 자리는 카카오 관광명소로 채움. (카카오만 쓰면 동네 유적·올레코스가 유명 명소를 거리로 눌러서
            #   삼성혈·박물관이 빠졌음. 반경 안에 내장 명소가 없으면 자연히 카카오 결과만 나옴)
            if kind == "관광지" and not exy2 and (not exact or (exact == "공원" and not any(w in str(want) for w in ("어린이", "놀이터")))):
                picked, exist = [], []
                # 공원은 큰 공원 2곳 + 가까운 동네(어린이)공원을 섞어서 (아이와 산책하다 들르기도 하니 놀이터도 남김)
                _cur = _attr_near(c_lat, c_lng, rad, spots=(PARK_SPOTS if exact == "공원" else None))
                for d, nm, la, ln, region in (_cur[:2] if exact == "공원" else _cur):
                    if any(haversine_distance(la, ln, a, b) < 300 for a, b in exist):
                        continue
                    picked.append({"name": nm, "type": ("공원" if exact == "공원" else "관광지"), "address": None, "lat": la, "lng": ln})
                    exist.append((la, ln))
                for c in sorted(cands, key=lambda c: haversine_distance(c_lat, c_lng, c["lat"], c["lng"])):
                    if any(haversine_distance(c["lat"], c["lng"], a, b) < 300 for a, b in exist):
                        continue
                    picked.append(c)
                    exist.append((c["lat"], c["lng"]))
                cands = picked[:max(1, min(int(k or 4), 8))]
                if exact == "공원":       # 섞은 뒤엔 가까운 순으로
                    cands.sort(key=lambda c: haversine_distance(c_lat, c_lng, c["lat"], c["lng"]))
            if exy2 and cands:      # 가는 길 순서대로 (출발지에서 가까운 것부터)
                cands.sort(key=lambda c: haversine_distance(s_info["lat"], s_info["lng"], c["lat"], c["lng"]))
            if not cands:
                note = (f"근처에서 '{want}'에 맞는 곳을 찾지 못했어요. "
                        "'공원', '박물관', '바다', '시장', '약국'처럼 장소 종류로 말해 주세요.")
            if kind == "기타" and not exy2 and (not cands or _mode == "name"):      # 지도로는 확실하지 않음 → 웹에서 찾아 확인하는 길도 안내
                _hint = _web_hint(_orig_want, s_info, area_q)
            if cands and want != _orig_want:
                note = f"'{_short(_orig_want)}' 가운데 지도에서 찾을 수 있는 '{want}'(으)로 찾았어요. " + (note or "")
            # '실내 관광지', '아이랑 갈 볼거리': 관광지는 보여 주되 '실내'·'아이랑'은 지도로 가릴 수 없음 → 웹에서 더 찾는 길도 안내
            if kind == "관광지" and cands and not exy2 and any(b in str(_orig_want) for b in BROAD_WORDS):
                _hint = _web_hint(_orig_want, s_info, area_q)
                note = ((note + " ") if note else "") + "'실내'·'아이랑' 같은 조건은 지도 자료로 가릴 수 없어서, 가까운 관광지를 그대로 보여 드려요."
            if cands and kind == "바다" and any(x in str(want) for x in SUN_WORDS):
                note = ("노을·일출 명소 자료는 따로 없어서 가까운 바닷가를 보여 드려요. "
                        "해가 뜨고 지는 방향과 시각은 직접 확인해 주세요." + (" " + note if note else ""))
        for c in cands:
            c["xy"] = f"{c['lat']:.6f},{c['lng']:.6f}"
            c["how"] = _how_to_get(s_info["lat"], s_info["lng"], c["lat"], c["lng"])
        return {"success": bool(cands), "kind": kind, "want": want, "start": s_info["name"],
                "start_xy": f"{s_info['lat']:.6f},{s_info['lng']:.6f}", "area": (c_info["name"] if area_q else None),
                "candidates": cands, "note": note, "error": (note if not cands else None), "web_hint": _hint,
                "processing_time_sec": round((datetime.now() - t0).total_seconds(), 2)}
    finally:
        _new_kcache()


# [추가 2026-11-19] '산책' 신호: 이 말이 들어오면(또는 산책 시간이 함께 오면) 최단 직진이 아니라 조금 둘러 가는 코스
STROLL_WORDS = ("산책", "산책로", "산책길", "마실", "거닐", "슬슬 걷", "천천히 걷")

def _navigate_impl(request, start, end, purpose, start_xy, end_xy, via_xy, via_name, stops,
                   loop_minutes, variant, avoid_roads, include_map):
    t0 = datetime.now()
    _req_state.rules = {}
    _req_state.timing = [("시작", t0)]
    _req_state.budget_s = None
    run_req = _parse_run(purpose)          # [추가 2026-11-05] 러닝 코스는 따로 (5km 제한 없음, 해안 따라)
    # [추가 2026-11-19] '산책'·'마실' 같은 말은 '길 종류'가 아니라 '둘러 가라'는 신호 → 테마에서 떼어내고 신호만 기억.
    #   (안 떼면 '산책'이라는 이름의 장소를 찾다가 '산책이 없다'는 오류가 났음)
    stroll_word = (not run_req) and bool(purpose) and any(w in str(purpose) for w in STROLL_WORDS)
    if stroll_word:
        _cleaned = str(purpose)
        for _w in sorted(STROLL_WORDS, key=len, reverse=True):
            _cleaned = _cleaned.replace(_w, " ")
        _cleaned = re.sub(r"\s+", " ", _cleaned).strip(" +,&/＋")
        purpose = _cleaned if len(_cleaned.replace(" ", "")) >= 2 else "밝은 길"      # 남은 게 없거나 너무 짧으면 밝은 길
    if run_req:
        themes, theme_name, theme_err = ["안심"], "러닝 코스", None
    else:
        themes, theme_name, theme_err = resolve_themes(purpose)
    if theme_err:
        return theme_err
    theme = primary_theme(themes)          # 한 가지만 골랐으면 그 테마 그대로
    multi = len(themes) > 1
    avoid = [a.strip() for a in str(avoid_roads or "").replace("|", ",").split(",") if a.strip()]

    sxy, exy = (_parse_xy(start_xy) if start_xy else None), (_parse_xy(end_xy) if end_xy else None)
    start, end = str(start or "").strip(), (str(end).strip() if end is not None else None)
    if sxy: start = _clean_name(start)
    if exy and end is not None: end = _clean_name(end)
    if not start and not sxy:       # [2026-11-26] 출발지를 빈칸으로 보내면 엉뚱한 정류장이 출발지로 잡혔음
        return {"success": False, "error": "출발지를 적어 주세요. 장소 이름이나 도로명 주소를 알려 주세요."}
    if not start: start = "출발지"
    if is_here_word(start) and not sxy:
        link = here_link(request, end=end, purpose=purpose)
        return {"success": False, "need_gps": True, "gps_link": link,
                "error": f"'내 위치'는 휴대폰 GPS가 있어야 알 수 있어요. 이 지도 링크를 휴대폰에서 열면 위치 사용을 묻고, 휴대폰이 가장 가까운 버스정류장을 출발지로 잡아 바로 길을 찾아요 (위치는 서버로 보내지 않음): {link}"}
    if is_here_word(start) and sxy:
        start = "내 위치"
    if run_req:
        if run_req.get("target_m") is None and loop_minutes:      # '40분 러닝' → 천천히 달리는 속도로 거리 계산
            run_req["target_m"] = max(RUN_MIN_M, min(RUN_MAX_M, float(loop_minutes) / RUN_PACE_MIN_PER_KM * 1000.0))
        loop_minutes = None                # 러닝 코스는 '산책 한 바퀴'가 아니라 왕복·편도 코스로 만듦
    # [추가 2026-11-19] '산책' 요청 + 방향(장소): 그 장소를 '들러서' 출발지로 돌아오는 한 바퀴 산책으로 바꿈.
    #   (최단 직진이 아니라 원하는 방향으로 갔다 돌아오는 코스. 옷가게·카페 등 테마도 함께 적용.
    #    새 라우팅을 짜지 않고, 이미 검증된 '들를 곳 한 바퀴 산책' 기능을 그대로 재사용함)
    if exy and sxy and haversine_distance(sxy[0], sxy[1], exy[0], exy[1]) < 60 and (loop_minutes is not None or stroll_word):
        end, end_xy, exy = None, None, None       # 도착지 좌표가 출발지와 같으면 그냥 한 바퀴 산책
        loop_minutes = loop_minutes or LOOP_DEFAULT_MIN
    if (not run_req) and (bool(exy) or (bool(end) and end.strip() != start.strip())) \
            and (loop_minutes is not None or stroll_word):
        if exy and not (stops and not via_xy and end):
            # 좌표로 받은 장소는 좌표 그대로 들를 곳에 넣고, 이름도 같은 순서로 붙임
            via_name = (end.strip() if end else "들를 곳") + (("|" + via_name) if via_name else "")
            via_xy = f"{exy[0]:.6f},{exy[1]:.6f}" + (("|" + via_xy) if via_xy else "")
        elif end:
            # 이름으로 받았거나, 이름으로 적은 다른 들를 곳이 이미 있으면 이름 목록에 함께 넣음
            stops = end.strip() + ((", " + stops) if stops else "")
        end, end_xy, exy = None, None, None
        loop_minutes = loop_minutes or LOOP_DEFAULT_MIN
    need_end = bool(end) and not exy and end.strip() != start.strip() and loop_minutes is None
    if not sxy and need_end:      # 출발지·도착지를 동시에 찾음
        s_found, e_found = _parallel([lambda: search_kakao_place(start), lambda: search_kakao_place(end)])
    else:
        s_found, e_found = (None if sxy else search_kakao_place(start)), None
    s_info = {"name": start, "lat": sxy[0], "lng": sxy[1]} if sxy else s_found
    if not s_info:
        return {"success": False, "error": _not_found_msg("출발지", start)}
    is_loop = loop_minutes is not None or not end or (end.strip() == start.strip() and not exy)
    same_place = bool(end) and loop_minutes is None and not stroll_word and is_loop      # 도착지를 적었는데 출발지와 같은 곳
    if is_loop:
        e_info = dict(s_info)
    else:
        e_info = {"name": end, "lat": exy[0], "lng": exy[1]} if exy else (e_found or search_kakao_place(end))
        if not e_info:
            return {"success": False, "error": _not_found_msg("도착지", end)}
    # [수정 2026-11-19] 사용자가 말한 이름으로 알려 줌 ('강남역' → 예전엔 찾은 가게 '제주은희네해장국 강남역점'으로 나왔음)
    outside = [f"{label} '{inp}'" for label, info, inp in (("출발지", s_info, start), ("도착지", e_info, end or e_info.get("name")))
               if info.get("out_of_jeju") and (label == "출발지" or not is_loop)]     # 산책(한 바퀴)은 도착지가 따로 없음
    if outside:
        return {"success": False, "error": f"{', '.join(outside)}이(가) 제주 밖에 있습니다. 안심제주는 제주 지역 안의 보행 경로만 지원합니다."}
    if not is_loop and haversine_distance(s_info['lat'], s_info['lng'], e_info['lat'], e_info['lng']) < 30.0:
        is_loop = True        # 출발지와 도착지가 같으면 산책(한 바퀴)으로 안내
        same_place = True

    S, E = (s_info['lat'], s_info['lng']), (e_info['lat'], e_info['lng'])
    _mark("장소 찾기")
    stop_list = _resolve_stops(via_xy, via_name, stops, S, E)
    _mark("들를 곳 찾기")
    missing_stops = [p["name"] for p in stop_list if p.get("missing")]
    if missing_stops:
        return {"success": False, "error": f"들를 곳 {', '.join(missing_stops)}을(를) 찾지 못했습니다. 가게 이름을 더 정확히 말하거나 주소로 알려 주세요."}
    # [2026-11-26] 출발지·도착지와 같은 자리(30m 안)인 들를 곳은 뺌 ('济州市厅'에서 '제주시청'으로 산책 → 0m·0분짜리 코스가 나왔음)
    stop_list = [p for p in stop_list if haversine_distance(S[0], S[1], p["lat"], p["lng"]) >= 30
                 and (is_loop or haversine_distance(E[0], E[1], p["lat"], p["lng"]) >= 30)]
    stop_list = _order_stops(S, stop_list, E)
    # [2026-11-26] 들를 곳이 너무 멀면 걷는 길을 만들지 않음 (예전엔 '5km 넘으면 걷기 안내 안 함'을 출발→도착 길에만 검사해서,
    #  제주시청→탑동에 성산일출봉을 들르면 90km·1,172분짜리 걷는 길이 그대로 나왔음)
    far_stops = [p["name"] for p in stop_list
                 if min(haversine_distance(S[0], S[1], p["lat"], p["lng"]), haversine_distance(E[0], E[1], p["lat"], p["lng"])) > WALK_MAX_M]
    if far_stops and not run_req:
        return {"success": False, "stop_too_far": True,
                "error": (f"들를 곳 {', '.join(far_stops)}이(가) 출발지·도착지에서 직선으로 {WALK_MAX_M/1000:.0f}km 넘게 떨어져 있어요. "
                          "걸어서 들르기엔 너무 멀어요. 가까운 곳으로 바꾸거나, 그곳까지는 버스 안내를 따로 받아 주세요.")}

    query = {"start": start, "end": ("" if is_loop else end), "purpose": purpose or "",
             "start_xy": f"{S[0]:.6f},{S[1]:.6f}", "end_xy": ("" if is_loop else f"{E[0]:.6f},{E[1]:.6f}"),
             "via_xy": "|".join(f"{p['lat']:.6f},{p['lng']:.6f}" for p in stop_list),
             "via_name": "|".join(p["name"] for p in stop_list),
             "loop_minutes": (str(int(loop_minutes or LOOP_DEFAULT_MIN)) if is_loop else ""),
             "variant": (str(int(variant or 0)) if is_loop else ""), "avoid_roads": ",".join(avoid)}

    if not is_loop and _island_of(S[0], S[1])[0] != _island_of(E[0], E[1])[0]:
        # [2026-11-26] 본섬과 우도·가파도·마라도·추자도 사이는 걸어서(달려서) 갈 수 없음
        _isl = _island_of(E[0], E[1])[0] or _island_of(S[0], S[1])[0]
        return {"success": False, "need_ferry": True,
                "error": f"{_isl}는 배를 타야 하는 섬이라, 본섬과 이어지는 걷는 길은 안내할 수 없어요. 섬 안에서의 길이나, 배 타는 곳까지의 길을 따로 물어봐 주세요."}
    if run_req:
        has_end = bool((end or "").strip() or exy) and haversine_distance(S[0], S[1], E[0], E[1]) >= 300
        return _plan_run(request, t0, {k: query[k] for k in ("start", "end", "purpose", "start_xy", "end_xy")},
                         s_info, (e_info if has_end else None), run_req, include_map)
    if is_loop:
        return _plan_loop(request, t0, query, s_info, theme, theme_name, stop_list, loop_minutes, variant, avoid, include_map,
                          themes=themes, same_place=same_place and not stop_list)

    # ── 일반 길안내 (출발 → 도착) ──
    pre_runs = {}
    _req_state.tmap_err = {}
    if stop_list:      # 들를 곳이 있으면 최단 경로와 '들를 곳 경유' 기본 3가지를 한꺼번에 받음
        pts = [S] + [(p["lat"], p["lng"]) for p in stop_list] + [E]
        opts3 = (0, 4, 30)
        got = _parallel([lambda: _route(s_info, e_info, search_option=30)] +
                        [(lambda o=o: _route_points(pts, search_option=o)) for o in opts3])
        short, pre_runs = got[0], dict(zip(opts3, got[1:]))
    else:
        short = _route(s_info, e_info, search_option=30)
    p_short, d_short, t_short_sec, r_short, steps_short = short
    if not p_short:
        why = _last_tmap_error() or "알 수 없는 원인"
        return {"success": False, "no_route": True, "detail": f"Tmap 보행자 경로를 받지 못했습니다 (원인: {why})",
                "error": _no_route_text(s_info, e_info, why)}
    if d_short > WALK_MAX_M:
        return {"success": False, "too_far": True, "bus_ready": bool(bus.BUS.get("ready")),
                "start_xy": f"{S[0]:.6f},{S[1]:.6f}", "end_xy": f"{E[0]:.6f},{E[1]:.6f}",
                "error": (f"{s_info['name']}에서 {e_info['name']}까지는 걸어서 {d_short/1000:.1f}km, 약 {int(math.ceil(t_short_sec/60))}분 걸립니다. "
                          f"걷기엔 너무 멀어서({WALK_MAX_M/1000:.0f}km 초과) 도보 경로를 추천하지 않습니다. 버스 등 대중교통 이용을 권합니다.")}
    notice = None      # [2026-11-26] '걷기엔 먼 편' 안내는 길을 고른 뒤에 만듦 (예전엔 최단 길 3.6km 로 안내하고 실제 고른 길은 4.0km 였음)

    _mark("기본 경로")
    mid = p_short[len(p_short) // 2]
    probe_source, probe_items, probe_info, err = _prepare_custom_theme(theme, mid[0], mid[1])
    if err: return err
    _mark("테마 준비")

    MAX_DIST_LIMIT = min(d_short * 1.25, d_short + 1000.0)
    if "언덕" in themes:      # 언덕 길은 오르막을 찾아 조금 더 돌아가도 됨
        MAX_DIST_LIMIT = min(d_short * 1.5, d_short + 1500.0)
    raw = [_cand("최단", short, is_shortest=True)]
    if stop_list:
        pts = [S] + [(p["lat"], p["lng"]) for p in stop_list] + [E]
        base_runs = {}
        for opt, nm in ((0, "들를곳경유(추천)"), (4, "들를곳경유(큰길)"), (30, "들를곳경유(최단)")):
            r = pre_runs[opt]
            if r[0]:
                raw.append(_cand(nm, r, forced=True)); base_runs[opt] = r
        if len(raw) == 1:
            return {"success": False, "error": "들를 곳을 지나가는 보행 경로를 찾지 못했습니다."}
        _d_via = min(r[1] for r in base_runs.values())
        if _d_via > STOP_ROUTE_MAX_M:      # [2026-11-26] 들를 곳을 다 돌면 너무 긴 길
            return {"success": False, "stop_too_far": True,
                    "error": (f"들를 곳을 모두 들르면 걸어서 {_d_via/1000:.1f}km, 약 {int(math.ceil(_d_via / WALK_SPEED_M_PER_MIN))}분 걸려요. "
                              f"걷기엔 너무 멀어서({STOP_ROUTE_MAX_M/1000:.1f}km 초과) 안내하지 않아요. 들를 곳을 줄이거나 가까운 곳으로 바꿔 주세요.")}
        # [수정 2026-10-15 #36] 들를 곳이 있어도 경로 종류마다 다른 길이 나오도록,
        #  '들를 곳 사이 구간'마다 테마에 맞는 경유지를 하나 더 넣은 후보를 만듦
        #  (예전엔 티맵 기본 3가지만 비교해서 밝은 길·새로운 길·카페 길이 모두 같게 나왔음)
        if themes != ["빠른길"] or avoid:
            ref = base_runs.get(30) or base_runs.get(0) or next(iter(base_runs.values()))
            d_ref = min(r[1] for r in base_runs.values())
            jobs = []
            for li, leg in _split_route_at(ref[0], pts):
                if len(leg) < 2 or sum(haversine_distance(leg[i][0], leg[i][1], leg[i + 1][0], leg[i + 1][1])
                                       for i in range(len(leg) - 1)) < 300:
                    continue
                wps = []
                if "안심" in themes: wps += [(w[0], w[1], "밝은곳") for w in _pick_bright_waypoints(leg)[:1]]
                if any(t in ("새로운길", "빠른길", "평지", "언덕") for t in themes):
                    wps += [(w[0], w[1], "비켜가기") for w in _pick_detour_waypoints(leg)[:2]]
                if is_place_theme(theme):
                    tw = _pick_theme_waypoints(leg, theme)[:1]
                    wps += [(w["lat"], w["lng"], "테마") for w in tw]
                    if not tw:   # 옆에 장소가 몰린 곳을 못 찾으면, 옆 골목으로 돌아가는 길도 비교해 봄
                        wps += [(w[0], w[1], "비켜가기") for w in _pick_detour_waypoints(leg)[:2]]
                for (wl, wg, kind) in wps:
                    jobs.append((f"들를곳경유+구간{li + 1}{kind}", pts[:li + 1] + [(wl, wg)] + pts[li + 1:]))
            got = _parallel([(lambda j=j: _route_points(j[1], search_option=0)) for j in jobs],
                            deadline=_budget_left(t0, keep=ROUTE_EVAL_RESERVE_S), fail=(None, 0, 0, [], []))
            for nm, r in zip([j[0] for j in jobs], got):
                    if r[0] and r[1] <= min(d_ref * 1.3, d_ref + 1200.0):
                        raw.append(_cand(nm, r, forced=True))
    elif themes != ["빠른길"] or avoid:
        todo = [("추천(0)", 0, ""), ("대로(4)", 4, "")]
        if "안심" in themes:
            if safe_path_coords:
                closest = min(safe_path_coords, key=lambda c: haversine_distance(mid[0], mid[1], c[0], c[1]))
                if haversine_distance(mid[0], mid[1], closest[0], closest[1]) <= 500.0:
                    todo.append(("안심귀갓길경유", 0, f"{closest[1]},{closest[0]}"))
            _bright_wps = _pick_bright_waypoints(p_short)
            for i, (wl, wg) in enumerate(_bright_wps, 1):
                todo.append((f"밝은곳경유{i}", 0, f"{wg},{wl}"))
            # [2026-11-26] 기준 길의 어두운 구간을 옆으로 비켜 가는 후보 (최대 2개)
            for i, (wl, wg) in enumerate(_pick_dark_bypass_waypoints(p_short, taken=_bright_wps), 1):
                todo.append((f"어두운곳비켜가기{i}", 0, f"{wg},{wl}"))
        if any(t in ("새로운길", "빠른길", "평지", "언덕") for t in themes):
            for i, (wl, wg) in enumerate(_pick_detour_waypoints(p_short), 1):
                todo.append((f"비켜가기{i}", 0, f"{wg},{wl}"))
        if "언덕" in themes:
            for i, (wl, wg) in enumerate(_pick_uphill_waypoints(p_short), 1):
                todo.append((f"높은곳경유{i}", 0, f"{wg},{wl}"))
        if is_place_theme(theme):
            wps = _pick_theme_waypoints(p_short, theme)
            for i, combo in enumerate([[w] for w in wps] + ([wps] if len(wps) == 2 else []), 1):
                todo.append((f"테마경유{i}", 0, "_".join(f"{p['lng']},{p['lat']}" for p in combo)))
        if "바닷가" in themes and COAST_TREE is not None:
            # [2026-11-05] 진짜 해안선 쪽으로 돌아가는 후보: 최단 경로의 1/3·2/3 지점에서 가장 가까운 해안 (1.2km 안)
            cps = []
            for f in (1 / 3, 2 / 3):
                q = p_short[int(len(p_short) * f)]
                cp = coast_near(q[0], q[1], 1200.0)
                if cp and all(haversine_distance(cp[0], cp[1], x[0], x[1]) > 300 for x in cps): cps.append(cp)
            for i, combo in enumerate([[c] for c in cps] + ([cps] if len(cps) == 2 else []), 1):
                todo.append((f"해안경유{i}", 0, "_".join(f"{c[1]},{c[0]}" for c in combo)))
        _lab = (getattr(_req_state, "lab", None) or ("add" if ENGINE_HYBRID else None)) if "안심" in themes else None
        if _lab == "off": _lab = None
        if _lab == "only": todo = []                      # 실험: 티맵 후보 없이 (티맵 최단 + 자체 엔진)만
        got = _parallel([(lambda t=t: _route(s_info, e_info, t[1], t[2])) for t in todo],
                        deadline=_budget_left(t0, keep=ROUTE_EVAL_RESERVE_S), fail=(None, 0, 0, [], []))
        raw += [_cand(t[0], r) for t, r in zip(todo, got)]
        if _lab and road_engine.ENGINE.ready:             # [2026-11-26] 자체 길찾기 엔진이 계산한 길을 후보로
            for b in _lab_betas():
                # [2026-11-26] 출발지·도착지에서 길까지 150m 넘게 직선으로 이어야 하면 엔진의 길은 후보에 넣지 않음 (성산일출봉은 267m 를 직선으로 이었음)
                er = road_engine.ENGINE.route(S[0], S[1], E[0], E[1], beta=b, snap_max=ENGINE_SNAP_OK_M)
                if er:
                    raw.append(_cand(f"자체엔진(β={b:g})", (er["coords"], er["distance_m"], er["time_sec"],
                                                          filter_pure_road_names(er.get("roads") or []), er.get("steps") or []), engine=er))

    _mark("후보 경로")
    # 후보 걸러내기 (Tmap 실패·거리 초과·중복)
    cand_log, kept = [], []
    for c in raw:
        if not c["poly"]:
            cand_log.append({"name": c["name"], "status": "Tmap 경로 없음"}); continue
        if not c.get("forced") and not c.get("is_shortest") and c["dist"] > MAX_DIST_LIMIT:
            cand_log.append({"name": c["name"], "dist": c["dist"], "status": f"거리 초과(한도 {MAX_DIST_LIMIT:.0f}m)"}); continue
        if any(c["poly"] == k["poly"] for k in kept):
            cand_log.append({"name": c["name"], "dist": c["dist"], "status": "다른 후보와 같은 길"}); continue
        kept.append(c)
    evals = _evaluate(kept, theme)
    _mark("후보 평가")
    base = next(c for c in evals if c.get("is_shortest"))
    # [2026-11-26] 티맵 '최단'보다 더 짧은 후보가 있으면 그 길이 진짜 '최단 경로' → 비교 기준을 바꿈
    #  (예전엔 "최단 경로보다 짧은 길"이 나오는 모순이 있었음. 들를 곳이 있을 때는 기준이 '들르지 않는 길'이라 그대로 둠)
    if not stop_list:
        _sh = _true_shortest(evals, base)
        if _sh is not base:
            base["is_shortest"] = False
            _sh["is_shortest"] = True
            base = _sh
            p_short, d_short = base["polyline"], base["distance_m"]
            t_short_sec = next((k["time"] for k in kept if k["name"] == base["name"]), base["time_min"] * 60)
    for c in evals:
        c["overlap"] = 1.0 if c is base else round(_overlap_ratio(c["polyline"], p_short), 3)
        c["avoided_hit"] = _avoids(c, avoid)

    pool = [c for c in evals if c.get("forced")] if stop_list else evals
    allowed = [c for c in pool if not c["avoided_hit"]] or pool
    if "안심" in themes and not stop_list:
        floor = base["lamps_per_km"] * 0.8
        allowed = [c for c in allowed if c is base or c["lamps_per_km"] >= floor] or allowed
        allowed = _bright_no_darker(allowed, base)      # [2026-11-26] 어두운 구간이 기준 길보다 늘어나는 후보는 뺌
    target_word = _theme_word(theme)
    # [2026-11-02] 다른 길을 못 고를 때 돌아갈 '기준 길'. 최단 경로가 피하고 싶은 도로를 지나면,
    #  그 도로를 피하는 길 중 가장 짧은 길을 기준으로 (예전엔 최단 경로로 되돌아가 피하기가 풀렸음)
    ref = base if any(c is base for c in allowed) else min(allowed, key=lambda c: c["distance_m"])

    def poi_score(c):
        detour = max(0.0, (c["distance_m"] - d_short) / max(d_short, 1.0) * 100.0)
        return c["pois_per_km"] - detour * 0.1

    if multi:
        multi_theme_scores(allowed, themes, {"d_ref": d_short})
        best = max(allowed, key=lambda c: (c["multi_score"], -c["distance_m"]))
    elif theme == "빠른길":
        best = min(allowed, key=lambda c: c["distance_m"])
    elif theme == "안심":
        best = max(allowed, key=lambda c: (c["score"], -c["distance_m"]))
    elif theme == "평지":
        with_slope = [c for c in allowed if c.get("slope")]
        best = min(with_slope, key=lambda c: flat_effort(c, d_short)) if with_slope else ref
        # [2026-11-26] 오르막이 눈에 띄게 줄지 않으면 돌아가지 않음 (예전엔 오르막 2m 줄이려고 72m 돌아가는 길을 골랐음)
        if not stop_list and best is not ref and ref.get("slope") and best["distance_m"] > ref["distance_m"]:
            _bs, _rs = best["slope"], ref["slope"]
            _less_up = _rs["ascent_m"] - _bs["ascent_m"]
            _less_steep = (_rs.get("steep_up_m", 0) + _rs.get("steep_down_m", 0)) - (_bs.get("steep_up_m", 0) + _bs.get("steep_down_m", 0))
            if _less_up < FLAT_MIN_GAIN_M and _less_steep < FLAT_MIN_STEEP_M:
                best = ref
    elif theme == "언덕":
        with_slope = [c for c in allowed if c.get("slope")]
        best = max(with_slope, key=lambda c: hill_gain(c, d_short)) if with_slope else ref
    elif theme == "바닷가" and base.get("coast_pct") is not None:
        def coast_score(c):
            detour = max(0.0, (c["distance_m"] - d_short) / max(d_short, 1.0) * 100.0)
            return c["coast_pct"] * 100.0 - detour * 0.3
        best = max(allowed, key=lambda c: (coast_score(c), -c["distance_m"]))
        if not stop_list and best is not ref and best["coast_pct"] < ref["coast_pct"] + 0.05:
            best = ref
    elif theme == "새로운길":
        fresh = [c for c in allowed if c is not base and c["overlap"] <= NEW_ROAD_MAX_OVERLAP]
        best = min(fresh, key=lambda c: (c["overlap"], -c["score"])) if fresh else (
            min(allowed, key=lambda c: c["overlap"]) if stop_list else ref)
    else:
        best = max(allowed, key=lambda c: (poi_score(c), -c["distance_m"]))
        if not stop_list and best is not ref and not (poi_score(best) > poi_score(ref) and len(best["pois"]) > len(ref["pois"])):
            best = ref
    has_alt = best is not base

    # 이유 문구
    diff = best["distance_m"] - d_short
    if stop_list:
        names = " → ".join(f"'{p['name']}'" for p in stop_list)
        reason = f"요청하신 {names}에 들렀다 가는 길입니다 ({_diff_text(diff)})."
        if multi:
            reason += f" 들를 곳을 지나는 길 중 {theme_name} 조건을 함께 가장 잘 맞추는 길이에요 ({multi_theme_detail(best, base, themes)})."
        elif theme == "안심": reason += f" 들를 곳을 지나는 길 중 안전 점수가 가장 높은 길이에요 ({best['score']}점)."
        elif theme == "새로운길": reason += f" 그중 최단 경로와 겹치는 구간이 가장 적은 길이에요 ({int(best['overlap'] * 100)}%)."
        elif theme == "평지" and best.get("slope"): reason += f" 그중 오르막이 가장 적은 길이에요 (오르막 총 {best['slope']['ascent_m']:.0f}m)."
        elif theme == "언덕" and best.get("slope"): reason += f" 그중 오르막이 가장 많은 길이에요 (오르막 총 {best['slope']['ascent_m']:.0f}m)."
        elif is_place_theme(theme):
            tw = _theme_word(theme)
            reason += f" 그중 길 주변에 {tw}{_josa_iga(tw)} 가장 많은 길이에요 ({len(best['pois'])}곳)."
        n_cmp = len([c for c in evals if c.get("forced")])
        if n_cmp > 1:
            reason += f" (들를 곳을 지나는 길 {n_cmp}개를 비교했어요)"
    elif multi:
        reason = ((f"비교한 길 {len(evals)}개 중 {theme_name} 조건을 함께 가장 잘 맞추는 길이에요. {_diff_text(diff)}. "
                   if has_alt else f"다른 길 {len(evals) - 1}개와 비교했지만, 지금 길이 {theme_name} 조건을 함께 가장 잘 맞춰요. ")
                  + f"({multi_theme_detail(best, base, themes)})")
    elif theme == "평지":
        bs, ss = best.get("slope"), base.get("slope")
        net_up = (bs["end_elev_m"] - bs["start_elev_m"]) if bs else 0
        if not bs:
            reason = "이 지역은 높이 자료가 없어 오르막을 비교하지 못했어요. 가장 빠른 길로 안내합니다."
        elif has_alt and ss:
            reason = (f"최단 경로보다 오르막이 {ss['ascent_m'] - bs['ascent_m']:.0f}m 적은 길이에요 "
                      f"(최단 경로 오르막 {ss['ascent_m']:.0f}m → 이 길 {bs['ascent_m']:.0f}m, {_diff_text(diff)}).")
        else:
            reason = (f"다른 길 {len(evals) - 1}개와 비교했지만, 지금 길이 오르막이 가장 적어요 (오르막 총 {bs['ascent_m']:.0f}m)."
                      if len(evals) > 1 else f"오르막 총 {bs['ascent_m']:.0f}m인 길이에요.")
        if bs and net_up >= 15:
            reason += (f" 도착지가 출발지보다 약 {net_up:.0f}m 높아서 오르막을 완전히 피할 수는 없어요. "
                       f"그중 가장 덜 가파른 길이에요 (가장 가파른 곳 {bs['max_up_pct']:.0f}%).")
    elif theme == "언덕":
        bs, ss = best.get("slope"), base.get("slope")
        if not bs:
            reason = "이 지역은 높이 자료가 없어 오르막을 비교하지 못했어요. 가장 빠른 길로 안내합니다."
        elif has_alt and ss:
            reason = (f"최단 경로보다 오르막이 {bs['ascent_m'] - ss['ascent_m']:.0f}m 많은 길이에요 "
                      f"(최단 경로 오르막 {ss['ascent_m']:.0f}m → 이 길 {bs['ascent_m']:.0f}m, 가장 가파른 곳 {bs['max_up_pct']:.0f}%, {_diff_text(diff)}).")
        else:
            reason = (f"다른 길 {len(evals) - 1}개와 비교했지만, 지금 길이 오르막이 가장 많아요 (오르막 총 {bs['ascent_m']:.0f}m)."
                      if len(evals) > 1 else f"오르막 총 {bs['ascent_m']:.0f}m인 길이에요.")
        if bs and bs["ascent_m"] < 15:
            reason += " 이 근처는 땅이 평평한 편이라 오르막이 많은 길이 별로 없어요."
    elif theme == "빠른길":
        reason = "가장 빠른 길을 선택했습니다." if not has_alt else f"피하고 싶은 도로를 빼고 가장 빠른 길입니다 ({_diff_text(diff)})."
    elif theme == "안심":
        reason = (f"최단 경로보다 안전 점수가 {best['score'] - base['score']:.1f}점 높은 길입니다 "
                  f"({_bright_gain_text(best, base)})." if has_alt else
                  f"다른 길 {len(evals) - 1}개와 비교했지만, 지금 길의 안전 점수가 가장 높습니다 ({base['score']}점)." if len(evals) > 1 else
                  "다른 길을 찾지 못해 최단 경로를 안내합니다.")
        # [2026-11-28] 무작위 1,200쌍으로 재 보니 어두운 구간이 있는 길의 62%는 더 밝은 길이 없었음(읍·면은 69%).
        #  그때 '밝은 길'이라는 이름만 보고 밝다고 오해하지 않게, 더 밝은 길이 없었다는 것과 남은 어두운 구간을 분명히 말함
        _dk = int((best.get("sub_scores") or {}).get("dark_m") or 0)
        #  [같은 날 고침] 실제 사이트에서 제주시청→탑동광장을 해 보니, 비교한 길 가운데 가장 짧은 길이 가장 밝기도 해서(어두운 구간 66m)
        #  '못 찾았어요'가 나왔음. 잘 찾은 길인데 나쁘게 읽힘 → 남은 어두운 구간이 길의 4분의 1 이상이고 200m 이상일 때만 그렇게 말하고,
        #  그보다 적으면 '가장 짧은 이 길이 점수도 가장 높아요'라고 말한 뒤 남은 어두운 구간만 덧붙임
        _len = float(best.get("distance_m") or 0) or 1.0
        if not has_alt and _dk >= 200 and _dk >= 0.25 * _len:
            reason = (f"주변에서 더 밝은 길을 찾지 못했어요. 가장 짧은 길로 안내하고, 어두운 구간 {_dk:,}m는 그대로 남아 있어요."
                      + (f" (다른 길 {len(evals) - 1}개와 비교함)" if len(evals) > 1 else ""))
        elif not has_alt and _dk >= 20:
            reason = ((f"비교한 길 {len(evals)}개 가운데 가장 짧은 이 길이 안전 점수도 가장 높아요 ({base['score']}점)." if len(evals) > 1 else
                       "다른 길을 찾지 못해 최단 경로를 안내합니다.") + f" 어두운 구간 {_dk:,}m가 남아 있어요.")
    elif theme == "바닷가" and best.get("coast_pct") is not None:
        bp, sp_ = int(round(best["coast_pct"] * 100)), int(round((base.get("coast_pct") or 0) * 100))
        reason = (f"길의 {bp}%가 바다에서 {COAST_NEAR_M:.0f}m 안이에요 (최단 경로는 {sp_}%, {_diff_text(diff)})." if has_alt else
                  (f"다른 길 {len(evals) - 1}개와 비교했지만, 지금 길이 바다에 가장 가까워요 (길의 {bp}%가 바다에서 {COAST_NEAR_M:.0f}m 안)." if bp
                   else "이 두 곳 사이에는 바다 옆으로 가는 길이 없어요. 가장 빠른 길로 안내합니다."))
        if best["pois"]: reason += f" 길 주변 해변·포구 {len(best['pois'])}곳."
    elif theme == "새로운길":
        reason = (f"평소 다니기 쉬운 최단 경로와 겹치는 구간이 {int(best['overlap'] * 100)}%뿐인 길이에요. "
                  f"{_diff_text(diff)}." if has_alt else
                  "최단 경로와 충분히 다른 길을 찾지 못했어요. 이 근처는 길이 단순한 편이라 최단 경로를 안내합니다.")
    else:
        if has_alt:
            reason = f"최단 경로보다 {diff:,}m 돌아가지만, 길 주변 {target_word} 수가 {len(best['pois']) - len(base['pois'])}곳 더 많은 길입니다."
        elif base["pois"]:
            reason = (f"다른 길 {len(evals) - 1}개와 비교했지만, 지금 길 주변에 {target_word}{_josa_iga(target_word)} 가장 많습니다 ({len(base['pois'])}곳)."
                      if len(evals) > 1 else f"길 주변에 {target_word}{_josa_iga(target_word)} {len(base['pois'])}곳 있는 최단 경로입니다.")
        else:
            reason = f"경로 주변(100m 안)에서 {target_word}{_josa_eulreul(target_word)} 찾지 못해 가장 빠른 길로 안내합니다."
    if avoid and best["avoided_hit"]:
        reason += f" (피하고 싶은 도로({', '.join(avoid)})를 완전히 피하는 길은 찾지 못했어요.)"

    # 경로 바로 옆에 원하는 장소가 없으면 가장 가까운 곳 '들렀다 가기' 제안
    nearby = None
    if theme not in POI_LESS_THEMES and not best["pois"] and not stop_list:
        items = probe_items or fetch_time_aware_active_pois_parallel(p_short, theme, radius_m=1000, sample_m=1000.0)[0]
        near = pois_near_route(p_short, items, max_m=1000.0)
        if near:
            nb = min(near, key=lambda p: p["_dist"])
            via = _route(s_info, e_info, 0, f"{nb['lng']},{nb['lat']}")
            extra_m = int(via[1] - d_short) if via[0] else None
            extra_min = max(1, int(math.ceil((via[2] - t_short_sec) / 60.0))) if via[0] else None
            nearby = {"name": nb.get("name"), "category": nb.get("category"), "address": nb.get("address"),
                      "lat": nb["lat"], "lng": nb["lng"], "xy": f"{nb['lat']:.6f},{nb['lng']:.6f}",
                      "dist_from_route_m": int(nb["_dist"]), "extra_m": extra_m, "extra_min": extra_min, "count_within_1km": len(near)}
            more = f", 들렀다 가면 약 {extra_min}분({extra_m:,}m) 더 걸립니다" if extra_m is not None else ""
            reason = (f"경로 바로 옆(100m 안)에는 {target_word}{_josa_iga(target_word)} 없습니다. "
                      f"가장 가까운 곳은 '{nb.get('name')}'(경로에서 약 {int(nb['_dist'])}m)이고{more}.")
        else:
            reason = f"경로에서 1km 안에는 {target_word}{_josa_iga(target_word)} 없어서 가장 빠른 길로 안내합니다."

    _mark("고르기")
    stops_info = _stops_with_hours(stop_list)
    _mark("영업시간")
    for c in evals:
        cand_log.append({"name": c["name"], "dist": c["distance_m"], "lamps_per_km": c["lamps_per_km"], "pois": len(c["pois"]),
                         "score": c["score"], "overlap": c.get("overlap"), "avoided": c["avoided_hit"],
                         "ascent": (c.get("slope") or {}).get("ascent_m"), "multi": c.get("multi_score"),
                         "status": "채택" if c is best else "후보"})
    if best["distance_m"] > WALK_WARN_M:
        notice = f"걷기엔 먼 편입니다 ({best['distance_m']/1000:.1f}km, 약 {best['time_min']}분). 버스 이용도 고려해 보세요."
    elif best["distance_m"] < SHORT_ROUTE_M:
        # [2026-11-26] 아주 짧은 길은 가로등 한두 개로 점수가 크게 달라져서, 점수를 그대로 믿지 않도록 알림
        notice = f"{best['distance_m']}m밖에 안 되는 아주 짧은 길이라, 안전 점수는 참고만 해 주세요 (가로등 한두 개 차이로 점수가 크게 바뀌어요)."
    if best.get("engine"):
        notice = f"{notice} {ENGINE_NOTE}" if notice else ENGINE_NOTE
    _res = _build_result(request, t0, query, s_info, e_info, theme, theme_name, best, reason, notice, "route",
                         base if has_alt else None, has_alt, nearby, probe_source, probe_info, stops_info, include_map, cand_log)
    if isinstance(_res, dict) and _res.get("success"):
        _te = getattr(_req_state, "tmap_err", None) or {}
        # 이 길을 누가 계산했는지 (own = 자체 엔진, kakao = 티맵이 안 돼서 카카오, tmap). [2026-11-26 밤] 카카오가 계산한 길도 'tmap' 이라고 적혔음
        _res["route_engine"] = ("own" if (best.get("engine") or (_te.get("engine_walk") and not _te.get("kakao_walk"))) else
                                ("kakao" if _te.get("kakao_walk") else "tmap"))
    if getattr(_req_state, "lab", None) and isinstance(_res, dict) and _res.get("success"):
        # [2026-11-26] 실험용 요청에는 어떤 후보를 비교했고 무엇을 골랐는지 함께 줌 (점수는 모든 후보를 같은 기준으로 매긴 것)
        _res["lab"] = {"mode": _req_state.lab, "engine_ready": road_engine.ENGINE.ready, "chosen": best.get("name"),
                       "candidates": [{"name": c.get("name"), "distance_m": c["distance_m"], "score": c["score"], "lamps_per_km": c["lamps_per_km"],
                                       "dark_m": (c.get("sub_scores") or {}).get("dark_m"), "is_shortest": bool(c.get("is_shortest")),
                                       "allowed": any(c is a for a in allowed), "engine_ms": (c.get("engine") or {}).get("ms")} for c in evals]}
    return _res


def _no_road_near(info):
    """자체 도로망에서 이 지점 300m 안에 걷는 길이 하나도 없으면 True (도로망을 못 읽었으면 None)"""
    try:
        eng = road_engine.ENGINE
        if not eng.ready: return None
        return eng._snap(info["lat"], info["lng"])[0] is None
    except Exception:
        return None


def _no_route_text(s_info, e_info, why=""):
    """[2026-11-26] 길을 못 받았을 때 보여 줄 말. 예전엔 'Tmap ... (JSONDecodeError)' 같은 개발자용 글자가 그대로 나갔음.
    바다 위·산속처럼 근처에 걷는 길이 없는 곳이면 그 점을 짚어 줌"""
    if "횟수를 모두" in str(why):
        return "오늘은 길찾기 요청이 많아서 더 계산하지 못했어요. 내일 다시 해 주세요."
    off = [lab for lab, info in (("출발지", s_info), ("도착지", e_info)) if _no_road_near(info)]
    if off:
        return (f"{'와 '.join(off)} 근처(300m 안)에 걸을 수 있는 길이 없어요. 바다 위나 산속을 찍은 것 같아요. "
                "길가의 건물이나 가게, 정류장으로 다시 골라 주세요.")
    return "두 곳 사이에 걸어갈 수 있는 길을 찾지 못했어요. 출발지나 도착지를 길가의 건물·가게·정류장으로 바꿔서 다시 해 주세요."


def _stops_with_hours(stop_list):
    out, keys_log = [], []
    got = _parallel([(lambda q=p: tmap_poi_hours(q["name"], q["lat"], q["lng"])) for p in stop_list])
    for p, (hours, keys) in zip(stop_list, got):
        keys_log.append(keys)
        out.append({"name": p["name"], "lat": p["lat"], "lng": p["lng"], "address": p.get("address"), "hours": hours,
                    "query": p.get("query"), "exact": p.get("exact", True)})
    _req_state.hours_keys = keys_log
    return out


def _plan_loop(request, t0, query, s_info, theme, theme_name, stop_list, loop_minutes, variant, avoid, include_map, themes=None,
               same_place=False):
    """[수정 2026-10-15 #28] 산책 모드: 출발지에서 출발해 출발지로 돌아오는 한 바퀴 코스"""
    themes = themes or [theme]
    multi = len(themes) > 1
    minutes = int(max(LOOP_MIN_MIN, min(LOOP_MAX_MIN, loop_minutes or LOOP_DEFAULT_MIN)))
    target = minutes * WALK_SPEED_M_PER_MIN
    R = target / 4.1          # 출발지·경유지 2곳을 잇는 삼각형 모양이 실제 길로 약 4.1R 정도가 됨
    S = (s_info["lat"], s_info["lng"])
    probe_source, probe_items, probe_info, err = _prepare_custom_theme(theme, S[0], S[1])
    if err: return err

    jobs = []
    if stop_list:
        ordered = [(p["lat"], p["lng"]) for p in _order_stops(S, stop_list, S)]
        jobs += [("들를곳경유", [S] + ordered + [S], None)]
        # 들를 곳만 찍고 같은 길로 돌아오지 않도록, 옆쪽 지점을 하나 더 넣어 한 바퀴 모양을 만듦
        far = max(ordered, key=lambda p: haversine_distance(S[0], S[1], p[0], p[1]))
        b0 = _bearing(S, far)
        d0 = max(200.0, min(haversine_distance(S[0], S[1], far[0], far[1]), R * 1.6))
        for side in (60, -60):
            w = _offset_point(S[0], S[1], b0 + side, d0 * 0.7)
            jobs.append((f"들를곳경유(한바퀴{'+' if side > 0 else '-'})", [S] + ordered + [w, S], None))
    else:
        bearings = LOOP_BEARING_SETS[int(variant or 0) % len(LOOP_BEARING_SETS)]
        if "평지" in themes:
            cb = contour_bearing(S[0], S[1], R)     # 높이가 거의 안 바뀌는 방향(등고선 방향)으로 먼저 돌아봄
            if cb is not None:
                v = int(variant or 0)
                bearings = tuple(round(cb + 30 * v + off) % 360 for off in (0, 180, 90))
        for b in bearings:
            w1, w2 = _offset_point(S[0], S[1], b - 35, R), _offset_point(S[0], S[1], b + 35, R)
            jobs.append((f"{_dir_name(b)} 한 바퀴", [S, w1, w2, S], b))
        if "바닷가" in themes:
            anchors = []
            for q in ("해변", "포구", "해안"):
                for p in _kakao_keyword_wide(q, S[0], S[1], radius_m=int(min(20000, R * 2.2))):
                    txt = (p.get("full_category") or "") + (p.get("name") or "")
                    if any(w in txt for w in ("해수욕장", "해변", "포구", "항구", "등대", "해안", "바다")):
                        anchors.append(p)
            seen = []
            for a in sorted(anchors, key=lambda p: haversine_distance(S[0], S[1], p["lat"], p["lng"])):
                if all(haversine_distance(a["lat"], a["lng"], q["lat"], q["lng"]) > 400 for q in seen):
                    seen.append(a)
                if len(seen) >= 2: break
            for a in seen:
                b = _bearing(S, (a["lat"], a["lng"]))
                d = min(haversine_distance(S[0], S[1], a["lat"], a["lng"]), R * 1.6)
                w2 = _offset_point(S[0], S[1], b + 45, d * 0.8)
                jobs.append((f"바닷가({a['name']}) 한 바퀴", [S, (a["lat"], a["lng"]), w2, S], b))
            # [2026-11-05] 진짜 해안선으로 만든 후보: 가장 가까운 바다로 가서 해안을 따라 양쪽 방향으로 한 바퀴
            c0 = coast_near(S[0], S[1], R * 1.6)
            if c0:
                d0 = c0[2]
                along = max(300.0, (target - 2 * d0) * 0.45)       # 해안을 따라 갈 거리 (나머지는 오가는 길)
                ring = coast_ring_points(c0[0], c0[1], along * 0.7, along * 1.1)
                if ring:
                    b_in = _bearing((c0[0], c0[1]), S)            # 바다에서 육지(출발지) 쪽 방향
                    for side in (90, -90):                         # 해안을 따라 왼쪽·오른쪽
                        want = (b_in + side) % 360
                        pick = min(ring, key=lambda p: abs(((p[2] - want + 180) % 360) - 180))
                        if abs(((pick[2] - want + 180) % 360) - 180) > 60: continue
                        jobs.append((f"해안 따라 {_dir_name(pick[2])} 한 바퀴", [S, (c0[0], c0[1]), (pick[0], pick[1]), S], _bearing(S, (pick[0], pick[1]))))

    # [수정 2026-10-24] 정해진 시간 안에 받은 코스만 비교 (하나도 없으면 첫 코스까지는 기다림)
    _req_state.tmap_err = {}
    got = _parallel([(lambda pts=pts: _route_points(pts, 0)) for nm, pts, b in jobs], workers=6,
                    deadline=_budget_left(t0, keep=ROUTE_EVAL_RESERVE_S), fail=(None, 0, 0, [], []), min_done=1)
    raw = [_cand(nm, r, bearing=b) for (nm, pts, b), r in zip(jobs, got) if r[0]]
    if not raw:
        why = _last_tmap_error() or "알 수 없는 원인"
        if _no_road_near(s_info):
            return {"success": False, "no_route": True, "detail": why,
                    "error": "출발지 근처(300m 안)에 걸을 수 있는 길이 없어요. 바다 위나 산속을 찍은 것 같아요. 길가의 건물이나 가게, 정류장으로 다시 골라 주세요."}
        return {"success": False, "no_route": True, "detail": why, "error": "산책 코스를 만들지 못했어요. 출발지를 큰길 근처로 바꿔서 다시 해 주세요."}

    kept = []
    for c in sorted(raw, key=lambda c: c["name"]):
        if not any(c["poly"] == k["poly"] for k in kept): kept.append(c)
    evals = _evaluate(kept, theme)
    in_range = [c for c in evals if 0.6 * target <= c["distance_m"] <= 1.5 * target] or evals
    allowed = [c for c in in_range if not _avoids(c, avoid)] or in_range
    max_pk = max([c["pois_per_km"] for c in allowed] + [0.01])
    def _climb(c):
        s = c.get("slope") or {}
        return s.get("ascent_m", 0.0) + 0.3 * s.get("steep_up_m", 0) + 5.0
    min_climb = min(_climb(c) for c in allowed)
    max_climb = max(_climb(c) for c in allowed)
    def _theme_s(c, t, fit):
        if t in ("안심", "새로운길"): return c["score"]
        if t == "빠른길": return fit * 100
        if t == "평지": return 100.0 * min_climb / _climb(c) if c.get("slope") else 0.0
        if t == "언덕": return 100.0 * _climb(c) / max_climb if c.get("slope") else 0.0
        if t == "바닷가" and c.get("coast_pct") is not None: return c["coast_pct"] * 100.0
        return c["pois_per_km"] / max_pk * 100
    for c in allowed:
        c["retrace"] = round(_retrace_ratio(c["polyline"]), 3)
        # [2026-11-26] 시간 맞춤은 거리 대신 '걷는 시간'으로 (60분을 부탁했는데 신호 대기 등으로 68분짜리가 '딱 맞는 코스'로 나왔음)
        fit = 1.0 - min(1.0, abs(c["time_min"] - minutes) / float(minutes))
        base_s = sum(_theme_s(c, t, fit) for t in themes) / len(themes)     # 여러 개 골랐으면 평균
        # 산책은 '같은 길로 되돌아오지 않는 것'이 중요해서 되돌아오는 비율도 크게 반영 (테마 50% · 시간 맞춤 25% · 한 바퀴 모양 25%)
        c["loop_score"] = round(base_s * 0.5 + fit * 100 * 0.25 + (1 - c["retrace"]) * 100 * 0.25, 1)
    best = max(allowed, key=lambda c: c["loop_score"])

    tw = _theme_word(theme)
    _off_min = abs(best["time_min"] - minutes)
    head = ((f"{minutes}분 산책 코스예요. " if _off_min < 5 else
             f"원하신 {minutes}분과 조금 다른 약 {best['time_min']}분 코스예요 (주변 길 모양에 맞춰 만들어서 딱 맞추기 어려워요). ") +
            (f"들를 곳({', '.join(p['name'] for p in stop_list)})을 지나 " if stop_list else
             f"출발지에서 {_dir_name(best['bearing'])} 방향으로 " if best.get("bearing") is not None else "") +
            f"한 바퀴 돌아오는 {best['distance_m']:,}m(약 {best['time_min']}분) 코스입니다.")
    if multi:
        parts = []
        for t in themes:
            if t == "안심": parts.append(f"안전 점수 {best['score']}점")
            elif t in ("평지", "언덕") and best.get("slope"): parts.append(f"오르막 총 {best['slope']['ascent_m']:.0f}m")
            elif t == "바닷가" and best.get("coast_pct") is not None: parts.append(f"길의 {int(round(best['coast_pct'] * 100))}%가 바다 옆")
            elif is_place_theme(t): parts.append(f"길 주변 {t.split(':', 1)[-1]} {len(best['pois'])}곳")
        tail = f" 비교한 코스 {len(allowed)}개 중 {theme_name} 조건을 함께 가장 잘 맞추는 코스예요" + (f" ({', '.join(parts)})." if parts else ".")
    elif theme == "안심":
        tail = f" 비교한 코스 {len(allowed)}개 중 안전 점수가 가장 높아요 ({best['score']}점)."
    elif theme == "평지":
        tail = (f" 비교한 코스 {len(allowed)}개 중 오르막이 가장 적어요 (오르막 총 {best['slope']['ascent_m']:.0f}m)." if best.get("slope")
                else " 이 지역은 높이 자료가 없어 오르막을 비교하지 못했어요.")
    elif theme == "언덕":
        tail = (f" 비교한 코스 {len(allowed)}개 중 오르막이 가장 많아요 (오르막 총 {best['slope']['ascent_m']:.0f}m, 가장 가파른 곳 {best['slope']['max_up_pct']:.0f}%)."
                if best.get("slope") else " 이 지역은 높이 자료가 없어 오르막을 비교하지 못했어요.")
    elif theme == "바닷가" and best.get("coast_pct") is not None:
        bp = int(round(best["coast_pct"] * 100))
        tail = (f" 비교한 코스 {len(allowed)}개 중 바다에 가장 가까운 코스예요 (길의 {bp}%가 바다에서 {COAST_NEAR_M:.0f}m 안)." if bp
                else " 이 근처에는 바다 옆으로 도는 길이 없어서, 비교한 코스 중 가장 걷기 좋은 코스를 골랐어요.")
    elif theme == "바닷가":
        tail = (f" 길 주변에 해변·포구 같은 바닷가 장소가 {len(best['pois'])}곳 있어요." if best["pois"]
                else " 근처에 바닷가 장소가 없어서, 비교한 코스 중 가장 걷기 좋은 코스를 골랐어요.")
    elif theme in POI_LESS_THEMES:
        tail = f" 비교한 코스 {len(allowed)}개 중 시간에 가장 잘 맞고 같은 길로 되돌아오는 구간이 적은 코스예요."
    else:
        tail = f" 길 주변에 {tw}{_josa_iga(tw)} {len(best['pois'])}곳 있어요."
    if best["retrace"] > 0.4:
        tail += " 일부 구간은 갔던 길로 되돌아와요."
    tail += " 다른 방향 코스를 원하면 '다른 코스'라고 말해 주세요."
    notice = None
    if _off_min / float(minutes) > 0.3:
        notice = f"원하신 {minutes}분과 차이가 큰 코스예요 (약 {best['time_min']}분). 주변 길 모양 때문에 딱 맞는 코스를 만들기 어려웠어요."
    if same_place:      # [2026-11-26] 예전엔 아무 말 없이 산책 코스로 바뀌었음
        _sp = f"출발지와 도착지가 같은 곳이라, {minutes}분 동안 한 바퀴 도는 산책 코스로 안내했어요."
        notice = f"{_sp} {notice}" if notice else _sp

    stops_info = _stops_with_hours(stop_list)
    cand_log = [{"name": c["name"], "dist": c["distance_m"], "score": c["score"], "pois": len(c["pois"]),
                 "retrace": c.get("retrace"), "loop_score": c.get("loop_score"), "ascent": (c.get("slope") or {}).get("ascent_m"),
                 "status": "채택" if c is best else "후보"} for c in evals]
    return _build_result(request, t0, query, s_info, dict(s_info), theme, theme_name, best, head + tail, notice, "loop",
                         None, True, None, probe_source, probe_info, stops_info, include_map, cand_log,
                         loop={"minutes": minutes, "target_m": int(target), "variant": int(variant or 0),
                               "direction": (_dir_name(best["bearing"]) if best.get("bearing") is not None else None),
                               "retrace_pct": int(best.get("retrace", 0) * 100), "compared": len(allowed)})


ROUTE_BUDGET_S = float(os.environ.get("ROUTE_BUDGET_S", "2.6"))      # [추가 2026-10-24] 길찾기 전체 목표 시간 (PlayMCP: 3초 안)
ROUTE_EVAL_RESERVE_S = float(os.environ.get("ROUTE_EVAL_RESERVE_S", "0.9"))   # 후보 평가·설명 만들기에 남겨 둘 시간
ROUTE_MIN_WAIT_S = 0.8          # 아무리 늦어도 후보 경로는 이만큼은 기다림 (안 그러면 늘 최단 경로만 나옴)

def _budget_left(t0, keep=0.0):
    """목표 시간까지 남은 초 (keep 만큼은 뒤 단계용으로 남김)"""
    return max(ROUTE_MIN_WAIT_S, ROUTE_BUDGET_S - keep - (datetime.now() - t0).total_seconds())

def _timing_summary():
    lst = list(getattr(_req_state, "timing", None) or []) + [("끝", datetime.now())]
    return {f"{i}.{b[0]}": round((b[1] - a[1]).total_seconds(), 2) for i, (a, b) in enumerate(zip(lst, lst[1:]), 1)}

def _spread_picks(pois, total_m, k=6):
    """길 주변 장소 중 '가는 길 내내 고르게' k곳 (출발 쪽에만 몰리지 않게 구간을 나눠 각 구간에서 길에 가장 가까운 곳)"""
    if not pois: return []
    k = min(k, len(pois)); total_m = max(total_m, 1)
    bins = [[] for _ in range(k)]
    for p in pois:
        along = p.get("_order", 0) * 20.0
        bins[min(k - 1, int(along / total_m * k))].append(p)
    out = [min(b, key=lambda p: p.get("_dist", 0)) for b in bins if b]
    if len(out) < k:      # 비어 있는 구간이 있으면 남은 것 중 길에 가까운 순으로 채움
        rest = sorted([p for p in pois if p not in out], key=lambda p: p.get("_dist", 0))
        out += rest[:k - len(out)]
    out.sort(key=lambda p: p.get("_order", 0))
    return [{**{kk: vv for kk, vv in p.items() if not kk.startswith('_')},
             "along_m": int(p.get("_order", 0) * 20), "off_route_m": int(p.get("_dist", 0))} for p in out]


# ===========================================================================
# [추가 2026-11-05] 러닝 코스 — 해안을 따라 긴 코스(마라톤·하프·10km 등)를 한 번에 만들기
#  - 걷기 길은 5km가 넘으면 버스로 넘기지만, '러닝 코스'를 고르면 제한 없이(최대 RUN_MAX_M) 만듦
#  - 해안선 뼈대(coast_ring.py, Natural Earth 공개 자료)를 따라 약 3km마다 중간 지점을 두고,
#    중간 지점은 그때그때 근처 포구·항·해수욕장으로 붙인 뒤(검색 결과는 저장하지 않음)
#    티맵 걷기 길로 조각마다 계산해서 하나로 이어 붙임
#  - 결과: 총거리(목표 거리에 맞춰 자름), 오르막 합계, 5km·하프·풀 지점, 어두운 긴 구간, 물 보충할 편의점
# ===========================================================================
from coast_ring import COAST as _COAST_RAW

RUN_WORDS = ("러닝", "런닝", "마라톤", "달리기", "조깅", "뛰기", "뛸 ", "러너")
RUN_DEFAULT_M = 10000.0
RUN_MIN_M, RUN_MAX_M = 3000.0, 50000.0
RUN_ANCHOR_GAP_M = 3000.0      # 해안선 위에서 중간 지점 간격 (실제 길은 이보다 조금 김)
RUN_ROAD_FACTOR = 1.12          # 해안선 뼈대보다 실제 길이 긴 정도 (넉넉히 잡고 마지막에 목표 거리에서 자름)
RUN_COAST_NEAR_M = 4000.0       # 출발·도착이 해안에서 이보다 멀면 안내만
RUN_PACE_MIN_PER_KM = 6.5       # 시간 예상용 (천천히 달리기 기준)
_ISLAND_C = (33.37, 126.55)


def _densify_ring(pts, step_m=100.0):
    out, cum = [], [0.0]
    n = len(pts)
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        d = haversine_distance(a[0], a[1], b[0], b[1])
        k = max(1, int(d // step_m))
        for j in range(k):
            p = (a[0] + (b[0] - a[0]) * j / k, a[1] + (b[1] - a[1]) * j / k)
            if out: cum.append(cum[-1] + haversine_distance(out[-1][0], out[-1][1], p[0], p[1]))
            out.append(p)
    total = cum[-1] + haversine_distance(out[-1][0], out[-1][1], out[0][0], out[0][1])
    return out, np.asarray(cum), total

_RING, _RING_CUM, _RING_LEN = _densify_ring(_COAST_RAW)
_RING_TREE = cKDTree([to_meters(a, b) for a, b in _RING])


def _ring_pos(lat, lng):
    """해안선 위 가장 가까운 지점의 위치(뼈대 시작점부터 시계 방향 m)와 해안까지 거리(m)"""
    d, i = _RING_TREE.query(to_meters(lat, lng))
    return float(_RING_CUM[i]), float(d)

def _ring_at(s):
    s = s % _RING_LEN
    i = int(np.searchsorted(_RING_CUM, s, side="right") - 1)
    return _RING[max(0, min(i, len(_RING) - 1))]


def _parse_run(purpose):
    """'러닝 코스 42km', '하프 마라톤', '마라톤 반시계' 등 → {target_m, direction, label} 또는 None"""
    w = str(purpose or "").strip()
    if not w or not any(k in w + " " for k in RUN_WORDS) and "하프" not in w and "풀코스" not in w:
        return None
    target, explicit = None, True
    m = re.search(r'(\d+(?:\.\d+)?)\s*(km|㎞|키로|킬로|k\b|K\b)', w)
    if m:
        target = float(m.group(1)) * 1000.0
    elif "하프" in w:
        target = 21097.5
    elif "풀코스" in w or "풀 코스" in w:
        target = 42195.0
    elif "마라톤" in w and "미니" not in w:      # '마라톤 코스 짜줘' → 풀코스로 보되, 도착지가 있으면 거리는 따지지 않음
        target, explicit = 42195.0, False
    direction = "ccw" if any(k in w for k in ("반시계", "서쪽으로", "왼쪽으로", "반대 방향", "반대로")) else (
        "cw" if any(k in w for k in ("시계", "동쪽으로", "오른쪽으로")) else None)
    if target is not None:
        target = max(RUN_MIN_M, min(RUN_MAX_M, target))
    oneway = any(k in w for k in ("편도", "한 방향", "한방향", "쭉 가", "돌아오지"))
    return {"target_m": target, "direction": direction, "raw": w, "oneway": oneway, "explicit": explicit}


def _run_anchor_place(pt):
    """해안선 위 지점 근처의 포구·항·해수욕장 (길 위에 있는 곳이라 티맵 길이 해안로를 타게 됨). 없으면 섬 안쪽으로 조금 옮긴 점"""
    cands = []
    for q in ("포구", "해수욕장"):
        pois, _, ok = fetch_kakao_poi_worker(pt[0], pt[1], 1800, {"type": "keyword", "query": q, "label": "해안"})
        for p in pois or []:
            nm = p.get("name") or ""
            good = nm.endswith(("포구", "항", "해수욕장", "해변", "방파제", "등대"))
            d = haversine_distance(pt[0], pt[1], p["lat"], p["lng"])
            cands.append(((0 if good else 1), d, p))
    if cands:
        cands.sort(key=lambda x: (x[0], x[1]))
        _, d, p = cands[0]
        if d <= 1800:
            return {"name": p["name"], "lat": p["lat"], "lng": p["lng"], "snapped": True}
    cp = coast_near(pt[0], pt[1], 1500.0)          # 높이 자료의 진짜 해안선이 있으면 그 점
    if cp:
        return {"name": None, "lat": cp[0], "lng": cp[1], "snapped": False}
    # 바다 위일 수 있으니 섬 가운데 쪽으로 300m 옮김
    b = _bearing(pt, _ISLAND_C)
    lat, lng = _offset_point(pt[0], pt[1], b, 300.0)
    return {"name": None, "lat": lat, "lng": lng, "snapped": False}


def _cut_polyline(poly, cut_m):
    """경로를 출발 후 cut_m 에서 자름 → (잘린 경로, 끝점)"""
    out, acc = [list(poly[0])], 0.0
    for a, b in zip(poly, poly[1:]):
        d = haversine_distance(a[0], a[1], b[0], b[1])
        if acc + d >= cut_m:
            f = (cut_m - acc) / max(d, 1e-6)
            p = [a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f]
            out.append(p)
            return out, p
        out.append(list(b)); acc += d
    return out, list(poly[-1])

def _point_at(poly, at_m):
    return _cut_polyline(poly, at_m)[1]

def _fmt_km(m):
    return f"{m / 1000:.1f}km"

def _run_label(m):
    if abs(m - 42195) < 1: return "풀코스(42.195km)"
    if abs(m - 21097.5) < 1: return "하프(21.1km)"
    return f"{m / 1000:g}km"

def _fmt_hm(minutes):
    h, mm = divmod(int(round(minutes)), 60)
    return f"{h}시간 {mm}분" if h else f"{mm}분"


def _run_leg(a, b):
    """러닝 코스의 한 조각. 해안 자료가 있으면 '조각 가운데에서 가장 가까운 바닷가'를 지나는 길도 받아서
    바다에 더 가까운 쪽을 고름 (너무 돌아가면 원래 길). 돌려주는 값은 _route_points 와 같음"""
    pa, pb = (a["lat"], a["lng"]), (b["lat"], b["lng"])
    jobs = [lambda: _route_points([pa, pb], search_option=0)]
    mid = ((pa[0] + pb[0]) / 2, (pa[1] + pb[1]) / 2)
    cp = coast_near(mid[0], mid[1], 900.0) if (COAST_TREE is not None and a.get("coastal")) else None
    if cp:
        jobs.append(lambda: _route_points([pa, (cp[0], cp[1]), pb], search_option=0))
    got = _parallel(jobs, fail=(None, 0, 0, [], []))
    base = got[0]
    if len(got) < 2 or not got[1][0]: return base
    if not base[0]: return got[1]
    alt = got[1]
    if alt[1] > base[1] * 1.3 + 300 or _retrace_ratio(alt[0]) > 0.15: return base     # 많이 돌아가거나 갔던 길을 되짚으면 원래 길
    cb, ca = coast_share(base[0]) or 0.0, coast_share(alt[0]) or 0.0
    return alt if ca > cb + 0.1 else base


def _plan_run(request, t0, query, s_info, e_info, run, include_map):
    """러닝 코스
       - 해안 코스: 해안선을 따라 약 3km마다 포구·해수욕장을 이어 한 줄로 (도착지가 없으면 기본은 '반환점 왕복')
       - 해안에서 먼 출발·도착: 두 곳을 잇는 길 (5km 제한 없음, 더 평평한 길로)"""
    _req_state.budget_s = 14.0          # 긴 코스라 주변 장소 검색 시간을 넉넉히 (보통 길찾기는 2.6초)
    S = (s_info["lat"], s_info["lng"])
    s0, s_off = _ring_pos(*S)
    raw_w = run.get("raw", "")
    want_coast = any(k in raw_w for k in ("해안", "바다", "바닷"))
    target = run.get("target_m")
    E = (e_info["lat"], e_info["lng"]) if e_info is not None else None
    e0, e_off = (_ring_pos(*E) if E else (None, 0.0))
    inland = E is not None and not want_coast and (s_off > 1500 or e_off > 1500)
    if E is None and s_off > RUN_COAST_NEAR_M:
        return {"success": False, "error": (f"'{s_info['name']}'은(는) 바다에서 약 {s_off / 1000:.1f}km 떨어져 있어요. 도착지만 없을 때는 해안을 따라 코스를 만들어요. "
                                             f"도착지를 함께 알려 주거나(그 사이 길로 코스를 만듦), 해안 가까운 곳(포구·해수욕장 등)을 출발지로 알려 주세요.")}
    if E is not None and not inland and (s_off > RUN_COAST_NEAR_M or e_off > RUN_COAST_NEAR_M):
        inland = True
    out_back = E is None and not run.get("oneway")
    direction = run.get("direction") or "cw"
    marks, turn = [], None

    if inland:
        # ── 해안에서 먼 두 곳: 두 곳을 잇는 길 중 더 평평한 길 ──
        got = _parallel([lambda: _route(s_info, e_info, search_option=0), lambda: _route(s_info, e_info, search_option=30)],
                        fail=(None, 0, 0, [], []))
        ok = [r for r in got if r[0]]
        if not ok:
            why = _last_tmap_error() or "알 수 없는 원인"
            return {"success": False, "no_route": True, "detail": why, "error": _no_route_text(s_info, e_info, why)}
        def _ascent(r):
            sl = route_slope(r[0]); return (sl or {}).get("ascent_m", 0.0) + r[1] * 0.002
        poly, dist, tsec, roads, steps = min(ok, key=_ascent)
        if dist > RUN_MAX_M * 1.1:      # [2026-11-26] 해안 코스에만 있던 길이 한도를 이쪽에도 (시험에서 50km 넘는 '러닝 코스'가 나왔음)
            return {"success": False, "error": f"두 곳을 이으면 약 {dist / 1000:.0f}km라 너무 길어요 ({RUN_MAX_M / 1000:.0f}km까지). 도착지를 더 가깝게 정해 주세요."}
        poly = list(poly); dist = float(dist); roads = list(roads); steps = list(steps)
        direction_txt = "두 곳을 잇는 길"
    else:
        if E is not None:
            cw = (e0 - s0) % _RING_LEN
            ccw = _RING_LEN - cw
            direction = run.get("direction") or ("cw" if cw <= ccw else "ccw")
            arc = cw if direction == "cw" else ccw
            if arc * RUN_ROAD_FACTOR > RUN_MAX_M * 1.1:
                return {"success": False, "error": f"해안을 따라가면 약 {arc * RUN_ROAD_FACTOR / 1000:.0f}km라 너무 길어요 ({RUN_MAX_M / 1000:.0f}km까지). 도착지를 더 가깝게 정해 주세요."}
        else:
            target = target or RUN_DEFAULT_M
            go = target / 2 if out_back else target          # 왕복이면 반만 가서 돌아옴
            arc = go / RUN_ROAD_FACTOR * 1.1 + 2 * RUN_ANCHOR_GAP_M      # 넉넉히 → 나중에 자름
        sign = 1.0 if direction == "cw" else -1.0
        n_mid = max(0, int(arc // RUN_ANCHOR_GAP_M))
        gap = arc / (n_mid + 1) if E is not None else RUN_ANCHOR_GAP_M
        ring_pts = [_ring_at(s0 + sign * gap * (k + 1)) for k in range(n_mid if E is not None else n_mid + 1)]
        _mark("러닝-중간 지점 정하기")
        anchors = _parallel([(lambda p=p: _run_anchor_place(p)) for p in ring_pts],
                            fail={"name": None, "lat": None, "lng": None, "snapped": False})
        anchors = [a for a in anchors if a and a.get("lat") is not None]
        clean = []
        for a in anchors:
            prev = clean[-1] if clean else {"lat": S[0], "lng": S[1]}
            if haversine_distance(prev["lat"], prev["lng"], a["lat"], a["lng"]) < 800: continue
            clean.append({**a, "coastal": True})
        if E is not None and clean and haversine_distance(clean[-1]["lat"], clean[-1]["lng"], E[0], E[1]) < 800:
            clean.pop()
        _mark("러닝-포구 찾기")
        pts = ([{"name": s_info["name"], "lat": S[0], "lng": S[1], "coastal": s_off <= 1500}] + clean +
               ([{"name": e_info["name"], "lat": E[0], "lng": E[1], "coastal": True}] if E is not None else []))
        if len(pts) < 2:
            return {"success": False, "error": "러닝 코스를 만들 지점을 찾지 못했어요. 출발지를 바꿔 보세요."}
        legs = _parallel([(lambda a=a, b=b: _run_leg(a, b)) for a, b in zip(pts, pts[1:])], workers=5, fail=(None, 0, 0, [], []))
        _mark("러닝-조각 길 계산")
        poly, dist, tsec, roads, steps = [], 0.0, 0.0, [], []
        for i, ((lp, ld, lt, lr, ls), b) in enumerate(zip(legs, pts[1:])):
            if not lp:
                if dist == 0 or E is not None:
                    why = _last_tmap_error() or "알 수 없는 원인"
                    return {"success": False, "no_route": True, "detail": why,
                            "error": ("오늘은 길찾기 요청이 많아서 더 계산하지 못했어요. 내일 다시 해 주세요." if "횟수를 모두" in str(why) else
                                      f"러닝 코스의 {i + 1}번째 구간에서 이어지는 길을 찾지 못했어요. 출발지나 도착지를 조금 바꿔서 다시 해 주세요.")}
                break      # 목표 거리만 맞추면 되는 경우: 받은 데까지만 씀
            poly += (lp if not poly else lp[1:])
            dist += ld; tsec += lt
            roads += [r for r in lr if r not in roads]
            steps += ls
            marks.append({"name": b["name"], "lat": b["lat"], "lng": b["lng"], "at_m": int(dist)})
        direction_txt = "시계 방향" if direction == "cw" else "반시계 방향"

    # ── 목표 거리에 맞추기 (도착지가 없을 때) ──
    cut_note = None
    if E is None:
        go = target / 2 if out_back else target
        if dist > go:
            poly, endp = _cut_polyline(poly, go)
            tsec *= go / max(dist, 1); dist = go
            marks = [m for m in marks if m["at_m"] < go - 300]
        else:
            endp = poly[-1]
            cut_note = f"해안 길을 {dist / 1000:.1f}km까지만 이어서 " + ("반환점까지 " if out_back else "") + f"목표보다 짧아요."
        near = marks[-1]["name"] if marks and marks[-1]["name"] else None
        if out_back:
            turn = {"name": "반환점" + (f" ({near} 지난 곳)" if near else ""), "near": near, "lat": endp[0], "lng": endp[1], "at_m": int(dist)}
            back = [list(p) for p in reversed(poly[:-1])]
            poly = poly + back
            tsec *= 2; dist *= 2
            steps = steps + [{"text": "반환점에서 돌아서 왔던 길로 그대로 돌아가기", "lat": endp[0], "lng": endp[1]}]
            marks.append({"name": "반환점", "lat": endp[0], "lng": endp[1], "at_m": turn["at_m"]})
            e_info = dict(s_info)
            direction_txt = ("시계 방향" if direction == "cw" else "반시계 방향") + "으로 갔다가 같은 길로 돌아오는 왕복"
        else:
            end_name = (_run_label(target) + " 지점" + (f" ({near} 지난 곳)" if near else "")) if not cut_note else (near or f"{dist / 1000:.1f}km 지점")
            e_info = {"name": end_name, "lat": endp[0], "lng": endp[1]}
            direction_txt += " 편도"
    elif target and run.get("explicit", True) and abs(dist - target) > 500:
        cut_note = f"이 두 곳을 이으면 {dist / 1000:.1f}km예요 (말한 {_run_label(target)}와 다름)."
    dist = float(dist)

    # ── 평가: 가로등·어두운 구간·높낮이·편의점·화장실·안전시설 ──
    half_poly = poly[: len(poly) // 2 + 1] if out_back else poly        # 왕복은 같은 길이라 가는 길만 검색
    safety_pool, pool_lower = build_poi_pool([half_poly], "안심", radius_m=300, sample_m=700.0)
    _mark("러닝-편의점·안전시설")
    dense = resample_polyline_at_intervals(poly, 20.0)
    l_cnt = get_unique_lamps_count(dense)
    darks = find_dark_sections(poly, dist)
    near_all = pois_near_route(poly, safety_pool, max_m=150)
    sp = [p for p in near_all if p.get("_dist", 999) <= SAFETY_SCORE["facility_near_m"]]
    sps = safe_paths_near_route(dense)
    score, sub = calculate_safety_score(dist, l_cnt, sp, sps, sum(d["end_m"] - d["start_m"] for d in darks))
    _, mean_safe, min_safe, safe_name = analyze_safe_paths_continuous(dense)
    slope = route_slope(poly)
    cpct = coast_share(poly)
    _mark("러닝-평가")

    cum = [0.0]
    for a, b in zip(dense, dense[1:]): cum.append(cum[-1] + haversine_distance(a[0], a[1], b[0], b[1]))
    tree = cKDTree([to_meters(a, b) for a, b in dense])
    def along_all(p, max_m=150):
        """경로 위 여러 번 지나는 곳(왕복)도 모두: 그 장소에서 max_m 안인 경로 지점들의 위치(m), 2km 넘게 떨어진 것만 따로"""
        idx = sorted(tree.query_ball_point(to_meters(p["lat"], p["lng"]), r=max_m))
        out = []
        for i in idx:
            if not out or cum[i] - out[-1] > 2000: out.append(cum[i])
        return out
    def spaced(items, min_gap):
        hits = sorted([(at, p) for p in items for at in along_all(p)], key=lambda x: x[0])
        out, last = [], -10**9
        for at, p in hits:
            if at - last >= min_gap:
                out.append({"name": p["name"], "at_m": int(at), "lat": p["lat"], "lng": p["lng"]}); last = at
        return out, hits
    stores = [p for p in near_all if "편의점" in str(p.get("category", "")) or any(k in str(p.get("name", "")) for k in ("CU", "GS25", "세븐일레븐", "이마트24", "편의점"))]
    water, store_hits = spaced(stores, 2500)
    gaps, prev = [], 0
    for at, _ in store_hits + [(dist, None)]:
        if at - prev >= 7000: gaps.append({"start_m": int(prev), "end_m": int(at)})
        prev = max(prev, at)
    toilet_ds = LOCAL_POI.get("toilet")
    toilets = []
    if toilet_ds:
        cand = {}
        for lat, lng in dense[:: 10]:            # 200m마다 반경 200m 안의 공중화장실
            for i in toilet_ds["tree"].query_ball_point(to_meters(lat, lng), r=200):
                cand[i] = toilet_ds["items"][i]
        toilets, _ = spaced(list(cand.values()), 2000)
    long_dark = [{"start_m": d["start_m"], "end_m": d["end_m"]} for d in darks if d["end_m"] - d["start_m"] >= 1000]
    dark_m = sum(d["end_m"] - d["start_m"] for d in darks)
    km_marks = []
    for k in range(5000, int(dist), 5000):
        p = _point_at(poly, k); km_marks.append({"label": f"{k // 1000}km", "at_m": k, "lat": p[0], "lng": p[1]})
    if dist >= 21097.5 + 200:
        p = _point_at(poly, 21097.5); km_marks.append({"label": "하프", "at_m": 21098, "lat": p[0], "lng": p[1]})
    km_marks.sort(key=lambda x: x["at_m"])
    steep = []
    if slope and slope.get("profile"):
        prof = slope["profile"]
        for (d1, z1), (d2, z2) in zip(prof, prof[1:]):
            if d2 > d1 and (z2 - z1) / (d2 - d1) * 100 >= 6 and z2 - z1 >= 6:
                steep.append({"at_m": int(d1), "rise_m": round(z2 - z1, 1), "pct": round((z2 - z1) / (d2 - d1) * 100, 1)})

    run_info = {
        "kind": ("inland" if inland else "out_back" if out_back else "one_way"),
        "target_m": int(target) if target else None, "distance_m": int(dist), "direction": direction_txt,
        "turn": turn, "pace_min_per_km": RUN_PACE_MIN_PER_KM, "run_time_text": _fmt_hm(dist / 1000 * RUN_PACE_MIN_PER_KM),
        "run_time_min": int(round(dist / 1000 * RUN_PACE_MIN_PER_KM)),
        "legs": [{"name": m["name"] or "해안 지점", "at_m": m["at_m"]} for m in marks],
        "km_marks": km_marks, "water": water, "toilets": toilets, "toilet_source": "제주시 공중화장실 공공데이터 (서귀포시 자료는 아직 없음)" if toilet_ds else None,
        "store_gaps": gaps, "long_dark": long_dark,
        "dark_pct": int(round(dark_m / max(dist, 1) * 100)), "stores_on_route": len(store_hits), "stores_lower_bound": pool_lower,
        "coast_pct": (int(round(cpct * 100)) if cpct is not None else None),
        "steep": steep[:5], "note": cut_note,
        "anchor_rule": ("출발지와 도착지를 잇는 티맵 걷기 길 중 오르막이 적은 길" if inland else
                        "해안선(Natural Earth 공개 자료)을 따라 약 3km마다 근처 포구·해수욕장을 이어 티맵 걷기 길로 계산"
                        + (", 조각마다 바다에 더 가까운 길을 고름(높이 자료의 해안선)" if COAST_TREE is not None else "")),
    }
    best = {"name": "러닝", "polyline": poly, "distance_m": int(dist), "time_min": int(math.ceil(tsec / 60.0)),
            "road_names": roads, "steps": steps, "lamps_per_km": round(l_cnt / max(dist / 1000.0, 0.05), 1),
            "pois": [], "pois_per_km": 0, "is_poi_lower_bound": pool_lower, "mean_safe_dist": mean_safe, "min_safe_dist": min_safe,
            "safe_name": safe_name, "score": score, "sub_scores": sub, "safety_pois": sp, "safe_paths": sps,
            "dark_sections": darks, "slope": slope, "coast_pct": cpct}
    lvl = (slope or {}).get("level")
    n_mid_named = len([m for m in marks if m["name"] and m["name"] != "반환점"])
    reason = (f"{_fmt_km(dist)} 러닝 코스 ({direction_txt}"
              + (f", 중간 지점 {n_mid_named}곳" if not inland and n_mid_named else "") + ")"
              + (f", 오르막 합계 {slope['ascent_m']:.0f}m·{lvl}" if slope else "")
              + (f", 길의 {run_info['coast_pct']}%가 바다 옆" if run_info["coast_pct"] is not None and not inland else ""))
    query = {**query, "end": (query.get("end") or ""), "end_xy": (query.get("end_xy") or "")}
    res = _build_result(request, t0, query, s_info, e_info, "안심", "러닝 코스", best, reason, cut_note, "route",
                        None, False, None, None, None, [], include_map, [])
    res["run"] = run_info
    title = (f"[{s_info['name']}] 출발·도착 왕복 러닝 코스 {_fmt_km(dist)}" if out_back
             else f"[{s_info['name']}] ➔ [{e_info['name']}] 러닝 코스 {_fmt_km(dist)}")
    res["recommended_route"]["title"] = title
    if include_map and "map_data" in res:
        res["map_data"]["run"] = {**run_info, "legs": [{"name": m["name"] or "해안 지점", "at_m": m["at_m"], "lat": m["lat"], "lng": m["lng"]} for m in marks]}
        res["map_data"]["title"] = title.replace("[", "").replace("]", "").replace(" ➔ ", " → ")
        res["map_data"]["theme_name"] = "러닝 코스"
    return res


# (이름, 위도, 경도, 반경 m) — 공공 가로등·보안등 자료에 안쪽 조명이 없는 것을 직접 확인한 광장
# [2026-11-28] 밤 위성 밝기와 견줘 보니(데이터 검증 탭) '어두움'으로 계산됐는데 위성에서는 가장 밝게 나온 곳 가운데
#   경기장·공항·항구 옆이 있었음 → 그런 시설 근처의 어두운 구간에는 '시설 조명은 자료에 없다'고 따로 알려 줌.
#   가로등 수나 점수는 고치지 않음 (근거 없는 숫자를 넣지 않기 위해). 근거: 탑동광장 = 자료에서 100m 안 0개 직접 확인,
#   제주종합경기장 = 로드뷰로 옆길 확인 + 밤 위성, 나머지 = 밤 위성(한 칸 약 500m)에서 최대 밝기
# (이름, 위도, 경도, 반경 m, 어떤 조명인지)
NO_LAMP_DATA_SPOTS = [("탑동광장", 33.51804, 126.52653, 350.0, "광장 안"),
                      ("제주종합경기장", 33.4971, 126.5137, 400.0, "경기장이 따로 단"),
                      ("제주월드컵경기장", 33.2465, 126.5090, 400.0, "경기장이 따로 단"),
                      ("제주국제공항", 33.5071, 126.4934, 800.0, "공항이 따로 단"),
                      ("제주항", 33.5200, 126.5400, 600.0, "항구가 따로 단")]

def _facility_near(coords):
    """어두운 구간의 점들 가운데 하나라도 위 시설의 반경 안이면 (이름, 어떤 조명인지), 아니면 None"""
    for nm, la, ln, r, what in NO_LAMP_DATA_SPOTS:
        if any(haversine_distance(la, ln, p[0], p[1]) <= r for p in (coords or [])):
            return nm, what
    return None

def _data_gap_notice(darks, distance_m):
    """길의 절반 넘게 어두운 구간이고 그 구간이 위 광장 근처면 알림 문구, 아니면 None"""
    try:
        dark_m = sum(max(0, d.get("end_m", 0) - d.get("start_m", 0)) for d in (darks or []))
        if not darks or dark_m < 0.5 * max(1, distance_m or 1):
            return None
        for d in darks:
            hit = _facility_near(d.get("coords"))
            if hit:
                return (f"{hit[0]} 근처는 실제보다 어둡게 계산됐을 수 있어요. 공공 가로등·보안등 자료만 쓰는데, "
                        f"{hit[1]} 조명은 그 자료에 들어 있지 않아요.")
        # [2026-11-26] 읍면·해안·섬처럼 공공 가로등 자료에 등이 적은 곳: 점수가 0점에 가깝게 나오는데 이유를 알려 주지 않았음
        return ("이 길은 절반 넘게 '어두운 구간'으로 계산됐어요. 공공 가로등·보안등 자료에 등록된 등이 적은 곳이에요. "
                "실제로 어두울 수 있으니 밤에는 조심하고, 가게 불빛처럼 자료에 없는 조명은 점수에 들어가지 않아요.")
    except Exception as ex:
        print(f"⚠️ 자료 한계 알림 실패: {ex}")
    return None

def _build_result(request, t0, query, s_info, e_info, theme, theme_name, best, reason, notice, mode,
                  base, has_alt, nearby, probe_source, probe_info, stops_info, include_map, cand_log, loop=None):
    if getattr(_req_state, "substitute_note", None):
        reason = f"{reason} ({_req_state.substitute_note})"
    clean_steps = tidy_steps(best.get("steps", []))
    darks = best.get("dark_sections", [])
    for _d in darks:      # [2026-11-28] 시설 근처의 어두운 구간에는 시설 이름을 붙여 화면이 '시설 조명은 자료에 없음'을 그 구간에 보여 주게 함
        _hit = _facility_near(_d.get("coords"))
        if _hit: _d["facility"] = _hit[0]
    # [추가 2026-11-19] 자료의 한계 알림: 광장 안 조명은 공공 가로등·보안등 자료에 없음(탑동광장은 100m 안에 0개).
    #   길의 절반 넘게 '어두운 구간'으로 나오고 그 구간이 광장 근처면, 실제보다 어둡게 계산됐을 수 있다고 알려 줌
    #   (점수는 고치지 않음 — 근거 없는 숫자를 넣지 않기 위해)
    _gap = _data_gap_notice(darks, best.get("distance_m"))
    if _gap:
        notice = f"{notice} {_gap}" if notice else _gap
    # [2026-11-23] 티맵이 길을 주지 못해 카카오맵 도보 길찾기로 계산한 경우, 그렇게 했다고 알려 줌
    if (getattr(_req_state, "tmap_err", None) or {}).get("kakao_walk"):
        _kw = "티맵 길찾기가 응답하지 않아 카카오맵 도보 길찾기로 계산한 길이에요."
        notice = f"{notice} {_kw}" if notice else _kw
    if (getattr(_req_state, "tmap_err", None) or {}).get("engine_walk"):
        _ew = "티맵·카카오 길찾기가 응답하지 않아, 자체 길찾기 엔진으로 계산한 길이 들어 있어요 (도로망 © OpenStreetMap). 횡단보도·인도는 현장에서 확인해 주세요."
        notice = f"{notice} {_ew}" if notice else _ew
    s_enc, e_enc = urllib.parse.quote(s_info['name']), urllib.parse.quote(e_info['name'])
    kmap_url = f"https://map.kakao.com/link/from/{s_enc},{s_info['lat']},{s_info['lng']}/to/{e_enc},{e_info['lat']},{e_info['lng']}"
    # [수정 2026-10-15 #26] 지도 링크에는 '검색 조건'만 담고, 페이지를 열 때 다시 계산함 (서버에 검색 결과를 저장하지 않음)
    map_url = f"{PUBLIC_BASE_URL or str(request.base_url).rstrip('/')}/map?" + urllib.parse.urlencode({k: v for k, v in query.items() if v not in ("", None)})

    def _place(p):
        return {"name": p.get("name"), "category": p.get("category"), "kind": p.get("kind"), "url": p.get("url"),
                "address": p.get("address"), "lat": p["lat"], "lng": p["lng"]}

    try:
        # [수정 2026-10-15 #39] 공개 서버에서는 사용자가 입력한 장소를 파일에 남기지 않음 (ROUTE_DEBUG_LOG=0)
        if os.environ.get("ROUTE_DEBUG_LOG", "0") != "1":     # [2026-11-02] 기본은 끔 (켤 때만 ROUTE_DEBUG_LOG=1)
            raise StopIteration
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "route_debug_log.jsonl"), "a", encoding="utf-8") as fp:
            fp.write(json.dumps({"time": t0.strftime("%H:%M"), "mode": mode, "start_input": query.get("start"), "end_input": query.get("end"),
                                 "theme": theme, "candidates": cand_log, "probe": {"source": probe_source, **(probe_info or {})},
                                 "stop_hours_found": [bool(s.get("hours")) for s in stops_info],
                                 "tmap_detail_keys": getattr(_req_state, "hours_keys", [])}, ensure_ascii=False) + "\n")
    except StopIteration:
        pass
    except Exception as e:
        print(f"⚠️ 디버그 로그 저장 실패: {e}")

    title = (f"[{s_info['name']}] 출발·도착 {theme_name} 산책" if mode == "loop" else f"[{s_info['name']}] ➔ [{e_info['name']}] {theme_name}")
    slope = best.get("slope")
    base_slope = base.get("slope") if base else None
    elevation = ({**{k: v for k, v in slope.items() if k != "profile"}, "summary": slope_text(slope),
                  "shortest_ascent_m": (base_slope or {}).get("ascent_m")} if slope else None)
    # [추가 2026-10-21] 지나가는 동네의 관광 지표 (제주관광빅데이터플랫폼) — 출발·가운데·도착 지점 기준
    poly = best.get("polyline") or []
    pts = [(s_info["lat"], s_info["lng"])] + ([tuple(poly[len(poly) // 2][:2])] if poly else []) + [(e_info["lat"], e_info["lng"])]
    try:
        tourism_ctx = tourism_data.route_context(pts)
    except Exception as ex:
        print(f"⚠️ 관광 데이터 붙이기 실패: {ex}")
        tourism_ctx = None
    result = {
        "success": True, "mode": mode, "map_url": map_url, "nearby_suggestion": nearby, "place_source": probe_source,
        "tourism_context": tourism_ctx,
        "request_time": t0.strftime("%H:%M"), "purpose_theme": theme_name, "theme_key": theme,
        "has_alternative_route": has_alt, "selection_reason": reason, "distance_notice": notice,
        "processing_time_sec": round((datetime.now() - t0).total_seconds(), 2),
        "timing": _timing_summary(),
        "loop": loop, "stops": stops_info, "elevation": elevation,
        "spatial_stats": {
            "lamps_per_km": best["lamps_per_km"],
            "route_safe_paths_mean_dist": round(best["mean_safe_dist"], 1) if best["mean_safe_dist"] else None,
            "route_safe_paths_min_dist": round(best["min_safe_dist"], 1) if best["min_safe_dist"] else None,
            "route_safe_paths_nearest_name": best["safe_name"],
            "safety_total_score": best["score"], "safety_sub_scores": best["sub_scores"], "pois_per_km": best["pois_per_km"],
            "coast_pct": (int(round(best["coast_pct"] * 100)) if best.get("coast_pct") is not None else None)},
        "recommended_route": {
            "title": title, "distance_m": best["distance_m"], "time_min": best["time_min"],
            "main_roads": " ➔ ".join(best["road_names"]) if best.get("road_names") else "경유 도로명 없음",
            "steps": [st["text"] for st in clean_steps],
            "dark_sections": [{k: v for k, v in d.items() if k != "coords"} for d in darks],
            "kakao_map_url": kmap_url, "active_poi_count_total": len(best["pois"]),
            "is_poi_lower_bound": best["is_poi_lower_bound"],
            "theme_poi_gain": (len(best["pois"]) - len(base["pois"])) if base else 0,
            "active_places_sample": _spread_picks(best["pois"], best["distance_m"], 6)},
        "comparison_with_shortest": ({
            "shortest_distance_m": base["distance_m"], "shortest_time_min": base["time_min"],
            "distance_increase_rate": round(max(0.0, (best["distance_m"] - base["distance_m"]) / max(base["distance_m"], 1) * 100), 1),
            "distance_diff_m": best["distance_m"] - base["distance_m"],
            "safety_gain_lamps_per_km": round(best["lamps_per_km"] - base["lamps_per_km"], 1),
            "shortest_safety_score": base.get("score"), "shortest_lamps_per_km": base.get("lamps_per_km"),
            "shortest_dark_m": (base.get("sub_scores") or {}).get("dark_m"),
            "overlap_pct": int(best.get("overlap", 1.0) * 100)} if base else {}),
    }
    if include_map:
        result["map_data"] = {
            "mode": mode, "title": title.replace("[", "").replace("]", "").replace(" ➔ ", " → "),
            "theme_name": theme_name, "theme_key": theme, "reason": reason, "notice": notice, "loop": loop,
            "start": {"name": s_info['name'], "lat": s_info['lat'], "lng": s_info['lng']},
            "end": {"name": e_info['name'], "lat": e_info['lat'], "lng": e_info['lng']},
            "route": {"coords": best["polyline"], "distance_m": best["distance_m"], "time_min": best["time_min"],
                      "roads": best.get("road_names", [])},
            "shortest": ({"coords": base["polyline"], "distance_m": base["distance_m"], "time_min": base["time_min"]} if base else None),
            "steps": [{"text": st["text"], "lat": st.get("lat"), "lng": st.get("lng")} for st in clean_steps],
            "dark_sections": darks, "safety": {"score": best["score"], **best["sub_scores"]},
            "safety_places": [_place(p) for p in best.get("safety_pois", [])], "safe_paths": best.get("safe_paths", []),
            "theme_places": ([_place(p) for p in best["pois"][:300]] if theme not in POI_LESS_THEMES else []),
            "recommended_places": (_spread_picks(best["pois"], best["distance_m"], 6) if theme not in POI_LESS_THEMES else []),
            "stops": stops_info, "kakao_map_url": kmap_url, "nearby_suggestion": nearby, "source": probe_source,
            "elevation": ({**slope, "summary": slope_text(slope)} if slope else None),
            "shortest_elevation": ({k: v for k, v in base_slope.items() if k != "profile"} if base_slope else None),
            "query": query}
    return result

# [2026-11-23] 중국어권 관광객용 '하루 동선' 페이지(/zh)와 주소(/api/trip). 따로 둔 파일(trip_zh.py)에서 붙임 — 기존 기능은 그대로
try:
    import trip_zh
    trip_zh.register(app, sys.modules[__name__])
except Exception as _e:
    print(f"⚠️ [하루 동선] 붙이지 못했어요 (다른 기능은 그대로 동작): {type(_e).__name__}: {_e}")
#  (아래 MCP 가 '/' 에 붙기 전에 넣어야 /zh, /api/trip 이 먼저 잡힘)

# [수정 2026-10-15 #34] PlayMCP(카카오) 같은 원격 MCP용: 같은 서버의 /mcp 주소로 MCP 도구를 엶 (MCP_HTTP=1 일 때만)
#  - 내 PC의 Claude 앱은 지금처럼 mcp_server.py 를 직접 실행(stdio)하므로 영향 없음
#  - 서버 이름(Host)이 도메인이라 DNS rebinding 보호는 끔 (공개 서버이고, 키는 서버 안에만 있음)
if MCP_HTTP:
    os.environ.setdefault("FASTAPI_BASE_URL", f"http://127.0.0.1:{PORT}")
    import mcp_server as _mcp_module
    from mcp.server.transport_security import TransportSecuritySettings
    _MCP_SERVER = _mcp_module.mcp
    _MCP_APP = _MCP_SERVER.streamable_http_app(
        streamable_http_path="/mcp", stateless_http=os.environ.get("MCP_STATELESS", "1") == "1",   # [수정 2026-10-24] PlayMCP 가이드: 세션 없는 방식 권장
        json_response=os.environ.get("MCP_JSON", "1") == "1",
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    # [수정 2026-10-15 #37] 알림 전용 통로(GET /mcp, SSE)는 쓰지 않음 → 바로 405로 답함
    #  Render 같은 프록시가 열린 채로 기다리는 통로를 붙잡아 두면 PlayMCP가 다음 요청(도구 목록)을 못 보내고 끊었음
    @app.get("/mcp")
    def _mcp_no_stream():
        return JSONResponse({"jsonrpc": "2.0", "error": {"code": -32000, "message": "SSE stream not supported; use POST"}},
                            status_code=405, headers={"Allow": "POST, DELETE"})
    app.mount("/", _MCP_APP)      # 위에 만든 /, /map, /api/... 가 먼저이고, 나머지(/mcp)는 MCP 로

    # [수정 2026-10-15 #38] PlayMCP 연결 문제를 찾기 위한 기록: /mcp 로 온 요청의 종류와 응답을 짧게 로그에 남김
    #  (MCP_DEBUG=1 일 때만 켬. 사용자가 입력한 장소 등은 앞 300자만)
    if os.environ.get("MCP_DEBUG", "0") == "1":
        class _McpLog:
            def __init__(self, inner): self.inner = inner
            async def __call__(self, scope, receive, send):
                if scope.get("type") != "http" or not scope.get("path", "").startswith("/mcp"):
                    return await self.inner(scope, receive, send)
                body, chunks = b"", []
                async def recv():
                    nonlocal body
                    m = await receive()
                    if m.get("type") == "http.request": body += m.get("body", b"")
                    return m
                async def snd(m):
                    if m.get("type") == "http.response.start":
                        chunks.append(f"status={m.get('status')}")
                    await send(m)
                hdr = {k.decode(): v.decode() for k, v in scope.get("headers", []) if k.decode() in ("mcp-protocol-version", "user-agent")}
                try:
                    await self.inner(scope, recv, snd)
                finally:
                    # [2026-11-27] 예전엔 요청·응답 앞부분(사용자가 말한 장소 이름·좌표)이 서버 기록에 그대로 남았음 → 어떤 도구를 불렀는지만 적음
                    what = ""
                    try:
                        j = json.loads(body.decode("utf-8", "replace") or "{}")
                        if isinstance(j, dict):
                            what = str(j.get("method") or "")[:40]
                            if what == "tools/call":
                                what += ":" + str((j.get("params") or {}).get("name") or "")[:40]
                                _use_count("AI 도구 " + what.split(":", 1)[1][:24])      # [2026-11-27] 도구별 하루 호출 횟수
                    except Exception:
                        what = "?"
                    print(f"🔎 [MCP] {scope.get('method')} {scope.get('path')} {what} {chunks[0] if chunks else ''} 헤더={hdr}", flush=True)
        app.add_middleware(lambda inner: _McpLog(inner))
else:
    _MCP_SERVER = _MCP_APP = None

if __name__ == "__main__":
    import uvicorn
    # proxy_headers: Nginx·클라우드 뒤에서도 https 주소를 제대로 알아보게 함
    uvicorn.run(app, host=HOST, port=PORT, proxy_headers=True, forwarded_allow_ips="*")