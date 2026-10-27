"""제주 버스 노선 자료를 TAGO 에서 받아 data/bus_routes.json 으로 저장 (깃허브에 같이 올리는 파일)

서버는 켜질 때 이 파일을 먼저 써서, 꺼졌다 켜질 때마다 TAGO 를 1,000번씩 부르지 않음.
노선이 바뀌었을 때(몇 달에 한 번) 다시 돌리면 됨.

    set TAGO_API_KEY=공공데이터포털_일반인증키      (맥/리눅스: export TAGO_API_KEY=...)
    python tools/save_bus_snapshot.py

출처: 국토교통부 TAGO 버스노선정보 (공공데이터포털, 이용허락범위 제한 없음)
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bus  # noqa: E402

if not bus._key():
    sys.exit("TAGO_API_KEY 환경변수를 먼저 넣어 주세요")
data = bus._download()
snap = bus.to_snapshot(data)
os.makedirs(os.path.dirname(bus.SNAPSHOT_FILE), exist_ok=True)
with open(bus.SNAPSHOT_FILE, "w", encoding="utf-8") as f:
    json.dump(snap, f, ensure_ascii=False, separators=(",", ":"))
print(f"저장: {bus.SNAPSHOT_FILE} — 노선 {len(snap['routes'])}개, 정류장 {len(snap['stops'])}곳, "
      f"받지 못한 노선 {bus.BUS.get('failed_routes', 0)}개, {os.path.getsize(bus.SNAPSHOT_FILE)/1e6:.1f}MB")
