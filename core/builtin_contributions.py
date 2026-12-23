# SPDX-License-Identifier: MIT
"""内置能力（= 核心自带插件）的声明式贡献数据。

这里刻意使用与 `plugin.json` 的 `contributes` **完全同形**的纯 dict 数据：
- 任务类型 det / seg / obb
- 标注格式由插件 `annotation_formats` 贡献，本模块不再声明

模型清单的来源是模型插件（`plugins/models_*/contributes.models[].catalog`）；
`resources/models.json` 默认留空，只作可人工编辑的内置扩展位，
由 `core/backend/model_catalog.py` 与插件贡献合并，不在此重复声明。

本模块只含数据，不 import 任何业务模块，避免循环依赖。
"""

BUILTIN_TASK_TYPES = [
    {
        "id": "det",
        "name": "目标检测",
        "icon": "TAG",
        "order": 10,
        "defaultExport": "yolo",
        "shapeKinds": ["rectangle"],
        "annotation": {"modes": ["rect"], "defaultMode": "rect",
                       "shapeType": {"rect": "rectangle"}, "buttonTask": {"rect": "det"}},
        "exporter": {"yolo": "builtin", "coco": "builtin", "voc": "builtin", "labelme": "builtin"},
    },
    {
        "id": "seg",
        "name": "目标分割",
        "icon": "TAG",
        "order": 20,
        "defaultExport": "yoloseg",
        "shapeKinds": ["polygon", "mask"],
        "annotation": {"modes": ["poly"], "defaultMode": "poly",
                       "shapeType": {"poly": "polygon"}, "buttonTask": {"poly": "seg"}},
        "exporter": {"yoloseg": "builtin", "coco": "builtin", "labelme": "builtin"},
    },
    {
        "id": "obb",
        "name": "旋转目标检测",
        "icon": "TAG",
        "order": 30,
        "defaultExport": "yoloobb",
        "shapeKinds": ["rotation"],
        "annotation": {"modes": ["obb"], "defaultMode": "obb",
                       "shapeType": {"obb": "rotation"}, "buttonTask": {"obb": "obb"}},
        "exporter": {"yoloobb": "builtin"},
        "requiresRotation": True,
    },
]

#: 内置能力契约：模型清单聚合器（消费方用 ctx.require_capability("models") 取用）
BUILTIN_CAPABILITIES = [
    {
        "name": "models",
        "provider": "core.model_api:builtin_provider",
        "description": "模型清单与推理器（模型插件贡献 + 可选内置扩展位）",
    },
]

BUILTIN_CONTRIBUTIONS = {
    "capabilities": BUILTIN_CAPABILITIES,
    "taskTypes": BUILTIN_TASK_TYPES,
}
