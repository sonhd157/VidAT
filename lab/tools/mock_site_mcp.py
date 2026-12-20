"""Máy chủ MCP GIẢ LẬP website (chỉ để thử VidAT, chạy trên 127.0.0.1). Theo đặc tả docs/website-mcp.md.

  venv\\Scripts\\python.exe tools\\mock_site_mcp.py --port 8765 --token thu-nghiem [--sse]

Bài và media lưu ở tools/mock_site_data/. --sse: trả lời dạng text/event-stream để thử nhánh đó của client.
"""
from __future__ import annotations

import argparse
import base64
import json
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DATA = Path(__file__).resolve().parent / "mock_site_data"
CATS = [{"id": "suc-khoe", "name": "Sức khỏe", "parent": None}, {"id": "doi-song", "name": "Đời sống", "parent": None},
        {"id": "game", "name": "Game", "parent": None}]
TOOLS = [{"name": n, "description": d, "inputSchema": {"type": "object"}} for n, d in (
    ("list_categories", "Danh sách chuyên mục"), ("upload_media", "Tải ảnh/âm thanh"), ("create_post", "Tạo bài"),
    ("update_post", "Sửa bài"), ("get_post", "Xem bài"))]


def tool(name: str, a: dict) -> dict:
    posts = DATA / "posts"
    posts.mkdir(parents=True, exist_ok=True)
    if name == "list_categories":
        return {"categories": CATS}
    if name == "upload_media":
        mid = "m" + uuid.uuid4().hex[:8]
        f = DATA / "media" / f"{mid}-{Path(a['filename']).name}"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(base64.b64decode(a["data_base64"]))
        return {"id": mid, "url": f"http://127.0.0.1/media/{f.name}"}
    if name in ("create_post", "update_post"):
        pid = a.get("id") if name == "update_post" else "p" + uuid.uuid4().hex[:8]
        f = posts / f"{pid}.json"
        if name == "update_post" and not f.exists():
            raise ValueError(f"không có bài {pid}")
        if a.get("status") not in (None, "draft"):
            raise ValueError("máy giả lập chỉ nhận bài nháp")
        cur = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        cur.update(a, id=pid, status="draft", url=f"http://127.0.0.1/bai-viet/{a.get('slug') or pid}")
        f.write_text(json.dumps(cur, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"id": pid, "url": cur["url"], "status": "draft"}
    if name == "get_post":
        cur = json.loads((posts / f"{a['id']}.json").read_text(encoding="utf-8"))
        return {k: cur.get(k) for k in ("id", "url", "status", "title")}
    raise ValueError(f"không có công cụ {name}")


def make_handler(token: str, sse: bool):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):  # noqa: D401
            pass

        def _send(self, code: int, obj: dict | None, extra: dict | None = None):
            self.send_response(code)
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            if obj is None:
                self.end_headers()
                return
            if sse:
                body = ("event: message\ndata: " + json.dumps(obj, ensure_ascii=False) + "\n\n").encode()
                self.send_header("Content-Type", "text/event-stream")
            else:
                body = json.dumps(obj, ensure_ascii=False).encode()
                self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):  # noqa: N802
            if self.headers.get("Authorization") != f"Bearer {token}":
                return self._send(401, {"error": "unauthorized"})
            msg = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if "id" not in msg:
                return self._send(202, None)
            m, p = msg.get("method"), msg.get("params") or {}
            extra = {}
            if m == "initialize":
                res = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                       "serverInfo": {"name": "mock-site", "version": "0"}}
                extra["Mcp-Session-Id"] = uuid.uuid4().hex
            elif m == "tools/list":
                res = {"tools": TOOLS}
            elif m == "tools/call":
                try:
                    out = tool(p.get("name"), p.get("arguments") or {})
                    res = {"content": [{"type": "text", "text": json.dumps(out, ensure_ascii=False)}],
                           "structuredContent": out}
                except Exception as e:  # noqa: BLE001
                    res = {"content": [{"type": "text", "text": str(e)}], "isError": True}
            else:
                return self._send(200, {"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": m}})
            self._send(200, {"jsonrpc": "2.0", "id": msg["id"], "result": res}, extra)

    return H


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--token", default="thu-nghiem")
    ap.add_argument("--sse", action="store_true")
    a = ap.parse_args()
    print(f"Máy chủ MCP giả lập: http://127.0.0.1:{a.port}/mcp  (token: {a.token}, dữ liệu: {DATA})", flush=True)
    ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(a.token, a.sse)).serve_forever()


if __name__ == "__main__":
    main()
