# 自动化测试指南

本仓库的测试分五层，各层职责独立、产物独立，可单跑也可用统合入口一次跑完。

| 层 | 覆盖内容 | 入口 | 产物 |
| --- | --- | --- | --- |
| L1 | 纯单测（界面渲染、插件、agent 组件、判分器等，不含主流程） | `python -u tests/run_all.py` | 控制台逐项 PASS/FAIL |
| L2 | 场景配置结构校验（不启动界面） | `python -u tests/tools/check_scenarios.py` | `_test_outputs/reports/scenarios_check.json` |
| L3 | 非 Agent 场景回放（配置里不含 `agent.*` 的场景） | `python -u scripts/run_replay.py --run` | `agent_sessions/replay_all.json` |
| L4 | 界面知识问答：agent 回答界面问题，按金标准判分 | 见下节 | `_test_outputs/reports/knowledge_qa.json` |
| L5 | 界面知识一致性（同一控件多来源描述是否打架） | `python -m core.main --test scenario_consistency.json` | 场景日志 |
| L6 | 对话指令（`scenario_dialog_extended.json` 的 agent 场景） | 统合入口 `--layers l6` | 测试日志 |
| L7 | 工具检索与口语化指令（`scenario_tool_retrieval` / `scenario_paraphrase`） | 统合入口 `--layers l7` | 测试日志 |

一条命令跑全部：

```bash
python -u tests/tools/run_full_suite.py                 # L1–L7
python -u tests/tools/run_full_suite.py --layers l2,l4  # 只跑指定层
python -u tests/tools/run_full_suite.py --no-judge      # L4 只做程序要点判定，不调大模型判分
```

自动化测试产物统一放在仓库根 `_test_outputs/`（已由 `.gitignore` 的 `_*/` 自动忽略）。统合脚本把每层日志写到 `_test_outputs/tmp/suite_l*.log`，汇总报告写到 `_test_outputs/reports/full_suite.json`；
任一层失败则整体退出码为 1。

## 运行前置条件

- 解释器与依赖：本仓库用 `sam3` 环境（Python 3.12 + PySide6）。用别的解释器时先确认能 `import PySide6`。
- 无显示环境（CI / 后台）：所有 `core/main.py --test` 调用都需要下列变量，`run_full_suite.py` 已自动注入：

  ```bash
  QT_QPA_PLATFORM=offscreen
  QTWEBENGINE_DISABLE_SANDBOX=1
  QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu --no-sandbox"
  ```

- 项目目录：场景默认操作 `external/tmp/flowtests/projects/`，可用 `VISIONMIND_PROJECTS_DIR` 覆盖。
  需要 Agent 基座项目时先跑 `python -u tests/tools/make_fixture.py`（生成 `test_agent_fixture`）。
- 无人值守：agent 的 `ask_user` 会阻塞等待用户作答，测试时设 `VISIONMIND_TEST_AUTO_ANSWER=1`，
  它按“每题选第一个选项（无选项则填「随便」）”自动回灌，避免整条回归被一个问题拖到超时。
  `run_full_suite.py` 已默认注入。
- AI 凭证：L4 需要能连上模型的 key。`python -u tests/tools/env_probe.py` 会报告当前生效的
  provider / 模型 / 项目目录是否可用。

## 各层已知限制

- **L3 场景回放**：
  - `scenario_plugin_tutorial.json` 要求 `quality` 与 `hello_demo` 插件已启用；不加参数直接跑会失败。
    用 `python -u tests/tools/run_full_suite.py --layers l3 --prepare-plugins`，它会在跑前临时把
    `core/plugins.json` 里这两个开关置 `true`，跑完再还原（`finally` 里恢复，进程被强杀时需手动检查）。
  - 交互类场景（SAM 打点、矩形拖拽、滚轮缩放、Tab 切换）依赖真实鼠标/滚轮事件，
    `QT_QPA_PLATFORM=offscreen` 下事件不会落到画布上，断言会失败。要覆盖这些场景，
    去掉 offscreen（在真实桌面会话里跑），或把它归到“需 GUI”的清单里手动执行。
