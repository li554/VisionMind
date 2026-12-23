---
name: visionmind-testing-guide
description: 指导如何创建 @action 装饰器方法 和 编写 JSON 测试流程配置（scenario_*.json）。包括 ActionRegistry 注册机制、装饰器参数说明、测试场景/步骤结构、断言用法、变量/表达式、Agent 对话与界面知识问答测试、录制与回放、七层全量测试工具链、最佳实践。新增或修改测试用例、跑回归、排查测试失败时使用。
whenToUse: 需要新增/修改测试场景（config/scenario_*.json 或 @action 步骤）、运行单测或七层 suite、处理 Agent 指令/界面知识问答测试、录制回放对齐、定位测试失败原因时加载。
---

# VisionMind 测试流程指南

指导创建 `@action` 方法（可被自动化测试调用的操作单元）和编写 JSON 测试配置文件。

---

## 1. 创建 Action

### 1.1 `@action` 装饰器

定义在 `core/common/action_registry.py`：

```python
def action(name: str, description: str = "", category: str = "通用",
           scope: str = "ui", params: Dict = None,
           read_only: bool = False, background: bool = False,
           aliases: tuple = None):
```

| 参数 | 必填 | 说明 |
|------|------|------|
| `name` | √ | action 名称，**全局唯一**。建议用 `snake_case`，并带**域前缀**（`域.动作`，如 `interact.add_sam_point`） |
| `description` | | 功能描述。**Agent 的工具说明直接取自这里**，请写清前提条件、参数枚举含义与坐标约定（支持 `\n` 多行） |
| `category` | | 分类标签（如 `"标注"`、`"画布"`、`"导航"`），用于 Agent 工具分组 |
| `scope` | | `"agent"`=AI 可调用（Agent 工具面只暴露这些）；`"ui"`=仅供工程回放与 UI 入口（默认），Agent 不可见 |
| `params` | | 参数 schema，支持四种格式（见 1.1.1），用于生成 OpenAI Function Calling 工具描述 |
| `read_only` | | `True`=纯查询/分析类（计划模式下仍可见可调用）；不改变 `scope` 语义 |
| `background` | | `True`=重计算类（推理/批量/导出），Agent 调用时在后台线程执行，不冻结界面 |
| `aliases` | | 兼容旧名：注册时一并登记为别名（旧名仍可调用，但不出现在动作列表里） |

#### 1.1.1 params 的四种格式

```python
# 格式1：简单类型字符串
params={"direction": "int"}

# 格式2：带描述
params={"role": {"type": "str", "description": "模型角色：interactive/auto/plain/refine"}}

# 格式3：静态 enum
params={"mode": {"type": "str", "enum": ["seg", "det", "obb"]}}

# 格式4：动态 enum（运行时由 DynamicToolManager 解析）
params={"image_path": {"type": "str", "dynamic_enum": "image_paths"}}

# 必填标记：dict 中 "required": True → 进入工具 schema 的 required 数组
params={"mode": {"type": "str", "required": True}}
```

`get_tool_schema()` 据此生成 OpenAI Function Calling 格式的工具描述（`description` 一并带入）。

### 1.2 基本结构

```python
from core.common.action_registry import action

class MyActions:
    @action("my_action", description="我的操作", category="通用",
            params={"param1": "str", "param2": "int"})
    def my_action(self, param1: str = "", param2: int = 0):
        """
        实现逻辑...
        """
        # 失败时返回 False，成功时返回 True
        if something_wrong:
            return False
        return True
```

**关键规则：**

- 方法必须属于某个类的实例方法（`self` 为第一参数）
- **返回值建议为 `bool`**：`True` = 成功，`False` = 失败，测试引擎据此判定步骤是否通过。返回 `None` 视为成功
- 参数建议提供默认值，方便从 JSON 配置中缺省调用
- 方法名不限（和 `name` 无关），但建议与 action name 一致或相近

### 1.3 Action 注册

#### 自动注册（推荐）

`plugin_manager.py` 在 `register_interface()` 中自动扫描所有继承 QWidget 的插件界面：

```python
# 自动注册界面类的 @action 方法，前缀 = objectName 去掉 "Interface" 后小写
# 例如 AnnotationInterface → 前缀 "annotation"
# 同时注册该界面的 draw_area 子组件
registry.register_instance(widget, prefix=prefix)
registry.register_instance(draw_area, prefix=prefix)
```

所以你在 `AnnotationInterface` 中写 `@action("select_image")`，最终注册名为 `annotation.select_image`。

#### 手动注册

在 `core/main.py` 中：

```python
registry = ActionRegistry.instance()
registry.register_instance(BuiltinActions())                     # 无前缀 → "wait", "assert", ...
registry.register_instance(InputSimulator(main_window), prefix="input")  # 前缀 "input" → "input.mouse", ...
registry.register_instance(main_window, prefix="main")           # → "main.switch_to"
```

### 1.4 别名机制

测试配置中通常使用**无前缀短名称**（如 `"select_image"`）。`TestEngine._register_aliases()` 自动为 `prefix.name` 创建别名 `name`：

```python
# annotation.select_image → 别名 select_image
# input.mouse         → 别名 mouse
```

所有 `@action` 方法的注册名和别名可以通过在运行时打印 `registry._actions` 和 `registry._aliases` 查看。

### 1.5 完整示例

**真实示例** — `drawing_widget.py` 中的 action：

```python
class DrawingWidget(QWidget):
    # ... 继承自 QWidget，由 plugin_manager 自动注册

    @action("set_drawing_mode", description="设置绘制模式", category="画布",
            params={"mode": "str"})
    def set_mode(self, mode):
        if isinstance(mode, str):
            mode = DrawingMode.from_string(mode)
        if mode is None:
            return False
        self.mode = mode
        self.update()
        return True

    @action("draw_rect", description="画矩形框", category="画布",
            params={"x": "int", "y": "int", "w": "int", "h": "int", "label": "str"})
    def action_draw_rect(self, x=100, y=100, w=200, h=200, label=""):
        annotation = {
            "type": "rect", "points": [[x, y], [x+w, y+h]],
            "label": label or "object"
        }
        self.add_annotation(annotation)
        return True
```

**框架基础设施** — `BuiltinActions` 在 `core/common/builtin_actions.py`：

```python
class BuiltinActions:
    def __init__(self, engine=None):
        self._engine = engine

    @action("set_variable", description="设置变量", category="基础控制",
            params={"name": "str", "value": "str"})
    def set_variable(self, name="", value=""):
        if self._engine:
            self._engine._variables[name] = value
        return True

    @action("assert", description="通用断言（lambda表达式）", category="断言",
            params={"check": "str", "message": "str"})
    def assert_check(self, check="", message=""):
        if not check:
            return False
        fn = eval(check)            # "lambda e: ..." → callable
        result = fn(self._engine)   # e = TestEngine
        return bool(result)
```

