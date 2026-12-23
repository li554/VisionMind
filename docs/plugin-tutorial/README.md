# 插件开发教程

本教程以项目里两个**真实可运行**的插件为载体，带你从零写第一个 action，再完整走通
Service/Interface 分层、事件驱动刷新、配置、PLUGIN.md 知识段与 Agent 工具化。

| 插件 | 定位 | 代码 |
|------|------|------|
| `hello_demo` | 最小可用插件，5 分钟跑出第一个 action | [plugins/hello_demo](../../plugins/hello_demo) |
| `quality` | 完整案例：纯 CPU 图像质检（模糊/曝光/分辨率） | [plugins/quality](../../plugins/quality) |

> **scope 命名说明**：`@action` 的 `scope` 取值是 `ui` 或 `agent`（见
> `core/common/action_registry.py`）。`scope="ui"` 表示仅供界面/录制回放调用，
> `scope="agent"` 表示暴露给 Agent 调用。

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
conda run -n sam3 python -u core/main.py --test scenario_plugin_tutorial.json
```

> 注意：`--test` 的参数是 **flow_configs/ 下的文件名**，不是相对路径。
> 传 `flow_configs/scenario_plugin_tutorial.json` 会被解析成 `flow_configs/flow_configs/...`。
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

## 用内置 testing 插件调试

plugins/testing 是内置插件（order=11，随主程序默认启用），入口在左侧导航「自动化测试」。
它把 flow_configs/scenario_*.json 变成可视化编辑对象，不必手写 JSON：

- 左侧「动作工具箱」按 ActionRegistry 的分类列出可用 action，双击加入步骤；
- 中间是步骤列表，右侧属性面板按 action 的 params 生成输入框，assert 步骤同样可视化；
- 顶部可加载/保存用户数据目录的 `flow_configs/scenario_*.json`、把当前步骤序列保存为配方（recipe）并导入导出；
- 「运行 / 停止」直接调用 TestEngine；「录制」用 ActionRecorder 采集界面操作，停止时保存成
  `flow_configs/scenario_*.json`，与 --test 使用的 JSON 格式完全一致；
- 「回放」选中 `flow_configs/scenario_*.json` 直接运行，改完插件后用它做快速回归。

录制与回放产生的会话、报告在 `agent_sessions/`，日志在 `logs/`；开发期的临时项目目录
放在 external/tmp/，例如流程测试的项目目录 external/tmp/flowtests/projects。

## 插件系统速查

| 你要做的事 | 写在哪里 | 关键 API |
|------------|----------|----------|
| 声明插件元信息 | `plugins/<id>/plugin.json` | `id/name/version/icon/order/dependencies/entry` |
| 只做数据操作、给 Agent 用 | `services/*.py` | `@action(..., scope="agent")` |
| UI 包装、刷新界面 | `interfaces/*.py` | `@action(..., scope="ui")`，命名追加 `_ui` |
| 注册服务/界面 | `plugin.py` | `ctx.register_service` / `ctx.register_interface` |
| 事件驱动刷新 | `plugin.py` 的 `on_load` | `ctx.register_state_handlers` |
| 发布状态事件 | service/interface | `event_bus.publish_state("{plugin_id}.{event}", data)` |
| 配置页 | `plugins/<id>/config.json` | 顶层为字段数组，设置页（QML）自动生成页面 |
| Agent 知识 | `PLUGIN.md` + `register_prompt_section` | 角色、规则、指标定义 |
| 自动化测试 | `flow_configs/scenario_*.json` | `core/main.py --test <文件名>` |
| 可视化编辑 / 录制 / 回放测试 | 内置 `plugins/testing` 页面 | 动作工具箱 → 步骤列表 → 属性面板；录制保存 `flow_configs/scenario_*.json`，选中即可回放 |
| 只贡献能力、不要页面 | `plugin.json` + `contributes` | `models/taskTypes/formats/commands/settings/services`，可省略 `entry` |
| 自定义模型的类型从哪来 | 模型插件 | 类型由 `contributes.models` 决定，插件禁用则类型消失；自训练 YOLO 是 `requireWeights` 类型，由用户添加实例。实例记录不会随插件消失：留在 `core.json` 的 `custom_models.instances`，启动或卸载时日志提示为孤儿实例，重装插件即恢复，`resource.remove_custom_model` 可清理 |
| 让标注界面适配新任务 | `contributes.taskTypes[i].annotation` | `modes/defaultMode/shapeType/buttonTask/drawEnabled`；不声明则按 `shapeKinds` 推导 |
| 让 Agent 体检/热重载插件 | 不用写代码 | `plugin.list / plugin.contributions / plugin.capabilities / plugin.services / plugin.enable / plugin.reload / plugin.install / plugin.uninstall / plugin.export_package / plugin.inspect_package` |
| 改代码后立即生效 | 配置页「重新加载」或 `plugin.reload` | 生命周期账本自动回收页面/服务/段/订阅；外部资源自己 `ctx.register_cleanup(fn)` |
| 打包分发给别人 | `python -m core.plugin_pack pack plugins/<id> -o <id>.vm` | `.vm` = zip，根级 `plugin.json`，可带 `checksums.json`；配置页「安装插件…」安装 |
| 模型要标注更多类型 | `contributes.taskTypes[i].annotation` | 内置 `det/seg/obb/kpt/cls/caption`；关键点存 `shape_type=point`、分类存 `flags`、描述存 `imageAnnotations` |
| 菜单里多一类模型 | `contributes.modelRoles` + `models[i].roles` | 内置 `interactive/example/refine/plain/text/understand`，菜单与配置页按角色表生成 |

## 目录

```text
docs/plugin-tutorial/
├── README.md                        # 本文件
├── 01-hello-world.md                # 最小插件
└── 02-advanced-quality-plugin.md    # 完整案例
```

相关文档：

- [插件开发指南技能](../../.agents/skills/visionmind-plugin-guide/SKILL.md)
- [项目规则](../../.trae/rules/project_rules.md)
- [测试流程示例](../../flow_configs/scenario_plugin_tutorial.json)
- [插件协议 v2：贡献点](../architecture/visionmind/03-contribution-points.md)
- [id 规约：同一概念只有一个规范 id](../architecture/visionmind/03-contribution-points.md#22-id-规约同一概念只有一个规范-id)

## 能力型插件（无页面也能装）

v2 起，插件可以只贡献能力、完全不占导航栏。插件协议当前是 13 类贡献点：
capabilities、modelRoles、uiGuide、pages、models、taskTypes、formats、importers、
inferenceBackends、evaluators、commands、settings、services，详见
[插件协议 v2：贡献点](../architecture/visionmind/03-contribution-points.md)。

模型实现已迁出 core：六个 `plugins/models_*` 贡献 15 个型号（`models_refine` 3、`models_sam` 3、
`models_sam_onnx` 3、`models_sam2` 4、`models_sam3` 1、`models_wevision` 1），加上 `example_model`
的示例类型共 16 个。例如 `plugins/models_sam2` 贡献 `sam2_b` / `sam2_l` /
`sam2_onnx_b` / `sam2_onnx_l`。旧的 `models_yolo_trained` 兜底插件已移除。
见 [§10 模型即插件](../architecture/visionmind/03-contribution-points.md#10-模型即插件七个模型插件--类型实例)。

| 插件 | 贡献点 | 说明 |
|------|--------|------|
| `example_model` | `models` + `commands` | 登记模型包装类与下载条目，并暴露查询命令 |
| `example_task` | `taskTypes` + `commands` | 新增任务类型「图像分类」，带校验器与导出映射 |
| `models_wevision` | `models`(capabilities+adapter) + 消费点 | 多任务视觉语言模型：文本提示分割 + 图生提示词 + 计数/OCR/抠图（需安装 `wevisone_vl`），经 `promptgen` 等消费点接入标注页 |
| 任意插件 | `importers` | 新增数据导入源（`ImportSource.detect/load`），内置 labelme_dir/yolo_dir/coco_json |
| 任意插件 | 全部 | **id 必须用规范写法**（`det`/`example`/`yolo`/`rect`），旧写法（`detection`/`auto`/`yolodet`）只在读取时归一，见[§22 id 规约](../architecture/visionmind/03-contribution-points.md#22-id-规约同一概念只有一个规范-id) |
| 任意插件 | `modelRoles` | 新增模型角色后，显示名/白名单键统一用 `model_api.role_label` / `role_enabled_key` 取，不要自己写死四类映射 |
| 任意插件 | `inferenceBackends` | 新增推理后端（`builder(info, model_type, weight_path)`），内置 local/remote |
| 任意插件 | `models` + `backend` | 服务端模型：`backend: local` 在服务端进程跑同一个 wrapper，`remote` 由客户端转发（`core/server` 用 `--plugins-dir` 装载，无独立贡献点） |
| 任意插件 | `evaluators` | 新增评测指标（`func(view, predict)`），内置 det_map50 |
| 任意插件 | `uiGuide` | **可选**：页面控件（按钮/复选/下拉/标签页/分组/菜单）已被自动扫描，对话框字段由源码静态扫描得出，插件摘要也自动登记；只有快捷键这类扫不到的界面才需要手写。Agent 用 `ui.search`/`ui.describe`/`ui.dialog_steps` 查询，合并优先级 action > 手写声明 > 页面扫描 > 源码扫描 |
| 任意插件 | `（无）` | 动作自带签名默认值即可被 Agent 正确调用；`action.search`/`action.describe` 会返回参数表与调用示例 |

## 打包与分发（`plugin.vm`）

```bash
# 1) 打包：目录内容作为包根，自动写 checksums.json
python -m core.plugin_pack pack plugins/hello_demo -o dist/hello_demo.vm

# 2) 检查（不安装）：id / 版本 / 文件数 / 校验和
python -m core.plugin_pack inspect dist/hello_demo.vm
```

安装方式有两种，效果一致：配置页「插件管理」→「安装插件…」选 `.vm`；或让 Agent 执行
`plugin.install({"path": "dist/hello_demo.vm"})`。安装后落在 `plugins/<id>` 并**立即加载**；
升级同一 id 会把旧目录整体备份到 `plugins/.backup/<id>-<时间戳>`。目录不再区分内置与用户安装，
来源记在 `settings/plugins.json` 的 `_sources`（首次从 `core/plugins.json` 模板复制）：只有 `user` 的插件能卸载，
被其它插件依赖时卸载会被拒绝。

注意三点：

1. `plugin.vm` 不做代码签名，装第三方包等同运行其代码，只装信任来源。
2. 与内置插件同 id 的包会被拒绝（内置优先），请改 id 或改内置源码。
3. 「启用/禁用」开关写配置、重启才生效；「安装/卸载/重新加载」立即生效。

详见 [§24 plugin.vm 打包、安装与卸载](../architecture/visionmind/03-contribution-points.md#24-pluginvm-打包安装与卸载)。

模型角色、模型能力、标注消费点、标注界面扩展点、标注类型扩展、标注工具目录（`annotation.tools`）、
绘制模式目录（`annotation.drawing_modes`）、画布交互族（`annotation.drawing_behaviors`）、模型运行时/远端推理、导入源/推理后端/评测器见
[§15–§21](../architecture/visionmind/03-contribution-points.md)。

两者在 `core/plugins.json` 中默认 `false`，启用并重启后控制台打印：

```text
[PluginManager] 插件 example_task (示例：任务插件) 加载成功：2 个贡献点，无页面
```

最小清单只有声明、没有 `entry`：

```json
{
  "id": "example_task",
  "name": "示例：任务插件",
  "pluginApiVersion": 2,
  "contributes": {
    "taskTypes": [{"id": "cls", "name": "图像分类", "defaultExport": "coco"}],
    "commands": [{"name": "example_task.list_tasks", "target": "@actions.py:list_tasks", "scope": "agent"}]
  }
}
```

验证：

```powershell
conda run -n sam3 python -u tests/plugin/test_manifest_parse.py
conda run -n sam3 python -u tests/plugin/test_plugin_contributions.py
```
