# 무료 서버(Hugging Face Spaces, Render, Koyeb 등)나 교수님 서버에서 같은 방식으로 실행하기 위한 설정
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# 키는 여기 적지 말고, 서버 설정 화면의 '환경변수(Secrets)'에 넣으세요
ENV HOST=0.0.0.0 PORT=7860 MCP_HTTP=1 TMAP_DAILY_LIMIT=900 PYTHONUNBUFFERED=1
EXPOSE 7860
CMD ["python", "main.py"]
