# 01 · Hello World：5 分钟写出第一个 action

目标：做一个最小插件 `hello_demo`，导航栏出现页面，按钮点击后调用 service action 并弹出提示，
同时让 Agent 能发现 `hello.say`。

> **前置条件（重要）**：`hello_demo` 是教学示例插件，仓库 `core/plugins.json` 中**默认关闭**
> （`"hello_demo": false`），因此启动后不会自动出现导航页。请先打开「系统配置 → 插件管理」，
> 启用「Hello 示例」并重启软件；或直接把 `core/plugins.json` 里的 `hello_demo` 改为 `true`。
> 进阶教程的 `quality` 同样是教学示例，默认关闭。

完成后的目录只有 8 个文件：

```text
plugins/hello_demo/
├── plugin.json
├── plugin.py
├── PLUGIN.md
├── __init__.py
├── services/
│   ├── __init__.py
│   └── hello_service.py
└── interfaces/
    ├── __init__.py
    └── hello_interface.py
```

## 1. 先理解最短链路

```text
plugin.json
   ↓  PluginManager 扫描并加载
plugin.py: on_load(ctx)
   ↓
ctx.register_service(HelloService(), prefix="hello")   → hello.say      (scope="agent")
ctx.register_interface(HelloInterface(), ...)          → hello.say_ui   (scope="ui") + 导航页
   ↓
ActionRegistry（全局 action 表）+ 左侧导航
```

三个关键点：

1. **一个插件 = 一个目录 + `plugin.json` + `IPlugin` 子类**。
2. **`scope="agent"` 只能写在 service 层**，表示纯数据操作，Agent 可调用。
3. **`scope="ui"` 写在 interface 层**，负责界面参数收集、刷新和提示；命名统一加 `_ui`。

> 规则文档中的 `scope="ai"` 在当前代码里是 `scope="agent"`，以 `ActionRegistry` 为准。

## 2. 创建目录

```powershell
cd <仓库根目录>
New-Item -ItemType Directory -Force plugins\hello_demo\services
New-Item -ItemType Directory -Force plugins\hello_demo\interfaces
```

四个 `__init__.py` 内容都只有一行许可证声明：

```python
# SPDX-License-Identifier: MIT
```

## 3. plugin.json：声明插件

`plugins/hello_demo/plugin.json`：

```json
{
    "id": "hello_demo",
    "name": "Hello 示例",
    "version": "1.0.0",
    "description": "插件开发教程的最小可用示例",
    "icon": "PEOPLE",
    "order": 90,
    "dependencies": ["dashboard"],
    "entry": "plugin.py:HelloDemoPlugin"
}
```

| 字段 | 说明 |
|------|------|
| `id` | 唯一标识，同时也是插件配置键、事件前缀的来源 |
| `icon` | 图标名（`core/common/icons.py` 的 `AppIcon` 名）；未知名称给空图标 |
| `order` | 导航栏顺序，越小越靠前 |
| `dependencies` | 依赖的插件 id；`dashboard` 提供项目服务，几乎所有业务插件都依赖它 |
| `entry` | `文件:类名`，PluginManager 用 importlib 动态加载 |

然后把 `hello_demo` 设为 `true`（`true` 表示启用）：

```json
{
  "dashboard": true,
  "annotation": true,
  "version": true,
  "quality": false,
  "hello_demo": true
}
```

> 仓库默认是 `"hello_demo": false`：教程插件属于教学示例，不进入正式用户的功能列表。
> 照着本文做时需要手动改成 `true` 并重启。`quality` 是进阶教程插件，同样默认 `false`。
> PluginManager 也会自动发现新目录并补默认值，但显式写入便于版本管理和排查。

## 4. Service：只做数据操作

`plugins/hello_demo/services/hello_service.py`：

```python
# SPDX-License-Identifier: MIT
"""HelloService — 最小领域服务示例。

Service 层只做纯数据操作，不导入任何 Qt 组件。
"""

from datetime import datetime

from core.common.action_registry import action


class HelloService:
    @action(
        "hello.say",
        description=(
            "返回一条问候语，用于验证插件 action 是否注册成功。\n"
            "- name：问候对象，默认 World\n"
            "- 返回 {status, message, time}"
        ),
        category="示例",
        params={"name": {"type": "str", "description": "问候对象，默认 World"}},
        scope="agent",
        read_only=True,
    )
    def say(self, name="World"):
        name = (name or "World").strip() or "World"
        if len(name) > 32:
            return {"status": "error", "message": "name 长度不能超过 32 个字符"}
        return {
            "status": "success",
            "message": f"Hello, {name}!",
            "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
```

### 参数说明

| 参数 | 作用 |
|------|------|
| `name` | action 名。最终注册名 = `prefix + "." + name`；若 `name` 已以 `prefix.` 开头则不重复添加 |
| `scope` | `"agent"` = 暴露给 Agent；`"ui"` = 仅供界面/回放 |
| `params` | Agent 工具 schema。`type` 支持 `str/int/float/bool/list/dict`，可加 `required`、`enum`、`description` |
| `read_only` | 纯读取，不改数据；Agent 规划时可并行/省确认 |
| `background` | 耗时操作标记，Agent 侧按后台任务处理 |
| `category` | 工具分组，便于检索 |

