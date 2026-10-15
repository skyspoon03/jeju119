---
title: Jeju SAFE-119
emoji: 🛡️
colorFrom: blue
colorTo: yellow
sdk: docker
app_port: 7860
pinned: false
short_description: 가로등·안전시설·높낮이로 고른 제주 걷기 길
---

# 제주 SAFE-119

제주 공공데이터로 걷기 길을 골라 주는 서비스예요. 일반 지도 앱은 가장 빠른 길만 알려주는데, 제주 SAFE-119는 길마다 가로등과 안전시설, 오르막을 따져 보고 사용자가 원하는 조건에 맞는 길을 골라요.

- **밝은 길**: 가로등·보안등 위치로 길의 밝기와 어두운 구간을 계산하고, 파출소·편의점·여성안심귀갓길을 더해 100점 만점 안전 점수를 매겨요.
- **평지 길**: 높이 자료(수치표고모델)로 오르막·내리막을 계산해요. 해외 서버에서는 Copernicus DEM, 한국 서버에서는 국토지리정보원 자료를 써요.
- **조건 섞기**: "밝은 길 + 평지 길"처럼 여러 조건을 함께 맞추는 길을 찾아요.
- **산책 코스와 들를 곳**: 출발지로 돌아오는 산책 코스를 만들고, 꼭 들를 가게를 넣은 길을 찾아요.
- **지도 페이지**: 카카오 지도 위에 경로를 보여 주고, "걷는 길 한 줄" 띠로 어두운 구간과 오르막을 한눈에 보여 줘요.

## 파일 구성

| 파일 | 하는 일 |
|---|---|
| `main.py` | 길찾기 서버 (FastAPI). 지도 페이지와 `/api/...` 를 제공하고, `MCP_HTTP=1` 이면 `/mcp` 도 엶 |
| `mcp_server.py` | Claude·PlayMCP 같은 AI가 쓰는 도구 3개 (`service_intro`, `find_places`, `calculate_context_route`) |
| `index.html` | 지도 페이지 |
| `dem_copernicus.py` | 해외 서버용 높이 지도 만들기 (유럽우주국 Copernicus DEM 30m). `Dockerfile` 이 서버를 만들 때 자동으로 실행 |
| `dem_prepare.py` | 국토지리정보원 높이 자료(.img)를 서버용 `jeju_dem.npz` 로 바꾸는 프로그램 (내 컴퓨터에서만 실행) |
| `*.csv`, `List.xls` | 가로등·보안등, 여성안심귀갓길, 공중화장실, 야외운동기구 등 공공데이터 |

## 내 컴퓨터에서 실행

1. `.env.example` 을 복사해 `.env` 로 바꾸고 키 3개를 넣어요.
2. `pip install -r requirements.txt`
3. `python main.py` → 브라우저에서 `http://127.0.0.1:8000/map`

## 서버에 올리기

`Dockerfile` 로 그대로 실행할 수 있어요. 서버 설정 화면의 **환경변수(Secrets)** 에 아래 값을 넣어요. 키는 절대 코드나 깃허브에 넣지 않아요.

| 이름 | 값 |
|---|---|
| `KAKAO_API_KEY`, `KAKAO_JS_KEY`, `TMAP_API_KEY` | 각 키 |
| `PUBLIC_BASE_URL` | 서버 주소 (예: `https://jeju119.example.com`) — 지도 링크에 쓰여요 |
| `MCP_HTTP` | `1` (PlayMCP용 `/mcp` 열기) |
| `TMAP_DAILY_LIMIT` | `900` (티맵 무료 한도 보호) |
| `TAGO_API_KEY` | 국토교통부 TAGO 버스노선정보 '일반 인증키' (버스 + 걷기 안내용, 없으면 그 기능만 꺼짐) |

올린 뒤에는 카카오 개발자 사이트 → 플랫폼 → Web → **사이트 도메인**에 서버 주소를 추가해야 지도가 떠요.

### 카카오 PlayMCP 등록

