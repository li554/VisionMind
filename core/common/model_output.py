# SPDX-License-Identifier: MIT
"""模型推理结果的统一容器。

`ModelOutput` 只定义"结果怎么装"，不定义"结果里有什么业务字段"：

- ``kind``：结果种类，自由字符串（``annotations`` / ``count`` / ``texts`` / ...）。
  由任务类型（``contributes.taskTypes.resultKind``）或消费点
  （``contributes.consumers.result_kind``）声明，核心不校验其取值。
- ``payload``：该种类的字段，由插件自己决定。仅 ``kind == "annotations"`` 的字段
  （``boxes`` / ``scores`` / ``classes`` / ``masks`` / ``names`` / ``polygons`` /
  ``points`` / ``texts`` / ``orig_img``）由 ``core/common/annotation_result.py``
  归一化成标注数据。

新增数据类型不需要修改本类：插件声明新的 ``kind`` 并提供自己的 ``normalizer``
即可，批量/单图/写盘链路原样复用。

放在 ``core/common`` 而不是 ``core/backend``，是为了让服务端（只依赖 numpy/cv2）
也能引用同一个结果类型，不必拉起 torch。
"""

from dataclasses import dataclass, field
from typing import Any, Dict


@dataclass
class ModelOutput:
    """模型推理结果的统一容器（字段语义见模块 docstring）。"""

    kind: str = "annotations"
    payload: Dict[str, Any] = field(default_factory=dict)
    model_id: str = ""
    task: str = ""

    def __len__(self) -> int:
        if self.kind != "annotations":
            return 0
        boxes = self.payload.get("boxes")
        try:
            return len(boxes) if boxes is not None else 0
        except TypeError:
            return 0

    def get(self, key: str, default: Any = None) -> Any:
        return self.payload.get(key, default)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "payload": dict(self.payload),
            "model_id": self.model_id,
            "task": self.task,
        }
