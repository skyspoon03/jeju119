import os
import sys
import requests
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

mcp = MCPServer("Jeju-SAFE-119", version="1.0.0",
                instructions="제주안심산책로(제주 SAFE-119) — 제주 걷기 길 추천 도구입니다. 처음이면 service_intro, 장소 확인은 find_places, 길찾기는 calculate_context_route, 걷기엔 멀거나 버스를 탈 때는 plan_bus_trip, 목적지가 애매하면(주변 바다, 애월 쪽 맛집, 숙소 근처 먹을 데) suggest_places 를 쓰세요.")
FASTAPI_BASE_URL = os.environ.get("FASTAPI_BASE_URL", "http://127.0.0.1:8000")   # 서버에 올릴 땐 환경변수로 바꿀 수 있음

THEME_LIST = ("빠른 길 / 밝은 길 / 새로운 길 / 바닷가 길 / 평지 길 / 언덕 길(오르막 많은 운동 길) / 옷가게가 많은 길 / 음식점이 많은 길 / "
              "관광지가 많은 길 / 카페가 많은 길 / 그 외(직접 말하기)")
THEME_CHOICES = THEME_LIST.replace(" / ", ", ")


# [수정 2026-10-15 #33] 처음 쓰는 사람(평가자 등)에게 서비스를 소개하는 도구
SERVICE_INTRO = """제주 SAFE-119 소개 (사용자에게 3~5줄로 쉽게 풀어서 전하세요. 표나 긴 목록은 쓰지 마세요)

한 줄 소개: 일반 지도 앱은 빠른 길만 알려주지만, 제주 SAFE-119는 제주 공공데이터로 길을 하나하나 따져 보고 원하는 조건에 맞는 걷기 길을 골라 줍니다.

할 수 있는 것:
1. 밝은 길 — 제주시·서귀포시 가로등·보안등 위치로 길의 밝기와 어두운 구간을 계산하고, 파출소·편의점·여성안심귀갓길을 더해 100점 만점 안전 점수를 매깁니다.
2. 평지 길 — 공개 높이 자료(수치표고모델)로 오르막·내리막을 계산해 덜 힘든 길을 고릅니다 (유모차·어르신과 걸을 때).
3. 조건 섞기 — "밝은 길 + 평지 길"처럼 여러 조건을 함께 고르면 둘 다 가장 잘 맞추는 길을 찾습니다. 카페·음식점·관광지·바닷가가 많은 길, 직접 말한 장소(예: 약국)가 많은 길도 됩니다.
4. 산책 코스 — 출발지로 돌아오는 30분 같은 산책 코스를 만들고, '다른 코스'로 방향을 바꿀 수 있습니다.
5. 꼭 들를 곳 — "동문시장에서 과일시루 사고 탑동 가기"처럼 들를 가게를 넣은 길을 찾고, 영업시간 정보가 있으면 알려 줍니다.
6. 버스 + 걷기 — 걷기엔 먼 곳은 탈 정류장까지 걷는 길 → 버스 번호 → 내릴 정류장 → 목적지까지 걷는 길을 한 번에 안내합니다. "○○번 타고 노형 가요"처럼 버스 번호만 말해도 어디서 내리면 되는지 알려 줍니다.
7. 목적지 추천 — "제주대에서 주변 바다", "애월 쪽 맛집", "숙소 근처 먹을 데"처럼 대충 말해도 후보를 골라 주고, 음식점은 가게가 몰려 있는 '음식점 거리'를 찾아 줍니다.
8. 지도 페이지 — 결과마다 지도 링크를 주고, 지도의 '걷는 길 한 줄' 띠에서 어두운 구간과 오르막을 한눈에 볼 수 있습니다.
9. 관광 데이터 — 제주관광빅데이터플랫폼 자료로 '밤에 관광객이 많이 가는 해변·시장'(밤 산책)과 '휠체어·유모차로 가기 좋은 무장애 관광지'를 추천하고, 길이 지나는 동네가 관광객에게 어떤 곳인지(방문 순위, 저녁 인기) 알려 줍니다.

시작 방법 예시 (하나를 골라 권하세요):
- "제주시외버스터미널에서 탑동광장까지 밝고 평평한 길로 가고 싶어"
- "제주시청에서 30분 산책 코스 추천해줘"
- "동문시장에서 과일시루 들렀다가 탑동 가는 길"
"""


@mcp.tool(title="제주 SAFE-119 소개", annotations=ToolAnnotations(title="제주 SAFE-119 소개", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False))
def service_intro() -> str:
    """[제주안심산책로] 제주안심산책로(제주 SAFE-119)가 무엇을 할 수 있는지 소개하는 도구입니다.

    이런 때 부르세요:
    - 이 대화에서 사용자가 처음 길안내·산책을 물어볼 때 (find_places 를 부르기 전에 한 번만)
    - 사용자가 "뭐 할 수 있어?", "이게 뭐야?", "어떻게 써?"처럼 물어볼 때
    받은 내용을 3~5줄로 쉽게 소개한 뒤, 사용자의 원래 질문을 이어서 처리하세요.
    (이미 이 대화에서 소개했다면 다시 부르지 마세요)
    """
    text = SERVICE_INTRO
    try:   # 높이 자료가 없는 서버(무료 해외 서버 등)에서는 평지 길을 소개하지 않음
        if not requests.get(f"{FASTAPI_BASE_URL}/api/status", timeout=5).json().get("elevation", True):
            text += "\n(참고: 이 서버에는 높이 자료가 연결되지 않아 지금은 '평지 길'과 오르막 정보를 쓸 수 없어요. 소개할 때 2번은 빼 주세요.)\n"
    except Exception:
        pass
    return text


