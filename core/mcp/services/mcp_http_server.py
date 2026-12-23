# SPDX-License-Identifier: MIT
"""最小 MCP Streamable HTTP 服务端（仅标准库）。

实现范围（足够当前主流客户端使用）：
- POST /mcp : JSON-RPC 2.0（支持批量），返回 application/json
- GET  /mcp : 405（不做服务端主动推送，因此不保持 SSE 长连接）
- DELETE /mcp : 204（无状态服务，结束会话为空操作）
- GET  /health : 最小存活状态（仅 status；不暴露端点、目录、工具或任务计数）

鉴权：Authorization: Bearer <token> 或 X-API-Key: <token>。
安全：默认只监听回环地址；带 Origin 的浏览器请求只允许本机来源（防 DNS rebinding）。

为什么不用 mcp SDK：插件需要在不引入新依赖的前提下随软件加载，
标准库实现可控且不会与项目的 PySide6 环境冲突。
"""

import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

MAX_BODY_BYTES = 8 * 1024 * 1024
MAX_PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25", "2026-07-28")
DEFAULT_PROTOCOL_VERSION = "2025-06-18"

JSONRPC_PARSE_ERROR = -32700
JSONRPC_INVALID_REQUEST = -32600
JSONRPC_METHOD_NOT_FOUND = -32601
JSONRPC_INVALID_PARAMS = -32602
JSONRPC_INTERNAL_ERROR = -32603

ALLOWED_ORIGIN_HOSTS = {"127.0.0.1", "localhost", "::1"}