### 1.6 最佳实践

1. **一个 action 做一件事**：保持方法职责单一
2. **参数都有默认值**：`name=""`、`index=-1`、`value=None`，让 JSON 配置可以只传需要的字段
3. **错误时返回 False，不要抛异常**：测试引擎捕获异常后会标记失败，但返回 False 更清晰
4. **每个 action 都写 print 日志**：方便在控制台跟踪执行流程
5. **`self._engine` 绑定**：如果 action 需要访问 TestEngine（变量、界面引用），在 `__init__` 中接收 engine 参数
6. **新增或修改 action 后务必更新本 Skill 第 3 节的 Action 完整清单**：保持清单与实际代码一致，否则后续使用时会遗漏可用 action

---

## 2. 创建测试流程

> **不想手写 JSON？** 让 Agent 代劳，三步（对应 testing 插件的四个工具）：
>
> 1. `testing.scenario_draft(intent="导入图片，画一个框，保存")` —— 返回候选动作
>    （含中文作用、参数类型、调用示例）与一份流程骨架。
>    找不到合适动作时，用 `action.search("画框")` / `action.describe("annotation.edit.save_current")`
>    或 `ui.search("保存按钮")` 先摸清界面与动作。
> 2. `testing.create_scenario(name="导入并标注", steps=[{"action": ..., "params": {...}}])`
>    —— 校验动作名（未知动作返回 suggestions）、写盘 `config/scenario_<name>.json` 并载入编辑器；
>    单步参数用 `testing.set_step_param(row=1, key="index", value=2)` 微调。
> 3. `testing.explain_scenario(path)` 把流程逐条翻成中文给用户确认 →
>    `testing.replay_test_recipe(path)` 回放（或用户自己点「运行」）。
>
> 命令行等价物：`python core/main.py --test scenario_<name>.json`，退出码 0 即通过。

### 2.1 JSON 配置文件结构

配置文件放在 `config/` 目录下，以 `scenario_` 开头（如 `config/scenario_annotation.json`；旧 `test_` 前缀仍兼容，但新文件一律用 `scenario_`）：

```json
{
    "test_scenarios": [
        {
            "name": "场景名称",
            "description": "场景说明",
            "enabled": true,
            "steps": [
                { "action": "action_name", "param1": "value1", ... }
            ],
            "on_complete": { "action": "print_result", "message": "完成" }
        }
    ],
    "settings": {
        "default_wait_after_action": 200,
        "fail_on_error": false,
        "log_level": "info",
        "auto_close_on_complete": true
    }
}
```

### 2.2 场景（Scenario）字段

| 字段 | 必填 | 说明 |
|------|------|------|
| `name` | √ | 场景名称，测试报告中显示 |
| `description` | | 场景描述 |
| `enabled` | | `true` 执行，`false` 跳过。默认 `true` |
| `steps` | √ | 步骤数组 |
| `on_complete` | | 场景完成后的回调 action（常用于打印结果） |

### 2.3 步骤（Step）字段

每个 step 是一个 JSON 对象：

```json
{ "action": "action_name", "description": "说明", "wait_after": 500, ...参数 }
```

| 字段 | 必填 | 说明 |
|------|------|------|
| `action` | √ | action 名称（支持短名称，如 `"select_image"`） |
| `description` | | 步骤说明，打印到控制台 |
| `wait_after` | | 执行后等待时间（ms），覆盖 settings 中的默认值；录制器写入上限为 `MAX_WAIT_AFTER_MS=5000` |
| 其他字段 | | 传入 action 方法的参数 |

`wait` action 是例外，它的参数是 `duration`：

```json
{ "action": "wait", "duration": 2000, "description": "等待2秒" }
```

### 2.4 断言（Assertion）

使用 `assert` action 在流程中插入验证：

```json
{ "action": "assert",
  "check": "lambda e: '类别A' in e.annotation_interface.categories",
  "message": "类别A应存在" }
```

- `check` 是 Python lambda 字符串，接收 `e`（TestEngine 实例），返回 bool
- 断言失败时引擎打印 `[Assert FAIL]`，增加 `error_count`
- 如果 `settings.fail_on_error: true`，断言失败会中止当前场景

**safe_builtins 可用函数：** 断言环境为受限 eval，支持 `len/str/int/float/bool/list/dict/set/tuple/abs/min/max/sum/range/enumerate/zip/isinstance/hasattr/getattr/normpath` 及 `True/False/None`。**注意：`any`/`all` 不在白名单内**，需用「列表推导 + len」替代：

```json
# ✅ 推荐：遍历控件查找（any 不可用，用 len(...)>0）
{ "action": "assert",
  "check": "lambda e: len([e.annotation_interface.category_list.item(i).text() for i in range(e.annotation_interface.category_list.count()) if e.annotation_interface.category_list.item(i).text() == '新类别']) > 0",
  "message": "界面类别列表应显示新类别" }
```

**常用断言模式：**

```json
# 验证 categories
{ "action": "assert", "check": "lambda e: 'cat' in e.annotation_interface.categories" }
{ "action": "assert", "check": "lambda e: 'cat' not in e.annotation_interface.categories" }

# 验证 current_category
{ "action": "assert", "check": "lambda e: e.annotation_interface.current_category == 'cat'" }

# 验证当前图片
{ "action": "assert", "check": "lambda e: e.annotation_interface.file_list.currentRow() == 0" }

# 验证标注数量
{ "action": "assert", "check": "lambda e: len(e.annotation_interface.draw_area.annotations) > 0" }

# 验证 mode
{ "action": "assert", "check": "lambda e: e.annotation_interface.draw_area.mode is not None" }

# 验证导出格式（version 插件管理）
{ "action": "assert", "check": "lambda e: e.version_interface.export_format_combo.currentText() == 'yoloseg'" }

# 验证 checkbox 状态
{ "action": "assert", "check": "lambda e: e.annotation_interface.cb_show_bbox.isChecked()" }

# 验证筛选
{ "action": "assert", "check": "lambda e: e.annotation_interface.filter_category is None" }
{ "action": "assert", "check": "lambda e: e.annotation_interface.filter_size_range is not None" }

# 验证 ROI
{ "action": "assert", "check": "lambda e: e.annotation_interface.draw_area.persistent_roi is None" }

# 验证剪贴板
{ "action": "assert", "check": "lambda e: __import__('PySide6').QtWidgets.QApplication.clipboard().text() == e.annotation_interface.current_image_path" }

# 验证任务模式
{ "action": "assert", "check": "lambda e: e.annotation_interface.draw_area.task_mode == 'det'" }

# 验证 selected_index
{ "action": "assert", "check": "lambda e: e.annotation_interface.draw_area.selected_index >= 0" }

# 验证 zoom
{ "action": "assert", "check": "lambda e: e.annotation_interface.draw_area.zoom > 0.1" }

# 验证变量
{ "action": "assert", "check": "lambda e: e._variables.get('myvar') == 'expected'" }
```

