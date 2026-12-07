# -*- coding: utf-8 -*-
"""AI 도구 연결(MCP): 도구 이름·개수가 바뀌지 않았는지 (바뀌면 카카오 PlayMCP 재심사 대상)"""
import mcp_server

TOOLS = ["service_intro", "find_places", "calculate_context_route", "plan_bus_trip", "suggest_places"]


def _rpc(client, body):
    r = client.post("/mcp", json=body, headers={"Accept": "application/json, text/event-stream"})
    return r.status_code, r.json()


def test_도구는_다섯_개이고_이름이_그대로(client):
    code, js = _rpc(client, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    tools = js["result"]["tools"]
    assert code == 200 and [t["name"] for t in tools] == TOOLS
    assert all(t["annotations"]["readOnlyHint"] and t["description"] for t in tools)


def test_규격대로_답한다(client):
    code, js = _rpc(client, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                             "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "0"}}})
    assert code == 200 and js["result"]["serverInfo"]["name"]
    assert _rpc(client, {"jsonrpc": "2.0", "id": 2, "method": "no/such"})[1]["error"]["code"] == -32601
    assert _rpc(client, {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "no_such_tool", "arguments": {}}})[1]["result"]["isError"]
    code, js = _rpc(client, {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "service_intro", "arguments": {}}})
    assert js["result"]["isError"] is False and js["result"]["content"][0]["text"]
    intro = js["result"]["content"][0]["text"]
    assert intro.startswith("안심제주 소개") and "하루 코스" in intro and "{TRIP}" not in intro          # 소개 글은 지금 이름과 기능을 말함


def test_장소를_못_찾으면_후보를_고르라고_하지_않는다(client, monkeypatch):
    class R:
        def __init__(self, r): self._r = r; self.status_code = r.status_code; self.text = r.text
        def json(self): return self._r.json()
    monkeypatch.setattr(mcp_server.requests, "get", lambda url, params=None, timeout=None, headers=None, **kw:
                        R(client.get(url.replace(mcp_server.FASTAPI_BASE_URL, ""), params={k: v for k, v in (params or {}).items() if v is not None}, headers=headers)))
    fn = getattr(mcp_server.find_places, "fn", mcp_server.find_places)
    out = fn(start="제주시청", end="없는곳없는곳")
    assert "찾지 못한 곳이 있어요" in out and "1번 후보로 진행" not in out
