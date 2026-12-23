# SPDX-License-Identifier: MIT
"""远端推理服务端命令行入口。

用法：
    python core/server.py --core-config core/core.json --port 8931 --token secret

模型来源与本地完全一致：类型来自 plugins/*/plugin.json 的 contributes.models，
实例（权重）来自该 core.json 的 custom_models.instances。

说明：本文件与包 core/server/ 同名。Python 解析 core.server 时包优先于同名模块，
因此代码里应使用 `from core.server.run import main`；本文件只作为
`python core/server.py` 的启动脚本存在。
"""
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from core.server.run import main  # noqa: E402


if __name__ == "__main__":
    raise SystemExit(main())
