# 插件协议 v2：贡献点（Contribution Points）

> 解决问题：v1 的插件 = 一个导航页面，装插件就必须占一格界面。
> v2 把「插件能提供什么」拆成 7 类**贡献点**，页面只是其中一类；
> 模型、任务类型、标注格式、命令、设置卡、服务都可以单独贡献，
> 一个插件可以只贡献能力、完全不占界面。

- 实现：`core/plugin_api.py`（协议与校验）、`core/plugin_registry.py`（落地/回滚）、
  `core/common/task_registry.py`、`core/backend/formats/registry.py`、
  `core/backend/model_catalog.py`、`core/backend/models/registry.py`
- 示例：`plugins/example_model`（模型插件）、`plugins/example_task`（任务插件），默认关闭
- 测试：`tests/plugin/test_manifest_parse.py`、`tests/plugin/test_plugin_contributions.py`、
  `tests/plugin/test_capability_contract.py`、`tests/plugin/test_model_plugin_sam2.py`、
  `tests/plugin/test_task_tools.py`
- v3 增补：`contributes.capabilities` + `requires` 软依赖、`ctx.get_service` 服务查找、
  导出分派器、任务形状驱动的工具栏与保存校验（见 §9–§12）

---

## 1. 核心变化

| | v1（页面插件） | v2（贡献点插件） |
|---|---|---|
| 插件是什么 | 一个 `IPlugin` 子类，`on_load` 里注册页面 | 一份 `plugin.json` 声明若干贡献点（可选再带页面） |
| 没有页面能装吗 | 不能，必须 `register_interface` | 能，`entry` 可以省略，纯能力插件 |
| 内置能力 | 硬编码在 factory/常量表 | 内置能力 = 内置插件，走同一条贡献点通路，天然优先 |
| 卸载 | 只删 `self.plugins`，页面与 action 残留 | 按 owner 撤销全部贡献点，回到加载前状态 |
| 模型/任务 | 各自硬编码 | `contributes.models` / `contributes.taskTypes` |

一个插件可以同时贡献多类能力，也**可以零页面**。协议不强制"一个插件一件事"，
但推荐按能力域拆分，方便独立启停。

## 2. plugin.json v2

