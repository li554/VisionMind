---
name: visionmind-plugin-guide
description: 指导如何创建新插件、理解插件架构、使用 PluginContext、@action 装饰器（scope/params/工具化）、领域服务注册、PLUGIN.md 与提示词知识段、EventBus 通信、配置卡片、界面知识（uiGuide 与自动扫描），以及插件与核心/Agent 的交互方式。新建插件、修改 plugin.json 或排查插件加载问题时使用。
whenToUse: 需要新建或改造插件、写 plugin.json/PLUGIN.md、注册 @action 或领域服务、配置界面知识、打包与热重载插件、排查插件加载或贡献点问题时加载。
---

# VisionMind 插件开发指南

VisionMind 的插件系统基于物理隔离的目录结构、依赖拓扑排序加载、事件总线通信。
插件不仅向 UI 注册界面，还同时向 **Agent（AI 智能体）** 暴露能力：`@action` 方法即 LLM 工具，`PLUGIN.md` 即 Agent 的领域说明书。

---

## 1. 插件目录结构

每个插件是一个独立文件夹，放在 `plugins/` 下：

```
plugins/<plugin_id>/
├── plugin.json          # 元数据
├── plugin.py            # IPlugin 实现
├── PLUGIN.md            # ★ 必备：插件级 Agent 领域说明书（见第 5 节）
├── interfaces/
│   └── <id>_interface.py  # UI 界面（Interface QFrame 子类）
├── services/            # 领域服务（@action(scope="agent") 的承载层）
│   └── *_service.py
├── config.json          # 插件设置 schema（自动生成「XX 配置」页）
└── ...                  # 其他文件
```

### 1.1 插件目录与来源

内置与用户安装的插件都在 `plugins/<id>`，不靠目录区分来源：

- 安装/卸载/导出：配置页「安装插件…」或 Agent action `plugin.install` / `plugin.uninstall` /
  `plugin.export_package` / `plugin.inspect_package`，包格式为 `.vm`（见 11.2）；
- 覆盖安装或卸载前，旧版本整体备份到 `plugins/.backup/<id>-YYYYmmdd-HHMMSS`；
- 来源记录在 `core/plugins.json` 的 `_sources` 键（打包态为 `userdata/config/core/plugins.json`）：
  `builtin` 随程序分发、不可卸载，`user` 为用户安装、可卸载；没有该标记时按内置处理；
- 加载时按 `plugin.json` 的 `dependencies` 拓扑排序，同 id 只保留第一个。

### 1.2 plugin.json

```json
{
    "id": "annotation",
    "name": "手动标注",
    "version": "1.0.0",
    "description": "图像手动标注与交互式分割",
    "icon": "TAG",
    "order": 2,
    "dependencies": ["dashboard"],
    "entry": "plugin.py:AnnotationPlugin"
}
```

| 字段 | 必填 | 说明 |
|------|------|------|
| `id` | √ | 插件唯一标识，也是目录名 |
| `name` | √ | 显示名称 |
| `version` | | 语义化版本号 |
| `description` | | 功能描述 |
| `icon` | √ | 图标名称字符串（见下方图标清单） |
| `order` | √ | 导航栏排序序号，越小越靠前 |
| `dependencies` | | 依赖的插件 ID 列表，依赖者后加载 |
| `entry` | √ | `文件名:类名`，如 `"plugin.py:AnnotationPlugin"` |

插件还可以用 `contributes` 声明贡献点（v2 写法，与 `entry` 二选一或并存）。当前支持 13 类：

| 贡献点 | 内容 |
|--------|------|
| `capabilities` | 插件对外声明的能力名，供 `requires` 与其它插件判断 |
| `modelRoles` | 新增模型角色（`role` 的显示名、适用任务、默认模型） |
| `uiGuide` | 可选补充：页面控件已自动扫描（`ui_scanner`，QWidget 与 QML/QQuickWidget 里的控件都会扫），对话框字段由源码静态扫描（`dialog_scan`）得出，插件摘要也自动生成；只有快捷键这类扫不到的界面才手写。Agent 侧用 `ui.search` / `ui.describe` / `ui.dialog_steps` / `ui.coverage` 查询，合并优先级 action > 手写声明 > 页面扫描 > 源码扫描。**自检**：`ui.coverage` 的 `pages[页面键]` 里 `count`/`items` 非空即扫到；`ui.describe("nav:页面键")` 看该页控件与动作；改完界面 `ui.rescan(页面键)` 再看 |
| `pages` | 导航页面（`widget` + `text`/`icon`/`order`，可 `lazy`） |
| `models` | 模型类型/实例、下载清单条目（`class`/`files`/`catalog`） |
| `taskTypes` | 新任务类型及其形状、标注模式（`annotation` 声明 `modes`/`drawEnabled`/`panels`） |
| `formats` | 导入/导出格式与导出分派 |
| `commands` | Agent 命令（提示词段 + 处理函数） |
| `settings` | 设置项（配置卡 schema 与默认值） |
| `services` | 领域服务（自动注册其 `@action` 方法） |
| `importers` | 数据导入器 |
| `inferenceBackends` | 推理后端（客户端从哪儿拿模型对象） |
| `evaluators` | 评测指标 |

没有 `contributes` 时按 v1 写法：`entry` + `IPlugin.on_load` 里注册。

**可用图标字符串**（`PluginContext._resolve_icon` 解析）：`HOME`, `TAG`, `HISTORY`, `IMAGE`, `VIEW`, `ROBOT`, `RULER`, `TEST`, `FLOW`, `DIAGNOSE`, `TRAINING`, `SETTING`, `PEOPLE`, `FOLDER`, `EDIT`, `ADD`, `DELETE`, `SEARCH`, `SAVE`, `CLOSE`, `BRIGHTNESS`。
其中 `HOME`/`TAG`/`HISTORY` 已映射为项目自绘的主题化图标（`core/common/icons.py` 的 `AppIcon.DASHBOARD/TAG/HISTORY`，随明暗主题自动着色），其余解析为 FluentIcon。

### 1.3 IPlugin 接口

`core/plugin_manager.py` 中定义的抽象基类：

```python
from core.plugin_manager import IPlugin, PluginContext

class MyPlugin(IPlugin):
    @staticmethod
    def plugin_id():      return "my_plugin"
    @staticmethod
    def plugin_name():    return "我的插件"
    @staticmethod
    def plugin_icon():    return "TAG"
    @staticmethod
    def dependencies():   return ["dashboard"]

    def on_load(self, ctx: PluginContext):
        # 1. 创建领域服务与界面
        # 2. 先注册 service（Agent action），再注册界面（UI action）
        # 3. 注册到导航栏
        # 4. 注册配置卡片（可选）/ 订阅事件（可选）
        ...

    def on_unload(self, ctx: PluginContext):
        # 清理：移除界面、断开信号
        ...
```

---

## 2. PluginContext API

`PluginContext` 是插件与核心交互的唯一入口，通过 `on_load(ctx)` 获取。