- **L4 判分**：每道题都是独立的 agent 会话，模型输出仍会有波动；报告里 `points` 是金标准要点
  覆盖度（供人工看漏了哪一点），是否通过以 `judge` 分数 + 无判负词 + 工具齐为准。
  同一份日志重复判分是确定的（`--judge-samples` 默认 2 次取平均，抵消评审模型抖动）；
  评审模型返回的 JSON 即使带未转义反斜杠（例如 `Ctrl+\`）也能被宽松解析，不会因为格式问题判 0 分。

## 界面布局回归（面板折叠 / 画布自适应）

改标注页布局、侧栏容器的显隐或画布缩放逻辑后，至少跑这三条：

```bash
python -u tests/annotation/test_panel_collapse_layout.py          # T1~T7：容器显隐、splitter 宽度、canvas 自适应
python -u core/main.py --test scenario_annotation_panels.json     # 真实应用里隐藏/恢复左右面板
python -u tests/tools/run_full_suite.py --layers l3               # 回放层会带上上面这个场景
```

要点：`interact.toggle_panel` 隐藏的是 `QSplitter` 的整列容器（`sidebar` / `right_sidebar`），
不是只藏里面的 QML 面板；`DrawingWidget._auto_fit` 为 `True` 时 `resizeEvent` 会按新尺寸重新
fit，用户主动缩放/拖拽视图后置 `False`，此时改布局不应改变其缩放。


## 录制与回放对齐

```bash
python -u tests/tools/record_replay_roundtrip.py
```

该检查（A–E）覆盖：录制产物 → 回放 → 状态一致；`dialog.op` 自动执行；标注框坐标一致；
录制 JSON 参数保真（`wait_after ≤ 5000ms`、必填参数在录制时写进 `params`）；对话框取值 key 与
回填规则一致。录制侧与回放侧的对齐约定：

- 画布拖拽录成 `manual.draw_rect`（图像坐标 `x/y/w/h`）；ROI 拖拽不录（依赖视图与模式，不可稳定复现）。
- 类别相关操作录注册全名并带参数：`edit.change_annotation_category{index,category}`、
  `manual.add_category{category_name}`、`category.delete_category{category_name,skip_confirm}`；
  回放是命令级重放，不弹确认框。
- `ActionRecorder.MAX_WAIT_AFTER_MS` 把真实操作间隔截到 5 秒；保存前 `_check_empty_params()` 会
  对“参数为空且后一步不是 dialog.*”的步骤告警。
- 回放对话框时，`ReplayDialogInterceptor._fill_values` 先按 `objectName` / `placeholderText`
  精确匹配输入框，再退回顺序填充；日志出现 `[Replay] 自动执行对话框操作` 表示生效。


## L4：界面知识问答的跑法

L4 不是“跑一遍看没报错”，而是给每道题准备一份**人工核准的参考答案**，再看 agent 的回答是否基本符合。
题库在 `tests/tools/knowledge_samples.py`，每道题包含：

- `question`：问 agent 的问题；
- `reference`：参考答案（人工核准，来自源码与界面实际行为）；
- `points`：必须覆盖的要点，每项是一组同义词，命中任意一个即算答到；
- `must_tools`：期望 agent 至少调用过的界面知识工具（如 `ui.search`）；
- `negative`：明确说错的判负词（例如把“能下载”说成“不会下载”）。

跑法：

```bash
python -u tests/tools/gen_knowledge_scenarios.py                    # 由题库生成 flow_configs/scenario_knowledge_qa.json
python -m core.main --test scenario_knowledge_qa.json               # 只写文件名（--test 会自己拼 flow_configs/）
python -u tests/tools/knowledge_runner.py                            # 从日志切题并按金标准判分
```

判分口径：程序要点命中率 ≥ 0.8、未出现判负词、题目要求的知识工具确实调用过、
大模型判分 ≥ 60（默认采样 2 次取平均），同时满足才算通过。
没拿到回答的题记入 `skipped`（多题全跑时出现即说明该题被中断），不计入失败数，但报告里可见。

## 新增/修改测试时注意

- 流程文件统一放 `flow_configs/scenario_*.json`，`--test` 参数只写文件名（`core/main.py` 会补 `flow_configs/` 前缀），
  写成 `flow_configs/xxx.json` 会被解析成 `flow_configs/flow_configs/xxx.json`。
- 场景步骤参数可以平铺在步骤对象里，也可以放进 `params` 对象，两种写法都支持；`run_all.py` 的 L2 校验两种都认。
- 断言表达式在受限环境执行，可用名称见 `core/common/test_engine.py`（`safe_builtins`），
  没有 `any`/`all`/`open`，需要这类语义时用列表推导加长度判断。
- 界面知识相关工具（`ui.list`、`ui.search`、`ui.describe`、`ui.dialog_steps`、`ui.rescan`、`ui.coverage`）
  是 agent 的只读能力，修改扫描逻辑后用 `flow_configs/scenario_consistency.json` 快速确认没有出现来源冲突。
- 页面是懒加载的：启动时只构建当前页，其它页的菜单与 QML 按钮文案要等这一页第一次被切到才进知识库。
  `MainWindow._refresh_page_knowledge()` 在每次切页后补扫一次；写知识题时要么先 `nav.switch_to` 到目标页，
  要么接受“该页未打开时答不出”的预期。
- 快捷键是三路来源合一的：`ShortcutManager` 配置、运行时 `QAction`/`QShortcut`、以及**源码静态扫描**
  （`core/common/shortcut_scan.py` 的 `_from_source()` 配对 `QAction("切换右栏")` + `setShortcut("Ctrl+\\")`）。
  因此像 `Ctrl+B` / `Ctrl+\` / `Ctrl+O` 这类写在页面构造里的绑定，不切页也能查到。
- QML 页的按钮文案来自源文件字面量扫描（`ui_scanner._scan_qml_source_text`），按属性归类：
  `text` → `button`、`placeholderText` → `input`、`title`/`displayText` → `label`。
- `ui.list(kind=...)` 超过 30 条时只返回 `groups` + 前 8 条 `sample`，具体键位用 `ui.search` 查；
  这样工具结果不会撑爆模型的上下文预算。
- 大模型判分对 429/5xx 会自动退避重试（0s/2s/5s/10s），其它 4xx 直接判失败；离线环境用 `--no-judge`。
