# SPDX-License-Identifier: MIT
"""VisionMind MCP Core 独立服务入口（无 Qt / 无桌面主窗口）。

用法：
    VISIONMIND_MCP_TOKEN=... python -m core.mcp.core_server --host 127.0.0.1 --port 8792
    VISIONMIND_MCP_TOKEN=... python -m core.mcp.core_server --projects-dir D:/VisionMindProjects

令牌优先从环境变量 VISIONMIND_MCP_TOKEN 读取；命令行 --token 仅保留兼容，不推荐。
留空时自动生成随机临时令牌（不打印、不落盘）；非回环地址必须显式提供令牌。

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

from core.mcp.services.core_mcp_service import CoreMcpService
from core.mcp.services.mcp_http_server import McpHttpServer
from core.common.service_support import is_loopback_host


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="VisionMind MCP Core 服务（无 GUI）")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8792)
    parser.add_argument("--token", default=os.environ.get("VISIONMIND_MCP_TOKEN", ""),
                        help="不推荐命令行传递（会进入进程列表）；优先环境变量 "
                             "VISIONMIND_MCP_TOKEN；留空则生成随机临时令牌")
    parser.add_argument("--projects-dir", default=os.environ.get("VISIONMIND_PROJECTS_DIR", ""))
    parser.add_argument("--once", action="store_true", help="仅启动后等待 Ctrl+C（默认行为）")
    args = parser.parse_args(argv)

    explicit_token = ((os.environ.get("VISIONMIND_MCP_TOKEN") or "").strip()
                      or (args.token or "").strip())
    if not is_loopback_host(args.host) and not explicit_token:
        print(f"[MCP-Core] 拒绝监听非回环地址 {args.host}：必须显式设置环境变量 "
              "VISIONMIND_MCP_TOKEN 提供认证令牌")
        return 2
    token = explicit_token or secrets.token_urlsafe(32)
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
    print("[MCP-Core] Authorization: Bearer <由 VISIONMIND_MCP_TOKEN 提供>；"
          "GET /health 最小存活检查；Ctrl+C 停止")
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