| 方法/属性 | 说明 |
|------|------|
| `register_service(service_instance, prefix)` | 注册领域服务的 `@action` 方法（Agent 能力面），**应在 `register_interface` 之前调用**，且前缀一致 |
| `register_interface(widget, icon, text, order)` | 注册导航页面，自动注册界面（及 `draw_area`）的 `@action` 方法，并按域自动生成提示词知识段 |
| `remove_interface(widget)` | 移除导航页面 |
| `register_config_card(title, widget_class, order)` | 兼容保留：QML 设置页不渲染配置卡片，已无消费点（见 8.2） |
| `get_config_cards()` | 获取所有配置卡片（排序后） |
| `register_prompt_section(section_id, title, content, ...)` | 手动注册 Agent 提示词知识段（见第 6 节） |
| `subscribe(event, callback)` | 订阅事件总线事件（重载/卸载时自动退订） |
| `register_cleanup(callback)` | 登记插件自己申请的外部资源（线程/定时器/文件句柄/第三方回调），重载或卸载时执行，每个回调只执行一次 |
| `publish(event, data)` | 发布事件到事件总线 |
| `switch_to(widget)` | 切换到指定插件界面 |
| `register_importer` / `register_inference_backend` / `register_evaluator` | 数据导入 / 推理后端 / 评测指标贡献点 |
| `register_ui_element` / `remove_ui_element` | 运行期登记界面元素（与 `uiGuide` 贡献点同源，随插件卸载回收） |
| `register_annotation_consumer` / `register_annotation_action` / `register_annotation_hook` / `register_annotation_panel` | 标注域消费点、扩展菜单动作、生命周期 hook、面板 |
| `project_service` | 项目服务实例 |
| `event_bus` | 事件总线实例 |

---

## 3. Action 分层与 @action 装饰器（核心）

### 3.1 两层结构与 scope

VisionMind 的可调用操作分两层，`scope` 决定暴露对象：

| 层 | scope | 承载 | 用途 |
|----|-------|------|------|
| **领域服务层** | `scope="agent"` | `services/*_service.py`（如 `manual`/`auto`） | Agent（LLM）直接调用的核心逻辑，纯数据操作、无 UI 依赖 |
| **界面层** | `scope="ui"` | `interfaces/*_interface.py` | 工程回放（TestEngine）与 UI 入口；常见 `*_ui` 后缀包装（内部调用 service action 后刷新界面） |

> Agent 只看到 `scope="agent"` 的 action；`scope="ui"` 对 Agent 不可见。

### 3.2 装饰器签名（`core/common/action_registry.py`）

```python
def action(name: str, description: str = "", category: str = "通用",
           scope: str = "ui", params: Dict = None,
           read_only: bool = False, background: bool = False,
           aliases: tuple = None):
```

| 参数 | 必填 | 说明 |
|------|------|------|
| `name` | √ | action 名称，**全局唯一**。建议带**域前缀**（`域.动作`，如 `interact.add_sam_point`、`nav.select_image`） |
| `description` | | 功能描述。**Agent 的工具说明直接取自这里**，请写清前提条件、参数枚举含义、坐标约定等（支持 `\n` 多行） |
| `category` | | 分类标签（如 `"标注"`、`"画布"`、`"导航"`、`"自动标注"`），用于 Agent 工具分组与工具面显示 |
| `scope` | | `"agent"`=AI 可调用；`"ui"`=仅供工程回放（默认） |
| `params` | | 参数 schema（见 3.4），生成 OpenAI Function Calling 格式 |
| `read_only` | | `True`=纯查询/分析（计划模式下仍可见可调用） |
| `background` | | `True`=重计算（推理/批量/导出），Agent 调用时后台线程执行，不冻结界面 |
| `aliases` | | 兼容旧名，注册时一并登记为别名 |

### 3.3 命名与自动注册

- `register_interface` 从 `widget.objectName()` 生成前缀：`AnnotationInterface` → `annotation`
- `meta.name` 已含插件前缀时不重复添加；最终注册名 = `插件前缀.meta.name`，如 `annotation.interact.add_sam_point`
- `draw_area` 子组件的 `@action` 方法也以同一前缀注册
- 调用时支持**后缀匹配**（`toggle_tool` → `annotation.toggle_tool`）；多候选时优先解析 `scope="ui"` 的 action
- `@action` 包装器自动做两件事：录制（TestEngine 回放，嵌套调用只录最外层）+ OperationLogger 状态快照（供意图分析）

### 3.4 params 的四种格式（生成 Tool Schema）

```python
# 格式1：简单类型字符串
params={"direction": "int"}

# 格式2：带描述
params={"role": {"type": "str", "description": "模型角色：interactive/auto/plain/refine"}}

# 格式3：静态 enum
params={"mode": {"type": "str", "enum": ["seg", "det", "obb"],
                 "description": "任务模式: seg=分割, det=检测, obb=旋转框"}}

# 格式4：动态 enum（运行时由 DynamicToolManager 解析）
params={"image_path": {"type": "str", "dynamic_enum": "image_paths"}}

# 必填标记：dict 中 "required": True → 进入 schema 的 required 数组
params={"mode": {"type": "str", "required": True}}
```

`description` 会进入 Tool Schema，`name` 全局唯一且调用名带插件前缀（如 `annotation.manual.get_state`）。

### 3.5 界面知识：uiGuide 与自动扫描

**大部分界面知识是自动扫描的，不需要手写。** 启动与切页后，系统自动收集四类来源：

| 来源 | 由谁产出 | 说明 |
|------|---------|------|
| 控件树 | `core/common/ui_scanner.py` | 读取 Qt 控件的 `text()/placeholderText()/toolTip/title`；QML 页面读 `QQuickItem` 树（`_QML_MAX_NODES=800`），并额外静态扫描 QML 源文件的字面量（`text`→button、`placeholderText`→input、`title/displayText`→label） |
| 快捷键 | `core/common/shortcut_scan.py` | `ShortcutManager.DEFAULTS` + 运行时 `QAction`/`QShortcut`（页面首次打开后菜单才构建）+ 源码 AST 配对 `setShortcut("...")`（Ctrl+B、Ctrl+\\ 这类不会漏） |
| 面板 | `ui_scanner._scan_panels` | `QFrame/QDockWidget/QScrollArea` 子类且 `objectName` 非空、至少 8 个子控件 |
| 导航页 | `core/agent/ui_index.py` | 从 `NavigationBar._top_items/_bottom_items` 取位置，`where` 形如“左侧导航栏 底部 第 3 项” |

`contributes.uiGuide`（可选）**只补语义**，例如“这个按钮和哪个 action 配合、为什么存在”，不负责文案：

```json
{ "id": "button.testing_record", "kind": "button", "title": "录制操作",
  "description": "开始录制当前标注操作，生成可回放的场景", "where": "测试页 → 顶部工具栏",
  "plugin": "testing", "order": 10 }
```