- MCP Endpoint: `https://서버주소/mcp` (Streamable HTTP)
- 인증: 없음 (키는 서버 안에만 있음)

## 높이 자료에 대해 (중요)

국토지리정보원 수치표고모델은 **측량성과**라서 허가 없이 해외로 내보내면 안 돼요 (공간정보관리법 제16조·제21조). 깃허브 서버도 해외라서 `jeju_dem.npz` 와 원본 `.img` 는 이 저장소에 올리지 않아요 (`.gitignore` 로 막아 둠).

- 해외 서버(Render)에서는 대신 **Copernicus DEM(GLO-30)** 을 서버를 만들 때 내려받아 써요. 누구나 무료로 쓸 수 있는 자료라 해외 서버에 있어도 괜찮아요. 건물·나무 높이가 섞인 자료라서, 좁게 솟은 부분(약 210m보다 좁은 것)은 깎아 내고 써요.
- 한국 서버에서는 `dem_prepare.py` 로 만든 국토지리정보원 파일을 `JEJU_DEM_PATH` 환경변수로 지정하면 그걸 써요.
- 높이 자료가 없으면 오르막·평지 기능만 꺼지고 나머지는 그대로 동작해요.
- 평지 길까지 쓰려면 **한국 안에 있는 서버**(교수님 서버 등)에 `jeju_dem.npz` 를 직접 복사해요.

## 데이터 출처와 이용 조건

저장소에 들어 있는 공공데이터는 모두 공공데이터포털에서 **"이용허락범위 제한 없음"** 으로 공개된 자료예요. 출처만 밝히면 가공(CSV 변환 등)과 상업적 이용이 모두 가능해요. (2026-10-15 확인)

| 파일 | 원본 데이터 (제공기관) | 이용허락범위 |
|---|---|---|
| `lamp1.csv` | [제주특별자치도 제주시_가로등현황](https://www.data.go.kr/data/15129786/fileData.do) (제주특별자치도 제주시) — 제주시에 요청해 받은 최신본 | 제한 없음 |
| `lamp2.csv` | [제주특별자치도 서귀포시_가로등 보안등 현황](https://www.data.go.kr/data/15129941/fileData.do) (제주특별자치도 서귀포시) | 제한 없음 |
| `경찰청 …여성안심귀갓길 위치_20240729.csv` | [경찰청 제주특별자치도경찰청_제주지역 여성안심귀갓길 위치](https://www.data.go.kr/data/15130721/fileData.do) (제주특별자치도경찰청) | 제한 없음 |
| `제주특별자치도 제주시_공중화장실_20251231.csv` | [제주특별자치도 제주시_공중화장실](https://www.data.go.kr/data/15110521/fileData.do) (제주특별자치도 제주시) | 제한 없음 |
| `제주도 야외운동기구 위치.csv` | [제주특별자치도_야외운동기구 위치](https://www.data.go.kr/data/15111400/fileData.do) (제주특별자치도) — 원본 SHP를 위도·경도 CSV로 변환 | 제한 없음 |

저장소에 넣지 않은 자료:
- Copernicus DEM GLO-30(해외 서버의 높이): © DLR e.V. 2010-2014 and © Airbus Defence and Space GmbH 2014-2018 provided under COPERNICUS by the European Union and ESA; all rights reserved. (무료, 상업적 이용 가능)
- 국토지리정보원 수치표고모델(높이): [국토교통부 국토지리정보원_DEM](https://www.data.go.kr/data/15059920/fileData.do) (공개 DEM, 90m) — 공공데이터포털 이용허락범위는 "제한 없음"이지만, 다운로드 때 공간정보관리법 제16조(측량성과 국외 반출 금지) 안내가 있어 해외 서버(깃허브 포함)에는 올리지 않음
- 유동인구 자료: 용량이 크고 길찾기에 쓰지 않음

길찾기·장소 검색은 티맵(SK open API)과 카카오 로컬 API를 사용하고, 그 결과는 저장하지 않아요.