### 校验放在 service 里

```python
if len(name) > 32:
    return {"status": "error", "message": "..."}
```

约定：**成功返回 `{"status": "success", ...}`，失败返回 `{"status": "error", "message": "..."}`**。
不要抛异常给 Agent（异常会被工具层转成不可读的堆栈），也不要在 service 里弹 InfoBar。

## 5. Interface：UI 包装 action

`plugins/hello_demo/interfaces/hello_interface.py`：

```python
# SPDX-License-Identifier: MIT
"""HelloInterface — 最小界面示例。

objectName 必须以 Interface 结尾：
register_interface 会据此生成 action 前缀（HelloInterface → hello）。
"""

from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout
from core.common.widgets.compat import BodyLabel, FIF, InfoBar, LineEdit, PrimaryPushButton

from core.common.action_registry import action
from core.common.widgets.base import Interface

from ..services.hello_service import HelloService


class HelloInterface(Interface):
    def __init__(self, project_service=None, parent=None):
        super().__init__("HelloInterface", parent)
        self.hello_service = HelloService()
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 20, 30, 30)
        layout.setSpacing(12)

        layout.addWidget(BodyLabel("这是插件开发教程的最小示例：一个 service action + 一个 UI 包装 action。"))

        row = QHBoxLayout()
        self.name_edit = LineEdit()
        self.name_edit.setPlaceholderText("输入名字，默认 World")
        self.name_edit.setFixedWidth(240)
        row.addWidget(self.name_edit)

        self.run_btn = PrimaryPushButton(FIF.PLAY, "运行示例 Action")
        self.run_btn.clicked.connect(lambda: self.say_ui())
        row.addWidget(self.run_btn)
        row.addStretch()
        layout.addLayout(row)
        layout.addStretch()

    @action(
        "hello.say_ui",
        description="UI 包装：读取输入框名字并调用 hello.say，结果用 InfoBar 提示。",
        category="示例",
        params={"name": {"type": "str", "description": "问候对象，留空则读取输入框"}},
        scope="ui",
    )
    def say_ui(self, name=""):
        if not name:
            name = self.name_edit.text().strip() or "World"
        result = self.hello_service.say(name)
        if result["status"] == "success":
            InfoBar.success("Hello", result["message"], parent=self)
        else:
            InfoBar.error("Hello", result["message"], parent=self)
        return result
```

三个容易踩的细节：

- `super().__init__("HelloInterface")` 的 objectName **必须以 `Interface` 结尾**，
  `register_interface` 会据此得到前缀 `hello`。
- 按钮点击用 `lambda: self.say_ui()`，不要直接 `clicked.connect(self.say_ui)`：
  `clicked` 会传一个 `checked: bool`，会被当成 `name`。
- UI 包装 action 只做三件事：**取界面参数 → 调 service → 刷新/提示**，不要在里面写业务计算。

## 6. plugin.py：注册入口

`plugins/hello_demo/plugin.py`：

```python
# SPDX-License-Identifier: MIT
from core.plugin_manager import IPlugin, PluginContext


class HelloDemoPlugin(IPlugin):
    @staticmethod
    def plugin_id(): return "hello_demo"

    @staticmethod
    def plugin_name(): return "Hello 示例"

    @staticmethod
    def plugin_icon(): return "PEOPLE"

    @staticmethod
    def dependencies(): return ["dashboard"]

    def on_load(self, ctx: PluginContext):
        from .interfaces.hello_interface import HelloInterface

        self.interface = HelloInterface(ctx.project_service)
        # 先注册 service（Agent 能力），再注册 interface（UI action + 导航页）
        ctx.register_service(self.interface.hello_service, prefix="hello")
        ctx.register_interface(self.interface, "PEOPLE", "Hello 示例", order=90)

    def on_unload(self, ctx: PluginContext):
        ctx.remove_interface(self.interface)
        self.interface = None
```

**注册顺序很重要**：先 service、后 interface。这样同名 action 冲突时 service 版本优先，
符合“默认值来自 service，UI 只做包装”的约定。

`prefix="hello"` 与 `HelloInterface` 推导出的前缀一致，所以最终 action 名是：

```text
hello.say       # service, scope=agent
hello.say_ui    # interface, scope=ui
```

## 7. PLUGIN.md：告诉 Agent 你是谁

`plugins/hello_demo/PLUGIN.md`：

```markdown
# hello_demo — Hello 示例

## 角色与定位

你是插件开发教程的最小示例插件，只负责返回一条问候语。

## 能力范围

- **问候**：`hello.say` 返回 Hello, {name}! 以及当前时间

## 行为规则

1. **只读**：本插件不修改任何项目数据或文件。
2. **参数**：`name` 为空时使用 World，长度上限 32 个字符。
```