### 2.5 变量和表达式

#### 内置变量

| 变量 | 说明 |
|------|------|
| `${loop_index}` | 当前循环索引（在 loop 步骤内使用） |
| `${project_count}` | 项目总数 |

#### 自定义变量

通过 `set_variable` 设置：

```json
{ "action": "set_variable", "name": "current_img", "value": "photo.jpg" }
```

之后在后续步骤中用 `${current_img}` 引用。变量替换作用于所有字符串字段（包括 `action` 名称）。

#### 算术表达式

`${loop_index % project_count}` 会被自动求值，支持简单算术表达式。

### 2.6 循环控制

```json
{ "action": "loop", "count": 3, "steps": [
    { "action": "select_image", "image_index": "${loop_index}" },
    { "action": "wait", "duration": 500 },
    { "action": "switch_image", "direction": 1, "description": "循环索引 ${loop_index}" }
]}
```

- `count`：循环次数
- `steps`：每次循环执行的步骤
- `${loop_index}` 自动从 0 递增

### 2.7 条件分支

```json
{ "action": "if", "condition": "has_categories", "then": [
    { "action": "delete_category", "category_name": "test" }
], "else": [
    { "action": "add_category", "category_name": "test" }
]}
```

支持的 `condition`：
- `has_categories` — categories 非空
- `has_annotations` — 当前图片有标注
- `has_images` — 文件列表非空
- `${var_name}` — 变量值为 truthy

### 2.8 等待策略

- 每个步骤执行后默认等待 `default_wait_after_action` ms（settings 中配置，默认 200ms）
- 单个步骤可覆盖：`"wait_after": 1000`
- 使用 `wait` action 插入等待：`{ "action": "wait", "duration": 3000 }`

### 2.9 Settings 说明

```json
"settings": {
    "default_wait_after_action": 200,   // 步骤间默认等待（ms）
    "fail_on_error": false,              // true=断言失败时终止场景；false=继续执行
    "log_level": "info",                 // 日志级别
    "auto_close_on_complete": true       // 完成后自动关闭
}
```

### 2.10 Agent 指令测试（内嵌 AI Agent）

用于自动化验证「自然语言指令 → Agent 工具执行 → 应用状态变更」链路，无需人工打开程序：

```json
{
    "name": "Agent指令-切换到下一张图片",
    "description": "发送指令并断言状态",
    "enabled": true,
    "steps": [
        { "action": "agent.initialize", "description": "初始化Agent（幂等，需系统配置API Key）" },
        { "action": "agent.chat", "text": "切换到下一张图片", "description": "发送指令（异步）" },
        { "action": "wait_until",
          "check": "lambda e: not e.main_window._ai_agent.is_busy()",
          "timeout": 180000, "interval": 1000, "message": "等待Agent执行完成" },
        { "action": "agent.result", "message": "Agent回复", "description": "打印LLM回复" },
        { "action": "assert",
          "check": "lambda e: e.annotation_interface.file_list.currentRow() == 1",
          "message": "当前图片应为第2张" }
    ]
}
```

关键点：

- `agent.initialize`：从当前激活的 AI 提供商配置读取 API Key（provider 配置），已初始化时幂等跳过；未配置 API Key 时返回 `False`
- `agent.chat`：异步发送指令，立即返回；Agent 未初始化或忙时返回 `False`
- `agent.wait_until`：轮询 `e.main_window._ai_agent.is_busy()` 直到 Agent 空闲（LLM 调用 + 工具执行期间主线程仍响应）
- `agent.result`：打印 `last_response`，便于人工核对 LLM 是否理解指令
- 场景间对话历史会累积；每个指令场景独立填写「发送 → 等待空闲 → 打印回复 → 断言状态」
- 无人值守跑批量场景时设 `VISIONMIND_TEST_AUTO_ANSWER=1`：Agent 调 `ask_user` 追问时会自动选第一个选项，不再无限等待（`core/agent/visionmind_agent.py` 的 requester）
- 需要核对会话确实落盘时用 `agent.verify_saved_session`（校验 `~/.corecoder/sessions/*.json` 存在且工具结果完整）
- 每道题/每条指令都是独立会话（`agent.chat` 的 `reset=True`），不要把前一条的状态当成前置

### 2.11 Agent 会话质量审查（agent.review）

只靠 `assert` 最终状态不足以验证 Agent 执行过程。`agent.review` 会解析**会话记录**（`agent._agent.messages`），还原 Agent 本次指令后的完整工具调用序列并逐项检查，运行完一条测试命令后据此判断：
① Agent 是否正常完成任务没有报错；② 是否真正完成了任务；③ 有没有多余的额外操作；④ 是否遵循「先输出 ## 执行计划 再调用工具」的行为规则。

```json
{ "action": "agent.review",
  "expected_tools": ["manual.get_state", "manual.add_category", "interact.set_drawing_mode", "interact.draw_rect", "manual.save_current"],
  "forbidden_tools": ["manual.remove_category", "manual.rename_category", "manual.clear_annotations", "manual.delete_annotation"],
  "save_report": "outputs/agent_review_07.json",
  "description": "审查会话：覆盖四类操作且无多余动作" }
```

| 参数 | 必填 | 说明 |
|------|------|------|
| `expected_tools` | | 期望被调用的工具**两段式名称**列表（如 `manual.navigate`/`manual.add_category`/`manual.get_state`），缺省不检查 |
| `forbidden_tools` | | 禁止调用的工具两段式名称列表，出现即判定为多余操作，缺省不检查 |
| `require_plan` | | 是否强制「按计划执行」检查，默认 `true`（严格）。单步简单任务（切图/加类别/切工具/查询）可设 `false` 豁免，报告仍如实显示 `plan_followed` 状态 |
| `save_report` | | 审查报告保存路径；留空自动保存到 `outputs/sessions/agent_review_时间戳.json` |

**5 项检查：**

| 检查项 | 含义 | 判定 |
|--------|------|------|
| `no_error` | 无工具报错 | 所有工具返回结果不以 `❌`/`Error` 开头 |
| `plan_followed` | 按计划执行 | 首次工具调用前助手消息须输出「## 执行计划」（规则来自 `core/AGENTS.md`） |
| `task_completed` | 任务完成 | 最后一条助手消息为纯文本回复（说明 Agent 正常收尾，而非卡在工具调用） |
| `expected_tools_ok` | 期望工具全部调用 | `expected_tools` 中的工具名都在调用序列中出现 |
| `forbidden_tools_ok` | 未调用禁止工具 | `forbidden_tools` 中的工具名都未出现 |

