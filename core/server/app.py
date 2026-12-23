# SPDX-License-Identifier: MIT
"""FastAPI 应用：GET /health + POST /v1/run。

契约见 core/backend/remote_model.py。

**服务端没有任何自己的模型配置**：类型来自插件清单 `contributes.models`
（与客户端同一个 `parse_manifest` + `apply_manifest`），实例（权重）来自
本地那份 `core.json` 的 `custom_models.instances`（界面「添加自定义模型」写的）。
所以"加一个模型"= 在插件里声明类型 + 在本地加一个实例，服务端不用改代码。
"""

from __future__ import annotations

import os
import secrets
import time
from typing import Any, Dict, Optional

from fastapi import Depends, FastAPI, Header, HTTPException

from .backends import BackendError, BackendUnavailable, RequestError, decode_image
from .model_cache import ModelCache
from .model_source import load_core_config
from .plugin_loader import builtin_models, load_models_from_plugins
from core.plugin_bootstrap import bootstrap_manifest_contributions
from .schema import RunRequest, RunResponse

#: 本地 core.json 路径环境变量（与客户端同一份文件格式）
CONFIG_ENV = "VISIONMIND_CORE_CONFIG"
#: 令牌环境变量（与客户端 DEFAULT_REMOTE_TOKEN 同名）
TOKEN_ENV = "VISIONMIND_REMOTE_TOKEN"


def _resolve_auth_token(token: Optional[str] = None) -> str:
    """解析 Bearer 令牌；未显式提供时生成本进程内有效的高熵随机令牌。"""
    supplied = token if token is not None else os.environ.get(TOKEN_ENV, "")
    supplied = str(supplied or "").strip()
    return supplied or secrets.token_urlsafe(32)


def create_app(core_config: Optional[str] = None, token: Optional[str] = None,
               plugins_dir: Optional[str] = None) -> FastAPI:
    """构造应用。

    Args:
        core_config: 本地 core.json 路径（覆盖本机实例表）；留空则沿用本机那份
        token: Bearer token；留空则生成本进程内随机令牌（始终启用鉴权）
        plugins_dir: 插件目录；留空则只有内置契约桩
    """
    builtin_models()
    bootstrap_manifest_contributions(kinds=("formats",))
    if plugins_dir:
        load_models_from_plugins(plugins_dir)

    target = (core_config if core_config is not None
              else os.environ.get(CONFIG_ENV, "")).strip()
    if target:
        loaded_cfg = load_core_config(target)
        if loaded_cfg.get("status") == "error":
            print("[server] 实例表载入失败：%s" % loaded_cfg.get("message"))

    auth_token = _resolve_auth_token(token)
    cache = ModelCache()

    app = FastAPI(title="VisionMind Remote Inference", version="1.3.0")

    def check_auth(authorization: Optional[str] = Header(default=None)) -> None:
        if not secrets.compare_digest((authorization or "").strip(),
                                      "Bearer " + auth_token):
            raise HTTPException(status_code=401, detail="鉴权失败：缺少或错误的 Bearer token")

    @app.get("/health")
    def health() -> Dict[str, Any]:
        # 仅最小存活探针；不泄露模型、插件、路径或鉴权配置。
        return {"status": "ok"}

    @app.post("/v1/run", response_model=RunResponse)
    def run(req: RunRequest, _auth=Depends(check_auth)) -> RunResponse:
        started = time.time()
        available = cache.ids()
        model_id = (req.model_id or "").strip()
        if not model_id or model_id not in available:
            raise HTTPException(
                status_code=404,
                detail="未知 model_id：%r（可用：%s）"
                       % (model_id, ", ".join(available) or "无"))
        try:
            image = decode_image(req.image)
        except RequestError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        task = (req.task or "").strip()
        try:
            model = cache.get(model_id)
            payload = model.predict(image, task, dict(req.prompts or {}))
        except RequestError as exc:
            raise HTTPException(status_code=422, detail=str(exc))
        except BackendUnavailable as exc:
            raise HTTPException(status_code=501, detail=str(exc)[:300])
        except BackendError as exc:
            raise HTTPException(status_code=500, detail=str(exc)[:300])
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=500, detail=("推理异常：%s" % exc)[:300])

        payload = {k: v for k, v in (payload or {}).items() if k in RunResponse.model_fields}
        payload["model_id"] = model_id
        payload["task"] = task
        payload["elapsed_ms"] = round((time.time() - started) * 1000.0, 1)
        return RunResponse(**payload)

    return app


#: uvicorn 默认入口（配置来自环境变量）
app = create_app()