class _McpHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, handler, service, token):
        self.service = service
        self.token = token
        super().__init__(address, handler)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "VisionMindMCP/1.0"
    timeout = 120

    # ------------------------------------------------------------------ HTTP 路由
    def do_OPTIONS(self):
        self._send_empty(204, cors=True)

    def do_GET(self):
        path = self._path()
        if path == "/health":
            if not self._origin_allowed():
                return self._send_json(403, {"error": "origin not allowed"}, cors=True)
            health = self.server.service.health() or {}
            return self._send_json(200, {"status": health.get("status", "unknown")},
                                   cors=True)
        if path in ("/mcp", "/"):
            if not self._authorized():
                return self._send_json(401, {"error": "unauthorized"}, cors=True,
                                       extra={"WWW-Authenticate": "Bearer"})
            # 无服务端主动消息，按规范允许返回 405
            return self._send_json(405, {"error": "SSE stream not supported; use POST"},
                                   cors=True, extra={"Allow": "POST, DELETE"})
        return self._send_json(404, {"error": "not found"}, cors=True)

    def do_DELETE(self):
        path = self._path()
        if path not in ("/mcp", "/"):
            return self._send_json(404, {"error": "not found"}, cors=True)
        if not self._authorized():
            return self._send_json(401, {"error": "unauthorized"}, cors=True,
                                   extra={"WWW-Authenticate": "Bearer"})
        # 无状态：没有可终止的会话
        return self._send_empty(204, cors=True)

    def do_POST(self):
        path = self._path()
        if path not in ("/mcp", "/"):
            return self._send_json(404, {"error": "not found"}, cors=True)
        if not self._origin_allowed():
            return self._send_json(403, {"error": "origin not allowed"}, cors=True)
        if not self._authorized():
            return self._send_json(401, {"error": "unauthorized"}, cors=True,
                                   extra={"WWW-Authenticate": "Bearer"})

        raw = self._read_body()
        if raw is None:
            return
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as e:
            return self._send_json(200, self._error(None, JSONRPC_PARSE_ERROR, f"JSON 解析失败: {e}"), cors=True)

        if isinstance(payload, list):
            responses = [r for r in (self._handle_message(m) for m in payload) if r is not None]
            if not responses:
                return self._send_empty(202, cors=True)
            return self._send_json(200, responses, cors=True)

        response = self._handle_message(payload)
        if response is None:
            return self._send_empty(202, cors=True)
        return self._send_json(200, response, cors=True)

    # ------------------------------------------------------------------ JSON-RPC
    def _handle_message(self, message: Any) -> Optional[Dict]:
        if not isinstance(message, dict):
            return self._error(None, JSONRPC_INVALID_REQUEST, "请求必须是 JSON 对象")

        method = message.get("method")
        msg_id = message.get("id")
        is_notification = "id" not in message
        params = message.get("params") or {}

        if not isinstance(method, str):
            return None if is_notification else self._error(msg_id, JSONRPC_INVALID_REQUEST, "缺少 method")

        try:
            if method == "initialize":
                result = self._initialize(params)
            elif method == "notifications/cancelled":
                if isinstance(params, dict):
                    cancel = getattr(self.server.service, "cancel", None)
                    if callable(cancel):
                        try:
                            cancel(params.get("requestId"))
                        except Exception:
                            pass
                return None
            elif method in ("notifications/initialized", "notifications/progress",
                            "notifications/roots/list_changed"):
                return None
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": self.server.service.tool_definitions()}
            elif method == "tools/call":
                result = self._tools_call(params, msg_id)
            elif method == "prompts/list":
                result = {"prompts": []}
            elif method == "resources/list":
                result = {"resources": []}
            elif method == "resources/templates/list":
                result = {"resourceTemplates": []}
            elif method == "completion/complete":
                result = {"completion": {"values": [], "total": 0, "hasMore": False}}
            elif method == "logging/setLevel":
                result = {}
            else:
                return None if is_notification else self._error(
                    msg_id, JSONRPC_METHOD_NOT_FOUND, f"不支持的方法: {method}")
        except Exception as e:
            import traceback
            traceback.print_exc()
            return None if is_notification else self._error(
                msg_id, JSONRPC_INTERNAL_ERROR, f"{type(e).__name__}: {e}")

        if is_notification:
            return None
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def _initialize(self, params: Dict) -> Dict:
        requested = ""
        if isinstance(params, dict):
            requested = str(params.get("protocolVersion") or "")
        version = requested if requested in MAX_PROTOCOL_VERSIONS else (
            requested or DEFAULT_PROTOCOL_VERSION)
        server_name = getattr(self.server.service, "server_name", "visionmind-mcp-bridge")
        server_version = getattr(self.server.service, "server_version", "1.0.0")
        return {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": server_name, "version": server_version},
            "instructions": getattr(self.server.service, "instructions", (
                "VisionLeeQT 本地控制桥。先调用 state_get/project_list 了解上下文；"
                "长耗时操作会返回 job_id，请轮询 job_status。"
            )),
        }

    def _tools_call(self, params: Dict, request_id: Any = None) -> Dict:
        if not isinstance(params, dict):
            raise ValueError("params 必须是对象")
        name = params.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError("缺少工具名 name")
        arguments = params.get("arguments")
        if getattr(self.server.service, "supports_request_cancel", False):
            envelope = self.server.service.call_tool(name, arguments, request_id=request_id)
        else:
            envelope = self.server.service.call_tool(name, arguments)
        # 工具可以返回自定义 MCP content（例如渲染工具返回 image content）
        custom_content = envelope.get("content") if isinstance(envelope, dict) else None
        if isinstance(custom_content, list) and custom_content:
            structured = envelope.get("structuredContent")
            if not isinstance(structured, dict):
                structured = {k: v for k, v in envelope.items() if k != "content"}
            result = {
                "content": custom_content,
                "structuredContent": structured,
                "isError": not bool(envelope.get("ok")),
            }
            return result
        text = json.dumps(envelope, ensure_ascii=False, default=str)
        result = {
            "content": [{"type": "text", "text": text}],
            "structuredContent": envelope,
            "isError": not bool(envelope.get("ok")),
        }
        return result

    @staticmethod
    def _error(msg_id: Any, code: int, message: str) -> Dict:
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}

    # ------------------------------------------------------------------ 鉴权/工具
    def _authorized(self) -> bool:
        token = self.server.token or ""
        if not token:
            return False
        supplied = ""
        auth = self.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            supplied = auth[7:].strip()
        if not supplied:
            supplied = (self.headers.get("X-API-Key") or "").strip()
        return bool(supplied) and secrets.compare_digest(supplied, token)

    def _origin_allowed(self) -> bool:
        origin = self.headers.get("Origin")
        if not origin:
            return True
        try:
            host = urlsplit(origin).hostname or ""
        except Exception:
            return False
        return host.lower() in ALLOWED_ORIGIN_HOSTS

    def _path(self) -> str:
        path = urlsplit(self.path).path or "/"
        if path != "/":
            path = path.rstrip("/") or "/"
        return path

    def _read_body(self) -> Optional[bytes]:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._send_json(400, {"error": "invalid content-length"}, cors=True)
            return None
        if length <= 0:
            return b""
        if length > MAX_BODY_BYTES:
            self._send_json(413, {"error": "request body too large"}, cors=True)
            return None
        return self.rfile.read(length)

    # ------------------------------------------------------------------ 响应
    def _send_json(self, status: int, payload: Any, cors: bool = True,
                   extra: Optional[Dict[str, str]] = None):
        body = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if cors:
            self._send_cors_headers()
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if status != 204:
            self.wfile.write(body)

    def _send_empty(self, status: int, cors: bool = True):
        self.send_response(status)
        self.send_header("Content-Length", "0")
        if cors:
            self._send_cors_headers()
        self.end_headers()

    def _send_cors_headers(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers",
                         "Authorization, Content-Type, Accept, Mcp-Session-Id, MCP-Protocol-Version, X-API-Key")
        self.send_header("Access-Control-Expose-Headers", "Mcp-Session-Id")

    def log_message(self, fmt, *args):
        # 默认实现会把每个请求打到 stderr；只保留错误，避免污染软件日志
        if args and str(args[0])[:1] in ("4", "5"):
            print(f"[McpBridge] {self.address_string()} {fmt % args}")


class McpHttpServer:
    def __init__(self, host: str, port: int, service, token: str):
        self.host = host
        self.port = port
        self.service = service
        self.token = token
        self._httpd: Optional[_McpHTTPServer] = None
        self._thread: Optional[threading.Thread] = None

    def start(self):
        if self._thread is not None and self._thread.is_alive():
            return  # 已在运行：重复 start 会覆盖引用，旧线程没人停
        self._httpd = _McpHTTPServer((self.host, self.port), _Handler,
                                     service=self.service, token=self.token)
        self._thread = threading.Thread(
            target=self._httpd.serve_forever,
            kwargs={"poll_interval": 0.2},
            daemon=True,
            name="mcp-http-server",
        )
        self._thread.start()

    def stop(self):
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None