全部通过返回 `True`，任一失败返回 `False`（测试引擎计为步骤失败，场景随之标记失败），同时把**完整审查报告**打印到控制台并落盘：

```text
========== [Agent 会话审查] ==========
  指令: ...
  工具调用序列 (N 次):
    [1] ✅ get_state({})
    [2] ✅ add_category({"category_name": "巡检缺陷", "color": "#FF0000"})
    ...
  检查结果:
    ✅ 无工具报错
    ✅ 按计划执行（## 执行计划）
    ✅ 任务完成（有最终文本回复）
    ✅ 期望工具全部调用
    ✅ 无禁止工具被调用
  最终回复: ...
  审查结论: ✅ 通过
======================================
```

**审查范围：** 只审查**最后一条** user 指令之后的会话段（`agent.review` 自动定位），之前的场景消息不受影响。

**重要约束：**
- 审查发生在 `agent.chat` → `wait_until`（等 Agent 空闲）→ `agent.result` 之后
- `expected_tools`/`forbidden_tools` 必须用工具**两段式名称**：Agent 调用工具时使用的名称是 `display_name` = 完整注册名去掉第一段（如 `annotation.manual.navigate` → `manual.navigate`、`annotation.interact.draw_rect` → `interact.draw_rect`）。匹配时同时支持去掉前缀后的短名（如 `manual.get_state` 也能匹配 core 工具的 `get_state`），因此测试配置统一写两段式即可
- 只有 `scope="agent"` 的 action 才会暴露给 Agent；`scope="ui"` 的包装 action（`*_ui` 后缀）Agent 不可见
- Agent 会话中可能调用 `get_state`/`search_tools`/`activate_tools` 等核心工具，这些不应列入 `forbidden_tools`
- 若 Agent 在长任务中滥用通用工具（如 `bash` 查文件、`manual.clear_annotations` 清空标注、`edit.add_annotation` 重复添加），应将它们列入 `forbidden_tools`，使 review 自动捕获这些**多余操作**

### 2.11.1 通用工具自测（agent.test_action）—— 新插件 action 一键验证

新插件开发的核心痛点：**无法保证新注册的 `scope="agent"` action 能被 Agent 正确发现并调用**。`agent.test_action` 把它封装成一行调用：模拟一段真实对话，让 Agent 自己去「找到并调用」目标工具，再自动判定调用是否正确。

```json
{ "action": "agent.test_action",
  "name": "annotation.manual.get_state",
  "hint": false,
  "save_report": "outputs/sessions/action_test_get_state.json",
  "description": "验证 Agent 能正确调用 get_state" }
```

| 参数 | 必填 | 说明 |
|------|------|------|
| `name` | √ | 目标 action **完整注册名**（如 `annotation.manual.get_state`）。只接受 `scope="agent"` 的 action，否则 Skip |
| `instruction` | | 自定义自然语言指令；缺省时**自动从 meta.description/params/category 生成**一条不泄露工具名的任务（测「能否被找到」） |
| `hint` | | `true` 指令中点名工具名（只测调用链路与参数；受 LLM 随机性影响小）；默认 `false` |
| `expect_tool` | | 期望被调用的工具名；缺省取该 action 的显示名（去掉前缀后一段，如 `get_state`） |
| `require_plan` | | 是否强制「按计划执行」检查，默认 `false`（单步/查询类工具常直接调用，不做流程编排审查；报告仍如实显示该状态），`--plan` 可强制开启 |
| `save_report` | | 报告保存路径；留空自动存到 `outputs/sessions/action_test_时间戳.json` |

**判定逻辑**（复用会话解析，与 `agent.review` 一致）：① 目标工具被调用（短名/完整名归一匹配）；② 调用无报错；③ 按计划执行（可豁免）；④ 任务完成（有最终回复）。全部通过返回 `True`。

**独立脚本**（`scripts/test_agent_action.py`）—— 无需手写 JSON，供开发期快速验证：

```bash
python scripts/test_agent_action.py --list                 # 列出所有 agent 可调用 action
python scripts/test_agent_action.py --name manual.get_state
python scripts/test_agent_action.py --name manual.get_state --hint
python scripts/test_agent_action.py --all                  # 遍历全部 agent action（耗时长）
python scripts/test_agent_action.py --name xxx --instruction "自定义指令"
```

脚本会生成临时 `config/scenario_agent_action_auto.json` 并交由 `core/main.py --test` 在软件窗口内执行，结果报告保存到 `outputs/sessions/action_test_<时间戳>/`。**前提：系统配置已填 AI API Key**，否则 Agent 初始化失败会 Skip。

### 2.12 Agent 指令设计建议

Agent 行为有 LLM 随机性，指令设计应尽量**明确操作方式与顺序**，避免二义性导致工具选择漂移：

- **短指令**（如「切换到下一张图片」）：验证单一工具调用链路，`expected_tools` 只放语义上必然调用的工具（如 `manual.navigate`）
- **复杂长指令**：串接多个操作，覆盖尽可能多的操作类别。例如「先查看状态 → 新增类别 → 切工具 → 画标注 → 保存」可一次覆盖 `manual.get_state`/`manual.add_category`/`interact.set_drawing_mode`/`interact.draw_rect`/`manual.save_current`
- **只读指令**：明确「不要修改任何数据」，`forbidden_tools` 列出全部修改/绘制/类别管理/导航类工具（含 `bash`），验证 Agent 无多余操作
- **巡检指令**：明确指定切换次数与回位方式（如「使用图片跳转功能回到第一张」），`expected_tools` 要求 `manual.navigate`/`manual.select_image` 全部被调用
- 若 LLM 用了不同但合理的实现方式导致 `expected_tools` 未命中，属正常现象：先看 review 报告中的工具序列，判断是否「真正完成任务」，再决定调整指令措辞还是调整期望

**expected_tools 自洽原则：** `expected_tools` 必须与指令语义严格自洽，否则 Agent 遵循指令反而会被判定违规。典型反例：指令写「画一个矩形，类别选择 X」，同时 `forbidden_tools` 列了 `manual.select_category`——Agent 正确的实现是直接 `interact.draw_rect(label="X")`（无需先选类别），若期望里又要求 `manual.select_category` 则必然失败。**当指令允许多种等价实现时，`expected_tools` 只放所有实现路径的共同必选工具**（如 `manual.add_category`/`interact.set_drawing_mode`/`interact.draw_rect`/`manual.save_current`），`forbidden_tools` 不要列指令语义允许的操作。