# [수정 2026-10-14 #17 / 2026-10-15 #29] 경로를 찾기 전에 출발지·도착지·들를 곳 후보를 먼저 확인하는 도구
@mcp.tool(title="장소 후보 찾기", annotations=ToolAnnotations(title="장소 후보 찾기", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True))
def find_places(start: str, end: str = "", stops: str = "") -> str:
    """[제주안심산책로] 제주 길안내·산책을 시작할 때 '가장 먼저' 부르는 제주안심산책로 도구입니다. 장소를 어떤 곳으로 찾았는지 후보를 보여줍니다.

    사용 순서:
    0. 이 대화에서 처음 길안내를 하는 거라면, 먼저 service_intro 를 불러 서비스를 짧게 소개하세요 (대화당 한 번).
    1. 사용자가 출발지·도착지(산책이면 출발지만), 들를 곳을 말하면 이 도구를 먼저 부르세요.
       - 들를 곳: "동문시장에서 과일시루 사고 갈래"처럼 꼭 들르고 싶은 가게가 있으면 stops 에 넣으세요 (여러 곳은 쉼표로)
    2. 사용자에게 한 번에 가볍게 물어보세요:
       - "출발지는 ○○(주소), 도착지는 ○○(주소)로 찾았어요." (각 1번 후보, 들를 곳도 같이)
         다른 후보가 있으면 "혹시 다른 곳이면 알려주세요 (예: △△, □□)" 정도로 짧게 덧붙이기
       - 경로 종류를 아직 안 정했으면 "어떤 경로로 가고 싶으신가요?" 와 선택지:
         빠른 길 / 밝은 길 / 새로운 길 / 바닷가 길 / 평지 길 / 옷가게가 많은 길 / 음식점이 많은 길 / 관광지가 많은 길 / 카페가 많은 길 / 그 외(직접 말하기)
         (여러 개 함께 골라도 된다고 알려 주세요. 예: 밝은 길 + 평지 길)
       - 산책인데 시간을 안 말했으면 "몇 분 정도 걸을까요? (기본 30분)"도 같이
       여러 질문을 따로 하지 말고 한 메시지로 물어보세요.
    3. 사용자가 답하면 calculate_context_route 를 부르세요. 확인된 후보의 xy 값을 start_xy / end_xy / stops_xy 에 넣으세요.

    Args:
        start: 사용자가 말한 출발지 (장소 이름 또는 도로명 주소)
        end: 사용자가 말한 도착지. 산책(출발지로 돌아오기)이면 비워 두세요
        stops: 꼭 들르고 싶은 곳 이름 (여러 곳은 쉼표로, 예: "과일시루, 온누리약국"). 없으면 비워 두세요
    """
    try:
        res = requests.get(f"{FASTAPI_BASE_URL}/api/places", params={"start": start, "end": end, "stops": stops}, timeout=30).json()
    except Exception as e:
        return f"⚠ 백엔드 엔진(main.py) 호출 실패: {e}"

    def block(label, info):
        cands = info.get("candidates", [])
        if not cands:
            return f"{label} '{info.get('query')}': 제주에서 찾지 못했습니다. 사용자에게 근처 건물·가게 이름이나 도로명 주소를 물어보세요."
        lines = [f"{label} '{info.get('query')}' 후보:"]
        for i, c in enumerate(cands, 1):
            cat = f" [{c['category']}]" if c.get("category") else ""
            lines.append(f"   {i}. {c['name']}{cat} - {c.get('address', '')} (xy={c['xy']})")
        return "\n".join(lines)

    parts = [block("출발지", res.get("start", {}))]
    if res.get("end"): parts.append(block("도착지", res["end"]))
    else: parts.append("도착지: 없음 → 출발지로 돌아오는 산책 코스로 안내하면 됩니다.")
    for i, st in enumerate(res.get("stops", []) or [], 1):
        parts.append(block(f"들를 곳 {i}", st))
    return ("\n\n".join(parts) + "\n\n→ 1번 후보로 진행할지와 함께, 경로 종류를 아래 목록 그대로 보여 주고 고르게 하세요 (산책이면 시간도):\n"
            "   " + THEME_LIST + "\n   (여러 개 함께 골라도 돼요. 예: 밝은 길 + 카페가 많은 길)\n"
            "⚠️ 사용자가 고르기 전에는 calculate_context_route 를 부르지 마세요. 밤이라서 밝은 길, 가까워서 빠른 길처럼 "
            "AI가 마음대로 정하지 마세요. 사용자가 처음부터 경로 종류를 말했다면 묻지 않아도 됩니다.")