```json
{
  "id": "example_task",
  "name": "示例：任务插件",
  "version": "1.0.0",
  "description": "只贡献任务能力、不带页面",
  "icon": "FLOW",
  "order": 61,
  "pluginApiVersion": 2,
  "contributes": {
    "taskTypes": [ /* ... */ ],
    "commands": [ /* ... */ ]
  }
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | 否 | 管理键；缺省取目录名，与目录名不一致时以目录名为准并告警 |
| `name` / `version` / `description` / `icon` / `order` | 否 | 展示信息，`icon` 见 `_ICON_MAP` |
| `pluginApiVersion` | 否 | 缺省 1；`>2` 报 error 并忽略 `contributes` |
| `dependencies` | 否 | 依赖的插件 id 列表，未加载则跳过本插件 |
| `entry` | 否 | `"file.py:Class"`；**省略即纯能力插件**（有贡献点时） |
| `contributes` | 否 | 见下节 |

清单校验**不抛异常**：每条问题生成一个 `ManifestIssue`（`level` = `error`/`warn`），
由 `PluginManager` 逐条打印 `[PluginManager] {issue}`，坏条目被单独丢弃，其余照常生效。

## 3. 十三类贡献点

### 3.1 pages — 导航页面

```json
"pages": [{
  "widget": "@page.py:ExamplePage",
  "text": "示例页",
  "icon": "TAG",
  "order": 40,
  "position": "top",
  "lazy": true
}]
```

- `widget` 指向一个 `QWidget` 子类；`lazy: true` 时页面在**首次显示**才实例化
  （`core/main_window.py` 的 `LazyPageHost`），启动更快、坏页面不拖垮首屏。
- 页面上的 `@action(scope="ui")` 会自动注册并生成 Agent 提示词段，和 v1 行为一致。
- 旧写法（`entry` 指向 `IPlugin` 子类，在 `on_load` 里 `ctx.register_interface`）继续可用。

### 3.2 models — 模型

```json
"models": [{
  "id": "example_edge_seg",
  "name": "示例边缘分割模型",
  "role": "plain",
  "category": "example",
  "class": "@model.py:ExampleEdgeSeg",
  "imgSize": 512,
  "weightPathKey": "example_edge_seg",
  "files": [{"filename": "edge_seg.onnx", "target": "example_edge_seg/edge_seg.onnx", "url": ""}]
}]
```

- `class` → 包装类注册进 `core/backend/models/registry.py`，`model_type` 即 `id`；
  推理代码用 `get_wrapper_class(id)` 取类，与内置模型完全一致。
- `files` → 下载清单条目进 `core/backend/model_catalog.py`，
  「模型管理」页与资源清单直接可见。
- `catalog` → 型号元数据（`name` / `description` / `files` /
  `bundled_in_setup` / `reuses` / `requires`），用于「无内置清单也能显示完整型号信息」。
- 二者至少给一个；`role` ∈ `interactive/example/refine/plain`。
- 内置清单 `resources/models.json` 的 `models` 默认留空（宿主扩展位）；
  型号元数据随模型插件提供，插件之间同 `id` 先注册者赢、后者跳过并告警。

### 3.3 taskTypes — 任务类型

```json
"taskTypes": [{
  "id": "cls",
  "name": "图像分类",
  "icon": "PEOPLE",
  "order": 40,
  "defaultExport": "coco",
  "shapeKinds": ["rectangle"],
  "annotatable": true,
  "validator": "@validators.py:validate_cls",
  "exporter": {"coco": "builtin"}
}]
```

- 注册即出现在「系统配置 → 任务类型」下拉、项目设置写入逻辑与 Agent 工具面中。
- `validator` 由注册表按需解析并缓存；`exporter` 映射"格式 → 导出实现"，
  值 `"builtin"` 表示复用内置导出。
- 内置 `det/seg/obb` 由 `core/builtin_contributions.py` 播种，同样走这条通路。

### 3.4 formats — 标注格式

```json
"formats": [{
  "id": "mytool",
  "name": "MyTool JSON",
  "class": "@format.py:MyToolFormat",
  "priority": 500,
  "extensions": ["mytool.json"]
}]
```

- 处理器需提供静态 `can_load(path)` 与 `load(path)`（可选 `save`），
  由 `core/backend/formats/registry.py` 按 `(priority, 注册顺序)` 排序探测。
- 内置 6 种（labelme/coco/yolo/voc/mask/sa1b）priority=100，插件默认 500 —— 数字小的先试。
- 优先级相同则按加载顺序稳定排序，结果可预测。

### 3.5 commands — 命令

```json
"commands": [{
  "name": "example_model.describe",
  "description": "列出当前模型清单里的模型 id",
  "target": "@actions.py:describe",
  "scope": "agent",
  "category": "示例",
  "read_only": true
}]
```

- `name` 必须形如 `域.命令`，注册进全局 `ActionRegistry`，界面与 Agent 都能调。
- `scope` ∈ `ui/agent`；`read_only`、`background` 透传给 Action 元数据。
- 这是"任务也可以是插件"的另一半：**能力（模型/格式）** 用声明式贡献点，
  **行为（长任务/批处理）** 用 commands 暴露成可调用的 action。

### 3.6 settings — 配置卡

```json
"settings": [{"title": "示例设置", "widget": "@settings.py:ExampleCard", "order": 120}]
```

挂在「系统配置」页，卡片类自行决定读写哪份配置；无需依赖插件页面。

### 3.7 services — 服务动作

```json
"services": [{"instance": "@service.py:SERVICE", "prefix": "example"}]
```

把带 `@action` 的实例注册进 `ActionRegistry`（等价 `ctx.register_service`），
但可由清单声明，不必写 `IPlugin.on_load`。

### 3.8 importers — 数据导入源

```json
"importers": [{
  "id": "mytool_dir",
  "label": "MyTool 目录",
  "class": "@importer.py:MyToolImporter",
  "priority": 400
}]
```

- 类需继承 `core/common/importers.py` 的 `ImportSource`，实现 `detect(dir) -> int`
  与 `load(dir) -> ImportBundle`；`priority` 数字小的先探测。
- `importers.select(dir)` 取探测分最高者，`DatasetService.import_and_normalize`
  的图片/标注/类别/划分发现全部改为走这里；没有源命中时回退原目录遍历。
- 内置三源（`core/backend/importers.py`）：`labelme_dir`(500) / `yolo_dir`(450) / `coco_json`(400)。

### 3.9 inferenceBackends — 推理后端

```json
"inferenceBackends": [{
  "id": "mybackend",
  "label": "我的推理后端",
  "builder": "@backend.py:build",
  "priority": 300
}]
```

- `builder(info, model_type, weight_path)` 返回一个 `ModelInterface`，返回 `None`
  表示"不接管，继续回落本地"。
- `ModelFactory.create` 按清单条目的 `backend` 字段查表（内置 `local` / `remote`），
  未知后端打印提示并回落 `local`，模型插件无需改动即可接自建服务。

### 3.10 服务端模型：与客户端共用同一份清单

推理服务端（`core/server/`）**没有**自己的贡献点类别：它直接读插件清单里的
`contributes.models`，靠 `backend` 字段决定这个模型在哪跑。

```json
"models": [{
  "id": "wevision",
  "backend": "local",
  "class": "@provider.py:WeViSionWrapper",
  "tasks": ["det", "seg", "obb", "kpt", "cls", "caption"]
}]
```

- `backend: "local"`（缺省）：服务端进程内构造这个 wrapper、`load(weights)`、`predict(...)`；
- `backend: "remote"`：服务端跳过它（自己就是远端），只有客户端会转发；
- wrapper 就是客户端的 `ModelInterface`，两端共用同一份代码；不再有 `Backend` 基类与
  `serverClass`（历史 `serverBackends` 贡献点在统一模型接口时删除）；
- 服务端启动：`core/server.py --plugins-dir plugins` → `plugin_loader.collect_models`
  读清单（不执行 `on_load`）→ 与 `config.json` 的实例表合并 → `ModelCache` 懒加载。

### 3.11 evaluators — 评测器

```json
"evaluators": [{
  "id": "my_metric",
  "label": "我的指标",
  "func": "@eval.py:run"
}]
```

- `func(view, predict, **kwargs)`，`view` 是 `DatasetView`（项目目录 + split + 标注），
  `predict(image_path)` 返回预测；返回 dict 会原样进评测记录。
- 内置 `det_map50`；`eval.run` / `eval.list` 两个 action 由 `EvaluatorService` 提供，
  记录落在 `<project>/.visionmind/evaluations/<时间戳>_<model_id>.json`。

### 3.12 uiGuide — 界面元素（给 Agent 的界面地图）

**先记住一句话：插件不需要为了"被 Agent 看见"而写 uiGuide。** 界面知识由四个来源
自动生成，手写声明只是可选的补充：

| 来源 | 谁产生 | 是否手写 | 强在哪 |
| --- | --- | --- | --- |
| `action` | 全部 `@action`（含插件运行时注册的） | 否 | 参数、枚举、默认值、能否直接执行 —— 最详细 |
| `runtime` | 导航页 + 页面控件树扫描（按钮/复选/下拉/标签页/分组卡片/菜单） | 否 | 页面里真实存在的控件，带所在分组 |
| `static` | 源码 AST 静态扫描（`core/common/dialog_scan.py`） | 否 | 对话框还没打开，就知道里面有哪些字段和按钮 |
| `declared` | 本贡献点 / `ctx.register_ui_element` / 插件摘要 | 是（可选） | 人手写的更准；摘要回答"这个插件干什么" |

**合并优先级：`action` > `declared` > `runtime` > `static`**（`core/agent/ui_merge.py`）。
去重键 =（种类组, 归一化标题），归一化会去掉 `&S` 助记符、`\t` 快捷键、括号、首尾空白、
全半角差异并转小写。只有标题**完全相等**才合并成一条 —— 标题互相包含（"删除" 与
"删除该模型"）只记进 `related`，不合并。合并后保留高优先级来源，其余来源写进
`sources` / `duplicate_ids`，Agent 因此既看到界面文案，也知道用哪个 action 精确调用。
分组只描述"是否可能是同一个东西"：动作类（button/tool/menu/shortcut）一组、
位置类（nav/panel）一组、对话框一组、输入项一组、文本一组；`plugin`（插件摘要）
**单独成组并按插件 id 去重** —— 插件摘要回答"这个插件干什么"，导航页回答"这个页面
怎么用"，两者同名也不合并，否则页面会被摘要吞掉。

- `kind` ∈ `nav / plugin / dialog / panel / button / shortcut / tool / input / option / label / menu`
  （中文别名自动归一，未知值只 warn 并降级为 `dialog`）。
- **页面扫描规则**：单页最多 500 控件 / 120 条目；同文本按 (kind, title) 去重并记
  "页面上有 N 处"；跳过空文本、长度 <2 或 >24、纯数字、纯符号、分隔符；
  页面本身已显示时才按 `isHidden()` 过滤（懒加载页首次显示前整棵树都是 hidden）。
  条目 id = `ui:<objectName>`，没有 objectName 时 `ui:<页面键>:<文本哈希8位>`。
- **对话框静态扫描规则**：只解析含 `Dialog`/`MessageBox` 字样的源文件；靠继承链判断
  （基类 `BaseDialog(QDialog)` / `MessageBoxBase` 也算），跳过 `QMessageBox`/`QFileDialog`/
  `QWizard` 等标准框；抽取 `setText`/`setPlaceholderText`/`setToolTip`/`addItem`/
  `addAction` 的字面量，f-string 只取常量前缀；条目 id = `dialog:<类名小写>`，`steps`
  保留出现顺序（这就是"对话框里从上到下有什么"）。文件按 mtime 缓存，首扫约 300ms、
  复用约 4ms；`VISIONMIND_UI_DIALOG_SCAN=0` 可整体关闭。
- **扫描时机**：插件 `on_load` 完成即扫它的页面（不等用户点开，见
  `PluginManager._scan_built_pages`，热重载后自动重扫新页）；对话框扫描在启动时
  后台线程跑一次，`core/main.py` 收尾再 `ensure_dialog_scan()` 兜底。
- Agent 侧入口：`ui.list(kind)`、`ui.search(query)`、`ui.describe(id)`、
  `ui.dialog_steps(name)`（某对话框的字段顺序，留空列出全部）、
  `ui.rescan(page)`（改了界面或按钮文字后重扫）、
  `ui.coverage(plugin_id)`（四个来源各多少条、合并掉多少、每页跳过了什么、有哪些插件摘要）。
- 生命周期：页面扫描条目归属 `scan:<页面键>`，页面重建/插件卸载/热重载时整体清掉后重扫；
  对话框条目归属 `scan:dialogs`，重扫时先清旧条目；插件摘要归属插件 id，随
  `unload_plugin` 回收。
- **控件归类**：输入类（LineEdit/TextEdit/ComboBox/SpinBox）记 `input`（取占位提示，
  不收用户输入内容）；复选框/单选框/开关（CheckBox/RadioButton/SwitchButton）记
  `option`（先于按钮判定，否则会被当成 `button`）；可点按钮记 `button`。
- **检索降噪**（`ui.search`）：命中 `id`/`title` 的算强命中，只命中 `description`/
  `where` 的算弱命中；有强命中时只回强命中，完全没有强命中才回弱命中（最多 5 条），
  每条带 `match` 说明命中在哪。英文检索会自动丢掉 2 字片段（`hello` 不会拆成
  `he/el/ll/lo` 去误命中别的动作）。

**怎么验证你的插件界面被扫到了**（新插件自检三步）：

1. `ui.coverage()` 看 `pages[<页面键>]`：`count`/`items` 非空说明这一页确实扫到了；
   `skipped` 里只有 `duplicate` 属正常，出现 `too_long`/`numeric`/`over_widget_limit`
   就回头看控件文字。
2. `ui.describe("nav:<页面键>")` 看这一页的 `widgets`（控件清单）与 `actions`
   （页面自己注册的动作，按"动作所属类 = 页面类名"关联）；页面没构建（懒加载）时会带
   `hint` 提示先打开页面或重扫。
3. 改完界面没生效就 `ui.rescan("<页面键>")` 再查一次。

**可扫描性门禁与协议约束**（新插件必须满足）：
- 协议层只校验引用与硬约束：manifest `pages[].widget` 必须含 `:`（`@file.py:Class` 或 `module:Class`，否则 `plugin_api._validate_page` 记 issue 并丢弃该页）；页面 `objectName()` 必须非空（`add_plugin_interface` 否则抛 `ValueError`）。
- 扫描是启发式的（规则见上）：动态文本、纯 QLabel 文本、自绘/纯图标控件扫不到，需用 `uiGuide` 兜底。
- 门禁测试 `tests/plugin/test_plugin_ui_scan_all.py`：遍历所有有页面的插件，断言每页条目非空、无 `over_widget_limit`/`over_item_limit` 截断、`ui_merge.coverage` 有该页记录，并验证懒加载页切页后可扫。
- 懒加载页（`LazyPageHost`/`register_lazy_interface`/manifest `pages` 的 `lazy`）：未构建时不扫描也不标记已扫；切页后 `_refresh_page_knowledge` 补扫真实页面。
- 运行时某页扫描 0 条目会打印 `[PluginManager] 页面 'X' 未扫描到任何界面元素` 警告。

给 Agent 的提问模板（照抄即可）：
「先 `ui.coverage` 看 Hello 示例页扫到几个控件，再 `ui.describe nav:HelloInterface`
告诉我这页有哪些按钮、对应动作怎么调用，最后用 `ui.search` 找一下『打开项目』在哪一页。」

```json
// 可选：只为"扫不到的界面"补一条
"uiGuide": [{
  "id": "button.testing_record",
  "kind": "button",
  "title": "开始录制 / 停止录制",
  "description": "录制真实界面操作并生成流程文件 config/scenario_<场景名>.json",
  "where": "自动化测试页顶部工具栏",
  "order": 21
}]
```

实测（启用 dashboard/annotation/version/quality 四个插件、均未写 uiGuide）：
原始 268 条 = 动作 162 + 页面控件 90 + 静态对话框 12 + 声明 4，合并后仍是 268 条
（按钮 148 / 工具 91 / 对话框 12 / 面板 5 / 插件摘要 4 / 导航页 4 / 快捷键 4）——
这四个插件里没有"同一处被多源登记"的情况，去重只在真正重复时生效（见测试 M3/M4：
同一按钮既有 action 又有扫描条目时只留 action）。对话框 12 个，首扫约 320ms、
复用约 4ms；启动日志打印
`[UIIndex] 界面知识就绪：新扫页面 N 个，对话框 12 个（352ms）`。
`ui.search("添加自定义模型")` 同时命中 `dialog:addcustommodeldialog`（静态，13 步）
和 `action:resource.add_custom_model`（可执行）。


## 4. target 引用语法

| 写法 | 含义 | 例 |
|---|---|---|
| `"@rel.py:Attr"` | 插件目录内相对文件 | `"@model.py:ExampleEdgeSeg"` |
| `"@sub/dir/a.py:Attr"` | 子目录也可 | `"@impl/seg.py:SegWrapper"` |
| `"pkg.mod:Attr"` | 绝对导入 | `"core.backend.formats.labelme_format:LabelMeFormat"` |
| `"builtin"` | 复用内置实现 | `"exporter": {"coco": "builtin"}` |

解析失败抛 `TargetResolveError`，由注册表捕获成 issue，**只影响该条目**。

## 5. 生命周期与回滚

```
discover_plugins → parse_manifest → apply_manifest → (可选) on_load → 提交
                                        │                              │
                                        └──── 任一环节失败 ── unregister_owner 回滚