### 2.13 工具返回值增强（防 Agent 绕道验证）

Agent 的「多余操作」（如用 `bash` 查图片尺寸、反复检查标注文件、重复保存）往往不是恶意绕道，而是**工具返回值信息不足导致的「被迫验证」**：它不信任结果，就用通用工具自查。修复手段是让工具返回值「自证完成」：

| 场景 | 之前返回值 | 增强后 |
|------|-----------|--------|
| `manual.get_state` | 无图片尺寸/标注摘要 | 补 `image_width`/`image_height`（带缓存）与 `annotations` 摘要（label+bbox 列表） |
| `manual.save_current` | 仅 `{"status":"success"}` | 补 `file_path` 保存路径、`annotation_count`、`annotations` 明细 |
| `interact.draw_rect` | `True` | 补 `index`/`label`/`bbox`/`annotation_count` |
| `edit.add_annotation` | `None` | 补 `index`/`label`/`bbox` |
| `interact.zoom` / `set_mode` | `None` | 补缩放倍率/当前模式 |

增强后 Agent 从返回值即可确认「画好了/存好了/尺寸是多少」，不再需要 bash 查文件。**这是比「禁止 bash」更根本的治理手段**：不禁止任何工具，而是消除 Agent 绕道的动机。

### 2.14 压缩记忆保护

Agent 长任务失控的另一个诱因是**上下文压缩后失忆**：对话 token 超限触发消息压缩（67 条→6 条），Agent 忘记自己已经画过/保存过，于是重复执行。`core/ai/message_compressor.py` 的三个压缩函数（`compress_messages`/`emergency_truncate`）在压缩时会调用 `build_operation_summary()` 提取**已成功执行的操作摘要**（工具名 + 关键参数），以 system 消息注入上下文：

```text
## 已完成操作（压缩前）
- manual.add_category(category_name=巡检缺陷)
- manual.save_current(annotation_count=1)
```

Agent 压缩后仍能感知「这些步骤已完成」，避免重复操作。若 Agent 出现「重复调用相同工具」「反复验证同一结果」的失控模式，优先检查压缩是否生效、摘要是否注入。

### 2.15 三大扩展能力（深度分析 / 文档生成 / 意图分析）

为支撑真正有价值的复杂指令，系统补齐了三类底层能力（均对 Agent 可见，属 `_core_tools` 核心工具或 `意图分析` 全局分类 action）：

**① python 脚本执行沙箱（`run_script`，核心工具）**

受限沙箱执行 python 脚本做**深度图像分析**（非浅层统计）：可导入 `cv2`/`numpy` 做灰度直方图、Canny 边缘提取、Sobel/Scharr 梯度、膨胀腐蚀、阈值分割等。自动注入上下文变量 `image_path`/`image_width`/`image_height`/`annotations`/`categories`/`image_index`；脚本把结果赋给变量 `result`（可 JSON 序列化）即作为工具返回值；`print` 输出一并返回；`save_result_image(img, 'name.png')` 可把可视化图保存到 `reports/`。安全约束：仅白名单模块（cv2/numpy/json/math/statistics/collections/re），禁止写文件/删文件/网络/subprocess，默认 30s 超时。

```python
import cv2, numpy as np
img = cv2.imread(image_path)
gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
edges = cv2.Canny(gray, 100, 200)
result = {"mean_gray": round(float(gray.mean()),2),
          "edge_ratio": round(float((edges>0).mean()),4)}
```

**② Markdown 文档工具（核心工具）**

- `generate_doc(filename, content, mode)`：生成/追加 md 文档到**当前项目 `reports/` 目录**（未开项目时用用户目录 `VisionLeeQT_Reports`），返回完整路径
- `read_doc(filename)`：读取文档全文用于核对
- `list_docs()`：列出已生成文档清单
- `open_doc(filename)`：在界面打开**文档编辑器窗口**（编辑区 + Markdown 实时预览，可保存），非模态
- 界面入口：`nav.open_document`（scope=ui，path 省略时打开最近文档）——文档编辑器由 `core/common/widgets/document_editor_dialog.py` 实现

**③ 操作/状态实时意图分析（`intent.*`，category=意图分析，全局暴露）**

与对话 Agent 分工：对话 Agent 只处理用户主动发出的指令；`IntentAnalyzer` 实时监测用户操作历史（`OperationLogger` 已在 action 调用链中**始终后台记录**，不受录制模式限制，每 20 条限流落盘）+ 当前程序状态，规则引擎分析用户意图并主动提出可执行建议（界面上以建议卡片展示，点击即可执行）：

- `intent.get_recent(count)`（scope=agent）：查询最近用户操作历史（action/params/前后状态快照）
- `intent.analyze()`（scope=agent）：规则分析当前意图（标注中/筛选中/浏览中/待保存等）+ 建议列表（含可执行 action 名）
- 后台检测规则：连续新增标注未保存→建议保存；连续翻图未标注→建议一键标注；频繁切换类别→建议整理；多次清空→建议检查；大量标注未导出→建议生成版本

测试场景 10/11 覆盖：10 要求 Agent 用 `run_script` 做深度分析并用 `generate_doc`+`read_doc` 生成核对报告；11 先用测试引擎产生操作历史，再要求 Agent 用 `intent.get_recent`+`intent.analyze` 感知用户意图。

### 2.16 界面知识问答测试（L4 金标准判分）

验证 Agent 是否真的了解界面（而不是背提示词或硬编码）：问一个界面问题，用**人工核准的参考答案**判定「基本符合」。

1. 题库：`tests/tools/knowledge_samples.py`，每题 `{id, level, question, reference, points(同义词组), must_tools, negative(禁词)}`。
2. 生成场景：`python tests/tools/gen_knowledge_scenarios.py` → `config/scenario_knowledge_qa.json`（每题独立会话，统一加前缀避免残留项目状态干扰）。
3. 运行：`python core/main.py --test scenario_knowledge_qa.json`（只写文件名或绝对路径）。
4. 判分：`python tests/tools/knowledge_runner.py --log outputs/sessions/l4_knowledge.log`。有凭证时 `passed = judge≥60 且 must_tools 齐 且无禁词`；加 `--no-judge` 时退化为 `points.ratio≥0.8`；`--judge-samples 2` 取多次平均降低波动。

判分注意：每题独立会话，回答会在 8–10/10 之间波动；judge 为 0 且 reason 提到 `HTTP 429` 或反斜杠时先看判分器日志，不要直接判「模型答错」。


---

## 3. Action 完整清单

以下按注册来源分组（共 229 个，来自 `core/main.py` 的实际注册顺序；插件启用状态不同会略有出入）。
动作名都是 `前缀.名字`，`ActionRegistry` 同时注册短名别名；参数与描述用 `action.describe(name)` 查询，不要凭记忆。