调试用 `ui.list`（`kind` 可选，超 30 条只回 groups + sample）、`ui.search`（打分：id+5/title+4/description+2/where+1）、`ui.describe`（`action:`/`dialog:` 前缀可查动作与对话框）、`ui.dialog_steps`、`ui.rescan`、`ui.coverage`。

**QML 页懒加载**：`QmlHost` 在构造时 `setSource(...)`，但 `LazyPageHost` 页面要首次切页才会构建控件树；`core/main_window.py:_switch_interface` 在切页后调用 `_refresh_page_knowledge()` 补扫（`ui_scanner.ensure_scanned` + `shortcut_scan.ensure_registered`）。若某个入口查不到，先 `nav.switch_to` 到那个页面再用 `ui.search`。

**新插件 UI 可扫描性门禁（必须知道）**：
- 协议层不强制可扫描，只有两条硬约束：页面 `objectName()` 非空（`add_plugin_interface` 否则抛 `ValueError`）；manifest `pages` 的 `widget` 引用必须含 `:`（`@file.py:Class` 或 `module:Class`，`plugin_api._validate_page` 校验，否则记 issue 并丢弃该页）。
- 扫描是启发式的（见上表）：控件文字长度 2–24、跳过纯数字/符号/分隔符、单页最多 500 控件/120 条目、QML 源 ≤256KB、QML 节点 ≤800、面板需 objectName + ≥8 子控件。**动态文本（绑定变量）、纯 QLabel 文本、自绘控件、纯图标按钮扫不到，必须用 `contributes.uiGuide` 显式声明**。
- 门禁测试：`python -u tests/plugin/test_plugin_ui_scan_all.py`（遍历所有有页面的内置插件，断言每页条目非空、无截断、`ui.coverage` 有记录，并验证 `register_lazy_interface` 懒加载页切页后可扫）。
- 运行时若某页扫描 0 条目，`PluginManager._scan_built_pages` 会打印 `[PluginManager] 页面 'X' 未扫描到任何界面元素` 警告。
- 懒加载页：`_scan_built_pages` 不会把未构建的懒加载宿主标记为已扫；切页后 `_refresh_page_knowledge` 会扫真实页面。


---

## 4. 领域服务注册（register_service）

Agent 能力应放在 **service 层**（纯逻辑、可测试、无 UI 耦合），通过 `register_service` 注册：

```python
def on_load(self, ctx: PluginContext):
    from .interfaces.annotation_interface import AnnotationInterface

    self.interface = AnnotationInterface(ctx.project_service, None)
    # 先注册领域服务，让 @action(scope="agent") 优先注册，
    # 从而覆盖 interface 层的同名 action（Agent 拿到的是纯逻辑版本）
    ctx.register_service(self.interface.manual, prefix="annotation")
    ctx.register_service(self.interface.auto, prefix="annotation")
    ctx.register_interface(self.interface, "TAG", "手动标注", order=2)
```

要点：
- `register_service` 与 `register_interface` 使用**相同前缀**；先注册者的同名 action 优先生效
- 不要在 interface 层再造 `*_ui` 包装 action：数据变更由事件驱动刷新，菜单/快捷键/按钮直接 connect 同名方法（历史遗留的 `*_ui` 动作已逐步移除，详见第 9 节的注册判定表）
- 注册时自动打印 `[ActionRegistry] 注册 N 个 action 来自 <类名>`，可用于确认

---

## 5. PLUGIN.md（★ 必备）

每个插件必须提供 `PLUGIN.md` —— 这是 **Agent 的领域说明书**（运行时注入 Agent 的知识段由 `@action` 描述自动聚合与 `register_prompt_section` 生成，PLUGIN.md 是这些规则的权威源文档与约定载体），与 `core/PLUGIN.md`（全局基础提示词）配合工作。

格式参照 `plugins/annotation/PLUGIN.md`：

```markdown
# <plugin_id> — <插件名>

## 角色与定位
你是 <X> 插件的操作指南，负责……（一句话说明领域）

## 能力范围
- **分组名**：能力列表……

## 行为规则
1. **规则名**：约束与顺序要求（如"必须先 set_drawing_mode 再绘制"）……
   - 细则、反例、易错点（Agent 依据这些规则避免误操作）

## 核心概念与数据格式
### 坐标系统 / 任务模式 / 数据格式
（Agent 正确调用所需的概念与格式约定，含代码示例）
```

写作要求：
- **行为规则**要写"负面清单"（明确禁止什么），Agent 对反例的遵守远好于正面描述
- 数据格式给出 JSON 示例；枚举值给出完整含义映射
- 规则条目要可直接执行、可判定，避免空泛描述

此外还可用代码注册更细粒度的知识段（供 Agent 按需注入）：

```python
ctx.register_prompt_section(
    section_id="annotation.interact.sam",   # 建议格式 <plugin_id>.<domain>.<subdomain>
    title="SAM 交互分割详解",
    content="……（Markdown）",
    category="guide",                        # concept/guide/example/reference/rule
    keywords=["SAM", "打点"],
    scenes=["sam"],
    priority=6,
)
```

`register_interface` 还会**自动**按 action 名的域前缀（`interact/edit/nav/batch/resource/review/category/misc`）聚合生成 PromptSection；已手动注册过同 ID 段则跳过。Agent 侧通过 `ListPromptSectionsTool` 列出可用知识段。

---

## 6. 创建插件界面

### Interface 基类

定义在 `core/common/widgets/base.py`：

```python
from core.common.widgets.base import Interface

class MyInterface(Interface):
    def __init__(self, project_service=None, parent=None):
        super().__init__('MyInterface', parent)  # objectName = "MyInterface"
        self._init_state()
        self.init_ui()
        self.connect_signals()
```

**关键约定：**
- `objectName` 必须以 `Interface` 结尾（如 `"MyInterface"`），用于 ActionRegistry 前缀生成
- 构造函数接收 `project_service=None` 和 `parent=None`
- 如果实现 `set_project(project_info)` 方法，会在项目切换时自动被调用

### 6.1 用 QML + shadcn 搭界面（推荐）

新界面优先用 QML 画外观：样式来自仓库内置的组件库，不写 QSS、不手搓绘制。
业务逻辑、动作、信号、服务全部留在 Python 的 `*Interface` 里，QML 只负责呈现与回写。
参考实现（同一套写法，主程序的配置页、模型管理页与窗口外壳也在这里）：