```

- 每个贡献点落地产出一个 `ContributionHandle`（`kind/owner/ident/detail/_remove`）。
- `PluginManager.unload_plugin(id)` → `on_unload` → `contribution_registry.unregister_owner(id)`，
  页面（含懒页面）、action、模型、任务、格式、配置卡、服务动作一并撤销，返回是否卸载成功。
- 纯能力插件会得到一个 `CapabilityPlugin` 占位实例，因此"已加载"状态、
  依赖检查、启停开关与普通插件表现一致。

## 6. 冲突规则

| 冲突 | 处理 |
|---|---|
| 内置任务/格式/模型 id 被插件占用 | 内置优先，插件条目跳过并告警 |
| 两个插件抢同一 id | 先加载者生效，后者告警跳过 |
| 页面 `order` 相同 | 按加载顺序稳定排序 |
| 任务 `defaultExport` 为空 | 回退 `yoloseg` |
| 命令重名 | 第二次注册返回 `False`，原实现保留 |

## 7. 怎么写一个能力型插件

```text
plugins/my_capability/
├── plugin.json      # 只有 contributes，无 entry
├── model.py         # 被 class 引用的包装类（可选）
├── actions.py       # 被 commands 引用的函数（可选）
└── PLUGIN.md        # Agent 知识段（可选，自动注册）
```

1. 写 `plugin.json`，`pluginApiVersion: 2`，只声明需要的贡献点；
2. 被引用的文件里放类/函数，按需 `from core...` 导入宿主能力；
3. `core/plugins.json` 里加 `"my_capability": true`；
4. 重启 → 控制台出现 `[PluginManager] 插件 my_capability (...) 加载成功：N 个贡献点，无页面`；
5. 验证：模型出现在「模型管理」，任务出现在配置页下拉，
   命令出现在 `[ActionRegistry] 已注册 N 个 action` 与 Agent 工具面。

## 8. 测试

```powershell
conda run -n sam3 python -u tests/plugin/test_manifest_parse.py
conda run -n sam3 python -u tests/plugin/test_plugin_contributions.py
```

- 前者：清单校验、issue 收集、target 解析、内置优先与命令重名。
- 后者：以 `example_model` / `example_task` 端到端验证"无页面也能装"、
  贡献点生效、命令可调用、卸载回滚、内置不受影响。

## 9. 跨插件协作：capabilities 与 requires（v3）

v2 解决了"能力能拆"，但没解决"插件之间怎么互相用"。v3 补两层：

1. **能力契约（capabilities）**：谁来提供一份可被别人调用的能力对象；
2. **软依赖（requires）**：消费方声明"我指望能力 X 存在"。

### 9.1 contributes.capabilities

```json
{
  "contributes": {
    "capabilities": [
      { "name": "models", "provider": "core.model_api:builtin_provider",
        "description": "模型清单与推理器", "replace": false }
    ]
  }
}
```

- `name`：能力名，全局唯一；`provider`：target 引用，解析成一个对象；
- `replace`：默认 false。同名能力已被占用时**跳过并告警**，只有 `replace: true` 才能顶掉；
- 内置能力 `models` 由 `core/builtin_contributions.py` 提供（`core/model_api.py:builtin_provider`），
  即"内置也是贡献点"，插件可以用 `replace` 做整体替换；
- 消费方取用：`contribution_registry.capability("models")`，
  或在插件里 `ctx.require_capability("models")`（缺失抛 `CapabilityError`）；
- 变化广播：`ctx.capability_changed(name, extra)` → 订阅 `capability_changed` 事件的界面自行刷新。

### 9.2 requires

```json
{ "id": "models_sam2", "requires": ["capability:models"] }
```

- 目前按**软依赖**处理：缺失只 `print` 告警，不阻塞加载（避免启动顺序死锁）；
- 支持三种前缀：`capability:X`、`taskType:X`、`plugin:X`；
- 卸载时：`PluginManager.unload_plugin` 会先收集该插件提供的能力，打印消费者清单，
  撤销后再逐个 `capability_changed` 通知刷新。

### 9.3 服务查找（组织内解耦）

`ctx.register_service(instance, prefix="annotation", name="manual")` 除了注册 action，
还会记一条可查找的服务键 `annotation.manual`（不给 `name` 时用类名小写）：

```python
`ctx.get_service("annotation.manual")`   # 无则 None
`ctx.list_services("annotation")`       # ["annotation.manual", ...]
```

这样"谁能用什么"从隐式单例变成显式契约，插件间不再靠 import 彼此。

## 10. 模型即插件（官方模型插件 + 类型/实例）

模型实现已全部迁出 `core/backend/models`，改由六个**纯能力插件**贡献；core 侧只剩
`__init__.py` / `base.py` / `registry.py` / `sam_support.py`
（接口、注册表与官方 SAM 输入/输出辅助），不再含具体模型实现或 Ultralytics 兼容层。

### 10.1 六个模型插件与 16 个类型（含示例）

| 插件 | 贡献的型号 | roles | tasks |
|---|---|---|---|
| `plugins/models_sam` | `sam_b` / `sam_l` / `sam_h`（`category=sam`） | `interactive` | det, seg |
| `plugins/models_sam2` | `sam2_b` / `sam2_l`（`category=sam2`）+ `sam2_onnx_b` / `sam2_onnx_l`（`category=sam2_onnx`） | `interactive` | det, seg, obb |
| `plugins/models_sam_onnx` | `mobilesam_onnx` / `sam_onnx_b` / `sam_onnx_l`（`category=sam_onnx`） | `interactive` | det, seg |
| `plugins/models_sam3` | `sam3` | `example`, `text` | det, seg, obb |
| `plugins/models_refine` | `hybrid` / `cascadepsp` / `vitmatte`（`category=refine`） | `refine` | seg |
| `plugins/models_wevision` | `wevision`（`requireWeights=true` + `weights` 指向仓库内权重目录） | `text`, `understand` | det, seg, obb, kpt, cls, caption |

六个模型插件贡献 **15 个类型**（14 个官方/ONNX/细化类型 + `wevision`，后者需自行准备
权重目录并安装 `wevisone_vl` 推理后端）；再加 `example_model` 的 `example_edge_seg`，启动清单共 16 个类型。
SAM / SAM2 / SAM3 适配器调用官方 Python 接口，权重不随仓库或安装包提供，只给官方下载链接。

### 10.2 清单约定

每份 `plugin.json` 的通用字段：

- `version`: `1.0.0`；`pluginApiVersion`: `3`；`loadPriority`: `10`；
- `requires`: `["capability:models"]`；
- **不写 `entry`**：纯能力插件不建页面、不注册服务，加载后只产出贡献点。

型号条目仍走 `contributes.models`（`id` / `name` / `role` / `category` / `class` /
`imgSize` / `weightPathKey`），`class` 用 `@model.py:类名` 指向插件目录内的实现；
细化族不写 `weightPathKey`（权重路径由包装类内部解析）。

**元数据同源**：每个型号的显示名、下载文件、`bundled_in_setup` / `reuses` 写在同一条
贡献点的 `catalog` 字段里，`resources/models.json` 的 `models` 已清空（只留
`schema` / `mirror_env` / `cloud`）。因此：型号只由插件定义，卸载插件=型号与元数据一起消失，
不会再出现「注册成功了但清单说 id 冲突」的错配。

### 10.3 需外接权重的类型（requireWeights）

- 插件可用 `requireWeights: true` 声明一个类型，不带内置权重；为它添加**实例**（名称 + 权重路径）
  后实例才进入菜单。旧的 `models_yolo_trained` 兜底插件及 `yolo_trained` / `plain` 类型已整体移除，
  程序不加载 YOLO `.pt` 权重，也不再提供类别级兜底加载器。
- 例如 `wevision` 通过 `weights` 指向本地权重目录后可用于文本/理解任务；其他官方或 ONNX 类型
  也可由用户通过「添加自定义模型」绑定自己的权重。权重来源与许可以各模型官方页面为准。

### 10.3.1 插件自带权重（`weights`）

插件自己把权重放在仓库里（或按约定目录定位）时，用 `weights` 声明路径，避免用户
必须手动添加实例：

```json
{ "id": "wevision", "roles": ["text", "understand"], "requireWeights": true,
  "weights": "weights/wevision/WeVisOne-VL-2B", "class": "@provider.py:WeViSionWrapper" }