| 来源 | 条数 | 动作名 |
| --- | --- | --- |
| DashboardService | 2 | `dashboard.project.copy_images`、`dashboard.project.import_dataset` |
| DashboardQmlPage | 5 | `dashboard.project.refresh_projects`、`dashboard.nav.click_project_card`、`dashboard.project.delete_project`、`dashboard.project.import_images`、`dashboard.project.create_project` |
| ManualAnnotationService | 40 | `annotation.manual.set_filter`、`annotation.manual.clear_filters`、`annotation.manual.get_annotations_for_image`、`annotation.manual.search_images`、`annotation.manual.find_images`、`annotation.manual.select_category`、`annotation.manual.set_task_mode`、`annotation.manual.set_split`、`annotation.manual.select_project`、`annotation.manual.add_category`、`annotation.manual.remove_category`、`annotation.manual.rename_category`、`annotation.manual.merge_categories`、`annotation.manual.import_categories`、`annotation.manual.export_categories`、`annotation.manual.set_hard_sample`、`annotation.manual.step_history`、`annotation.manual.delete_annotation`、`annotation.manual.clear_annotations`、`annotation.manual.add_annotation`、`annotation.manual.remove_annotation`、`annotation.manual.draw_rect`、`annotation.manual.update_annotation_label`、`annotation.manual.toggle_annotation_visibility`、`annotation.manual.set_annotation_visibility`、`annotation.manual.save_current`、`annotation.manual.load_secondary_annotations`、`annotation.manual.clear_secondary_annotations`、`annotation.manual.accept_secondary_annotation`、`annotation.manual.add_secondary_as_primary`、`annotation.manual.predict_mask_with_bbox`、`annotation.manual.predict_mask_with_points`、`annotation.manual.predict_similar_in_image`、`annotation.manual.refine_annotation`、`annotation.manual.fit_check_current`、`annotation.manual.dataset_splits`、`annotation.manual.get_state`、`annotation.manual.open_directory`、`annotation.manual.select_image`、`annotation.manual.navigate` |
| AutoAnnotationService | 23 | `annotation.annotate.by_current`、`annotation.resource.remove_example`、`annotation.resource.clear_example_library`、`annotation.resource.add_custom_model`、`annotation.resource.remove_custom_model`、`annotation.resource.set_model`、`annotation.resource.select_trained_model`、`annotation.resource.list_custom_models`、`annotation.resource.list_builtin_models`、`annotation.batch.one_click_by_current`、`annotation.annotate.list_consumers`、`annotation.batch.one_click_by_all`、`annotation.resource.list_examples`、`annotation.resource.set_examples`、`annotation.resource.get_selected_examples`、`annotation.resource.clear_examples_selection`、`annotation.resource.set_as_example`、`annotation.resource.list_prompts`、`annotation.resource.add_prompt`、`annotation.resource.delete_prompt`、`annotation.resource.clear_prompts`、`annotation.resource.get_rules`、`annotation.resource.set_rule` |
| AnnotationInterface | 42 | `annotation.nav.change_save_path`、`annotation.interact.toggle_view`、`annotation.interact.cancel_current`、`annotation.nav.refresh_files`、`annotation.nav.open_in_explorer`、`annotation.nav.copy_file_path`、`annotation.nav.copy_image_to_clipboard`、`annotation.nav.delete_image_file`、`annotation.interact.toggle_panel`、`annotation.interact.toggle_recording`、`annotation.interact.set_display_options`、`annotation.nav.switch_image`、`annotation.interact.toggle_tool`、`annotation.nav.switch_project`、`annotation.nav.open_directory`、`annotation.nav.select_image`、`annotation.interact.clear_persistent_roi`、`annotation.edit.delete_selected`、`annotation.edit.select_annotation`、`annotation.edit.step_history`、`annotation.edit.add_secondary_as_primary`、`annotation.edit.change_annotation_category`、`annotation.edit.clear_annotations`、`annotation.edit.delete_annotation`、`annotation.interact.refine_single_annotation`、`annotation.edit.toggle_hard_sample`、`annotation.edit.set_annotation_visibility`、`annotation.category.select_category`、`annotation.category.switch_category`、`annotation.category.add_category`、`annotation.category.import_categories`、`annotation.category.export_categories`、`annotation.edit.clear_secondary_annotations`、`annotation.edit.accept_secondary_annotation`、`annotation.batch.set_split`、`annotation.interact.set_task_mode`、`annotation.review.search_images`、`annotation.review.set_filter`、`annotation.review.clear_filters`、`annotation.edit.save_current`、`annotation.category.delete_category`、`annotation.category.rename_category` |
| DrawingWidget | 13 | `annotation.interact.toggle_enhance`、`annotation.interact.reset_view`、`annotation.interact.set_drawing_mode`、`annotation.edit.select_in_rect`、`annotation.edit.delete_polygon_vertex`、`annotation.edit.add_polygon_vertex_on_edge`、`annotation.interact.zoom`、`annotation.interact.add_sam_point`、`annotation.interact.add_polygon_vertex`、`annotation.interact.commit_keypoints`、`annotation.interact.close_polygon`、`annotation.interact.confirm_sam_annotation`、`annotation.edit.select_annotation_at` |
| HelloService | 1 | `hello.say` |
| HelloInterface | 1 | `hello.say_ui` |
| QualityService | 3 | `quality.check_image`、`quality.scan_project`、`quality.get_last_report` |
| QualityQmlPage | 1 | `quality.refresh_projects` |
| TestInterface | 13 | `testing.apply_test_recipe`、`testing.get_current_recipe_data`、`testing.start_test_recording`、`testing.stop_test_recording`、`testing.replay_test_recipe`、`testing.get_test_recording_state`、`testing.scenario_draft`、`testing.create_scenario`、`testing.set_step_param`、`testing.explain_scenario`、`testing.load_test_scenario`、`testing.get_test_scenario`、`testing.get_test_step_data` |
| VersionService | 8 | `version.list_versions`、`version.delete_version`、`version.export`、`version.get_export_content`、`version.export.list_example_sets`、`version.export.set_example_sets`、`version.export.get_selected_example_sets`、`version.export.clear_example_sets_selection` |
| VersionQmlPage | 9 | `version.generate_version`、`version.export_finished`、`version.export_error`、`version.open_version`、`version.delete_version_ui`、`version.refresh_versions`、`version.update_stats`、`version.split_mode_changed`、`version.export_format_changed` |
| BuiltinActions | 28 | `dialog.op`、`control.wait`、`control.print`、`control.print_result`、`control.set_variable`、`system.close_app`、`control.loop`、`timer.start`、`timer.stop`、`timer.assert_less_than`、`fs.remove_tree`、`fs.ensure_dir`、`assert.generic`、`control.if`、`assert.ui_responsive`、`assert.ui_consistency`、`control.wait_until`、`agent.initialize`、`agent.sidebar`、`agent.chat`、`agent.result`、`agent.review`、`agent.test_action`、`agent.verify_saved_session`、`control.eval_tool_retrieval`、`intent.get_recent`、`intent.analyze`、`intent.set_enabled` |
| InputSimulator | 4 | `input.mouse`、`input.key_press`、`input.key_type`、`input.key_shortcut` |
| MainWindow | 3 | `main.nav.switch_to`、`main.nav.toggle_theme`、`main.nav.open_document` |
| ProjectService | 6 | `project.create_project_data`、`project.load_project_data`、`project.get_image_count`、`project.delete_project_data`、`project.rename_project`、`project.update_project_info` |
| PluginManager | 11 | `plugin.list`、`plugin.contributions`、`plugin.capabilities`、`plugin.services`、`plugin.enable`、`plugin.disable`、`plugin.reload`、`plugin.inspect_package`、`plugin.install`、`plugin.uninstall`、`plugin.export_package` |
| EvaluatorService | 2 | `eval.run`、`eval.list` |
| RemoteServerService | 5 | `remote.server_list`、`remote.server_add`、`remote.server_remove`、`remote.refresh`、`remote.models` |
| ActionQueryService | 3 | `action.search`、`action.describe`、`action.categories` |
| UiGuideService | 6 | `ui.list`、`ui.search`、`ui.describe`、`ui.dialog_steps`、`ui.rescan`、`ui.coverage` |