# [수정 2026-10-14 #6 / 2026-10-15] 도구 설명에 사용 순서를 적음. AI는 이 설명을 읽고 그 순서대로 사용자와 대화함
@mcp.tool(title="제주 걷기 길·산책 코스 추천", annotations=ToolAnnotations(title="제주 걷기 길·산책 코스 추천", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True))
def calculate_context_route(start: str, end: str = "", purpose: str = "", start_xy: str = "", end_xy: str = "",
                            stops_xy: str = "", stops_name: str = "", minutes: int = 0, variant: int = 0,
                            avoid_roads: str = "", via_xy: str = "", via_name: str = "") -> str:
    """[제주안심산책로] 제주 보행 경로(출발 → 도착)와 산책 코스(출발지로 돌아오는 한 바퀴)를 추천하고 설명하는 제주안심산책로 도구입니다.
    Tmap 보행자 도로망과 제주 공공데이터(가로등·보안등, 여성안심귀갓길, 주변 업종)를 분석합니다.

    사용 순서:
    1. 먼저 find_places 로 장소 후보를 확인하고, 위치 확인과 경로 종류를 한 메시지로 물어보세요.
       선택지: 빠른 길 / 밝은 길 / 새로운 길 / 바닷가 길 / 평지 길 / 옷가게가 많은 길 / 음식점이 많은 길 / 관광지가 많은 길 / 카페가 많은 길 / 그 외(직접 말하기)
    ⚠️ purpose(경로 종류)는 사용자가 직접 말하거나 고른 것만 넣으세요. 시간대(밤)·거리·상황을 보고 AI가 마음대로
       '밝은 길', '빠른 길'로 정하지 마세요. 아직 안 골랐다면 선택지 목록을 보여 주고 먼저 물어보세요.
    2. 이 도구를 부르는 방법:
       - 일반 길안내: start, end, purpose 와 확인된 start_xy / end_xy
       - 산책(같은 곳으로 돌아오기, "30분 산책", "한 바퀴"): end 는 비우고 minutes 에 걸을 시간(분, 기본 30)을 넣으세요
         · 사용자가 "다른 코스", "다른 방향"을 원하면 같은 값에 variant 를 1, 2, 3 … 으로 올려서 다시 부르세요
       - 들를 곳이 있으면: stops_xy (여러 곳은 '|'로, 예 "33.51,126.52|33.50,126.51") 와 stops_name (같은 순서, '|'로)
         · 순서는 서버가 덜 돌아가는 순서로 알아서 정합니다
       - 새로운 길: "평소 안 가본 길", "색다른 길"이면 purpose="새로운 길". 사용자가 평소 다니는 도로를 말하면 avoid_roads 에 (쉼표로)
       - 바닷가 길: "바다 보면서", "해안 따라"면 purpose="바닷가 길"
       - 평지 길: "오르막 없는 길", "언덕 피해서", "유모차·어르신이랑 편하게"면 purpose="평지 길" (오르막이 가장 적은 길)
       - 언덕 길: "평지가 아닌 길", "오르막 많은 길", "운동 삼아 걷고 싶어"면 purpose="언덕 길" (오르막이 가장 많은 길, 평지 길과는 함께 못 고름)
         · 높낮이 자료가 아직 없으면 도구가 '지원하지 않는다'고 답합니다. 그때는 그대로 전하세요
       - 여러 조건을 함께 원하면 '+'로 이어서 넣으세요 (최대 3개). 예: "밝고 오르막 없는 길" → purpose="밝은 길 + 평지 길"
         · '장소가 많은 길'(음식점·카페·관광지·옷가게·바닷가·그 외)은 한 번에 하나만 섞을 수 있어요 (예: "평지 길 + 카페가 많은 길" 가능)
       사용자가 '그 외'를 고르면 어떤 장소가 많은 길을 원하는지 물어본 뒤, 그 장소 이름을 purpose에 넣으세요. (예: "약국", "꽃집")
       - 음식 종류: "뜨끈한 국물 요리", "국밥", "고기", "회", "냉면", "분식"처럼 말하면 그 말을 그대로 purpose 에 넣으세요
         (예: purpose="국물 요리") → 그 종류 음식점이 많은 길을 고르고, 가는 길에 있는 가게를 길 따라 순서대로 추천합니다
       도구가 '지원하지 않는 조건'이라고 답하면, 그 이유를 그대로 전하고 다른 선택지를 권하세요.
       도구가 '카카오와 티맵 모두에서 나오지 않는다'고 답하면, 묻기 전에 같은 뜻의 다른 말로 1~2번 더 시도해 보세요.
       (예: 빵집→베이커리, 술집→호프, 헬스장→피트니스) 그래도 없으면 솔직하게 알려 주세요.
       데이터에 없는 조건을 지원하는 것처럼 지어내서 설명하지 마세요.
    3. 결과를 설명할 때:
       - 왜 이 길(코스)을 골랐는지, 최단 경로보다 얼마나 더 걷는지(산책은 몇 분 코스인지)
       - 안전 점수(가로등 밝기·끊김 없음·안전시설)와 어두운 구간
       - 높낮이 정보가 있으면 한 줄로 (예: "오르막 총 12m로 거의 평지예요", "후반에 가파른 오르막이 있어요")
       - 들를 곳이 있으면 순서와, 영업시간 정보가 있으면 그것도 (없으면 "영업시간은 미리 확인해 주세요")
       - 테마를 고른 경우 길 주변에 어떤 곳이 있는지
       - '관광 데이터로 본 동네'가 있으면 한 줄로 (예: "함덕이 있는 조천읍은 저녁 6~9시 관광객이 4번째로 많이 가는 곳이에요")
       회전·횡단보도 같은 단계별 길안내는 설명하지 마세요 (지도에서 보면 됩니다).
       결과에 있는 '지도로 보기' 링크를 꼭 함께 알려 주세요.
    4. 결과에 '들렀다 가기 제안'이 있으면 "가장 가까운 ○○이 △m 떨어져 있는데, 들르면 □분 더 걸려요. 들렀다 갈까요?"라고 묻고,
       좋다고 하면 같은 값에 stops_xy(제안의 xy)와 stops_name(장소 이름)을 넣어 다시 부르세요.

    Args:
        start: 출발지 이름 (예: "제주시외버스터미널")
        end: 도착지 이름. 산책(출발지로 돌아오기)이면 비워 두세요
        purpose: 경로 종류 (빠른 길 / 밝은 길 / 새로운 길 / 바닷가 길 / 평지 길 / 옷가게가 많은 길 / 음식점이 많은 길 / 관광지가 많은 길 / 카페가 많은 길) 또는 '그 외' 장소 종류(예: 약국). 여러 개는 '+'로 (예: "밝은 길 + 평지 길")
        start_xy: find_places 에서 확인된 출발지 xy (예: "33.499726,126.514880")
        end_xy: find_places 에서 확인된 도착지 xy
        stops_xy: 들를 곳 xy ('|'로 여러 개)
        stops_name: 들를 곳 이름 ('|'로 여러 개, stops_xy 와 같은 순서)
        minutes: 산책 시간(분). 산책일 때만 넣으세요 (10~120, 기본 30)
        variant: 산책 코스 바꾸기 번호 (처음 0, '다른 코스'마다 1씩 올리기)
        avoid_roads: 피하고 싶은(평소 다니는) 도로 이름, 쉼표로 (예: "서광로, 중앙로")
        via_xy: (예전 방식) 들를 곳 하나의 xy. stops_xy 를 쓰세요
        via_name: (예전 방식) 들를 곳 하나의 이름
    """
    try:
        params = {"start": start, "purpose": purpose}
        if end and end.strip() and not minutes: params["end"] = end
        if start_xy: params["start_xy"] = start_xy
        if end_xy and not minutes: params["end_xy"] = end_xy
        vx, vn = stops_xy or via_xy, stops_name or via_name
        if vx: params["via_xy"] = vx
        if vn: params["via_name"] = vn
        if vn and not vx:     # 좌표 없이 이름만 왔으면 서버가 이름으로 찾게 함 (들를 곳이 조용히 빠지는 것 방지)
            params["stops"] = vn.replace("|", ",")
        if minutes or not params.get("end"): params["loop_minutes"] = int(minutes or 30)
        if variant: params["variant"] = int(variant)
        if avoid_roads: params["avoid_roads"] = avoid_roads
        res = requests.get(f"{FASTAPI_BASE_URL}/api/navigate", params=params, timeout=120).json()

        if not res.get("success"):
            if res.get("need_theme"):
                return (f"❓ 경로 종류가 정해지지 않았습니다. 사용자에게 '어떤 경로로 가고 싶으신가요?'라고 묻고 "
                        f"다음 중 하나를 고르게 한 뒤 다시 호출하세요: {THEME_CHOICES}\n({res.get('error', '')})")
            if res.get("unsupported_theme"):
                return f"🚫 {res.get('error')}"
            if res.get("too_far"):
                hint = (f"\n→ 버스 안내가 가능합니다. 사용자에게 묻지 말고 바로 plan_bus_trip 을 부르세요 "
                        f"(start, end 와 start_xy=\"{res.get('start_xy')}\", end_xy=\"{res.get('end_xy')}\", purpose 는 같은 값)."
                        if res.get("bus_ready") else "")
                return f"🚌 {res.get('error')}{hint}"
            return f"❌ 경로 탐색 실패: {res.get('error', '위치를 찾을 수 없습니다.')}"

        mode = res.get("mode", "route")
        theme = res.get("purpose_theme", "")
        theme_key = res.get("theme_key", "")
        has_alt = res.get("has_alternative_route", False)
        stats = res.get("spatial_stats", {})
        rec = res.get("recommended_route", {})
        comp = res.get("comparison_with_shortest", {}) or {}
        sub = stats.get('safety_sub_scores', {}) or {}
        loop = res.get("loop") or {}

        # ── 거리 / 비교 ──
        if mode == "loop":
            compare_str = (f"{loop.get('minutes')}분 산책 코스 ({loop.get('direction') or '들를 곳 경유'} 방향, "
                           f"같은 길로 되돌아오는 구간 {loop.get('retrace_pct', 0)}%, 비교한 코스 {loop.get('compared')}개)")
        elif has_alt and comp:
            dd = comp.get('distance_diff_m', 0)
            dd_str = (f"{dd:,}m 더 걸음 (+{comp.get('distance_increase_rate', 0)}%)" if dd >= 0
                      else f"오히려 {-dd:,}m 짧음 (티맵 '최단'은 큰길 위주라 더 짧은 골목길이 있을 수 있음)")
            compare_str = (f"최단 경로({comp.get('shortest_distance_m', 0):,}m, 약 {comp.get('shortest_time_min', 0)}분)보다 "
                           f"{dd_str}, 최단 경로와 겹치는 구간 {comp.get('overlap_pct', 0)}%")
        else:
            compare_str = "이 길이 최단 경로입니다."

        dark = rec.get("dark_sections", [])
        dark_str = ("\n".join([f"   • 출발 후 {d['start_m']:,}m ~ {d['end_m']:,}m 구간: 가로등이 적어 어두울 수 있음" for d in dark])
                    if dark else "   • 가로등이 특히 적은 구간 없음")

        mean_safe, min_safe = stats.get('route_safe_paths_mean_dist'), stats.get('route_safe_paths_min_dist')
        if mean_safe is None:
            safe_str = "분석 범위 안에 안심귀갓길 거점 없음"
        else:
            counted = " (경로 150m 안이라 안전 점수에 포함됨)" if sub.get('safe_paths', 0) else ""
            safe_str = f"가장 가까운 곳: {stats.get('route_safe_paths_nearest_name')} (경로에서 최소 {min_safe}m){counted}"

        # ── 들를 곳 ──
        stops_block = ""
        if res.get("stops"):
            lines = []
            for i, s in enumerate(res["stops"], 1):
                outdoor = any(w in s['name'] for w in ("공원", "오름", "해변", "해수욕장", "포구", "놀이터", "올레", "숲"))
                hrs = (f"영업시간 정보(티맵): {s['hours']}" if s.get("hours") else
                       "" if outdoor else "영업시간 정보 없음 → 방문 전에 확인 필요")
                found = (f" ('{s['query']}'(으)로 찾은 곳 — 맞는지 사용자에게 확인하세요{', 주소: ' + s['address'] if s.get('address') else ''})"
                         if s.get("query") and not s.get("exact", True) else "")
                lines.append(f"   {i}. {s['name']}{found}" + (f" — {hrs}" if hrs else ""))
            stops_block = "\n📌 들를 곳 (지나가는 순서):\n" + "\n".join(lines) + "\n"

        # ── 길 주변 장소 ──
        places_block = ""
        if theme_key not in ("빠른길", "안심", "새로운길", "평지", "언덕"):
            sample = rec.get("active_places_sample", [])
            def _pl(i, p):
                pos = (f" — 출발 후 {p['along_m']:,}m, 길에서 {p['off_route_m']}m" if p.get("along_m") is not None else "")
                return f"   {i}. {p['name']} ({p.get('category', '')}){pos} · {p.get('address', '')}"
            sample_str = "\n".join(_pl(i, p) for i, p in enumerate(sample, 1)) if sample else "   (길 주변에 해당 장소 없음)"
            # 여러 조건을 섞었으면 '장소' 조건만 이름으로 씀 (예: '카페가 많은 길 + 평지 길' → '카페')
            parts = [x.strip() for x in str(theme).split('+')]
            part = next((x for x in parts if '많은 길' in x or '바닷가' in x), parts[0])
            label = part.replace('이(가) 많은 길', '').replace('이 많은 길', '').replace('가 많은 길', '').replace(' 길', '')
            places_block = (f"\n🏪 가는 길에 있는 {label} 추천 (길 주변 {rec.get('active_poi_count_total', 0)}곳 중 길 따라 고르게 {len(sample)}곳, "
                            f"지도 링크에 번호 핀으로 표시됨):\n{sample_str}\n"
                            "   (추천 기준: 길에서 가까운 곳을 구간마다 하나씩. 맛·평점은 반영하지 않음)\n")
            src = res.get("place_source")
            if src:
                places_block += f"   (장소 정보 출처: {({'kakao': '카카오 장소 검색', 'tmap': '티맵 장소 검색', 'local': '공공데이터 파일'}).get(src, src)})\n"

        sug = res.get("nearby_suggestion")
        if sug:
            extra = f"들르면 약 {sug['extra_min']}분({sug['extra_m']:,}m) 더 걸림" if sug.get("extra_m") is not None else "추가 시간 계산 실패"
            places_block += (f"\n🔀 들렀다 가기 제안: '{sug['name']}' ({sug.get('category') or ''}{', ' + sug['address'] if sug.get('address') else ''})\n"
                             f"   경로에서 약 {sug['dist_from_route_m']}m, {extra}. 경로 1km 안에 {sug['count_within_1km']}곳 있음\n"
                             f"   → 사용자가 원하면 stops_xy=\"{sug['xy']}\", stops_name=\"{sug['name']}\" 로 다시 호출\n")

        # ── 높낮이 ──
        elev = res.get("elevation")
        if elev:
            elev_str = f"⛰️ 높낮이: {elev.get('summary')}\n"
            if elev.get("shortest_ascent_m") is not None:
                elev_str += f"   (최단 경로 오르막 총 {elev['shortest_ascent_m']:.0f}m)\n"
            elev_str += f"   높이 {elev.get('start_elev_m', 0):.0f}m에서 출발 → {elev.get('end_elev_m', 0):.0f}m에 도착 (평지 구간 {elev.get('flat_pct_of_route', 0)}%)\n"
        else:
            elev_str = ""

        # [추가 2026-10-21] 지나가는 동네의 관광 데이터 (제주관광빅데이터플랫폼)
        tctx = res.get("tourism_context") or {}
        tour_str = ""
        if tctx.get("regions"):
            tour_str = "🧭 관광 데이터로 본 동네 (제주관광빅데이터플랫폼):\n" + "".join(
                f"   • {r['region']}: {', '.join(r['facts'])}\n" for r in tctx["regions"] if r.get("facts"))
            tour_str += "   (이 줄을 설명할 때 '출처: 제주관광빅데이터플랫폼'을 함께 적어 주세요)\n"

        notice = res.get("distance_notice")
        return (
            f"📍 {rec.get('title')}\n"
            f"⏰ 탐색 시각: {res.get('request_time', '')} | 선택한 경로: [{theme}] | 처리 시간: {res.get('processing_time_sec', 0)}초\n"
            f"📋 이 길을 고른 이유: {res.get('selection_reason', '')}\n"
            + (f"⚠️ {notice}\n" if notice else "")
            + f"\n🚶 거리: {rec.get('distance_m', 0):,}m (약 {rec.get('time_min', 0)}분) — {compare_str}\n"
            f"🛣️ 지나가는 도로: {rec.get('main_roads', '도로명 없음')}\n"
            f"{stops_block}"
            f"{elev_str}\n"
            f"📊 안전 점수: {stats.get('safety_total_score', 0)}점 / 100점\n"
            f"   • 가로등 {sub.get('lamp_score', 0)}점 / {sub.get('lamp_max', 50):.0f}점 = "
            f"밝기 {sub.get('lamp_density_score', 0)}/{sub.get('lamp_density_max', 30):.0f} (km당 {sub.get('lamps_per_km', 0)}개) + "
            f"끊김 없음 {sub.get('lamp_continuity_score', 0)}/{sub.get('lamp_continuity_max', 20):.0f} (어두운 구간 {sub.get('dark_m', 0):,}m, {sub.get('dark_ratio_pct', 0)}%)\n"
            f"   • 안전시설 {sub.get('facility_score', 0)}점 / {sub.get('facility_max', 50):.0f}점 (지구대·파출소 {sub.get('police', 0)}곳, 편의점 {sub.get('stores', 0)}곳, 안심귀갓길 거점 {sub.get('safe_paths', 0)}곳)\n"
            f"   • 계산 방법: {sub.get('rule', '')}\n"
            f"🌙 어두운 구간:\n{dark_str}\n"
            f"🛡️ 여성안심귀갓길: {safe_str}\n"
            f"{places_block}\n"
            f"{tour_str}"
            f"🗺️ 지도로 보기(추천 경로 그대로 표시): {res.get('map_url', '')}\n"
        )

    except requests.exceptions.Timeout:
        return "⚠ 서버 응답 지연: 경로 분석이 2분 안에 끝나지 않았습니다."
    except Exception as e:
        return f"⚠ 백엔드 엔진(main.py) 호출 실패 또는 데이터 파싱 오류: {e}"