```

- `weights` 是**相对仓库根**的路径，目录（HuggingFace 权重目录）与单文件都可以；
- `requireWeights: true` + `weights` 指向的路径**存在**时，类型直接出现在角色菜单里，
  `ModelFactory.create()` 把它作为默认权重；路径不存在时退化为「需外接权重」，
  不进菜单（不会留一个点了就报错的空模型）；
- 路径优先用 `weights`，仍可用 `weightPathKey` 指向设置页可改的路径键（后者优先，
  为空时回落 `weights`）；
- 这是**本地**模型：客户端不需要开任何服务端，插件启用即可用；服务端用同一份清单，
  所以服务端也不需要额外配置文件。

### 10.4 加载顺序

`core/plugin_manager.py:_resolve_order` 以 `(loadPriority, 插件 id)` 为键排序后再做依赖
拓扑展开（依赖先加载），`loadPriority` 缺省 `100`。模型插件都写 `10`，因此先于
`annotation`（未写该字段，按 100）加载，标注插件启动时模型清单已就绪。

### 10.5 注册与消费

- 型号注册：`core/plugin_registry.py:_apply_models` → `model_registry.register_wrapper(..., owner=插件id)`
  + `model_catalog.register_descriptor`（内存清单，不写回 `resources/models.json`）；
- 冲突：型号元数据只来自插件（内置清单留空），插件之间同 id 先注册者赢；
  包装类层仍保留「同 model_type 已被他人占用则跳过」的护栏；
- 消费侧统一走能力对象 `models`（`core/model_api.py:ModelProvider`）：
  `list_ids(role)` / `descriptor(id)` / `is_ready(id)` / `predictor(role)` / `revision()`；
- 标注插件不再 import `ModelFactory`，改走门面
  `plugins/annotation/services/model_provider.py:models`
  （`list_interactive` / `role_of` / `builtin_of` / `register_custom` / `create` …）；
- 卸载：`unregister_owner(插件id)` 回收注册表与清单条目；六个模型插件都卸掉后
  注册表与清单均为空（没有内置残留）。

### 10.6 已删除的模型族

原 SAM2 试点插件目录（已由 `plugins/models_sam2` 取代）与 `fs_*`（少样本）、
`hqsam*`（HQ-SAM）、`yoloe-26*`（YOLOE）、`yolo_trained`（自训练 YOLO）均已删除，程序不再加载；
`weights/README.md` 中相关行仅作历史记录。

### 10.7 自定义模型：类型 + 实例

两个概念别混：

- **类型**：插件 `contributes.models` 的条目（wrapper 类 + `roles` + `tasks` + 是否需要
  外接权重 + 权重扩展名白名单 + 可选内置权重与 `catalog` 元数据）；
- **实例**：用户给某个类型挂的一份具体权重，由 `core/backend/model_instances.py:InstanceStore`
  管理，落在 `core.json` 的 `custom_models`：

```json
{"instances": [{"name": "my_sam", "type": "sam_b",
                "weight_path": "weights/sam/sam_vit_b_01ec64.pth",
                "roles": ["interactive"], "tasks": ["det"],
                "source": "user", "created_at": "..."}]}