**分层要点**

- `scope="agent"` 才是 Agent 工具；`scope="ui"` 只给测试步骤/界面用。
- 内置动作（`BuiltinActions`）是 `prefix="core"`，步骤里用短名（`wait`）或 `control.wait` 都能解析。
- 模型插件（`models_*`）只贡献模型能力与消费点，不注册动作，动作库里没有「模型」分类。
- 已移除的插件（flow / inference / kachi / training / unsupervised / generation）不再有任何动作，看到旧文档提到它们直接忽略。

---

## 4. 测试工具链与七层 suite

| 工具 | 作用 |
| --- | --- |
| `tests/run_all.py` | 单测回归（86 项子进程，退出码判读；末尾校验 `core/core.json` 未被改写，避免测试污染配置）：`python -u tests/run_all.py` |
| `tests/tools/run_full_suite.py` | 七层统合：L1 单测 / L2 场景结构校验 / L3 非 Agent 回放 / L4 知识问答 / L5 界面知识一致性 / L6 Agent 对话 / L7 工具检索；`--layers l1,l2`、`--no-judge`、`--prepare-plugins`、`--out` |
| `tests/tools/check_scenarios.py` | L2：校验 `config/scenario_*.json` 结构（参数可平铺或进 `params`，动作名需可解析） |
| `tests/tools/make_fixture.py` | 生成 `test_agent_fixture` 测试项目（3 张图 / 3 个类别 / labelme 标注），供 Agent 场景使用 |
| `tests/tools/env_probe.py` | 环境体检：PySide6、WebEngine、AI 凭证、项目目录 |
| `tests/tools/knowledge_samples.py` | L4 金标准题库（reference + 要点同义词组 + 禁词） |
| `tests/tools/gen_knowledge_scenarios.py` | 由题库生成 `config/scenario_knowledge_qa.json` |
| `tests/tools/knowledge_runner.py` | L4 判分：程序要点 + LLM 判分（`--judge-samples`），输出 `outputs/reports/knowledge_qa.json` |
| `tests/tools/record_replay_roundtrip.py` | 录制 → 回放闭环：无对话框 / 对话框 / 画布拖拽 / 参数保真 |
| `tests/tools/migrate_scenarios.py` | 旧 `config/test_*.json` 迁到 `scenario_*.json` |

**产物位置**：`outputs/tmp/suite_l*.log`（逐层日志）、`outputs/reports/full_suite*.json`（总报告）、`outputs/reports/knowledge_qa.json`（L4 判分结果）。

**运行前置**（offscreen 环境缺一不可）：

```powershell
$env:QT_QPA_PLATFORM = "offscreen"
$env:QTWEBENGINE_DISABLE_SANDBOX = "1"
$env:QTWEBENGINE_CHROMIUM_FLAGS = "--disable-gpu --no-sandbox"
$env:VISIONMIND_PROJECTS_DIR = "external/tmp/flowtests/projects"
```

**已知限制**：L3 里矩形/SAM/滚轮缩放等交互场景在 offscreen 下事件不落到画布，需要真实 GUI；L4 存在采样波动；`--prepare-plugins` 会临时把 `quality`/`hello_demo` 置为启用以跑教程场景。

---

## 5. 录制与回放对齐约定

录制器（`core/common/action_recorder.py`）在每次 action 调用后记一步 `{action, description, params, wait_after}`，回放由 `TestEngine` 逐步执行；对话框操作由 `core/common/replay_dialog_interceptor.py` 在弹窗前自动填值并执行 `dialog.op`。

必须遵守四条：

1. **只录注册名 + 显式参数**：`record()` 写 `@action` 的完整注册名、参数进 `params`；不要依赖裸方法名（回放靠短名别名兜底，但不保证）。
2. **`wait_after` 有上限**：真实间隔会夹到 `MAX_WAIT_AFTER_MS = 5000`，避免录一次长推理让回放卡十分钟。
3. **空参要申报**：`ALLOW_EMPTY_PARAMS` 之外的动作若 `params` 为空且下一步不是 `dialog.*`，`save_to_file` 会打印空参告警——补参数或补对话步骤。
4. **改动作就同步录制语义**：新增/删除/重命名 action、改参数名、改对话框输入框时，同时更新本指南与 `tests/tools/record_replay_roundtrip.py`，否则回放要么找不到动作、要么参数错位。

已知限制：ROI 拖拽不录（依赖视图/缩放/模式）；纯 UI 事件（双击打开图片、滚轮、平移）不播，场景里补 `manual.select_image` 等前置步骤；回放是命令级执行，不会重放鼠标轨迹。

---

## 6. 内置 testing 插件：编辑器 / 录制 / 回放

`plugins/testing` 是随主程序默认启用的内置插件（order=11），把本指南第 2 节的 JSON 配置变成可视化编辑：

