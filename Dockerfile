# 무료 서버(Render 등)나 교수님 서버에서 같은 방식으로 실행하기 위한 설정

# ── 1단계: 평지 길용 높이 지도 만들기 (Copernicus DEM, 해외 서버에 올려도 되는 공개 자료) ──
#  국토지리정보원 자료는 해외 반출 금지라 여기서는 쓰지 않음. 실패해도 서버는 그대로 만들어짐(평지 길만 꺼짐)
FROM python:3.12-slim AS dem
RUN pip install --no-cache-dir numpy scipy tifffile imagecodecs
COPY dem_copernicus.py /build/
RUN mkdir -p /out && python /build/dem_copernicus.py /out

# ── 2단계: 실제 서버 ──
FROM python:3.12-slim

# 서버 시계를 한국 시간으로 (탐색 시각·영업 중 판단·티맵 하루 사용량 계산에 씀)
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*
ENV TZ=Asia/Seoul

# Hugging Face Spaces 는 1000번 사용자로 실행하므로, 그 사용자가 파일을 쓸 수 있게 만듦
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user PATH=/home/user/.local/bin:$PATH
WORKDIR /home/user/app

COPY --chown=user requirements.txt .
RUN pip install --no-cache-dir --user -r requirements.txt
COPY --chown=user . .
COPY --from=dem --chown=user /out/ ./

# 키는 여기 적지 말고, 서버 설정 화면의 '환경변수(Secrets)'에 넣으세요
ENV HOST=0.0.0.0 PORT=7860 MCP_HTTP=1 TMAP_DAILY_LIMIT=900 ROUTE_DEBUG_LOG=0 PYTHONUNBUFFERED=1
EXPOSE 7860
CMD ["python", "main.py"]