PLUGIN.md 是插件级系统提示，PluginManager 加载插件时会自动读取并注入 Agent。
复杂插件还应调用 `ctx.register_prompt_section(...)` 注册可按需检索的知识段，
详见 [进阶教程](02-advanced-quality-plugin.md#8-promptmd-与提示词知识段)。

## 8. 启动并验证

```powershell
conda run -n sam3 python core/main.py
```

### 验证 1：导航页出现

左侧导航出现「Hello 示例」。输入 `Trae` 点击按钮，应弹出 `Hello, Trae!`。

### 验证 2：看注册日志

控制台应出现：

```text
[ActionRegistry] 注册 1 个 action 来自 HelloService: ['hello.say']
[ActionRegistry] 注册 1 个 action 来自 HelloInterface: ['hello.say_ui']
[PluginManager] 插件 hello_demo (Hello 示例) 加载成功
```

如果看到的是 `[PluginManager] 插件 hello_demo 已禁用，跳过`，说明还没启用，见文首前置条件。

### 验证 3：自动化测试

`flow_configs/scenario_plugin_tutorial.json` 里已经包含 hello 的断言。运行前必须先把
`quality` 和 `hello_demo` 都改为 `true` 并重启——两个教程插件默认关闭，
否则测试会在第一个断言处明确提示“教程插件加载检查：quality 与 hello_demo 需已启用”，
不会静默跳过。运行：

```powershell
conda run -n sam3 python -u core/main.py --test scenario_plugin_tutorial.json
```

关键断言：

```json
{ "action": "assert",
  "check": "lambda e: e.main_window.find_interface('HelloInterface') is not None",
  "message": "Hello 示例界面应已加载" }
```

### 验证 4：Agent 能否发现它

`scope="agent"` 的 action 会自动进入工具表。启动软件后可在 Agent 工具列表看到
`hello.say`；也可以用项目自带脚本做真实对话自测（需要已配置 AI Key）：

```powershell
conda run -n sam3 python tests/tools/test_agent_action.py --name hello.say
```

## 9. 常见错误

| 现象 | 原因 | 修复 |
|------|------|------|
| 插件列表里没有 | `plugin.json` 的 `entry` 路径/类名不对 | 必须是 `plugin.py:HelloDemoPlugin` |
| 导航页没有 | 没调用 `ctx.register_interface`，或 objectName 不是 `*Interface` | 补注册；检查 `super().__init__` 名称 |
| action 名变成 `hello_demo.hello.say` | `register_service` 的 prefix 与 action 名不一致 | prefix 用 `hello`，或 action 名直接写 `hello_demo.hello.say` |
| 点击按钮报 `name` 是 bool | `clicked` 直接连到了带参方法 | 用 `lambda: self.say_ui()` |
| `ModuleNotFoundError: plugins...` | 用脚本单独跑插件文件，没有项目根目录在 `sys.path` | 从项目根启动，或 `python -m` |
| Agent 看不到 action | 写成了 `scope="ui"`，或 service 没注册 | service 注册 + `scope="agent"` |

## 10. 练习

1. 给 `hello.say` 增加 `lang` 参数（`zh/en`），用 `enum` 限制取值。
2. 新增 `hello.say_ui` 的第二个按钮，读取当前项目名，调用 `hello.say(project_name)`。
3. 把 `PLUGIN.md` 的规则改成“名字超过 32 字符时提示用户缩短”，观察 Agent 行为变化。

## 11. 从这个插件继续

hello 插件只覆盖了 `pages` + `services`（服务里注册 `@action`）。插件协议当前是 13 类贡献点：
`capabilities`、`modelRoles`、`uiGuide`、`pages`、`models`、`taskTypes`、`formats`、`commands`、
`settings`、`services`、`importers`、`inferenceBackends`、`evaluators`，都可以省掉 `entry`
只写在 `plugin.json` 的 `contributes` 里（见 [插件协议 v2：贡献点](../architecture/visionmind/03-contribution-points.md)）。

三个立刻能用的能力：

- **热重载**：改完 `plugin.py` 不必重启，配置页「插件管理」点「重新加载」或让 Agent 执行
  `plugin.reload({"plugin_id": "hello_demo"})`；它会清 `sys.modules` 与 `__pycache__`，
  并级联重载依赖它的插件。
- **打包分发**：`python -m core.plugin_pack pack plugins/hello_demo -o dist/hello_demo.vm`，
  再用配置页「安装插件…」或 `plugin.install` 安装；安装落在 `plugins/hello_demo`，
  旧版本备份到 `plugins/.backup/hello_demo-<时间戳>`。
- **录制回放**：内置 `plugins/testing`（左侧导航「自动化测试」）可以把你的点击录成
  `flow_configs/scenario_hello_demo.json`，改完插件后选中该文件直接回放，产物在 `agent_sessions/`。

完成后进入 [02 进阶：完整案例 quality](02-advanced-quality-plugin.md)。
