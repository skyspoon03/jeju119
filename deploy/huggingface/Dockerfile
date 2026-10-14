# Hugging Face Space 용 (코드 비공개 방식)
# Space 에는 이 Dockerfile 과 README.md 두 개만 올리고,
# 실제 코드는 빌드할 때 비공개 깃허브 저장소에서 받아옴 → Space 의 Files 탭에 코드가 보이지 않음
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates && rm -rf /var/lib/apt/lists/*
RUN useradd -m -u 1000 user
USER user
ENV HOME=/home/user PATH=/home/user/.local/bin:$PATH
WORKDIR /home/user

# GITHUB_TOKEN: Space Settings → Variables and secrets 에 넣은 '읽기 전용' 깃허브 토큰
# (토큰이 이미지에 남지 않도록 받은 뒤 .git 폴더를 지움)
RUN --mount=type=secret,id=GITHUB_TOKEN,mode=0444,required=true \
    git clone --depth 1 "https://x-access-token:$(cat /run/secrets/GITHUB_TOKEN)@github.com/skyspoon03/jeju119.git" app \
    && rm -rf app/.git

WORKDIR /home/user/app
RUN pip install --no-cache-dir --user -r requirements.txt

# 키(KAKAO_API_KEY 등)는 Space 의 Secrets 에서 실행할 때 자동으로 들어옴
ENV HOST=0.0.0.0 PORT=7860 MCP_HTTP=1 TMAP_DAILY_LIMIT=900 PYTHONUNBUFFERED=1
EXPOSE 7860
CMD ["python", "main.py"]
