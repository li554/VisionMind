# SPDX-License-Identifier: MIT
"""远端推理服务端（参考实现）。

客户端侧见 core/backend/remote_model.py；本包只依赖 fastapi + uvicorn + numpy + cv2，
不 import Qt，可独立部署到有 GPU 的机器上。
"""

from .app import create_app

__all__ = ["create_app"]
