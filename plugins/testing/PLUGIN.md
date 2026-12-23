# 自动化测试插件（testing）

把内置测试引擎（`core/common/test_engine.py`）做成可视化页面：左侧动作库、中间步骤列表、
右侧步骤属性，支持录制真实操作生成流程、回放流程、以及直接由 agent 生成流程。

## 页面上有什么

- 导航「自动化测试」（order=11，objectName=`TestingInterface`，action 前缀 `testing.`）。
- 左栏动作库：列出所有已注册动作（含插件注册的动作），按分类分组，可搜索。
- 中间步骤列表：一个流程的步骤序列，可增删、上下移动、双击编辑。
- 右栏步骤属性：所选步骤的参数（按类型给出下拉/开关/数字/文本框）。
- 顶部按钮：新建 / 打开 / 保存 / 配方 / 刷新 / 开始录制 / 回放… / 运行 / 停止。

## 流程文件

- 位置：`flow_configs/scenario_<名称>.json`（Windows 默认 `%LOCALAPPDATA%\VisionMind\flow_configs\`）。
- 结构：`{"test_scenarios": [{name, description, enabled, steps}], "settings": {...}}`；
  每步 `{action, description, params, wait_after?}`。
- 用 `python core/main.py --test test_<名称>.json` 也能直接跑（不需要打开界面），
  退出码 0 表示全部断言通过。

## agent 如何生成流程

不必让用户认识 action 名，按下面三步即可：

1. `testing.scenario_draft(intent="导入图片后画一个框并保存", limit=10)`
   —— 按自然语言给出候选动作（含中文作用、参数类型、调用示例）和一份流程骨架。
   需要更细的参数说明时用 `action.describe(name)` 或 `ui.search("画框")`。
2. `testing.create_scenario(name="导入并标注", steps=[{action, params}, ...],
   description="...")` —— 校验动作名（未知动作会返回 suggestions）、写盘并载入编辑器。
   单步参数改动用 `testing.set_step_param(row=1, key="index", value=2)`。
3. 交给用户确认后：`testing.replay_test_recipe(path="scenario_导入并标注.json")` 回放；
   或让用户自己点「运行」。`testing.explain_scenario(path)` 可以把流程逐条翻成中文说明，
   用于向用户确认"这条流程会做什么"。

## 录制与回放

- 「开始录制」后，在其它界面上的操作会被 `ActionRecorder` 记录；再点一次「停止录制」即保存为
  `flow_configs/scenario_<场景名>.json` 并载入编辑器。录制期间会自动忽略本插件自己的 8 个 action，
  避免把"点录制/停止录制"写进流程。
- 「回放…」选择一个 `flow_configs/scenario_*.json` 即用内置引擎执行；执行结果显示在下方日志与状态栏。
- agent 侧对应 action：`testing.start_test_recording` / `testing.stop_test_recording` /
  `testing.get_test_recording_state` / `testing.replay_test_recipe`。

## 注意

- 流程里出现的动作名必须是运行时已注册的 action；插件被禁用时它的 action 会消失，
  流程会在回放时报"未知动作"。
- 断言步骤用引擎内置的 `assert` / `assert_less_than` / `wait_until`，
  其 `check` 只允许写 `lambda e: ...` 形式的受限表达式（可用 `file_exists`/`list_dir`/`read_json`），
  不支持 `any`/`all`。