| 页面 | QML | 页面类 | 桥 |
| --- | --- | --- | --- |
| 自动化测试 | `plugins/testing/qml/TestPage.qml` | `plugins/testing/interfaces/qml_page.py` | `plugins/testing/interfaces/qml_bridge.py` |
| 项目大厅 | `plugins/dashboard/qml/DashboardPage.qml` | `plugins/dashboard/interfaces/dashboard_qml_page.py` | 同文件内 `DashboardBridge` |
| 版本管理 | `plugins/version/qml/VersionPage.qml` | `plugins/version/interfaces/version_qml_page.py` | 同文件内 `VersionBridge` |
| 图像质检 | `plugins/quality/qml/QualityPage.qml` | `plugins/quality/interfaces/quality_qml_page.py` | 同文件内 `QualityBridge` |
| 标注界面（左右栏 + 模式栏 + 底栏） | `plugins/annotation/qml/AnnotationSidebar.qml`、`AnnotationPanel.qml`、`AnnotationModeBar.qml`、`AnnotationStatusBar.qml` | `plugins/annotation/interfaces/annotation_interface.py` | `plugins/annotation/interfaces/annotation_qml_bridge.py` |
| 系统配置（主程序） | `core/qml/AppUi/ConfigPage.qml` | `core/view/config_qml_page.py` | 同文件内 `ConfigBridge` |
| 模型管理（主程序） | `core/qml/AppUi/ModelManagerPage.qml` | `core/view/model_manager_qml_page.py` | 同文件内 `ModelManagerBridge` |
| 窗口外壳：标题栏 / 导航栏 / 状态栏 | `core/qml/AppUi/TitleBar.qml`、`NavRail.qml`、`StatusBar.qml` | `core/common/widgets/qml_title_bar.py`、`core/view/shell_qml.py` | `TitleBarBridge` / `NavRailBridge` / `StatusBarBridge` |
| 输入类对话框 | `core/qml/AppUi/FormDialog.qml` | `core/common/widgets/qml_form_dialog.py` | 同文件内 `FormDialogBridge` |
| 确认 / 提示框 | `core/qml/AppUi/ConfirmDialog.qml` | `core/common/widgets/qml_confirm_dialog.py` | 同文件内 `ConfirmBridge` |

深浅色不要各写一份：色板只有 `core/qml_support/theme.py`（注入成 QML 的 `Tokens`），shadcn 组件的色彩由
`core/qml/AppTheme/ThemeSync.qml` 同步（页面根对象放一行 `ThemeSync { syncDark: Tokens.dark }`）。

注意：离屏/无头（`QT_QPA_PLATFORM=offscreen`）跑测试或探针时，QML 创建期的***绑定***求值偶尔拿到
`Tokens`/`bridge` 为 `null`，stderr 会刷 `TypeError: Cannot read property 'xxx' of null`；同一份代码在真实窗口里
不复现（实测真机启动 NULL_HITS=0）。判定方法：让页面 `Component.onCompleted` 里打印一次
`Tokens === null`，若为 `false` 就是环境噪声，不要为此改动页面。
在页面里再写 `Theme.lightOverrides` / `Theme.darkOverrides` 会让同一程序出现两种深色，测试 `tests/plugin/test_testing_qml.py` 的 Q9 会拦住。

**窗口圆角要由 QML 外壳自己让角。** 主窗口是圆角的（`FramelessWindow._apply_round_mask` 给窗口加 mask，
最大化 / 全屏时清空 mask 变直角），但 `setMask` 只裁窗口自身的绘制，`QQuickWidget` 是矩形、会把四角盖回尖角。
所以铺到窗口边缘的外壳页（`TitleBar.qml`、`StatusBar.qml`）必须：根节点 `radius: bridge.maximized ? 0 : 10`、
对应 `QmlHost` 传 `transparent=True`（否则角部露出 QQuickWidget 的默认白底），
`FramelessWindow._sync_corner_state()` 会同时广播 `bridge.maximized` 并把外层 QSS 的 `border-radius` 切成 0。
只改其中之一都会留下白角或尖角；回归脚本是 `tests/plugin/test_window_round_corners.py`（W0–W6）。

输入类对话框不要再手写 `QFormLayout`：继承 `QmlFormDialog`，把字段写成数据即可。

```python
from core.common.widgets.qml_form_dialog import QmlFormDialog

dialog = QmlFormDialog(
    "新建项目",
    [
        {"key": "name", "label": "项目名称", "required": True, "placeholder": "例如: Defect"},
        {"key": "task", "label": "任务类型", "kind": "combo",
         "options": ["目标检测", "目标分割"], "value": "目标检测"},
    ],
    parent=self,
    desc="创建后自动切换到这个项目。",
    ok_text="立即创建",
)
if dialog.exec() != QDialog.DialogCode.Accepted:
    return
data = dialog.values()   # {'name': '…', 'task': '目标分割'}
```

字段支持 `string` / `combo` / `bool` / `path`，另有 `required` / `secret` / `placeholder` / `hint`；
必填校验与错误提示由基类负责，不用自己弹 `QMessageBox`。需要把结果换成业务要的形状时，
在调用处读 `values()` 再组装即可（例：`plugins/dashboard/interfaces/dashboard_actions.py` 的
`_prompt_display_name` 只取其中的显示名）。
对话框是一次性的：基类在 `done()` / `closeEvent` 里清空 QML 场景，否则关闭瞬间会刷 `Cannot read property ... of null`。

确认与提示别再用 `QMessageBox`：

```python
from core.common.widgets.qml_confirm_dialog import ask, inform

if not ask(self, '确认删除', f'删除项目 {name} 后不可撤销。',
           ok_text='确定删除', danger=True):
    return '已取消删除'

inform(self, '转换完成', '共处理 32 张图片')   # 只有一个「知道了」
```

`ask()` 返回 `bool`，语义与 `QMessageBox.question(...) == Yes` 一致；`danger=True` 换成红色图标与 Destructive 按钮；
正文按行数估算高度（上限 460px）。全仓只剩一处原生 `QMessageBox`：崩溃提示
（`core/common/exception_handler.py`——异常可能就出在 QML 引擎上，那时不能再弹 QML）。

设置页的两条边界，改配置界面时别踩回去：① 表单不是逐项手写，而是按 `settings.get_schema()` 的 key 清单分组渲染
（项目设置 / 快捷键配置 / AI 提供商三页有专用面板，数据层在 `core/view/config_panels.py`，逐段容错，某段读失败不会拖空整页）；
② 权重与 ONNX 路径只在模型管理页的「权重与目录」卡里配置（`core/common/model_paths.py` 提供分组），设置页不重复列。

#### 目录与最小骨架

```
plugins/my_plugin/
├── qml/
│   ├── qmldir            # 可选：多文件时用它组织模块（单入口单文件可以不要）
│   └── MyPage.qml        # 页面根对象，建议 Rectangle 铺满
├── interfaces/
│   ├── my_page.py        # 页面类：业务（服务/信号/@action）+ 装 QML
│   └── my_bridge.py      # 桥：QObject，QML 读写的那一层
└── plugin.py             # 只做装配
```

界面只有 QML 一版：页面类直接继承 `Interface`（`core/common/widgets/base.py`），
业务方法与 `@action` 留在页面类或它背后的 service 上。**不再有 QWidget 版界面，
也不需要环境变量回退开关** —— 主程序的页面已全部按这个形状收敛。

