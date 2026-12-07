"""装窑助手 HTTP 服务（仅依赖 Python 标准库）。

路由
----
GET  /                 前端单页（static/index.html）
GET  /static/<file>    静态资源
GET  /api/config       釉种、坯件、窑炉参数与取舍规则
POST /api/evaluate     入参 {"placements": [{pieceId, layer, col, row}, ...]}
                       返回摆位校验、气氛对决、设定温度与烧成曲线
"""
from __future__ import annotations

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import engine

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
}


class KilnHandler(BaseHTTPRequestHandler):
    server_version = "KilnAssistant/1.0"

    def _send_json(self, payload: dict, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, rel_path: str) -> None:
        # 防目录穿越
        safe = os.path.normpath(os.path.join(STATIC_DIR, rel_path))
        if not safe.startswith(STATIC_DIR + os.sep) or not os.path.isfile(safe):
            self.send_error(404, "Not Found")
            return
        ext = os.path.splitext(safe)[1].lower()
        with open(safe, "rb") as fh:
            body = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", _CONTENT_TYPES.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._send_file("index.html")
        elif path.startswith("/static/"):
            self._send_file(path[len("/static/"):])
        elif path == "/api/config":
            self._send_json(engine.config_payload())
        else:
            self.send_error(404, "Not Found")

    def do_POST(self) -> None:  # noqa: N802
        if self.path.split("?", 1)[0] != "/api/evaluate":
            self.send_error(404, "Not Found")
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length) if length else b"{}"
            payload = json.loads(raw.decode("utf-8"))
            placements = payload.get("placements", [])
            if not isinstance(placements, list):
                raise ValueError("placements 必须是数组")
        except (ValueError, json.JSONDecodeError) as exc:
            self._send_json({"ok": False, "errors": [f"请求体解析失败：{exc}"], "warnings": []}, 400)
            return
        try:
            result = engine.evaluate_kiln(placements)
        except Exception as exc:  # 兜底，保证服务不被异常请求打挂
            self._send_json({"ok": False, "errors": [f"服务端计算异常：{exc}"], "warnings": []}, 500)
            return
        self._send_json(result, 200 if result.get("ok") else 422)

    def log_message(self, fmt: str, *args) -> None:  # 安静一点
        pass


def make_server(host: str = "127.0.0.1", port: int = 8000) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), KilnHandler)


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="陶瓷装窑助手")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    httpd = make_server(args.host, args.port)
    print(f"装窑助手已启动：http://{args.host}:{args.port}/  (Ctrl+C 退出)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