```

- `roles` / `tasks` 为空列表 = 继承类型声明；非空 = 覆盖（界面上的「恢复继承」就是清空）；
- 旧格式（`{"interactive": [...], "auto": [...]}` 按角色分组）首次加载自动迁移：
  `category` 反查类型、`role` 映射为 `roles`（`auto`→`example`）、`tasks` 留空继承；
- 添加校验（`InstanceStore.add`）：名称合法、不得与任何类型 id 同名（否则会顶掉内置
  `sam3` 这类型号）、不得与已有实例重名、权重必填且文件存在、扩展名在类型白名单内、
  `roles`/`tasks` 必须是已注册的角色/任务；
- API：`instance_store.add/update/remove/list/by_type/by_role/roles_for/tasks_for/failures`；
  跨插件走能力对象 `core/model_api.py:ModelProvider` 的
  `list_instances` / `add_instance` / `update_instance` / `remove_instance`；
- 兼容：`path_resolver.get_custom_models(role)` 返回实例的只读视图，
  `save_custom_models()` 已废弃（只打印迁移提示），避免旧路径覆盖整张实例表；
- 恢复：`core/backend/core.py:register_custom_models_from_config()` → `instance_store.load()`，
  幂等；失败项经 `report_custom_model_failures` 去重提示；
- 插件被禁用 → 实例保留在表里但不出现在菜单，启动时报告失败项，重新启用即恢复。

**菜单按（角色 + 当前任务）过滤**：`ModelFactory.get_interactive_models(task_type=...)`
等走 `_models_for_role`：先取"有内置权重且 `roles` 命中"的类型，再取角色命中的实例；
`task_type` 不匹配的跳过（实例的 `tasks` 优先于类型声明）。标注界面把
`_current_task_id()` 传下去，所以切到"旋转框检测"时只剩声明了 `obb` 的型号。

| 角色 | 本机默认可见型号 |
|---|---|
| `interactive` | `sam_b/sam_l/sam_h`、`sam2_b/sam2_l/sam2_onnx_b/sam2_onnx_l`、`mobilesam_onnx/sam_onnx_b/sam_onnx_l` |
| `example` | `sam3` |
| `text` | `sam3` |
| `understand` | （暂无内置型号，供 WeVisOne 一类多任务模型使用） |
| `refine` | `hybrid`、`cascadepsp`、`vitmatte` |
| `plain` | `example_edge_seg`（示例插件）；旧 `yolo_trained` 类型已移除 |

角色本身也可由插件贡献（`contributes.modelRoles`，见 §15），内置 6 个：
`interactive` / `example` / `refine` / `plain` / `text` / `understand`。

## 11. 导出分派由任务/格式贡献点生成

`core/service/export_dispatcher.py` 把"选了什么任务 + 选了什么格式"收敛成一个 `ExportSpec`：

| 能力 | 说明 |
|---|---|
| `all_formats()` | 合并内置格式 + 插件 `contributes.formats`（按注册表顺序） |
| `task_for_format(fmt)` | 格式反查任务（`yoloseg→seg`、`yoloobb→obb`、`labelme→None` 通用格式不绑任务） |
| `resolve(fmt, task_type, project_task)` | 优先级：显式任务 > 格式反查 > 项目任务 > 默认任务 |
| `subdir(fmt)` | 打包子目录约定；未知格式回落 `<fmt>_annotations` |
| `ui_formats(task)` | 该任务在界面上可选的格式 = 任务声明格式 + 通用格式（coco/voc/labelme），去重且保持首选在前 |
| `is_compatible(fmt, task)` | 格式与任务是否匹配（`yolodet`/`yolo` 视为同一格式） |
| `default_format(task)` | 任务默认导出格式；任务未注册时返回调用方给的 fallback |

接线点：`core/service/project_service.py` 的导出任务判定与打包目录、
设置页 `core/view/config_qml_page.py` 的导出格式候选（经 `core/view/config_panels.py` 的
`export_formats(task_id)` 取 `ui_formats`，切任务/加载项目时重建，不兼容的当前值自动纠正并提示一次）、
`plugins/version/interfaces/version_qml_page.py`（任务下拉与格式下拉都由注册表填充，
原 `fmt_to_task_index` / `task_format_map` 两张硬编码表已删除）、
`plugins/version/services/version_service.py`（`version.export` 的格式白名单改为运行时
`all_formats()` + `is_compatible` 校验）。
插件新增格式或任务后无需改这几处，只加 `contributes.formats` / `contributes.taskTypes`。

## 12. 任务形状与绘制工具

`contributes.taskTypes` 的 `shapeKinds` 现在有消费方：

- `core/common/drawing_tools.py`：内核独立默认表（任务 → 可用绘制工具
  `rectangle→矩形`、`polygon/mask→多边形`、`rotation→旋转框`），
  提供 `shape_kinds_for / buttons_for / visible_buttons / tools_for_task / describe`；
  未注册的任务 id **放开全部工具**（不误禁），不回落默认任务。
  界面实际工具已改由 `annotation.tools` 扩展点决定（见 §13.1），本表只在无插件场景兜底；
- `plugins/annotation/interfaces/annotation_interface.py`：工具栏按任务收敛
  （`_apply_task_tool_visibility`，在构建工具栏、任务模式切换、应用项目设置时各调一次）；
- 保存校验：`contributes.taskTypes.validator` 指向的函数在
  `plugins/annotation/services/manual_annotation_service.py:_task_validation_problems`
  里于落盘前执行，返回问题列表即拦截并提示；校验器缺失或自身异常时放行，不影响正常保存。

`shapeKinds` 只回答"能画什么形状"；"界面怎么画、保存成什么、点按钮要不要换任务"由
`annotation` 声明，见下一节。

## 13. 任务类型 → 标注界面（annotation profile）

任务类型变成贡献点后，界面行为不能再看 `task_mode == "obb"` 这类字面量。
`contributes.taskTypes[i].annotation` 声明界面行为，字段全部可选：

| 字段 | 含义 |
|---|---|
| `modes` | 可用工具，取值为 `annotation.tools` 目录里的工具 id（内置 `rect` / `poly` / `obb` / `point`，见 §13.1） |
| `defaultMode` | 切到该任务时选中的模式；不在 `modes` 里会被补入并告警 |
| `drawEnabled` | `false` = 该任务只读（审核/浏览），绘制按钮全部隐藏 |
| `shapeType` | `{"模式": "shape_type"}` 保存映射，如 `{"rect": "rectangle"}` |
| `buttonTask` | `{"按钮": "任务id"}`，点按钮连带切任务 |
| `panels` | 预留：面板白名单 |

非法字段只记 warn 并丢弃（不让界面因声明写错而崩）；未声明时按 `shapeKinds` 推导
（`rectangle→rect`、`polygon/mask→poly`、`rotation→obb`）；
**未注册的任务 id 全放开**——与 `drawing_tools` 同一取舍：宁可多给，不可误禁。

消费方统一走 `core/common/annotation_profile.py`（纯函数、不 import Qt，可无界面测试）：

| API | 用途 |
|---|---|
| `profile_for(task)` | 归一化后的完整声明（含 `declared` 标记） |
| `visible_buttons_for(task)` | 三个绘制按钮的可用状态 |
| `shape_type_for(task, mode)` | 保存用的 `shape_type`；任务显式声明了 `shapeType` 时，未声明的模式收敛到任务自己的形状（det 任务里 SAM 产出的 mask 仍存成矩形，与旧行为一致） |
| `task_for_button(task, btn)` | 点按钮应切到哪个任务，`None` = 不切 |
| `editable_shape_types(task)` | 是否支持顶点编辑（多边形/旋转框） |
| `default_task_id()` / `task_ids()` | 默认任务（内置后仍是 `seg`）/ 可标注任务列表 |

接线点：`plugins/annotation/interfaces/annotation_interface.py`（工具栏显隐、
`on_annotation_finished` 的保存形状、`interact.set_task_mode` 去静态 enum 改运行时校验、
`find_similar` 与 SAM 添加的形状转换）、
`plugins/annotation/services/manual_annotation_service.py`（`resolve_tool_mode` 的按钮→任务、
`apply_task_mode` 按注册表校验）、`plugins/annotation/widgets/drawing_widget.py`（初始任务取注册表）。

**新任务类型怎么让界面自适应**：写 `contributes.taskTypes`，声明 `shapeKinds` 与
`annotation`，不要碰界面代码。例（只用矩形、点矩形按钮即本任务）：

```json
{
  "id": "cls", "name": "图像分类", "shapeKinds": ["rectangle"],
  "annotation": {
    "modes": ["rect"], "defaultMode": "rect",
    "shapeType": {"rect": "rectangle"},
    "buttonTask": {"rect": "cls"}
  }
}
```

### 13.1 工具栏工具目录（annotation.tools 扩展点）

工具栏上的每个工具都来自标注插件声明的 `annotation.tools` 扩展点，界面不再硬编码按钮。
新增任务类型只要在 `annotation.modes` 里写工具 id 即可，**不需要改界面代码**：

```python
from plugins.annotation import tools as annotation_tools

def on_load(ctx):
    point_id = annotation_tools.declare(ctx)      # 返回 "annotation.tools"
    annotation_tools.contribute_builtin(ctx)      # 标注插件贡献 8 个内置工具
    # 第三方插件追加自己的工具：复用已有绘制模式即可
    ctx.contribute(point_id, "cross_point", annotation_tools.ToolSpec(
        id="cross_point", label="十字关键点", tooltip="十字关键点 (T)",
        icon="POINT", mode="POINT", shape_kinds=["point"], shortcut="T", order=75))