```python
import os

from PySide6.QtWidgets import QVBoxLayout

from core.common.widgets.base import Interface
from core.qml_support.host import QmlHost
from core.qml_support.theme import ThemeBridge
from .my_bridge import MyBridge


class MyPage(Interface):
    _qml_page = True          # 主窗口与 QML 冒烟测试按此识别「纯 QML 页」

    def __init__(self, project_service=None, parent=None):
        super().__init__("MyInterface", parent)   # 动作前缀靠 objectName，必须保持
        self.service = MyService(project_service)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._bridge = MyBridge(self)
        self._theme = ThemeBridge(self)
        self._host = QmlHost(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "qml", "MyPage.qml"),
            self._bridge, parent=self, object_name="MyQmlView", tokens=self._theme)
        layout.addWidget(self._host)
        if not self._host.load_ok:
            raise RuntimeError(self._host.load_error)   # 装载失败要明确报错，别静默降级
```

`plugin.py` 只做装配：

```python
@staticmethod
def _create_interface(project_service):
    from .interfaces.my_page import MyPage
    return MyPage(project_service)
```


#### 6.2 QmlHost：把 QML 装进 QWidget

`core/qml_support/host.py` 的 `QmlHost(qml_file, bridge, parent=None, object_name='QmlView', tokens=None, context_name='bridge')`
负责四件容易踩的事：QML 控件风格切 Basic、`core/qml` 加进 importPath、退出前清场景、把桥对象强引用住。

QML 侧固定拿到两个 context property：

- `bridge`：你的桥对象（临时参数用 `context_name='page'` 改名）
- `Tokens`：`ThemeBridge` 色表（`Tokens.bg` / `card` / `border` / `text` / `sub` / `faint` / `brand` / `ok` / `warn` / `err` / `chip` …）

名字是 `Tokens` 不是 `Theme`：`import Shadcn` 后 `Theme` 是库里的 singleton，同名会让绑定解析歧义。

**不要在 QML 的槽里同步销毁场景。** 按钮的 `onClicked` 里回调到 Python 后，如果那边
立刻执行 `host.shutdown()`（内部是 `view.setSource(QUrl())`）、`deleteLater()` 之外的删除动作，
Qt 会直接以 Fatal 中止整个进程：

```
Object 0x... destroyed while one of its QML signal handlers is in progress.
Most likely the object was deleted synchronously ... This behavior is NOT supported!
```

对话框这类「点按钮即关」的场景用 `core/qml_support/host.py` 里的排队版本，等事件循环转一圈再清：

```python
from core.qml_support.host import deferred_shutdown

def done(self, result):
    host, self._host = getattr(self, '_host', None), None
    deferred_shutdown(host)          # 不要写 host.shutdown()
    super().done(result)
```

参考实现：`core/common/widgets/qml_confirm_dialog.py`、`core/common/widgets/qml_form_dialog.py`；
回归用例 `tests/plugin/test_qml_dialogs.py` 的 D9/D10 会真的点一次 QML 按钮。

#### 6.3 Bridge：QML 与 Python 的唯一接口

桥是一个 `QObject`，三种成员：`Property`（读）、`Slot`（写/触发）、`Signal`（通知）。

```python
from PySide6.QtCore import Property, QObject, Signal, Slot
from core.qml_support.models import DictListModel

class _ItemsModel(DictListModel):
    _roles = {Qt.UserRole + 1: 'name', Qt.UserRole + 2: 'desc', Qt.UserRole + 3: 'state'}

class MyBridge(QObject):
    changed = Signal()                       # 一个信号驱动全部 Property 重算
    _items = _ItemsModel()

    def __init__(self, page):
        super().__init__(page)
        self._page = page

    def _emit(self):
        self.changed.emit()

    items = Property(QObject, lambda self: self._items, constant=True)
    count = Property(int, lambda self: len(self._items.rows()), notify=changed)
    statusText = Property(str, lambda self: self._status, notify=changed)

    @Slot()
    def reload(self):
        self._items.set_rows(self._page.service.list_rows())
        self._emit()
```

约定：

- 一个 `changed` 信号足够，不要为每个字段开信号；`Property(..., notify=changed)` 即可。
- 模型用 `DictListModel` 子类（只读行），`set_rows()` 内部已 `beginResetModel/endResetModel`。
- 列表行里不要塞 Python 对象；需要引用时回传索引或 id，槽里再查。
- QML 调用的方法一律 `@Slot(...)` 并声明参数类型；返回 dict/list 用 `Slot(result='QVariant')`。
- 桥里不要直接操作 QWidget 控件（QML 页里没有那些控件），也不要在槽里做耗时任务（用线程 + 信号回主线程）。

#### 6.4 QML 写法与实测坑

```qml
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn
import AppTheme 1.0      // 需要统一深浅色时
import LucideIcons 1.0

Rectangle {
    id: page
    color: Tokens.bg
    ThemeSync { syncDark: Tokens.dark }      // 一处同步 Shadcn 调色板

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            Text { text: '列表'; color: Tokens.text; font.pixelSize: 15; font.bold: true }
            Item { Layout.fillWidth: true }
            Button { text: '刷新'; variant: 'Outline'; iconName: 'refresh-cw'; onClicked: bridge.reload() }
        }

        ListView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            model: bridge.items
            spacing: 6
            clip: true
            delegate: Rectangle {
                required property string name
                required property string desc
                width: ListView.view.width
                height: 56
                radius: 8
                color: Tokens.card
                border.color: Tokens.border
                Text { anchors.left: parent.left; anchors.leftMargin: 12; anchors.verticalCenter: parent.verticalCenter
                       text: name; color: Tokens.text }
                Text { anchors.right: parent.right; anchors.rightMargin: 12; anchors.verticalCenter: parent.verticalCenter
                       text: desc; color: Tokens.faint }
            }
        }
    }
}
```

踩坑清单（都是真机踩过的）：

1. **delegate 用 `required property` + 裸名**。Qt6 里 `model.name` / `model.displayName` 会报
   `Unable to assign [undefined] to QString`，`model is not defined`。在 delegate 根节点声明
   `required property string name`，绑定里直接写 `name`。
2. **图标用 `LucideIcon`，不要用字符图标**：`LucideIcon { anchors.centerIn: parent; name: 'refresh-cw'; size: 16; color: Tokens.sub }`。
   可用名字见 `core/qml/LucideIcons/assets/lucide_codepoints.js`（如 `plus`、`trash-2`、`pencil`、`box`、`layers`、`folder-open`、`refresh-cw`、`arrow-right`）。
3. **组件库必须整目录平铺**。`core/qml/Shadcn` 里的 179 个 `.qml` 全在同一层、`qmldir` 逐行登记；
   保留上游子目录会出现 `FocusRing is not a type`。新增/替换组件时照此办理。
4. **深色不发黄、浅色不刺眼，只在一处写调色板**：用 `core/qml/AppTheme/ThemeSync.qml`（`syncDark: Tokens.dark`），
   不要在各个页面里重复写 `Theme.lightOverrides`，更不要在别处 `Binding { target: Theme }`（`Theme is not defined`）。
