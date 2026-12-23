# SPDX-License-Identifier: MIT
"""动作库分组：一级按插件，二级按插件内的子域小节。

动作注册时把归属写进 ActionMeta.plugin / plugin_label（见 action_registry），
核心插件的 16 个 category 在显示层合并成 5 个小节；数据层的 category 保持原值
（断言判定、agent 统计、录制回放都依赖它）。界面只按这里给出的顺序与显示名渲染。
"""

from typing import Dict, Iterable, List, Tuple

#: 一级分组顺序；未列出的插件按发现顺序追加到末尾
PLUGIN_ORDER = ["core", "annotation", "dashboard", "version", "testing"]

#: 一级分组显示名
PLUGIN_LABELS: Dict[str, str] = {
    "core": "核心",
    "annotation": "标注",
    "dashboard": "项目大厅",
    "version": "版本管理",
    "testing": "自动化测试",
}

#: 宿主动作 16 个 category → 5 个小节（只影响显示，不改 meta.category）
CORE_SECTIONS: Dict[str, str] = {
    "基础控制": "流程与断言",
    "循环控制": "流程与断言",
    "流程控制": "流程与断言",
    "断言": "流程与断言",
    "计时器": "流程与断言",
    "项目": "项目与文件",
    "文件": "项目与文件",
    "插件": "平台能力",
    "动作": "平台能力",
    "界面": "平台能力",
    "导航": "平台能力",
    "输入模拟": "输入与交互",
    "对话框交互": "输入与交互",
    "意图分析": "智能与评测",
    "评测": "智能与评测",
    "远端服务器": "平台能力",
}

#: 插件内小节顺序（未列出的按首次出现顺序追加）
SECTION_ORDER: Dict[str, List[str]] = {
    "core": ["流程与断言", "项目与文件", "平台能力", "输入与交互", "智能与评测"],
    "annotation": ["标注", "自动标注", "画布", "导航", "视图"],
    "dashboard": ["项目", "导航"],
    "version": ["版本管理", "资源管理"],
    "testing": ["自动化测试"],
}

DEFAULT_PLUGIN = "core"
DEFAULT_SECTION = "通用"


def plugin_display(plugin_id: str, fallback: str = "") -> str:
    """插件 id → 一级分组显示名。优先级：映射表 > 清单名 > id 本身。"""
    pid = (plugin_id or "").strip() or DEFAULT_PLUGIN
    return PLUGIN_LABELS.get(pid) or (fallback or "").strip() or pid


def section_of(plugin_id: str, category: str) -> str:
    """category → 插件内小节名（核心插件做显示层合并）。"""
    pid = (plugin_id or "").strip() or DEFAULT_PLUGIN
    category = (category or "").strip()
    if pid == DEFAULT_PLUGIN:
        return CORE_SECTIONS.get(category, category or DEFAULT_SECTION)
    return category or DEFAULT_SECTION


def resolve(meta) -> Tuple[str, str, str]:
    """ActionMeta → (plugin_id, plugin_label, section)。"""
    pid = (getattr(meta, "plugin", "") or "").strip() or DEFAULT_PLUGIN
    label = plugin_display(pid, getattr(meta, "plugin_label", ""))
    return pid, label, section_of(pid, getattr(meta, "category", ""))


def order_plugins(plugin_ids: Iterable[str]) -> List[str]:
    """按 PLUGIN_ORDER 排序（去重），未列出的按出现顺序追加到末尾。"""
    seen: List[str] = []
    for pid in plugin_ids:
        pid = (pid or "").strip() or DEFAULT_PLUGIN
        if pid not in seen:
            seen.append(pid)
    head = [p for p in PLUGIN_ORDER if p in seen]
    tail = [p for p in seen if p not in PLUGIN_ORDER]
    return head + tail


def order_sections(plugin_id: str, sections: Iterable[str]) -> List[str]:
    """按 SECTION_ORDER 排序（去重），未列出的按出现顺序追加。"""
    seen: List[str] = []
    for name in sections:
        name = (name or "").strip() or DEFAULT_SECTION
        if name not in seen:
            seen.append(name)
    preferred = SECTION_ORDER.get((plugin_id or "").strip() or DEFAULT_PLUGIN, [])
    head = [s for s in preferred if s in seen]
    tail = [s for s in seen if s not in preferred]
    return head + tail