# SPDX-License-Identifier: AGPL-3.0-or-later
"""VisionMind MCP Core 独立服务入口（无 Qt / 无桌面主窗口）。

用法：
    python -m plugins.mcp_bridge.core_server --host 127.0.0.1 --port 8792
    python -m plugins.mcp_bridge.core_server --projects-dir D:/VisionMindProjects --token xxx

工具集：项目/图片/标注只读查询、文本/示例/交互/普通模型标注、标注渲染。
"""
from __future__ import annotations

import argparse
import os
import secrets
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from plugins.mcp_bridge.services.core_mcp_service import CoreMcpService
from plugins.mcp_bridge.services.mcp_http_server import McpHttpServer


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="VisionMind MCP Core 服务（无 GUI）")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8792)
    parser.add_argument("--token", default=os.environ.get("VISIONMIND_MCP_TOKEN", ""))
    parser.add_argument("--projects-dir", default=os.environ.get("VISIONMIND_PROJECTS_DIR", ""))
    parser.add_argument("--once", action="store_true", help="仅启动后等待 Ctrl+C（默认行为）")
    args = parser.parse_args(argv)

    token = (args.token or "").strip() or secrets.token_urlsafe(32)
    service = CoreMcpService(projects_dir=args.projects_dir or None)
    service.host = args.host
    service.port = args.port
    server = McpHttpServer(host=args.host, port=args.port, service=service, token=token)
    try:
        server.start()
    except OSError as e:
        print(f"[MCP-Core] 启动失败 {args.host}:{args.port}: {e}")
        return 2
    service.status = "running"
    print(f"[MCP-Core] 已启动 http://{args.host}:{args.port}/mcp")
    print(f"[MCP-Core] 项目目录: {service.data.root}")
    print(f"[MCP-Core] tools={len(service.tool_definitions())}")
    print(f"[MCP-Core] token={token}")
    print("[MCP-Core] Authorization: Bearer <token>；GET /health 健康检查；Ctrl+C 停止")
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\n[MCP-Core] 停止中...")
    finally:
        server.stop()
        service.status = "stopped"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