5. **文本里不要留换行**：步骤摘要等字段带 `\n` 会把卡片撑高，绑定里 `text: summary.replace(/\n/g, ' ')`。
6. **不要给 Python 桥对象设 `CppOwnership`**：设了之后 QML 侧取到 null（`Cannot read property 'bg' of null`），
   由 `QmlHost` 保存 Python 强引用即可。
7. **别在 QML 里做业务判断**，判断放桥里：QML 只读 Property、调 Slot。
8. **表格/复杂编辑控件慎用 QML 重写**，QML 那边没有 `QTableWidget` 的现成能力；用 `ListView` + 行委托更稳。

#### 6.5 页面类与 Interface 协作

页面类直接继承 `Interface`（`core/common/widgets/base.py`）。基类只做三件事：
`setObjectName`（动作前缀、QSS 定位、`find_interface` 都靠它）、`WA_StyledBackground`、
给主窗口一个可 `switchTo` 的容器。业务方法与 `@action` 就写在这个类上，不要再为 QML 包一层。

四条硬规则：

- `_qml_page = True` 必须写：主窗口与 `tests/plugin/test_qml_smoke.py` 按这个标记统计「纯 QML 页」，
  漏写会让冒烟测试少算一页。
- 桥 `*Bridge(QObject)` 由页面构造并持有，QML 只读 Property、只调 Slot；
  `QmlHost` 会替你把桥对象强引用住，**不要**再设 `CppOwnership`（设了 QML 侧取到 null）。
- 状态提示统一走页面上的钩子（如 `_notify(kind, title, text)`、`_set_status(text)`），
  由页面转给桥显示；业务代码里不要直接 `InfoBar.warning(...)`。
- 需要沿用旧控件形状时先看 `core/common/widgets/compat.py`（`PushButton` / `CaptionLabel` /
  `InfoBar` / `FIF` 等原生替身）与 `plugins/annotation/interfaces/ui_state.py`
  （`ListState` / `ComboState` / `CheckState` 等状态对象），别为迁就旧调用点再造一套 QWidget。

#### 6.6 验证与截图

- 契约测试放 `tests/plugin/test_qml_pages.py` 那类脚本里：断言 QML 文件存在、`_qml_page` 为真、
  `_host.load_ok` 与 `_host._view.rootObject()` 非空（页面类本身没有 `load_ok`，要读 host）、桥的槽可调用、
  QML 装载失败时构造函数明确抛错（已不再有 QWidget 回退）。
- 离屏截图要指定字体目录，否则所有文字是空白：`$env:QT_QPA_FONTDIR='C:\Windows\Fonts'`，
  并设 `QT_QPA_PLATFORM=offscreen`、`QT_QUICK_BACKEND=software`。
- 页面要单独截图时：`page.setParent(None); page.resize(1360, 820); page.show()` 之后再 `grab()`，
  挂在主窗口里会被布局压小。
- 截图目录用 `external/tmp/`（临时文件统一放这里），不要进版本库。

#### 6.7 反模式

- 「一个页面两套界面」：界面只有 QML 一份，别再留 QWidget 版做回退——两套状态机立刻分叉。
- 「QML 里存状态」：列表选中项、筛选条件放桥（Python）里，QML 被重建后状态不能丢。
- 「为 QML 单开一套 action」：动作照旧注册在 Interface 上，QML 通过桥调同一批方法。
- 「每个按钮都注册 action」：弹菜单、弹对话框、纯视觉开关不注册（见第 3 节判定表）。

#### 6.8 面板与画布布局约定

- **隐藏面板要隐藏整列容器**：面板是真的 `QSplitter` 子项（如 `sidebar`/`right_sidebar`），`setVisible(False)` 只藏 QML 内容会留下一条带背景和边框的空白列（QSS `#AnnotationSidebar`/`#AnnotationRightSidebar` 还画了边框）。正确做法是隐藏容器本身、把 splitter 尺寸该栏置 0、画布保底 240px，恢复时还原记录过的宽度。
- **折叠/展开后画布要重新 fit**：`DrawingWidget` 有 `_auto_fit` 开关；容器尺寸变化（`resizeEvent`）或 `reset_view()` 时按“适应窗口 ×0.9”重新计算 zoom 并居中；用户自己滚轮缩放/平移/聚焦后置 `False`，别强行夺回视图。
- **验证**：`tests/annotation/test_panel_collapse_layout.py` 直接断言 splitter 尺寸与 `zoom`，`config/scenario_annotation_panels.json` 走真实应用链路。

---

## 7. 事件总线通信

```python
def on_load(self, ctx: PluginContext):
    ctx.subscribe("project:selected", self.on_project_changed)

def on_project_changed(self, project_info):
    if hasattr(self.interface, 'set_project'):
        self.interface.set_project(project_info)
```

发布事件：`ctx.publish("project:selected", project_info)`。

---

## 8. 插件配置页 / 导航切换 / 加载流程

### 8.1 首选：config.json 的 schema（设置页自动生成）

插件自己的设置写成 `plugins/<id>/config.json`，启动时自动生成
「设置 → 插件管理 → <插件名> 配置」一页，不需要写任何界面代码：

```json
[
  {"key": "blur_threshold", "title": "模糊阈值", "type": "float",
   "min": 1.0, "max": 1000.0, "default": 80.0, "description": "越低越宽松。"},
  {"key": "auto_save", "title": "自动保存", "type": "combo",
   "options": ["打开", "关闭"], "default": "打开", "description": "完成操作后自动保存。"}
]
```

- 支持的 type：`string` / `int` / `float` / `bool` / `combo`
- 改值即保存（combo 选项变了立刻写回，字符串/数字失焦写入）
- `float` 在界面上按 1/100 精度显示（`80.0` 显示为 8000），保存时自动还原，
  schema 里正常写小数即可
- 打包态读写复制到 userdata 的副本，模板文件保持只读

### 8.2 例外：schema 表达不了的界面写在页面 QML 里

服务器列表、文件预览这类需要按钮/异步状态的自定义界面，**直接写在该插件的 QML 页里**：
数据经 `*Bridge` 暴露给 QML，动作照旧用 `@action` 注册。设置页只渲染
`settings.get_schema()` 的 key 清单，**不消费配置卡片** —— `ctx.register_config_card()` 与
`get_config_cards()` 为兼容保留，当前没有任何渲染方，注册了也不会出现在界面上。

现成的例子：本机服务端启停与远程服务器列表都在 `core/view/config_qml_page.py` 的
远程服务器面板里（`reloadServers` / `startLocalServer` / `stopLocalServer` / `localServerText`）。

**不要**为 config.json 里已有的字段再另做界面：同一批设置会出现两处入口，
且手写页往往只覆盖少数几项。

导航与切换：

```python
ctx.switch_to(widget)              # 通过 PluginContext
main_window.switchTo(widget)       # 直接通过 MainWindow
```

