# SPDX-License-Identifier: MIT
"""WeViSion 模型的封装（provider）。

统一接口下的两条约定：

1. load() 只做「权重目录能不能用」的检查：目录完整且装了 wevisone_vl 时，把真实
   后端注册进 service 并返回 True；否则返回 False（框架会报「权重不可用」）。
   客户端通常没装 wevisone_vl，因此默认仍是 False，不影响界面启动。
2. predict() 转发到 plugins.models_wevision.service 的 run() 契约，再把统一 dict
   转成框架结果对象；不可用或推理失败时返回空列表（不抛异常）。
"""

import os
from typing import Any, Dict, List

import numpy as np

from core.backend.models.base import ModelInterface

#: model_id -> 权重目录（供 service 的后端工厂查找）
_MODEL_DIRS: Dict[str, str] = {}


def _device() -> str:
    return os.environ.get("VISIONMIND_WEVISION_DEVICE") or "auto"


def _backend_factory(model_id: str, weight_files):
    """service 的后端工厂：按 model_id 找到目录后构造真实后端。"""
    from plugins.models_wevision.backend import WeVisOneInferenceBackend

    model_dir = _MODEL_DIRS.get(model_id) or _MODEL_DIRS.get("*") or ""
    return WeVisOneInferenceBackend(model_dir, device=_device())


class WeViSionWrapper(ModelInterface):
    """多任务模型封装：能装库时走真实推理，否则保持不可用。"""

    model_type = "wevision"
    type = "example"
    img_size = 1024

    def __init__(self, model_type: str = "wevision"):
        self.model_type = model_type or type(self).model_type
        self._loaded = False
        self._weight_path = ""
        self._weight_files: List[str] = []
        self._model_dir = ""

    @property
    def model_id(self) -> str:
        return getattr(self, "model_type", None) or "wevision"

    @property
    def weight_path(self) -> str:
        return self._weight_path

    @property
    def weight_files(self) -> List[str]:
        return list(self._weight_files)

    @property
    def model_dir(self) -> str:
        """真实推理用的权重目录（空表示不可用）。"""
        return self._model_dir

    # ------------------------------------------------------------------ 路径
    def _candidate_paths(self) -> List[str]:
        """候选权重路径：显式路径 + 注册表权重键 + 清单 files + weights 目录惯例。"""
        candidates: List[str] = []
        if self._weight_path:
            candidates.append(self._weight_path)
        try:
            from plugins.models_wevision.service import resolve_weight_paths

            candidates.extend(resolve_weight_paths(self.model_id) or [])
        except Exception:  # noqa: BLE001 - provider 不因辅助模块缺失而崩
            pass
        try:
            root = os.environ.get("VISIONMIND_WEIGHTS_DIR") or ""
            if not root:
                from core.common.app_paths import weights_dir

                root = weights_dir() or ""
            if root:
                for name in ("wevision/WeVisOne-VL-2B", "wevision", "WeVisOne-VL-2B"):
                    candidates.append(os.path.join(root, name))
        except Exception:  # noqa: BLE001
            pass
        return candidates

    def _existing_weight_files(self) -> List[str]:
        files: List[str] = []
        seen = set()
        for candidate in self._candidate_paths():
            for piece in str(candidate).split(","):
                piece = piece.strip()
                if not piece or piece in seen:
                    continue
                seen.add(piece)
                try:
                    if os.path.isfile(piece):
                        files.append(piece)
                except OSError:
                    continue
        return files

    # ------------------------------------------------------------------ 生命周期
    def load(self, weight_path: str = "") -> bool:
        """检查权重目录；能装库就注册真实后端并返回 True。"""
        self._weight_path = weight_path or ""
        self._weight_files = self._existing_weight_files()
        self._loaded = False
        self._model_dir = ""
        try:
            from plugins.models_wevision.backend import resolve_model_dir
        except Exception as exc:  # noqa: BLE001
            self.last_error = "WeVisOne 后端模块不可用：%s" % exc
            print("[WeViSion] 后端模块不可用：%r" % (exc,))
            return False

        model_dir = resolve_model_dir(self._candidate_paths())
        if not model_dir:
            return False
        try:
            import wevisone_vl  # noqa: F401 - 只检查推理库是否装了
        except Exception:  # noqa: BLE001 - 客户端常态：没有推理库
            self.last_error = ("未安装可选依赖 wevisone_vl（权重目录 %s）："
                               "pip install -e <WeVisOne-VL 仓库路径>" % model_dir)
            print("[WeViSion] 找到权重目录但未安装 wevisone_vl，推理不可用：%s" % model_dir)
            return False

        _MODEL_DIRS[self.model_id] = model_dir
        _MODEL_DIRS["*"] = model_dir
        try:
            from plugins.models_wevision.service import set_backend_factory

            set_backend_factory(_backend_factory)
        except Exception as exc:  # noqa: BLE001
            self.last_error = "注册 WeVisOne 后端工厂失败：%s" % exc
            print("[WeViSion] 注册后端工厂失败：%r" % (exc,))
            return False

        self._model_dir = model_dir
        self._loaded = True
        print("[WeViSion] 权重目录就绪：%s（device=%s）" % (model_dir, _device()))
        return True

    def get_features(self, image: np.ndarray):
        return None

    def predict(self, image: np.ndarray, bboxes=None, points=None, labels=None,
                texts=None, conf: float = 0.5, img_size: int = 1024,
                **kwargs) -> List[Any]:
        """转发到统一服务：task 缺省 detection，文本提示取 texts[0]。"""
        if not self._loaded:
            return []
        text = ""
        if texts:
            text = texts[0] if isinstance(texts, (list, tuple)) else str(texts)
        task = str(kwargs.get("task") or kwargs.get("task_type") or "detection")
        try:
            from plugins.models_wevision.backend import to_result_object
            from plugins.models_wevision.service import get_wevisone_service

            payload = get_wevisone_service().run(
                model_id=self.model_id,
                task=task,
                image=image,
                query=text,
                boxes=bboxes,
                points=points,
            )
        except Exception as exc:  # noqa: BLE001 - 推理失败不影响主流程
            print("[WeViSion] 推理失败：%r" % (exc,))
            return []
        if not payload or payload.get("status") != "ok":
            return []
        return [to_result_object(payload)]

    def release(self):
        self._loaded = False
        self._weight_files = []

    def reset_cache(self):
        pass

    @property
    def loaded(self) -> bool:
        return self._loaded
