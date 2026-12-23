# SPDX-License-Identifier: MIT
"""绘制模式（画布 mode 数值）的唯一事实源。

界面（DrawingWidget.mode）、agent 工具（interact.toggle_tool 的 enum）、
状态输出（get_state 的 drawing_mode_name）以前各写一张表，新增工具时容易漏改。
现在统一从这里取值：这里只放纯常量与查表方法，不依赖 Qt，core 侧可直接 import。
"""


class DrawingMode:
    EDIT = 0
    RECT = 1
    POLYGON = 2
    SAM = 3  # AI 点工具 (智能分割点)
    OBB = 4
    ROI = 5
    AI_RECT = 6  # AI 矩形框工具
    POINT = 7  # 关键点标注工具

    #: 数值 → 工具名（agent 参数与状态输出使用；新增工具只加这里）
    NAMES = {
        EDIT: "edit",
        RECT: "rect",
        POLYGON: "polygon",
        SAM: "sam",
        OBB: "obb",
        ROI: "roi",
        AI_RECT: "ai_rect",
        POINT: "point",
    }

    #: 内置默认工具顺序。界面实际显示的工具来自 annotation.tools 扩展点
    #: （第三方插件可追加），这里的顺序只作无插件场景的默认值。
    TOOL_ORDER = (SAM, AI_RECT, RECT, POLYGON, OBB, POINT, EDIT, ROI)

    #: 数值 → 交互族（画布按族分派绘制逻辑）。插件贡献的新模式也复用一个族，
    #: 由 plugins.annotation.drawing_modes 扩展点查询；这里只放内置兜底。
    BEHAVIORS = {
        EDIT: "edit",
        RECT: "rect",
        POLYGON: "polygon",
        SAM: "sam",
        OBB: "obb",
        ROI: "roi",
        AI_RECT: "ai_rect",
        POINT: "point",
    }

    @classmethod
    def behavior_of(cls, mode) -> str:
        """模式值 → 内置交互族；未知值回落 "edit"（只读，不误触绘制）。"""
        try:
            return cls.BEHAVIORS.get(int(mode), "edit")
        except (TypeError, ValueError):
            return "edit"

    @classmethod
    def name_of(cls, mode) -> str:
        """模式值 → 工具名；未知值返回 "unknown"。"""
        try:
            return cls.NAMES.get(int(mode), "unknown")
        except (TypeError, ValueError):
            return "unknown"

    @classmethod
    def tool_names(cls) -> list:
        """界面可切换工具的名字序列（按工具栏顺序）。"""
        return [cls.NAMES[m] for m in cls.TOOL_ORDER]