```

| 字段 | 含义 |
|---|---|
| `id` | 工具 id（`^[a-z][a-z0-9_]*$`），同时是任务 `annotation.modes` 的取值 |
| `label` / `tooltip` | 按钮文字 / 悬停提示 |
| `icon` | `AppIcon` 名（如 `POINT` / `RECT`），缺省用默认图标 |
| `mode` | 绘制模式：`DrawingMode` 成员名（如 `POINT`）或 `annotation.drawing_modes` 的模式 id（如 `point`），见 §13.2 |
| `shape_kinds` | 保存/校验用的形状集合（`point` / `rectangle` / `polygon` / `rotation` / `mask`） |
| `shortcut` | 快捷键字母（可空） |
| `order` | 工具栏顺序，内置依次 20/30/40/50/60/70/80/90 |

规则：

- 扩展点由标注插件 `declare(ctx)`，其它插件只 `contribute`；条目先于声明到达会暂存，声明后自动生效。
- `unique_ids=True` 保证同 id 一个 owner；`allow_override=True` 允许第三方用同 id 覆盖内置条目。
- `mode` 必须能解析到绘制模式：内置枚举或 `annotation.drawing_modes` 扩展点贡献的模式 id（§13.2）。
- 控件侧：`AnnotationInterface._build_tool_buttons()` 构建按钮行后由 `refresh_annotation_tools()`
  追加缺口按钮，切任务只切可见性、不重建；QML 模式栏 `bridge.modeButtons` 从同一目录生成；
  `resolve_tool_mode` / `manifest` 校验也读同一份目录。

### 13.2 绘制模式目录（annotation.drawing_modes 扩展点）

`DrawingMode` 的内置数值（edit=0 … point=7）保持不变；插件新增的是
**模式 id → 数值 + 交互族** 的映射，由标注插件声明的 `annotation.drawing_modes` 提供：

```python
from plugins.annotation import drawing_modes as annotation_modes

def on_load(ctx):
    point_id = annotation_modes.declare(ctx)     # 返回 "annotation.drawing_modes"
    annotation_modes.contribute_builtin(ctx)     # 内置 8 个模式（value 与 DrawingMode 一致）
    # 第三方插件追加新模式：复用已有交互族即可
    ctx.contribute(point_id, "cross_point", annotation_modes.DrawingModeSpec(
        id="cross_point", label="十字关键点", behavior="point",
        tooltip="十字关键点 (T)", icon="POINT", shortcut="T", order=95))
```

| 字段 | 含义 |
|---|---|
| `id` | 模式 id（`^[a-z][a-z0-9_]*$`），工具的 `mode` 可写它 |
| `label` | 模式名（模式栏 / 日志用） |
| `value` | 模式数值；不填自动分配 ≥100，内置模式显式给 0–7 |
| `behavior` | 交互族，必须是 `edit/rect/polygon/sam/obb/roi/ai_rect/point` 之一 |
| `tooltip` / `icon` / `shortcut` / `order` | 展示与排序字段 |

规则：

- 画布（`DrawingWidget`）按 `mode_behavior` 分派鼠标/绘制逻辑，不再比较 `DrawingMode` 常量；
  插件复用已有交互族即可得到完整绘制行为。
- 工具目录的 `mode` 字段同时接受模式 id（`"point"`）与枚举名（`"POINT"`）：
  `annotation_tools.resolve_mode()` 先查模式目录，再回落枚举。
- 全新交互（例如直线）不必再改内核：插件可注册自己的交互族，见 §13.3；
  内置 `edit/rect/polygon/sam/obb/roi/ai_rect/point` 始终可用。
- 任务 `annotation.modes` / `defaultMode` 与 `annotation.tools` 的校验读同一份目录；
  `core/agent/tools/get_state` 返回的绘制模式名也优先取目录 id。

### 13.3 画布交互族（annotation.drawing_behaviors 扩展点）

`drawing_modes` 的 `behavior` 原本只能是内核内置的 8 个交互族；现在插件可以
通过 `annotation.drawing_behaviors` 注册**全新交互**，画布在事件入口优先询问
handler，返回 `True` 表示该事件已被接管：

```python
from plugins.annotation import behaviors as annotation_behaviors

class LineBehavior(annotation_behaviors.DrawingBehavior):
    id = "line"

    def on_press(self, widget, event, img_pos):
        if img_pos is None:
            return False
        widget.bo_line_start = (img_pos.x(), img_pos.y())
        widget.update()
        return True

    def on_move(self, widget, event, img_pos):
        widget.bo_line_hover = img_pos
        widget.update()
        return True

    def on_release(self, widget, event, img_pos):
        start = getattr(widget, "bo_line_start", None)
        widget.bo_line_start = None
        if start is None or img_pos is None:
            return False
        widget.commit_shape({"type": "line", "shape_type": "line", "label": "line",
                             "points": [list(start), [img_pos.x(), img_pos.y()]]})
        return True

    def paint(self, widget, painter):
        """在画布上画交互预览（坐标与画布一致，需自行换算）。"""
        return None

def on_load(ctx):
    point_id = annotation_behaviors.declare(ctx)   # "annotation.drawing_behaviors"
    ctx.contribute(point_id, "line", LineBehavior)
