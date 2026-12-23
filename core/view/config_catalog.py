# SPDX-License-Identifier: MIT
"""设置页目录（唯一事实来源）。

QML 设置页（core/view/config_qml_page.py）从这里取「有哪些组、有哪些页、每个页
来自哪」，不再自己维护一份清单。

页面来源分三类，界面上要能分辨：
  builtin  核心 settings schema 渲染出的表单页（随 core/core.json 变化）
  panel    代码内专用面板（项目设置 / 快捷键 / 远程服务器 / AI 提供商）
  plugin   插件目录里的 config.json（运行时随插件启停增减）

历史问题（重构原因）：
  * 分组与页面清单原先在两处各写一遍，容易走样；
  * 「插件管理」一组里混了「已安装插件」「远程服务器」「插件 config.json」三类
    不同来源，用户看不出哪些是硬编码、哪些随插件启停；
  * 远程服务器靠锚点插在标注插件页之后，插件一禁用就掉到末尾。
"""

from core.common.plugin_config import PluginConfig
from core.view import model_roles

# 一级分组：按「配置归属于谁/哪一层」划分，顺序即界面顺序
GROUP_ORDER = ["app", "models", "project", "plugins", "agent"]
GROUP_LABELS = {
    "app": "应用",
    "models": "模型与推理",
    "project": "当前项目",
    "plugins": "插件",
    "agent": "AI 助手",
}

# 页面来源
SOURCE_BUILTIN = "builtin"
SOURCE_PANEL = "panel"
SOURCE_PLUGIN = "plugin"

# 导航徽标文案（插件页会拼上插件显示名）
SOURCE_LABELS = {
    SOURCE_BUILTIN: "内置",
    SOURCE_PANEL: "面板",
    SOURCE_PLUGIN: "插件",
}

# 各 schema 页用哪些键（唯一副本，QML 版与 QWidget 版都读这里）
_GENERAL_KEYS = ["theme", "outputs_root"]
# 模型角色相关的键不再在这里逐条列举：交给 core/view/model_roles.py 按角色推导
# （历史角色的显式键映射 + 新角色的 <role>_model / <role>_img_size 命名规则），
# 否则插件新增一个模型角色就得改这份清单，否则永远不建页。
_POSTPROCESS_KEYS = ["high_precision", "mask_smooth_enabled", "mask_smooth_epsilon"]
_SLICE_KEYS = ["slice_inference_enabled", "slice_rows", "slice_cols", "slice_overlap_ratio",
               "slice_postprocess_type", "slice_match_metric", "slice_match_threshold"]
_AI_KEYS = ["tool_expose_all", "tool_expose_all_max", "tool_max_count",
            "tool_max_tokens", "intent_analysis_enabled",
            "intent_analysis_cooldown"]
_MCP_KEYS = ["mcp_core_host", "mcp_core_port", "mcp_core_stop_on_app_exit"]
# 「当前项目」组的默认值页：只影响新建项目的初值，逐项目仍可在项目设置里改
_PROJECT_KEYS = ["default_export_format", "default_export_task"]


# 专用面板页（不走 schema 表单，数据层在 core/view/config_panels.py 或页面自身）
PANEL_PAGE_IDS = ("project", "shortcuts", "remote_servers", "ai_providers")


def _entry(entry_id, group_id, title, desc, source, items=None, owner="",
           source_label="", sections=None):
    """构造一个目录条目（字段固定，便于两版与测试共用）。

    sections 只给「一页多卡」的页面用（目前是 models_roles）：
    [{"title": 卡片标题, "desc": 卡片副标题}]，顺序即卡片顺序。
    """
    return {
        "id": entry_id,
        "group_id": group_id,
        "group": GROUP_LABELS.get(group_id, group_id),
        "title": title,
        "desc": desc,
        "source": source,
        "source_label": source_label or SOURCE_LABELS.get(source, ""),
        "owner": owner,
        "items": list(items or []),
        "sections": [dict(s) for s in (sections or [])],
    }


def _schema_items(schema, keys):
    wanted = set(keys)
    return [item for item in (schema or []) if item.get("key") in wanted]


def plugin_pages(plugins, read_schema=None):
    """插件 config.json 生成的页；没有 schema 的插件不建页。"""
    reader = read_schema or (lambda path: PluginConfig(path).get_schema())
    pages = []
    for plugin in plugins or []:
        plugin_id = str(plugin.get("id") or "")
        path = plugin.get("path") or ""
        if not plugin_id or not path or not plugin.get("loaded", True):
            continue
        try:
            schema = reader(path)
        except Exception:  # noqa: BLE001 - 单个插件配置坏了不影响设置页其它部分
            continue
        if not schema:
            continue
        name = str(plugin.get("name") or plugin_id)
        pages.append(_entry(
            "plugins_%s" % plugin_id, "plugins",
            "%s 配置" % name,
            "由插件 config.json 自动生成，改值即保存",
            SOURCE_PLUGIN, items=schema, owner=plugin_id,
            source_label="插件 · %s" % name,
        ))
    return pages