加载流程：

```
main.py
  └─ PluginManager(plugins_dir, config, context)
       ├─ load_config()              # 读取 core/plugins.json
       ├─ discover_plugins()         # 扫描 plugins/ 目录（新目录默认启用）
       └─ load_all()                 # 依赖拓扑排序后逐个加载
            └─ _load_plugin(id)      # 动态导入 entry 模块
                 └─ IPlugin.on_load(ctx)
                      ├─ ctx.register_service()        # Agent action（先）
                      ├─ ctx.register_interface()      # UI action + 自动提示词段
                      ├─ ctx.register_config_card()     # 兼容保留，设置页已不渲染
                      ├─ ctx.register_prompt_section()（可选）
                      └─ ctx.subscribe()
```

插件启停由 `core/plugins.json` 控制（新发现目录默认 `true`；置 `false` 跳过加载）。

---

## 9. 完整示例：创建新插件

### 目录

```
plugins/my_plugin/
├── plugin.json
├── PLUGIN.md          # ★ Agent 领域说明书
├── plugin.py
├── interfaces/
│   ├── my_page.py     # 页面类：业务 + 装 QML
│   └── my_bridge.py   # 桥：QObject
├── qml/
│   └── MyPage.qml     # 界面
├── services/
│   └── my_service.py  # 领域服务（Agent 能力）
└── config.json        # 插件设置 schema（自动生成配置页）
```

### plugin.json

```json
{
    "id": "my_plugin",
    "name": "我的插件",
    "version": "1.0.0",
    "description": "示例插件",
    "icon": "TAG",
    "order": 15,
    "dependencies": ["dashboard"],
    "entry": "plugin.py:MyPlugin"
}
```

### plugin.py

```python
from core.plugin_manager import IPlugin, PluginContext


class MyPlugin(IPlugin):
    @staticmethod
    def plugin_id(): return "my_plugin"

    @staticmethod
    def plugin_name(): return "我的插件"

    @staticmethod
    def plugin_icon(): return "TAG"

    @staticmethod
    def dependencies(): return ["dashboard"]

    def on_load(self, ctx: PluginContext):
        from .interfaces.my_page import MyPage
        from .services.my_service import MyService

        self.service = MyService()
        self.interface = MyPage(ctx.project_service)
        # 先 service（Agent action 优先），后 interface（UI action + 界面）
        ctx.register_service(self.service, prefix="my")
        ctx.register_interface(self.interface, "TAG", "我的插件", order=15)
        ctx.subscribe("project:selected", self.on_project_changed)

    def on_unload(self, ctx: PluginContext):
        ctx.remove_interface(self.interface)
        self.interface = None

    def on_project_changed(self, project_info):
        if hasattr(self.interface, 'set_project'):
            self.interface.set_project(project_info)
```

### services/my_service.py（Agent 能力层）

```python
from core.common.action_registry import action


class MyService:
    @action("data.process", description="处理一条数据。\n- data_id：数据唯一标识（必填）\n- mode：处理模式，fast=快速 / full=完整", category="数据处理",
            params={"data_id": {"type": "str", "required": True},
                    "mode": {"type": "str", "enum": ["fast", "full"]}},
            scope="agent")
    def process(self, data_id: str = "", mode: str = "fast"):
        # 纯逻辑，返回结构化结果（dict），Agent 直接消费
        return {"status": "ok", "data_id": data_id, "mode": mode}
```

**category 是自由声明的，不是白名单。** 分类只写在 `@action(category=...)` 里，注册进
`ActionRegistry` 后由界面、`action.categories` 查询服务、Agent 工具集动态读取：

- 不需要在任何地方登记分类名，也不需要改 `core/agent/dynamic_tool_manager.py`；
- 切到你的界面时，`get_interface_categories()` 会把**当前界面所在插件包**内所有已注册动作的
  category 自动加入检索加权（静态表 `INTERFACE_CATEGORIES` 只是人工偏好提示）；
- 分类名建议用领域词（如「数据处理」「图像质检」），不要为某个具体模型/算法单独开分类——
  模型差异应该体现在模型清单与任务/能力声明上，而不是再造一套专属动作。

**命名与分类的三条硬规则**（整理主程序 175 个动作后的结论）：

1. **动作名必须带域前缀**：`插件id.域.动作`（如 `testing.load_test_scenario`）或沿用宿主
   实例的 `域.动作`（如 `manual.select_image`）。裸名如 `load_test_scenario` 虽然还能靠
   `ActionRegistry` 的后缀匹配调通，但在动作库、分类统计和 Agent 工具列表里会失去归属。
2. **分类跟着功能域走，不跟着界面走**：同一个域的 agent 动作与界面动作放同一分类
   （服务层 `manual.*` 与界面 `manual.*_ui` 都归「标注」）；不要因为写在某个页面文件里就新开一类。
3. **清单命令也要写 category**：`plugin.json` 的 `contributes.commands[i]` 若不写
   `"category"`，会默认成插件 id 这样一个孤立分类。示例插件已统一写 `"category": "示例"`。

主程序当前收敛后的分类（13 个）：标注 / 画布 / 自动标注 / 导航 / 项目 / 版本管理 /
图像质检 / 资源管理 / 远端服务器 / 自动化测试 / 视图 / 自检 / 示例。自查脚本见
`external/tmp/audit_cats.py`（打印 TOTAL、CATS、每个分类的 action 列表与
`NO_PREFIX` 计数，后者应为 0）。

**不是界面上的每一处都要注册 action。** 判定标准是「这个操作是否可被复用」：

| 情形 | 是否注册 action |
|------|-----------------|
| 有操作语义、数据或状态会变（标注、筛选、切模型、导入导出） | 注册，service 层 scope="agent" 为主 |
| 弹一个菜单 / 打开一个对话框（纯界面跳转） | **不注册**，界面按钮直接 connect 方法 |
| 只改视觉呈现（缩放、显示开关、面板显隐） | 一般**不注册**；确有 Agent 需求时只注册一个动作，不要再造 *_ui 重复包装 |
| 与已有 agent 动作只差一次界面刷新 | **不注册**——数据变更由事件（annotation:annotations_changed 等）驱动刷新 |

界面菜单项本身不是 API：用户点开「一键标注」菜单里的每一项，背后都有独立的业务动作
（batch.one_click_by_all / resource.set_as_example / resource.set_rule），菜单只是这些动作的导航。

### PLUGIN.md

```markdown
# my_plugin — 我的插件

## 角色与定位
你负责……（领域一句话）

## 能力范围
- **数据处理**：process 数据处理（fast/full 两种模式）

## 行为规则
1. **模式选择**：用户未说明时默认 fast；要求完整分析时用 full
```

### interfaces/my_page.py（UI 层）

界面只有 QML 一版：页面类只留业务与 `@action`，外观与交互写在 `qml/MyPage.qml`，
两边靠 `MyBridge`（`QObject`）读写。