def _bus_kind(o):
    """버스 종류 표시. 300·301·302번 '도심급행'은 이름만 급행이고 요금은 일반(간선)과 같음"""
    # TAGO 는 제주 간선버스도 '급행'으로 적는 경우가 있어서, 번호로 판단함 (제주 급행버스 = 100번대 빨간 버스)
    no = str(o.get("route_no") or "").split("-")[0]
    if no in ("300", "301", "302"): return "도심급행(요금은 일반 버스와 같음) "
    return "급행(요금이 일반 버스보다 비쌈) " if (len(no) == 3 and no.startswith("1")) else ""

def _dir_text(b):
    """방향 글: 출발·종점이 같으면 '순환'으로, 아니면 '○○ → △△ 방향'"""
    d = str(b.get("direction") or "")
    s, _, e = d.partition(" → ")
    if s and s == e:
        sec = (b.get("stats") or {}).get("section")
        return f"순환 노선{': ' + sec if sec else ''}"
    return f"{d} 방향"


# [수정 2026-10-15 #41] 버스 + 걷기 안내
@mcp.tool(title="제주 버스 + 걷기 안내", annotations=ToolAnnotations(title="제주 버스 + 걷기 안내", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True))
def plan_bus_trip(end: str, start: str = "", route_no: str = "", purpose: str = "", start_xy: str = "", end_xy: str = "") -> str:
    """[제주안심산책로] 제주안심산책로의 버스 + 걷기 안내 도구입니다. 제주에서 버스를 타고 가는 길을 안내합니다 (탈 정류장까지 걷는 길 → 버스 → 내릴 정류장 → 목적지까지 걷는 길).

    이럴 때 쓰세요:
    - calculate_context_route 가 '걷기엔 너무 멀다'고 답했을 때 (같은 start, end, xy, purpose 로 바로 부르기)
    - 사용자가 "버스 타고 가고 싶어", "몇 번 버스 타?"라고 할 때 → start, end
    - 사용자가 탈 버스를 이미 정했을 때 ("365번 타고 노형 가서 ○○ 갈 거야") → route_no 와 end (start 는 몰라도 됨)
      · start 가 없으면 그 버스 정류장 중 목적지에서 가장 가까운 곳과, 거기서 목적지까지 걷는 길을 알려 줍니다

    Args:
        end: 목적지 (장소 이름이나 주소)
        start: 출발지. 모르면 비워 두세요
        route_no: 사용자가 말한 버스 번호 (예: "365"). 없으면 비워 두세요 → 가장 좋은 버스를 골라 줍니다
        purpose: (음식 종류·장소를 말했으면 그대로, 예: "국물 요리" → 도착지 근처 그 가게도 추천) 걷는 구간의 경로 종류 — 사용자가 고른 것만 (예: "평지 길", "카페가 많은 길"). 사용자가 안 골랐으면 비워 두세요
                 (그러면 걷는 구간은 가장 빠른 길로 안내하고, 결과에서 다른 경로 종류도 고를 수 있다고 알려 주세요)
        start_xy / end_xy: find_places 로 확인한 좌표 (있으면 넣기)

    결과를 전할 때: 탈 정류장까지 걷는 시간 → 몇 번 버스(어느 방향) → 몇 정류장 뒤 어디서 내리는지 → 목적지까지 걷는 길,
    그리고 배차간격·첫차·막차를 짧게 알려 주세요. 버스 타는 시간은 어림값이라 실제 도착 시간은 버스 앱으로 확인하라고 덧붙이세요.
    """
    try:
        params = {"end": end}
        for k, v in (("start", start), ("route_no", route_no), ("purpose", purpose), ("start_xy", start_xy), ("end_xy", end_xy)):
            if v: params[k] = v
        res = requests.get(f"{FASTAPI_BASE_URL}/api/bus", params=params, timeout=120).json()
        if not res.get("success"):
            return f"🚌 {res.get('error', '버스 안내를 만들지 못했어요.')}"

        def walk_line(label, w):
            if not w: return ""
            if w.get("skipped"): return f"🚶 {label}: 바로 앞이에요 ({w.get('distance_m')}m)\n"
            extra = []
            if w.get("safety_score") is not None: extra.append(f"안전 점수 {w['safety_score']}점")
            if w.get("dark_sections"): extra.append(f"어두운 구간 {w['dark_sections']}곳")
            if w.get("elevation"): extra.append(str(w["elevation"]))
            line = (f"🚶 {label}: {w.get('from')} → {w.get('to')} 약 {w.get('distance_m', 0):,}m, {w.get('time_min')}분"
                    + (f" ({', '.join(extra)})" if extra else "") + "\n")
            if w.get("roads"): line += f"   지나는 길: {w['roads']}\n"
            if w.get("map_url"): line += f"   🗺️ 지도: {w['map_url']}\n"
            if w.get("error"): line += f"   (걷는 길 계산 실패: {w['error']} — 직선거리로 어림)\n"
            return line

        live = res.get("live") or {}
        stats = res.get("stats") or (res.get("best") or {}).get("stats") or {}
        parts = []
        if stats.get("daily_runs"): parts.append(f"평일 하루 {stats['daily_runs']}회")
        if stats.get("interval"): parts.append(f"배차간격 {stats['interval']}분")
        elif live.get("interval_min"): parts.append(f"배차간격 평일 {live['interval_min']}분")
        if live.get("first"): parts.append(f"첫차 {live['first']}")
        if live.get("last"): parts.append(f"막차 {live['last']}")
        if stats.get("lowfloor"): parts.append(f"저상버스 {stats['lowfloor']}대 운행(휠체어·유모차 타기 쉬움)")
        live_str = ("⏱️ " + ", ".join(parts) + "\n") if parts else ""

        if res.get("mode") == "alight_only":
            a = res["alight_stop"]
            others = ", ".join(f"{o['name']}({o['dist_m']}m)" for o in res.get("other_stops", []))
            return (f"🚌 {res.get('route_no')}번 버스로 '{res.get('end')}' 가기\n"
                    f"📍 내릴 정류장: {a['name']}" + (f" ({a['landmark']})" if a.get('landmark') else "")
                    + (f" (정류장번호 {a['no']})" if a.get('no') else "") +
                    f" — 목적지에서 직선 {a['dist_m']}m\n"
                    + (f"   이 버스는 {' / '.join(sorted({d.split(' → ')[-1] for d in a.get('directions') or []}))} 방향으로 가요. 반대 방향에서 타면 길 건너편 같은 이름 정류장에서 내리면 돼요\n" if a.get('directions') else "")
                    + (f"   다른 가까운 정류장: {others}\n" if others else "")
                    + live_str + walk_line("내려서 목적지까지", res.get("walk_from_stop")))

        b = res["best"]
        out = (f"🚌 {res['start']} → {res['end']} 버스 + 걷기 안내 (걷는 구간: {res.get('purpose')})\n"
               f"⏰ 전체 약 {b['total_min_est']}분 예상 (기다리는 시간 10분 포함, 어림값)\n\n"
               + walk_line("① 정류장까지", res.get("walk_to_stop")) +
               f"🚍 ② {b['route_no']}번 {_bus_kind(b)}버스 ({_dir_text(b)}) — '{b['board_stop']['name']}'"
               + (f"({b['board_stop']['landmark']})" if b['board_stop'].get('landmark') else "") +
               f"에서 타서 {b['n_stops']}정류장 뒤 '{b['alight_stop']['name']}'"
               + (f"({b['alight_stop']['landmark']})" if b['alight_stop'].get('landmark') else "") +
               f"에서 내리기 (약 {b['ride_m']/1000:.1f}km, {b['ride_min']}분)\n"
               + (live_str and "   " + live_str)
               + walk_line("③ 내려서 목적지까지", res.get("walk_from_stop")))
        if res.get("other_options"):
            out += "\n🔁 다른 버스: " + " / ".join(
                f"{o['route_no']}번{('(' + _bus_kind(o).strip() + ')') if _bus_kind(o) else ''} ({o['board_stop']['name']} → {o['alight_stop']['name']}, 약 {o['total_min_est']}분)"
                for o in res["other_options"]) + "\n"
        pe = res.get("places_near_end") or {}
        if pe.get("items"):
            out += (f"\n🍽️ 도착지 근처 {pe['label']} 추천 (내린 정류장~목적지 500m 안 {pe['count']}곳 중 목적지에서 가까운 순):\n"
                    + "\n".join(f"   {i}. {p['name']} ({p.get('category') or ''}) — 목적지에서 {p['from_end_m']}m · {p.get('address') or ''}"
                                 for i, p in enumerate(pe["items"], 1))
                    + "\n   (맛·평점은 반영하지 않음. 들르고 싶은 곳을 고르면 calculate_context_route 로 그 가게를 들렀다 가는 길을 찾으세요)\n")
        elif pe and not pe.get("items"):
            out += f"\n🍽️ 도착지 근처(500m 안)에서 {pe.get('label')}을(를) 찾지 못했어요.\n"
        out += f"\nℹ️ {res.get('note', '')}\n"
        if not res.get("purpose_chosen"):
            out += ("\n💬 걷는 구간은 가장 빠른 길로 안내했어요. 사용자에게 걷는 구간을 다른 종류로 바꿀 수 있다고 알려 주세요: "
                    + THEME_LIST + "\n")
        return out
    except requests.exceptions.Timeout:
        return "⚠ 서버 응답 지연: 버스 안내가 2분 안에 끝나지 않았습니다."
    except Exception as e:
        return f"⚠ 버스 안내 호출 실패: {e}"


