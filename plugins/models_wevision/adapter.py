# SPDX-License-Identifier: MIT
"""WeViSion 示范模型的适配器。

适配器是「模型能力」的实际执行者，约定：

  available()                                    -> bool        模型是否可用（权重/后端就绪）
  run(task, image, query=None, boxes=None, points=None) -> dict  统一运行契约
  segment(image, **kwargs)                       -> list[dict]  示例分割（基于 run）
  prompt_from_image(image, **kwargs)             -> list[str]   看图生成提示词（基于 run）

标注界面的消费点按能力挑模型，再通过 core.model_api.get_adapter(model_id)
调到这里；所有任务最终都委托给 plugins.models_wevision.service。
"""

from typing import Any, Dict, List, Optional

import numpy as np


class WeViSionAdapter:
    def __init__(self, model_id: str = "wevision"):
        self.model_id = model_id

    # ------------------------------------------------------------------ 状态
    def available(self) -> bool:
        """权重/推理后端是否就绪（骨架默认 False）。"""
        try:
            from plugins.models_wevision.service import get_wevisone_service

            return bool(get_wevisone_service().available(self.model_id))
        except Exception:  # noqa: BLE001 - 适配器只负责汇报，不把异常抛给界面
            return False

    def unavailable_reason(self) -> str:
        try:
            from plugins.models_wevision.service import get_wevisone_service

            return get_wevisone_service().unavailable_reason(self.model_id)
        except Exception:  # noqa: BLE001
            return "WeViSion 不可用"

    # ------------------------------------------------------------------ 契约
    def run(
        self,
        task: str,
        image: Any,
        query: Optional[str] = None,
        boxes: Any = None,
        points: Any = None,
    ) -> Dict[str, Any]:
        """统一运行契约：直接委托 service.run。

        Raises:
            WeVisOneUnavailable: 模型不可用。
            ValueError: task/image 参数非法。
        """
        from plugins.models_wevision.service import get_wevisone_service

        return get_wevisone_service().run(
            model_id=self.model_id,
            task=task,
            image=image,
            query=query,
            boxes=boxes,
            points=points,
        )

    # ------------------------------------------------------------------ 能力
    def segment(self, image: np.ndarray, **kwargs) -> List[Dict[str, Any]]:
        """文本提示 / 框提示分割：基于 run('segmentation') 的结果。

        能力声明为 ``segment_text``：``kwargs["text"]``（或 ``prompt``）会作为
        ``query`` 传给后端，由模型的文本提示链路做开集分割。不支持示例输入
        （示例标注模式会退化为普通分割）。
        """
        if not self.available():
            raise RuntimeError("WeViSion 插件未提供权重，无法执行分割")
        query = kwargs.get("text") or kwargs.get("prompt") or kwargs.get("query") or ""
        result = self.run(
            "segmentation",
            image,
            query=query or None,
            boxes=kwargs.get("boxes"),
            points=kwargs.get("points"),
        )
        masks = result.get("masks") or []
        boxes = result.get("boxes") or []
        labels = result.get("labels") or []
        scores = result.get("scores") or []
        items: List[Dict[str, Any]] = []
        for index, box in enumerate(boxes):
            items.append(
                {
                    "bbox": list(box),
                    "label": labels[index] if index < len(labels) else "",
                    "score": scores[index] if index < len(scores) else 0.0,
                }
            )
        if items:
            return items
        return [{"mask": mask} for mask in masks]

    def prompt_from_image(self, image: np.ndarray, **kwargs) -> List[str]:
        """看图生成提示词：基于 run('referring') 的结果（能力 ``prompt_gen``）。"""
        if not self.available():
            raise RuntimeError("WeViSion 插件未提供权重，无法生成提示词")
        result = self.run(
            "referring",
            image,
            query=kwargs.get("text") or kwargs.get("query") or "",
        )
        texts = result.get("texts") or []
        if texts:
            return [str(text) for text in texts]
        return [str(label) for label in (result.get("labels") or [])]