```

handler 协议（全部方法可选，**必需** `on_press` / `on_move` / `on_release` / `paint`）：

| 方法 | 何时调用 | 返回 |
|---|---|---|
| `on_enter(widget)` / `on_leave(widget)` | 切进 / 切出该模式 | 忽略 |
| `on_press(widget, event, img_pos)` | 画布左键按下（图像外 `img_pos` 为 `None`） | `True` 接管 |
| `on_move(widget, event, img_pos)` | 鼠标移动 | `True` 接管 |
| `on_release(widget, event, img_pos)` | 鼠标释放（任意键） | `True` 接管 |
| `on_double_click(widget, event, img_pos)` | 左键双击 | `True` 接管 |
| `on_key(widget, event)` | 画布获得键盘焦点时的按键 | `True` 接管 |
| `paint(widget, painter)` | 画布绘制完标注后 | 忽略 |

规则：

- 内置 8 族优先：handler 只对「由本扩展点注册且被模式引用」的交互族生效，
  内置族没有 handler，行为完全不变。
- handler 通过 widget 的**公开能力**完成交互：`to_image_coords()`、
  `annotations`、`update()`、`commit_shape(shape, category="")`
  （内部走标注服务，统一刷新、保存与发事件，不需要自己碰文件）。
- 校验：候选对象必须是类或实例，且实现了上述四个必需方法，否则贡献被拒
  （`[ExtensionPoints] 扩展点 'annotation.drawing_behaviors' 拒绝条目 …`）。
- 交互族 id 与内置族同名会覆盖内置交互（`allow_override=True`），慎用；
  新交互请用新 id。

## 14. 插件管理 Agent 工具（plugin.*）

`PluginManager` 自身注册为 action 域（`core/main.py` 里
`registry.register_instance(pm, prefix="plugin")`），Agent 可直接体检与热重载插件：

| action | 权限 | 说明 |
|---|---|---|
| `plugin.list` | agent / 只读 | 插件 id、名称、版本、依赖、`enabled` / `loaded` |
| `plugin.contributions` | agent / 只读 | 不传 `kind` 返回各类贡献点数量与解析告警；传 `kind` 返回该类型明细（owner/kind/id/detail） |
| `plugin.capabilities` | agent / 只读 | 能力契约与版本号（谁提供了 `models` 等） |
| `plugin.services` | agent / 只读 | 具名服务键，可按 `prefix` 过滤 |
| `plugin.enable` / `plugin.disable` | agent | 写 `plugins.json`，返回 `restart_required: true`（启用/禁用仍需重启，语义不变） |
| `plugin.reload` | agent | 卸载 + 重新加载，撤销并重建全部贡献点；被其他插件依赖时拒绝卸载 |

查询类都是 `read_only=True`，计划模式下也能调用；变更类会真实改状态，失败返回
`{"status": "error", "message": ...}` 而不是抛异常。

## 15. 模型角色可注册（modelRoles）

角色（role）原本写死为「交互 / 示例 / 普通 / 细化」四类，菜单、白名单、配置页都按这四类
分支。现在角色本身是贡献点：

```json
"contributes": {
  "modelRoles": [{
    "id": "vlm",
    "label": "视觉语言模型",
    "order": 25,
    "icon": "BRAIN",
    "description": "看图说话的通用大模型",
    "enabledKey": "enabled_vlm_models"
  }],
  "models": [{ "id": "my_vlm", "name": "MyVLM", "role": "vlm", "class": "@m.py:W" }]
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | 是 | 小写字母开头的 `[a-z0-9_]`；与内置角色重名会被拒（先注册者赢） |
| `label` / `name` | 是 | 菜单与配置页显示的组名 |
| `order` | 否 | 默认 60；内置四类为 10/20/30/40 |
| `enabledKey` | 否 | 该角色的型号白名单设置键；留空则菜单不过滤 |
| `capabilities` | 否 | 该角色模型的默认能力（见 §16） |

落地点：`core/model_api.py` 的 `RoleSpec` / `register_role` / `list_roles`；
清单校验在 `core/plugin_api.py:_validate_model_role`，模型条目里的 `role` 只校验语法，
未注册角色会告警并回退 `plain`。菜单（`annotation_interface._append_role_model_menus`）、
白名单（`_role_enabled_key`）、设置页（`config_qml_page._model_roles`）都遍历角色表，
**新增角色不需要改界面代码**。

## 16. 模型能力与适配器（capabilities / adapter）

一个模型能干什么，用能力声明，而不是靠角色猜：

```json
"models": [{
  "id": "wevision", "name": "WeViSion", "role": "example",
  "category": "wevision", "class": "@provider.py:WeViSionWrapper",
  "capabilities": ["segment_example", "prompt_gen"],
  "adapter": "@adapter.py:WeViSionAdapter"
}]
```

- 内置能力：`segment_interactive`、`segment_example`、`segment_plain`、
  `segment_text`、`refine`、`prompt_gen`、`classify`（`MODEL_CAPABILITIES`）。
  未登记的能力只告警、不丢弃（前向兼容）。
- 未声明能力时按角色推导（`ROLE_DEFAULT_CAPABILITIES`：交互→`segment_interactive`、
  示例→`segment_example`、细化→`refine`、普通→`segment_plain`）。
- 适配器是能力的执行者，约定三个方法：`available()`、`segment(image, **kw)`、
  `prompt_from_image(image, **kw)`；不给适配器则消费方退回旧的 `ModelFactory` 链路。
- 查询：`model_api.capabilities_of(model_id)`、`has_capability`、`get_adapter`；
  门面里也有 `models.capabilities_of`。

## 17. 标注消费点（annotation consumers）

「基于文本标注 / 基于示例标注 / 基于普通模型标注」原本是写死在
`auto_annotation_service.one_click_by_current` 里的三个 mode。现在是注册表：

```python
ctx.register_annotation_consumer(
    "promptgen", "看图生成提示词", my_executor,
    scope="current",                 # current / all / both（批量是否可用）
    required_capability="prompt_gen", # 没有该能力的模型置灰并说明原因
    order=40, task_types=["det"],
    description="由具备 prompt_gen 能力的模型生成提示词",
)
```

- 执行：`consumers.run(consumer_id, payload)`；payload 含 `text`、`image`、
  `model_id`、`task_type`、`reference_annotation` 等字段，由调用方按需读取。
- 可用性：`consumers.availability(spec, model_id, task_type)` 返回 `(bool, 原因)`。
- 内置三条由标注插件在 `on_load` 里注册（owner = `annotation`），插件新增消费点
  **不需要改 service 或界面**。
- Agent 侧：`annotation.list_consumers` 返回所有消费点及其可用性。
- 输出类型：消费点可声明 `resultKind`（默认 `annotations`）；非 annotations
  的输出交给任务类型声明的 `normalizer`（`taskTypes[].normalizer`）转换，
  或原样透传给调用方。批量入口 `batch.one_click_by_all` 对内置模式与消费点
  走同一条路径，新增模型/数据类型不需要新增批量函数。

## 18. 标注界面扩展点（扩展菜单 / hook / 面板）

`core/common/annotation_extensions.py` 提供三个扩展面：

| API | 说明 |
|---|---|
| `ctx.register_annotation_action(id, title, handler, menu="扩展", order, shortcut, toolbar, enabled)` | 往标注界面菜单注入动作（`menu` 非「扩展」时归入子菜单），handler 可返回 `{"message": "..."}` 由界面提示 |
| `ctx.register_annotation_hook(event, callback)` | 订阅 `image_opened` / `annotation_finished` / `selection_changed` / `project_loaded`；回调异常被捕获，不打断标注 |
| `ctx.register_annotation_panel(panel_id, title, builder, area="right", order)` | 注册侧边面板构造器（界面接入在后续版本，本期只做注册与回收） |

卸载插件时这些注册项按 owner 一并撤销；从插件现场注册的 owner 是插件 id
（`PluginContext.current_plugin`），不是 `core`。

## 19. 标注类型扩展（关键点 / 图像分类 / 图像描述）

内置任务从 3 个扩到 6 个（`core/common/task_registry.py`）：

| 任务 | 名称 | annotation 声明 | 落地形态 |
|---|---|---|---|
| `det` | 目标检测 | rect | rectangle 形状 |
| `seg` | 分割 | poly | polygon 形状 |
| `obb` | 旋转框检测 | obb | rotation 形状 |
| `kpt` | 关键点检测 | point（`buttonTask=kpt`） | `shape_type=point`，每点一个 shape |
| `cls` | 图像分类 | image（`drawEnabled=false`） | 图像级 `flags` |
| `caption` | 图像描述 | image（`drawEnabled=false`） | 图像级 `imageAnnotations` |

- **LabelMe 兼容**：分类写 shape 之外的 `flags`，描述写顶层 `imageAnnotations`，关键点写
  `shapes[i].shape_type = "point"` + `points=[[x, y]]`，官方 labelme 仍能直接打开；
- 读：`core/backend/formats/labelme_format.py:load` 认 `point`（此前当未知类型丢弃），
  并一并读出 `flags` / `imageAnnotations`；
- 写：`manual_annotation_service.save_image_annotations(..., image_meta=, flags=,
  description=)`；**只填分类/描述不再删除标注文件**（旧逻辑会删掉空 shapes 的文件）；
- 画布：`DrawingMode.POINT=7`，左键累积点、`Enter` 提交；
  `@action("interact.commit_keypoints")` 让 Agent 也能提交
  （`set_drawing_mode("point")` → `add_keypoint(x, y)` → `interact.commit_keypoints`）；
- 界面自适应：`core/common/annotation_profile.py` 的
  `modes_for` / `visible_buttons_for` / `shape_type_for` / `panels_for` 都是按任务声明
  计算的纯函数，新增任务只改数据不改界面代码；`drawEnabled=false` 时画布只读并提示。

## 20. 模型运行时共享与远端推理

**实例共享（同进程一份模型对象）**：`core/backend/model_runtime.py:ModelRuntime`

- `acquire(model_id, purpose, factory)`：同 id 复用一个对象，按 purpose 记引用计数；
  `bind_model` 让插件适配器与框架共用同一对象；`release` 只减账本、`trim` 清条目；
  `inference_lock(model_id)` 保证同一模型串行推理、不同模型并行；
- `BaseSegmentor.get_model` 走 `acquire(..., "segmentor")`，`release_models` 时
  `release` + `trim`，所以"示例推理"与"提示词生成"不会再各加载一份权重。

**远端推理（本地没有权重时）**：`core/backend/remote_servers.py` + `core/backend/remote_model.py`

- 客户端在「设置 → 远程服务器」登记服务端（HTTPS；仅本机/受信内网可显式允许不安全 HTTP），
  刷新时从 `/health` 拉取模型目录；模型以 `remote:<server_id>:<model_id>` 标识，不再给清单条目写 `backend: remote`；
- 目录缓存只是上次运行的快照，只有本次进程 `refresh` 成功的服务器才视为在线并进入云端模型列表；
  离线或陈旧目录只提示，不混入本地可用模型；
- `RemoteModel` 实现 `ModelInterface`：`predict` 把图片编码成 PNG base64，`POST {base_url}/v1/run`，
  body `{model_id, task, image, prompts}`，Header 可带 `Authorization: Bearer <token>`；
- 响应 `{boxes, scores, classes, masks, polygons, points}` 用
  `core.common.model_output.ModelOutput` 还原成框架结果对象；HTTP 非 2xx / 非法 JSON 抛 `RemoteModelError`，
  不再吞掉错误伪装成空结果。

**服务端参考实现**：`core/server/`（独立进程，不依赖 Qt；入口 `core/server.py`）

```bash
pip install -r core/server/requirements-server.txt
python core/server.py --core-config core/core.json \
    --host 0.0.0.0 --port 8000 --token secret
# 等价入口
python -m core.server.run --core-config core/core.json \
    --host 0.0.0.0 --port 8000 --token secret
```

- `GET /health` 免鉴权；`POST /v1/run` 需 `Authorization: Bearer <token>`（可用环境变量
  `VISIONMIND_REMOTE_TOKEN`）；
- 服务端没有独立模型表：类型来自 `plugins/*/plugin.json` 的 `contributes.models`，实例来自同一份
  `core.json` 的 `custom_models.instances`，只读取不写回；
- 后端由插件适配器提供：`stub`（联调假结果）、官方 SAM / SAM2 / SAM3、ONNX、细化与 `wevision`
  （缺失依赖或权重时该类型 `ready=false`，请求返回 501 并附原因）；
- 错误码：401 鉴权 / 404 未知 model_id / 422 请求非法（含任务不支持）/ 501 后端不可用 /
  500 内部异常；detail 截断 300 字符，正好对上客户端日志；
- 并发：每个 model_id 一把锁串行推理，模型惰性加载；
- 客户端登记服务端后刷新目录，即可把在线远端模型切为当前模型；模型推理仍走 `ModelInterface`。

## 21. 数据导入 / 推理后端 / 评测（v3.4）

三类贡献点都是"宿主留洞、插件填洞"，共同点是：**注册表在 core，消费点在内核**。

### 21.1 导入链路

```
DatasetService.import_and_normalize(source_dir)
  → ensure_builtin_importers()
  → importers.select(source_dir)        # 探测分最高者，没有则 None
  → ImportBundle(images, labels, categories, splits, importer, notes)
  → 复制图片 / 读标注 / 回填 class_id / 写 labelme
```

`_discover()` 返回 `(image_files, label_map, split_map, categories, importer_id)`，
任何一步异常或无文件都回退到原 `os.walk` + `find_label_file` 路径 —— 所以"没有任何源命中"
和"源加载失败"都不会让导入挂掉，只是少了 `importer_id`。

### 21.2 推理后端

`core/backend/inference_backends.py` 只决定"模型对象怎么来"，不参与推理：

| id | 行为 |
|---|---|
| `local`（内置） | `builder` 返回 `None` → 继续实例化权重 |
| `remote`（内置） | `RemoteModel(RemoteModelClient(base_url, token), model_id)`，POST `/v1/run` |
| 插件 | `builder(info, model_type, weight_path)` 自便，返回 `None` 即回落 |

清单字段：`backend`、`endpoint`、`endpointSetting`（从 settings 读地址）、
`endpointEnv`（从环境变量读 token，默认 `VISIONMIND_REMOTE_TOKEN`）。

### 21.3 评测

`DatasetView` 是只读视图：读 `dataset_split.json` 选样本、读 `annotations/<stem>.json`
取真值（bbox 从 labelme 的 `[x,y,w,h]` 统一成 `xyxy`），`predict` 由调用方注入。
内置 `det_map50` 按类别贪心匹配（IoU≥0.5）算 precision/recall/F1/AP@0.5，
"预测了但该类无真值"一律记 FP。

`EvaluatorService` 负责把模型与视图接起来：`model_runtime.acquire(model_id, "evaluator")`
→ 逐图 `predict` → 结果落盘 → `eval.list` 可回读。评测器本身与模型、任务解耦，
新增指标只需注册一个函数。

### 21.4 边界

- 导入源只做"发现与读取"，落盘仍是 labelme；不支持"只导入不复制图片"。
- 后端只换"模型对象来源"，不做请求队列/批处理/断线重试。
- 评测只做单项目、单模型、单个 split；没有跨项目汇总与历史对比界面。

### 21.5 服务端模型（统一清单）

```
core/server.py --config core/server/config.json --plugins-dir plugins
  → core.server.app.create_app(plugins_dir=...)
  → builtin_models()（内置 stub）+ plugin_loader.collect_models(dir)
       遍历 <dir>/<id>/plugin.json → core.plugin_api.parse_manifest
       → contributes.models[*]（backend=remote 跳过；不 import 插件模块，只留 class_ref）
  → ModelTable（config 的实例表 ∪ 清单类型，权重相对配置文件目录解析）
  → POST /v1/run: ModelCache.get(model_id) → ServerModel._ensure()
       resolve_target(class_ref, plugin, folder) → 构造 → load(weights) → predict(...)
  → serialize.results_to_payload → JSON（masks 变 base64 灰度 PNG）
```

- "内置"与"插件"只差 owner：内置只有 `stub`（`core/server/backends.py`），其余模型都来自插件；
- 同一 `model_id` 只构造一次，推理串行；`GET /health` 的 `models / plugins / loaded`
  可确认装载与加载情况；
- 想让服务端跑新架构：写一个插件、清单里声明 `models`（`class` 指向 `ModelInterface` 子类）
  即可，**不需要改 core/server 代码**；装不了依赖的机器用 `backend=remote` 把请求转走。


## 22. id 规约：同一概念只有一个规范 id

贡献点越多，"同一个东西在不同地方写法不同"就越容易变成静默故障。典型症状是
**菜单/列表为空、消费点永远置灰、导出丢标注**——而且不报错。

### 22.1 五个域的唯一别名来源

| 域 | 别名来源（唯一） | 规范化函数 | 历史/外部写法 |
| --- | --- | --- | --- |
| 任务 | `core.common.task_registry.TASK_ALIASES` | `task_registry.canonical()` / `canonical_task_id()` / `normalize_task_id()` | `detection`→`det`、`segmentation`→`seg` |
| 角色 | `core.backend.models.registry.ROLE_ALIASES` | `canonical_role()` | `auto`→`example` |
| 格式 | `core.service.export_dispatcher.FORMAT_ALIASES` | `canonical_format()` | `yolodet`→`yolo` |
| 形状/模式 | `core.common.annotation_profile.MODE_ALIASES` | `profile_for()` / `shape_type_for()` | `rectangle`→`rect`、`kpt`→`point`、`caption`→`image` |
| 能力 | `core.plugin_api.MODEL_CAPABILITIES`（白名单） | `_as_capabilities()` 丢弃未登记项 | 未登记 = 拼写错误，warn + 丢弃 |

五条规则：

1. **注册端存规范 id**：清单、注册表、实例表里只出现规范 id（`det`/`example`/`yolo`/`rect`）。
2. **消费端先规范化再比较**：任何"相等判断"之前都过一遍对应的 `canonical_*`；
   不要各自维护 `{"detection": "det"}` 这类局部字典。
3. **存盘值不动**：旧项目里的 `task_type: "detection"`、旧实例里的 `role: "auto"`
   照原样保留，只在读取时归一。这样升级不会改用户数据。
4. **未注册 ≠ 无限制**：任务未注册才放开全部标注工具；已注册任务的
   `tasks` 为空表示"全部任务可用"，但任务 id 必须能规范化成功。
5. **能力 id 是代码白名单**：新增能力要同时改 `MODEL_CAPABILITIES`、
   `ROLE_DEFAULT_CAPABILITIES`（或插件清单 `capabilities`）、消费点
   `required_capability` 三处；漏改会得到"能力 id 未定义"的明确诊断，而不是永久置灰。

### 22.2 已接线的位置（2026-11）

- 任务：`annotation_profile._task`、`drawing_tools._task`、
  `ModelFactory._task_matches` / `_models_for_role` / `get_training_models`、
  `export_dispatcher.task_exists` / `formats_for`；`TaskTypeRegistry.normalize` 内部统一走 `canonical`。
- 角色：`registry._merge_roles`、`model_instances.roles_of/by_role`（add/update 用 `_clean_roles`）、
  `ModelFactory._models_for_role/role_for_category`、`model_api.role_spec/has_role/register_role/list_ids`。
- 格式：`formats_for` 逐项 `canonical_format` 去重（`det` 返回 `[yolo, coco, voc, labelme]`）。
- 能力：`annotation_consumers.availability` 先校验 `MODEL_CAPABILITIES`，
  未定义直接给出"可能拼写错误"的原因。
- 角色显示名/设置键：消费端不再各写一份四类映射——
  `model_api.role_label`（显示名）与 `model_api.role_enabled_key`（白名单设置键）