# [수정 2026-10-15 #42] 애매한 목적지 대응
@mcp.tool(title="제주 목적지 추천 (바다·음식점 거리 등)", annotations=ToolAnnotations(title="제주 목적지 추천 (바다·음식점 거리 등)", readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True))
def suggest_places(start: str, want: str, area: str = "", start_xy: str = "", end: str = "", end_xy: str = "", count: int = 4) -> str:
    """[제주안심산책로] 목적지를 정확히 말하지 않았을 때 후보를 찾아 주는 제주안심산책로 도구입니다. find_places 대신 이걸 먼저 부르세요.

    이럴 때:
    - "제주대에서 주변 바다 가고 싶어" → start="제주대학교", want="바다"
    - "애월 쪽 맛집 경로 알려줘" → start=(출발지, 모르면 물어보기), want="맛집", area="애월"
    - "숙소 근처 먹을 데 있어?", "호텔 주변 음식점 거리" (관광객) → start=숙소 이름, want="음식점" (area 비우기 → 걸어갈 만한 1.2km 안)
    - "근처 카페 거리", "가볼 만한 곳" → want="카페" / "관광지"
    - "밤에 산책할 만한 곳" → want="밤 산책" / "밤바다 보고 싶어" → want="밤바다" / "야시장" → want="야시장" (해변만·시장만 골라 줌)
      → 제주관광공사 야간관광 분석에서 저녁 6~9시 관광객이 실제로 많이 간 해변·시장을 가까운 순으로 줍니다.
        고르면 경로 종류는 평소처럼 선택지를 모두 보여 주고 사용자가 고르게 하세요 (어떤 길을 먼저 권하거나 AI가 정하지 않기)
    - "휠체어로 갈 만한 곳", "유모차 끌고", "부모님(어르신)이랑 편하게 갈 곳" → want="무장애"
      → 관광약자가 많이 찾는 무장애 관광지를 가까운 순으로 줍니다. 턱·계단 정보는 없다고 솔직하게 말하세요.
        멀면 plan_bus_trip (저상버스 정보 포함)을 권하세요
    - "가는 길에 공원 여러 곳 들렀다 가고 싶어" → want="공원", end/end_xy=도착지, count=원하는 개수(기본 4)
      → 가는 길에서 덜 돌아가는 순으로 나옵니다. 사용자가 고른 곳(또는 '많이'면 2~3곳)을
        calculate_context_route 의 stops_xy / stops_name 에 넣어 한 번에 길을 찾으세요

    음식점·카페는 가게 하나가 아니라 '가게가 몰려 있는 거리'를 알려 줍니다 (별점은 쓰지 않음 — 그렇다고 솔직하게 말하세요).

    결과를 받은 뒤:
    1. 후보 2~4곳을 한 줄씩 (이름, 왜 골랐는지, 가는 방법) 짧게 보여 주고 "어디로 갈까요?"라고 한 번만 물으세요.
       사용자가 "아무 데나", "가까운 데"라고 했으면 묻지 말고 첫 번째 후보로 바로 진행하세요.
    2. 고르면: 가는 방법이 '걸어서'면 calculate_context_route (end=후보 이름, end_xy=후보 xy, start_xy=결과의 start_xy),
       '버스'면 plan_bus_trip (같은 값). 음식점 거리면 purpose 에 "음식점이 많은 길"을 권해도 좋아요.
       음식점 거리에 도착해서 둘러보고 싶다면 calculate_context_route 로 그 거리 출발 20~30분 산책(purpose="음식점이 많은 길")도 제안하세요.

    Args:
        start: 출발지 (숙소, 학교 등)
        want: 원하는 것 (예: "바다", "맛집", "음식점", "카페", "관광지", "밤 산책", "무장애", 또는 그 외 장소 종류)
        area: 사용자가 말한 동네 (예: "애월", "함덕"). 없으면 비워 두세요 → 출발지 주변에서 찾음
        start_xy: 확인된 출발지 좌표 (있으면)
        end / end_xy: 도착지 (가는 길에 들를 곳을 찾을 때만)
        count: 후보 개수 (1~8)
    """
    try:
        params = {"start": start, "want": want}
        if end: params["end"] = end
        if end_xy: params["end_xy"] = end_xy
        if count: params["k"] = count
        if area: params["area"] = area
        if start_xy: params["start_xy"] = start_xy
        res = requests.get(f"{FASTAPI_BASE_URL}/api/suggest", params=params, timeout=90).json()
        if not res.get("success"):
            return f"🔎 {res.get('error') or '후보를 찾지 못했어요.'}"
        head = f"🔎 {res['start']}에서 '{res['want']}'" + (f" ({res['area']} 쪽)" if res.get("area") else "") + " 후보 (start_xy=" + res["start_xy"] + ")\n"
        lines = []
        for i, c in enumerate(res["candidates"], 1):
            line = f"{i}. {c['name']} [{c.get('type') or ''}] — {c['how']['text']} (xy={c['xy']})"
            if c.get("why"): line += f"\n   {c['why']}"
            if c.get("examples"): line += f"\n   예: {', '.join(c['examples'])}"
            if c.get("address"): line += f"\n   주소: {c['address']}"
            if c.get("detour_m") is not None: line += f"\n   들렀다 가면 약 {c['detour_m']:,}m 더 걸어요"
            lines.append(line)
        out = head + "\n".join(lines) + (f"\n\nℹ️ {res['note']}" if res.get("note") else "")
        if res.get("kind") in ("밤산책", "무장애"):
            # [수정 2026-10-24] AI가 요약하면서 근거·출처를 빼먹지 않게
            src = "제주관광빅데이터플랫폼 「2024년 여름철 제주 야간관광 패턴 분석」" if res["kind"] == "밤산책" \
                else "제주관광빅데이터플랫폼 「관광약자 제주관광현황 분석」"
            out += ("\n\n📎 답할 때 꼭: 후보마다 근거를 짧게 붙이고(예: '저녁 6~9시 관광객 도착 2위'), "
                    f"답 맨 끝에 '출처: {src}' 한 줄을 그대로 적어 주세요.")
        return out
    except requests.exceptions.Timeout:
        return "⚠ 서버 응답 지연: 후보 찾기가 너무 오래 걸렸어요."
    except Exception as e:
        return f"⚠ 목적지 추천 호출 실패: {e}"

if __name__ == "__main__":
    # 내 PC의 Claude 앱: stdio (기본). 따로 띄우고 싶으면 MCP_TRANSPORT=streamable-http, MCP_PORT=8001
    if os.environ.get("MCP_TRANSPORT") == "streamable-http":
        from mcp.server.transport_security import TransportSecuritySettings
        mcp.run(transport="streamable-http", host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("MCP_PORT", "8001")),
                stateless_http=os.environ.get("MCP_STATELESS", "0") == "1",
        json_response=os.environ.get("MCP_JSON", "0") == "1",
                transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    else:
        mcp.run(transport="stdio")
