# SPDX-License-Identifier: MIT
"""启动服务端：python core/server.py。

示例：
    python core/server.py                                  # 用仓库 plugins/ 与用户配置
    VISIONMIND_REMOTE_TOKEN=secret python core/server.py --port 8931
    python core/server.py --core-config core/core.json --plugins-dir plugins
    python -m core.server.run --port 8931                  # 等价

模型来源与本地完全一致：类型来自 plugins/*/plugin.json 的 contributes.models，
实例（权重）来自本机 core.json 的 custom_models.instances。
令牌由环境变量 VISIONMIND_REMOTE_TOKEN 提供（与客户端同名，推荐）；
命令行 --token 仅保留兼容，可能泄露到进程列表，不要用于自动化启动。
留空时会生成随机临时令牌并始终启用鉴权；默认只监听 127.0.0.1，
监听非回环地址必须显式提供令牌。
"""

from __future__ import annotations

import argparse
import os

from .app import CONFIG_ENV, TOKEN_ENV, create_app
from core.common.service_support import is_loopback_host


def _default_plugins_dir() -> str:
    try:
        from core.common.app_paths import resource_root
        return os.path.join(resource_root(), "plugins")
    except Exception:  # noqa: BLE001
        return ""


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="VisionMind 远端推理服务端")
    parser.add_argument("--core-config", default=os.environ.get(CONFIG_ENV, ""),
                        help="本地 core.json 路径（custom_models.instances 就是模型实例表）；"
                             "留空则沿用本机那份")
    parser.add_argument("--plugins-dir", default=os.environ.get("VISIONMIND_SERVER_PLUGINS_DIR", ""),
                        help="插件目录，多个用 os.pathsep 分隔（读取 contributes.models；"
                             "默认仓库 plugins/）")
    parser.add_argument("--host", default="127.0.0.1",
                        help="默认仅回环 127.0.0.1；监听非回环地址必须显式提供 token")
    parser.add_argument("--port", type=int, default=8931)
    parser.add_argument("--token", default=os.environ.get(TOKEN_ENV, ""),
                        help="Bearer token；不推荐命令行传递（会进入进程列表），"
                             "优先使用环境变量 %s；留空则生成随机临时令牌" % TOKEN_ENV)
    parser.add_argument("--log-level", default="info")
    args = parser.parse_args(argv)

    explicit_token = (args.token or "").strip() or (os.environ.get(TOKEN_ENV) or "").strip()
    if not is_loopback_host(args.host) and not explicit_token:
        print("[server] 拒绝监听非回环地址 %s：必须显式设置环境变量 %s 提供认证令牌"
              % (args.host, TOKEN_ENV))
        return 2

    plugins_dir = args.plugins_dir or _default_plugins_dir()
    app = create_app(core_config=args.core_config or None, token=explicit_token or None,
                     plugins_dir=plugins_dir or None)

    try:
        from .model_source import available_models
        ready = [item["id"] for item in available_models() if item.get("ready")]
        waiting = [item["id"] for item in available_models() if not item.get("ready")]
        print("[server] 可用模型：%s" % (", ".join(ready) or "无"))
        if waiting:
            print("[server] 待补权重实例：%s" % ", ".join(waiting))
    except Exception as exc:  # noqa: BLE001
        print("[server] 打印模型清单失败：%s" % exc)

    try:
        import uvicorn
    except Exception as exc:  # noqa: BLE001
        print("[server] 需要 uvicorn：pip install uvicorn（%s）" % exc)
        return 2
    uvicorn.run(app, host=args.host, port=args.port, log_level=args.log_level)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