def build(schema, roles=None, plugins=None, read_plugin_schema=None):
    """返回有序目录条目列表。

    schema: core settings schema（settings.get_schema()）
    roles:  模型角色 spec 列表（core.model_api.list_roles()）
    plugins: [{"id","name","path","loaded"}]，供插件配置页使用
    """
    entries = []

    # ── 应用：外观与通用行为 + 键位 ──
    general_items = _schema_items(schema, _GENERAL_KEYS)
    if general_items:
        entries.append(_entry(
            "general", "app", "主题与通用", "应用外观与通用行为",
            SOURCE_BUILTIN, items=general_items,
        ))
    entries.append(_entry(
        "shortcuts", "app", "快捷键配置",
        "标注与画布键位表，可逐项改键或恢复默认", SOURCE_PANEL,
    ))

    # ── 模型与推理：所有角色集中在「模型配置」一页，每个角色一张卡片 ──
    # 卡片由 model_roles 按角色动态生成：插件新增角色（contributes.modelRoles）
    # 不需要改代码、也不需要改 core.json 就会多出一张卡。
    cards = model_roles.cards(schema, roles)
    if cards:
        model_roles.ensure_schema_items([i for c in cards for i in c["items"]])
        entries.append(_entry(
            "models_roles", "models", "模型配置",
            "每个模型角色一张卡片：绑定模型与输入尺寸；候选来自当前已安装的模型插件",
            SOURCE_BUILTIN,
            items=[i for c in cards for i in c["items"]],
            sections=[{"title": c["label"], "desc": c["desc"]} for c in cards],
        ))
    postprocess = _schema_items(schema, _POSTPROCESS_KEYS)
    if postprocess:
        entries.append(_entry(
            "inference_postprocess", "models", "细化处理",
            "掩码后处理与精度模式", SOURCE_BUILTIN, items=postprocess,
        ))
    slice_items = _schema_items(schema, _SLICE_KEYS)
    if slice_items:
        entries.append(_entry(
            "inference_slice", "models", "切片推理",
            "大图切片推理设置", SOURCE_BUILTIN, items=slice_items,
        ))
    entries.append(_entry(
        "remote_servers", "models", "远程服务器",
        "登记远端推理服务端，模型列表实时拉取；也可一键拉起本机服务端",
        SOURCE_PANEL,
    ))

    # ── 当前项目 ──
    # 默认值页在前：它决定「新建项目」的初值，逐项目仍可在下面的项目设置里改
    project_items = _schema_items(schema, _PROJECT_KEYS)
    if project_items:
        entries.append(_entry(
            "project_defaults", "project", "项目默认值",
            "新建项目时的任务类型与导出格式初值；候选来自已装载的任务与格式插件",
            SOURCE_BUILTIN, items=project_items,
        ))
    entries.append(_entry(
        "project", "project", "项目设置",
        "任务类型、导出格式、ROI、类别、提示词与示例", SOURCE_PANEL,
    ))

    # ── 插件：已安装列表 + 各插件自己的 config.json ──
    # 已安装插件列表由页面自己渲染（可开关、可安装），不是 schema 表单
    entries.append(_entry(
        "plugins_toggle", "plugins", "已安装插件",
        "启用/禁用下次启动生效；安装、卸载、重新加载立即生效", SOURCE_PANEL,
    ))
    entries.extend(plugin_pages(plugins, read_schema=read_plugin_schema))

    # ── AI 助手 ──
    ai_items = _schema_items(schema, _AI_KEYS)
    if ai_items:
        entries.append(_entry(
            "ai_agent", "agent", "AI 助手配置",
            "工具暴露与意图分析参数", SOURCE_BUILTIN, items=ai_items,
        ))
    entries.append(_entry(
        "ai_providers", "agent", "AI 提供商",
        "按提供商分组管理大语言模型 API，可切换激活提供商", SOURCE_PANEL,
    ))
    mcp_items = _schema_items(schema, _MCP_KEYS)
    if mcp_items:
        entries.append(_entry(
            "ai_mcp", "agent", "MCP 服务",
            "手动启动/停止独立 MCP 服务（实现位于 core/mcp/）",
            SOURCE_BUILTIN, items=mcp_items,
        ))

    return entries


def groups(entries):
    """目录里的组（按 GROUP_ORDER 排序，组内页序即条目顺序）。"""
    grouped = {}
    for entry in entries:
        grouped.setdefault(entry["group_id"], []).append(entry)
    order = [gid for gid in GROUP_ORDER if gid in grouped]
    order.extend([gid for gid in grouped if gid not in GROUP_ORDER])
    return [(gid, GROUP_LABELS.get(gid, gid), grouped[gid]) for gid in order]

