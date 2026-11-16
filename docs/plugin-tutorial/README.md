# 插件开发教程

本教程以项目里两个**真实可运行**的插件为载体，带你从零写第一个 action，再完整走通
Service/Interface 分层、事件驱动刷新、配置、Prompt 知识段与 Agent 工具化。

| 插件 | 定位 | 代码 |
|------|------|------|
| `hello_demo` | 最小可用插件，5 分钟跑出第一个 action | [plugins/hello_demo](../../plugins/hello_demo) |
| `quality` | 完整案例：纯 CPU 图像质检（模糊/曝光/分辨率） | [plugins/quality](../../plugins/quality) |

> **scope 命名说明**：项目规则文档里写作 `scope="ai"`，当前代码中的实际取值是
> `scope="agent"`（见 `core/common/action_registry.py`）。本教程一律以代码为准。
> `scope="ui"` 表示仅供界面/录制回放调用，`scope="agent"` 表示暴露给 Agent 调用。

## 两条学习路线

1. **[01-hello-world.md](01-hello-world.md)**：只做最小插件，理解
   `plugin.json → Service action → Interface + _ui → plugin.py 注册` 这条最短链路。
2. **[02-advanced-quality-plugin.md](02-advanced-quality-plugin.md)**：以 `quality` 为例，
   讲清 scope 分层、参数校验、QThread、事件驱动刷新、配置页、Prompt 知识段和工具化验证。

## 前置条件

- Windows + 项目已安装依赖
- 使用 `sam3` conda 环境
- 项目根目录执行命令（以下均同）
- **先启用教程插件**：`hello_demo` 与 `quality` 是教学示例，`core/plugins.json` 中默认
  `false`，启动后不会出现在导航栏。请先打开「系统配置 → 插件管理」启用它们
  （或把 `core/plugins.json` 中对应值改为 `true`），重启软件后再照教程操作。

## 5 分钟跑通 hello world

```powershell
conda run -n sam3 python core/main.py
```

启动后左侧导航出现「Hello 示例」，输入名字点击「运行示例 Action」，弹出 InfoBar 即成功。
控制台应出现：

```text
[ActionRegistry] 注册 1 个 action 来自 HelloService: ['hello.say']
[ActionRegistry] 注册 1 个 action 来自 HelloInterface: ['hello.say_ui']
[PluginManager] 插件 hello_demo (Hello 示例) 加载成功
```

## 验证完整案例

```powershell
# 自动化测试：插件加载 + action 注册 + 参数校验（会自动关闭窗口）
conda run -n sam3 python -u core/main.py --test test_plugin_tutorial.json
```

> 注意：`--test` 的参数是 **config/ 下的文件名**，不是相对路径。
> 传 `config\test_plugin_tutorial.json` 会被解析成 `config/config/...`。
>
> 该测试依赖两个教程插件已启用。未启用时会在第一个断言处提示
> “教程插件加载检查：quality 与 hello_demo 需已启用（core/plugins.json 改 true 后重启）”，
> 并以非 0 退出码失败，不会静默跳过。

预期结尾：

```text
总场景数: 1
成功: 1
失败: 0
步骤成功率: 100.0%
```

手动验证：启动软件 → 选择一个包含图片的项目 → 打开「图像质检」→ 点击「扫描项目」，
列表会显示每张图的尺寸、清晰度、亮度、得分与结论；「检查单张图片」支持文件对话框。

## 插件系统速查

| 你要做的事 | 写在哪里 | 关键 API |
|------------|----------|----------|
| 声明插件元信息 | `plugins/<id>/plugin.json` | `id/name/version/icon/order/dependencies/entry` |
| 只做数据操作、给 Agent 用 | `services/*.py` | `@action(..., scope="agent")` |
| UI 包装、刷新界面 | `interfaces/*.py` | `@action(..., scope="ui")`，命名追加 `_ui` |
| 注册服务/界面 | `plugin.py` | `ctx.register_service` / `ctx.register_interface` |
| 事件驱动刷新 | `plugin.py` 的 `on_load` | `ctx.register_state_handlers` |
| 发布状态事件 | service/interface | `event_bus.publish_state("{plugin_id}.{event}", data)` |
| 配置页 | `plugins/<id>/config.json` | 顶层为字段数组，`ConfigInterface` 自动生成页面 |
| Agent 知识 | `Prompt.md` + `register_prompt_section` | 角色、规则、指标定义 |
| 自动化测试 | `config/test_*.json` | `core/main.py --test <文件名>` |

## 目录

```text
docs/plugin-tutorial/
├── README.md                        # 本文件
├── 01-hello-world.md                # 最小插件
└── 02-advanced-quality-plugin.md    # 完整案例
```

相关文档：

- [插件开发指南技能](../../.agents/skills/插件开发指南/SKILL.md)
- [开发规范](../DEVELOPMENT.md)
- [项目规则](../../.trae/rules/project_rules.md)
- [测试流程示例](../../config/test_plugin_tutorial.json)