```python
import os

from PySide6.QtWidgets import QVBoxLayout

from core.common.action_registry import action
from core.common.widgets.base import Interface
from core.qml_support.host import QmlHost
from core.qml_support.theme import ThemeBridge

from .my_bridge import MyBridge


class MyPage(Interface):
    _qml_page = True          # 主窗口与 QML 冒烟测试按此识别「纯 QML 页」

    def __init__(self, project_service=None, parent=None):
        super().__init__("MyInterface", parent)   # 动作前缀靠 objectName，必须保持
        self.project_service = project_service
        self._bridge = MyBridge(self)
        self._theme = ThemeBridge(self)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._host = QmlHost(
            os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "qml", "MyPage.qml"),
            self._bridge, parent=self, object_name="MyQmlView", tokens=self._theme)
        layout.addWidget(self._host)
        if not self._host.load_ok:
            raise RuntimeError(self._host.load_error)

    @action("my.run_ui", description="UI 包装：调用 service 后刷新界面（供菜单/快捷键/回放）",
            category="数据处理", scope="ui")
    def run_ui(self):
        self._bridge.reload()
```

---

## 10. 现有插件清单

| ID | objectName | 导航名 | 依赖 | 设置页 |
|----|-----------|--------|------|--------|
| dashboard | `DashboardInterface` | 项目大厅 | 无 | 无 |
| annotation | `AnnotationInterface` | 手动标注 | dashboard | 远程服务器面板 + config.json schema |
| version | `VersionInterface` | 版本管理 | dashboard | 仅 config.json schema |
| quality | `QualityInterface` | 图像质检 | dashboard | 仅 config.json schema |
| hello_demo | `HelloInterface` | Hello 示例 | dashboard | 无（最小示例） |
| testing | QML 页（无传统 interface） | 自动化测试 | dashboard | 无 |
| example_model | 无页面 | — | models | 无 |
| example_task | 无页面 | — | — | 无 |
| annotation_formats | 无页面 | — | — | 无 |
| models_sam | 无页面 | — | models | 无 |
| models_sam_onnx | 无页面 | — | models | 无 |
| models_sam2 | 无页面 | — | models | 无 |
| models_sam3 | 无页面 | — | models | 无 |
| models_refine | 无页面 | — | models | 无 |
| models_wevision | 无页面 | — | models | 无 |
| *(built-in)* | `ConfigInterface` | 系统配置 | — | 按各插件 config.json 的 schema 渲染 |
| *(built-in)* | `ModelManagerInterface` | 模型管理 | — | 模型下载/导入/状态（导航栏底部） |

### 10.1 模型插件自带权重（`weights`）

模型插件的清单条目除了 `class` / `roles` / `tasks`，还能声明权重位置：

```json
{ "id": "wevision", "roles": ["text", "understand"], "requireWeights": true,
  "weights": "weights/wevision/WeVisOne-VL-2B", "class": "@provider.py:WeViSionWrapper" }
```

- `weights` 是**相对仓库根**的路径，目录或单文件都行；
- `requireWeights: true` 且该路径存在 → 类型直接进角色菜单，客户端不需要开任何服务端；
  路径不存在 → 退化为「需外接权重」，不进菜单（不会留一个点了就报错的空模型）；
- `weightPathKey`（设置页可改的路径键）优先，为空时回落 `weights`；
- 插件启用后模型就可用，不要再为单个模型造专属 action 或专属分类（推理走统一模型接口）。

> generation / training / unsupervised / inference / flow / kachi 等插件已移除（`core/plugins.json` 中未启用，无对应目录）；
> `testing` 是内置插件（order=11，默认启用），提供可视化测试编辑器、录制与回放，用法见 `visionmind-testing-guide` Skill。
> **新增或修改插件后，务必更新上表以保持文档准确。**

---

## 11. 热重载与打包分发

### 11.1 改代码立即生效

三种触发：配置页插件列表的「重新加载」按钮、Agent action `plugin.reload {"plugin_id": ...}`、
环境变量 `VISIONMIND_PLUGIN_WATCH=1`（轮询插件目录 mtime，1.5s 去抖后自动重载）。

重载会自动回收该插件注册过的一切（页面、`draw_area` action、服务、配置卡、提示词段、
状态处理器、事件订阅），并清理 `sys.modules` 与 `__pycache__` 后重新加载；依赖它的插件会级联
重载。**插件自己申请的外部资源必须用 `ctx.register_cleanup(fn)` 登记**，否则重载后会出现两份。

### 11.2 打包为 plugin.vm

```bash
python -m core.plugin_pack pack plugins/<id> -o <id>.vm   # 自动写 checksums.json
python -m core.plugin_pack inspect <id>.vm                # 只读检查 id/版本/文件数/校验和
```

`.vm` 是 zip：根级必须有 `plugin.json`，可选 `PLUGIN.md`/`README.md`/`checksums.json`；
单文件 ≤32MB、总量 ≤64MB、≤2000 文件，拒绝绝对路径/`..`/符号链接/`__pycache__`，不做代码签名。
安装落点 `plugins/<id>`（立即加载，升级会备份旧目录到 `plugins/.backup/<id>-YYYYmmdd-HHMMSS/`）；
界面入口是配置页「安装插件…」，Agent 入口是 `plugin.install / plugin.uninstall /
plugin.export_package / plugin.inspect_package`。与内置插件同 id 的包会被拒绝。

### 11.3 输出目录与临时文件

| 目录 | 内容 |
|------|------|
| `outputs/sessions` | Agent 会话文件、`agent.test_action` 与 `agent.review` 报告、`scripts/run_replay.py` 与 `run_dialog.py` 的汇总 JSON |
| `outputs/logs` | `crash_log_*.txt`、`mcp_core.log` |
| `outputs/states` | `first_run.json`、`mcp_core.json` 等运行状态 |
| `outputs/reports` | 全量 suite 报告 `full_suite*.json`、L4 判分 `knowledge_qa.json` |

路径统一由 `core/common/app_paths.py` 的 `sessions_dir()` / `logs_dir()` / `state_dir()` 给出，不要自己拼
`outputs/`（打包态会落到 `userdata/outputs/...`）。开发期的临时产物（导出的测试项目、调试脚本输出）
放 `external/tmp/`，例如流程测试项目 `external/tmp/flowtests/projects`，不要提交。

### 11.4 推理服务端（core/server）

远端推理的服务端在 `core/server/`（独立进程，不依赖 Qt），入口 `core/server.py`：

```bash
pip install -r core/server/requirements-server.txt
python core/server.py --config core/server/config.example.json \
    --host 0.0.0.0 --port 8000 --token xxx
```

等价入口 `python -m core.server.run`。客户端只需在模型清单条目写 `"backend": "remote"` +
`endpoint`（或 `endpointSetting` / `endpointEnv`），`ModelFactory.create` 会返回 `RemoteModel`，
上层代码不变；协议与部署细节见 `docs/ours/inference-server.md`。