- **左侧动作工具箱**：按 `ActionRegistry` 分类列出当前可用的 action，双击或拖入中间列表；
- **中间步骤列表**：当前场景的 `steps`，可上下移动、删除、复制；
- **右侧步骤属性面板**：按 action 的 `params` schema 生成输入控件（含必填校验与类型转换）；
- **配方（recipe）**：保存当前编辑状态、导入/导出 recipe，便于跨机器复用；
- **配置文件**：加载/保存 `config/scenario_*.json`，与手写文件完全兼容；
- **运行与停止**：调用 `TestEngine` 执行当前场景，日志与结果面板实时输出；
- **录制**：`ActionRecorder` 的 start/stop，stop 时直接保存为 `config/scenario_*.json`，录下的步骤格式与
  `python core/main.py --test config/scenario_xxx.json` 完全一致；
- **回放**：在文件列表选中一个 `config/scenario_*.json` 直接运行，不需要先加载到编辑器。

推荐流程：先用录制跑一遍手工操作 → 在编辑器里补 `assert.*` 与变量 → 保存 → 回放确认 → 再交给 CI 的 `--test`。

**产物位置**：测试报告与日志写 `outputs/sessions`、`outputs/logs`（见插件开发指南 11.3）；
开发期临时项目（例如给流程测试准备的项目目录）放 `external/tmp/`，常用布局是
`external/tmp/flowtests/projects`，测试步骤里用相对路径引用，不要写进 `D:\VisionMindProjects`。
- offscreen 下跑含 Agent 对话的场景要先设 `QTWEBENGINE_DISABLE_SANDBOX=1` 与 `QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu --disable-software-rasterizer --no-sandbox"`，否则 WebEngine 可能在流程中途 native abort（`Fatal Python error: Aborted`）。

```powershell
# 让测试创建的项目落到仓库内的临时目录，不污染 D:\VisionMindProjects
$env:VISIONMIND_PROJECTS_DIR = "external/tmp/flowtests/projects"
python core/main.py --test scenario_flow_demo.json
```

### 6.1 界面实现：QML

自动化测试页只有 QML 一版（旧的 QWidget 界面与其 `VISIONMIND_TEST_UI` 开关已删除）：

| 项 | 位置 |
|----|------|
| QML 界面 | `plugins/testing/qml/*.qml`（TestPage 为根，含 TopBar / ActionLibrary / StepList / StepRow / Inspector / ParamField / OutputPanel / LogDrawer / BottomBar，配方管理是 `RecipeDialog.qml`） |
| 装载器 | `plugins/testing/interfaces/qml_page.py`（`TestQmlPage` 内部是 `QQuickWidget`，向 QML 注入 `testBridge` 与色板桥 `Tokens`） |
| 页面类 | `plugins/testing/interfaces/test_interface.py`（`TestInterface` 继承 `Interface`，只管流程与引擎，界面全由 QML 渲染） |
| 控件库 | `core/qml/Shadcn`（[shadcn-qtquick](https://github.com/JunchongTang/shadcn-qtquick) 的扁平化副本，MIT，Button/Input/Select/Switch/Badge/Progress 等 178 个组件）与 `core/qml/LucideIcons`（lucide 图标字体）；`qml_page.py` 用 `engine().addImportPath()` 挂上，环境变量 `VISIONMIND_QML_IMPORTS` 可换目录 |
| 数据桥 | `plugins/testing/interfaces/qml_bridge.py`（四个 `QAbstractListModel` + 槽，把界面操作翻译成 ActionRegistry / TestEngine 调用） |

QML 装载失败时构造函数直接抛 `RuntimeError`（提示缺失的 QML 与原因），不再静默回退。

**单步运行与返回值**：选中步骤后按 Ctrl+Enter，或点右栏「运行此步」（步骤行悬停也有 ▶），只执行这一步。返回值显示在右栏「运行结果」面板，含状态、耗时、类型（`dict(23)` / `list[3]` 等）与格式化 JSON，可一键复制。引擎侧对应 `TestEngine.run_single_step(step)` 与 `test_step_output` / `test_single_finished` 信号；成功步骤也会写入 `step_results`（含 `elapsed_ms` 与 `output`）。

**样式与主题**：控件一律用库里的 shadcn 组件，不手绘按钮/输入框；颜色走 `Theme` 的 token（`background` / `card` / `primary` / `border` / `mutedForeground` 等），深浅切换统一由 `AppTheme/ThemeSync { syncDark: Tokens.dark }` 注入（`page.dark` 取自 `Tokens.dark`，与项目大厅、版本管理等页同一套）。不要在各页写 `Theme.lightOverrides` 或 `Binding { target: Theme }`。中文字体统一 `Microsoft YaHei UI`，等宽（动作名、JSON）用 `Consolas`。

**注意模块布局**：`core/qml/Shadcn` 里所有 .qml 扁平放在模块根目录（qmldir 逐行登记类型）。不要把库源码按原仓库的子目录结构放进来——组件之间的裸引用（例如 Button 里的 `FocusRing`）只在同目录下解析，分目录会报 `FocusRing is not a type`。

**旧代码兼容**：`TestInterface` 会补齐旧控件名的占位（`_install_qml_compat`）：`log_text` 变成写 `bridge.log_model` 的代理（HTML 标签会被剥掉），`step_table` / `prop_panel` / `status_label` / `btn_*` 换成空操作占位，`_refresh_step_list` 改为把 `self._steps` 同步进步骤模型。因此录制、载入流程、`testing.*` agent 动作照常工作，写新逻辑时不必再判断界面实现。

**输入参数从哪来**：右栏参数行优先用 `@action(params={...})` 的显式声明；没有声明时从被绑定方法的**签名**推导（参数名 / 类型注解 / 默认值，跳过 `self` 与 `**kwargs`），所以给动作方法写类型注解与默认值，界面就会自动出现对应的输入行。想彻底控制控件形态（下拉、文件选择、单位）时再写显式 `params`。`paramCount` / `paramRequired` 是带 `paramChanged` 信号的 Property——QML 绑定不能直接依赖 `row_count()` 这类槽调用，否则切步骤后计数不刷新。

**QML 控件也能被自动扫描**：QML 内部控件不是 QWidget，`ui_scanner` 除遍历 QWidget 外，还会走 `QQuickWidget.rootObject()` 的 QQuickItem 树——类名含 `Button` → button；`Input / TextField / TextInput / TextArea / SpinBox` 取 `placeholderText` → input；`ComboBox / CheckBox / Checkbox / Switch / Select / RadioButton / TabBar` → option；`QQuickText / Badge` → label（按钮内嵌的 Label 已经由父控件表达，不重复收录；图标字体这类纯符号文本会被过滤）。所以 `contributes.uiGuide` 只写语义（这块面板为什么存在、和哪个动作配合），不必再罗列控件文字。验证方式：`ui.describe("nav:testing")`，或看 `ui.coverage` 里该页的 `count`/`items`。想让 QML 从别的目录加载（做试验版）时设 `VISIONMIND_TEST_QML=<目录>`。

