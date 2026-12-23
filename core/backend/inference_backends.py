# SPDX-License-Identifier: MIT
"""推理后端注册表：把"模型对象怎么来"从 ModelFactory 里拆出来。

`ModelFactory.create` 曾经把远端转发硬编码成一行 `if backend == "remote"`；那部分现在
归 `core/backend/remote_servers.py` + `ModelFactory._create_remote`，这里只留可插拔后端
（本地 socket 服务、TensorRT 引擎、云端 API）。
这里定义 `BackendSpec`：后端就是一个工厂函数，返回"可 predict 的模型对象"。

    builder(info, model_type, weight_path) -> Optional[ModelInterface]

约定：
    * 返回 None 表示"这个后端不接管，请继续用本地 wrapper 构造"；
    * 返回对象表示"由我接管"，ModelFactory 直接把它交出去；
    * 未注册的 backend 名字回落 `local`（只打印一次提示），保持向后兼容。

贡献点写法（plugin.json）::

    "commands": [...],
    "inferenceBackends": [{
      "id": "trt", "label": "TensorRT 本地引擎", "priority": 200,
      "class": "@backend_trt.py:TrtBackend"
    }]
"""
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional


@dataclass
class BackendSpec:
    """一个推理后端：id 决定清单里 backend 字段的取值。"""

    id: str
    label: str = ""
    builder: Optional[Callable] = None
    owner: str = "core"
    priority: int = 100
    description: str = ""

    def build(self, info: dict, model_type: str, weight_path: Optional[str]):
        if self.builder is None:
            return None
        return self.builder(info or {}, model_type, weight_path)


class BackendRegistry:
    """全局推理后端表（先注册者赢，内置 local/remote 在启动早期占位）。"""

    def __init__(self) -> None:
        self._specs: Dict[str, BackendSpec] = {}

    def register(self, spec: BackendSpec) -> bool:
        sid = (getattr(spec, "id", "") or "").strip().lower()
        if not sid:
            print("[InferenceBackends] 跳过后端：id 为空")
            return False
        existing = self._specs.get(sid)
        if existing is not None and existing.owner != spec.owner:
            print("[InferenceBackends] 跳过后端 %r：已被 %s 占用（先注册者赢）"
                  % (sid, existing.owner))
            return False
        spec.id = sid
        self._specs[sid] = spec
        return True

    def unregister(self, backend_id: str, owner: Optional[str] = None) -> bool:
        spec = self._specs.get((backend_id or "").strip().lower())
        if spec is None:
            return False
        if owner is not None and spec.owner != owner:
            return False
        self._specs.pop(spec.id, None)
        return True

    def unregister_owner(self, owner: str) -> int:
        ids = [sid for sid, spec in self._specs.items() if spec.owner == owner]
        for sid in ids:
            self._specs.pop(sid, None)
        return len(ids)

    def get(self, backend_id: str) -> Optional[BackendSpec]:
        return self._specs.get((backend_id or "").strip().lower())

    def ids(self) -> List[str]:
        return sorted(self._specs)

    def list(self) -> List[BackendSpec]:
        return sorted(self._specs.values(), key=lambda s: (s.priority, s.id))

    def build(self, backend_id: str, info: dict, model_type: str,
              weight_path: Optional[str] = None):
        """按 backend 字段构造模型对象；不接管或后端不存在时返回 None。"""
        spec = self.get(backend_id)
        if spec is None:
            return None
        return spec.build(info, model_type, weight_path)

    def describe(self) -> dict:
        return {sid: {"label": s.label, "owner": s.owner, "priority": s.priority}
                for sid, s in self._specs.items()}


#: 全局推理后端注册表
inference_backends = BackendRegistry()


# ----------------------------------------------------------------------
# 内置后端
# ----------------------------------------------------------------------
def _local_builder(info: dict, model_type: str, weight_path):
    """本地后端：不接管，交回 ModelFactory 用 wrapper 构造。"""
    return None


def _remote_builder(info: dict, model_type: str, weight_path):
    """远端后端：不加载本地权重，改为 HTTP 调用 `/v1/run`。"""
    import os

    from core.backend.remote_model import (DEFAULT_REMOTE_TOKEN, RemoteModel,
                                           RemoteModelClient)

    endpoint = info.get("endpoint") or ""
    if not endpoint:
        setting_key = info.get("endpointSetting")
        if setting_key:
            from core.common.settings import settings
            endpoint = settings.get(setting_key, "") or ""
    if not endpoint:
        from core.backend.remote_model import RemoteModelError
        raise RemoteModelError(
            "[ModelFactory] 模型 %s 声明为远端推理但未配置地址（%s）"
            % (model_type, info.get("endpointSetting") or "endpoint"))
    token_env = info.get("endpointEnv") or DEFAULT_REMOTE_TOKEN
    token = os.environ.get(token_env, "")
    allow_insecure = bool(info.get("allow_insecure") or info.get("endpointInsecure"))
    return RemoteModel(RemoteModelClient(endpoint, token=token or None,
                                         allow_insecure=allow_insecure), model_type,
                       img_size=info.get("img_size", 640))


_BUILTIN_SPECS = (
    BackendSpec(id="local", label="本地权重", builder=_local_builder, priority=10),
    BackendSpec(id="remote", label="远端 HTTP 服务", builder=_remote_builder, priority=20),
)


def ensure_builtin_backends() -> int:
    """注册内置后端（幂等），返回本次新增数量。"""
    added = 0
    for spec in _BUILTIN_SPECS:
        if inference_backends.get(spec.id) is None and inference_backends.register(spec):
            added += 1
    return added
