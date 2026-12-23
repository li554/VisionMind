# VisionMind

**Agent 驱动的工业级图像标注软件 · 基于 PySide6 + QML + LLM**

[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)]()
[![PySide6](https://img.shields.io/badge/PySide6-Qt6-green)]()

***

## 项目简介 / Overview

VisionMind 是一款 **Agent 驱动的工业级图像标注软件**：内置对话式智能体，用自然语言即可驱动全部标注操作——"说话即标注"。意图分析自动匹配操作，`@action` 动作体系全量暴露为 LLM 工具（Tool Call），支持多模态读图（原图 / ROI 裁剪 / 标注叠加），并结合官方 SAM / SAM 2 / SAM 3 分割与 ONNX 模型推理，提供从手动标注到 AI 辅助标注、从数据管理到模型推理的完整工作流。自有代码采用 MIT 许可，不捆绑模型权重；插件化架构让能力可扩展、可测试、可被 Agent 调用。

<video src="docs/videos/01-agent-demo.mp4" controls width="960"></video>

**实操演示 · 一句话完成整套标注（2:10）**　无法内嵌播放时，直接下载观看：[01-agent-demo.mp4](docs/videos/01-agent-demo.mp4)

一条中文指令 + 一次快捷键，走完 Agent 对话指挥与示例标注两条主链路：

- **Agent 对话指挥**：一句指令完成「打开图片 → 按文本分割窗口 → 定位左上角第一个窗户 → 添加为示例 → 清空后按示例重标整图」，24 个窗户一次找回，并自动输出执行总结；
- **示例标注 + 快速聚焦**：手动框住一个窗户 → 右键「设为示例」并命名 → 按 `G` 基于示例标注当前图片，模型自动找出 10 个同类窗口 → `↑` / `↓` 切换标注，画布自动聚焦；
- 另含文本标注、高精度模式、副标注比对、图像增强显示与插件扩展。

全部画面为真实软件界面录制，未做摆拍与后期剪辑特效（仅压缩无用等待时间）。

***

## 特性 / Features

### 多模式标注

- 矩形框（Bounding Box）

- 多边形（Polygon）

- 旋转矩形（OBB）

- SAM 交互式分割（点击/框选提示）：官方 SAM / SAM2（需自行安装官方推理包并准备权重）

### AI 辅助标注

- 示例分割与文本引导分割（可选官方模型）：SAM 3 概念分割、SAM 2 多掩码交互式分割、SAM 框/点提示分割

- 基于示例的少样本标注（Few-Shot）

- 文本引导标注（Text-Guided）

- ONNX 模型推理（内置 ONNX Runtime，可用于支持检测/分割的 ONNX 权重）

- 多任务示范模型 WeViSion（`models_wevision`，text / understand 角色，推理需安装 `wevisone_vl`）

### 多格式支持

- LabelMe JSON

- COCO（实例分割）

- VOC（Pascal VOC XML）

- YOLO（TXT 标注）

- SA1B（SAM 格式）

- Mask（二值掩码）

### 项目管理

- 项目模式统一管理数据集与标注

- 版本管理与格式转换

- 数据集导入导出

### 自动化

- 自动标注流程（Auto Annotation Pipeline）

- 切片推理（Sliced Inference）

- 推理规则过滤（Rule-Based Filtering）

### AI 智能体（Agent）

- 内置对话式 Agent 侧栏：多会话管理、流式输出、工具调用过程可视化

- 自然语言驱动标注：意图分析自动匹配操作，建议卡片一键执行

- `@action` 动作体系自动暴露为 LLM 工具（Tool Schema），Agent 可调用全部标注能力

- 多模态理解：附加图片/文件（回形针/图片按钮），支持原图、ROI 裁剪、标注叠加等读图模式

- 沙箱 Python 工具：受限环境中执行脚本，结合 cv2/numpy 对当前图片做深度分析

- 意图分析悬浮球：常驻状态提示与快捷操作入口

- 界面知识自动扫描：按钮、菜单、导航、对话框与快捷键自动入库（`ui_scanner` / `dialog_scan` / `shortcut_scan`），Agent 通过 `ui.search` / `ui.describe` / `ui.dialog_steps` 查询

### 插件系统

- 完整的插件开发框架（`IPlugin` 接口 + `PluginContext` 上下文）

- 依赖排序加载与热插拔

- `EventBus` 事件总线实现插件间松耦合通信

- `ActionRegistry` 统一注册与调用插件动作

- 13 类贡献点（`plugin.json` 的 `contributes`），含 `uiGuide` 声明与插件页面可扫描性门禁

### 自动化测试

- 基于 `TestEngine` 的 UI 自动化测试框架

- JSON 配置驱动的测试场景

- 七层全量测试工具链（单测 / 配置校验 / 场景回放 / 界面知识问答 / 一致性 / 对话扩展 / 工具检索）

- `@action` 装饰器注册可测试动作

### 界面外观（QML + shadcn）

- 全部页面（项目大厅、版本管理、图像质检、自动化测试、模型管理、系统设置、标注界面、Agent 对话侧栏）都由 QML 绘制，
  组件来自仓库内置的 `core/qml/Shadcn`（shadcn 风格）与 `core/qml/LucideIcons`（图标），深/浅色跟随主题

- 页面类只保留业务（动作、信号、服务），界面结构与样式全部在 QML 里，通过 `*Bridge` 读写；
  旧的 QWidget 页面实现与 `VISIONMIND_*_UI=widget` 回退开关已全部移除

- 界面不再依赖 qfluentwidgets：主题由 `core/common/theme_manager.py` 管理，旧控件名由
  `core/common/widgets/compat.py` 提供原生替身；标注画布 `DrawingWidget` 仍是 QWidget（画布用 QML 重写没有收益）

- Agent 侧栏走 QML（`core/agent/qml/`）；旧 WebEngine 版 `core/agent/webui/` 已移除

- QML 模块路径可用 `VISIONMIND_QML_IMPORTS` 覆盖

***

## 技术栈 / Tech Stack

| 类别       | 技术                             |
| -------- | ------------------------------ |
| UI 框架    | PySide6 (Qt6)                  |
| 界面层      | QML（Qt Quick）+ 内置 Shadcn 组件 |
| 交互式分割    | 官方 SAM / SAM 2（可选 Meta 包）     |
| 示例/文本引导分割 | 官方 SAM 3（可选 Meta 包）          |
| 检测/分割模型  | ONNX Runtime（插件扩展 / 自带权重）   |
| 多任务模型    | WeViSion（需 `wevisone_vl`）       |
| 模型部署     | ONNX Runtime / PyTorch         |
| 大语言模型    | OpenAI 兼容接口（多模型可配）             |
| Agent 架构 | Tool Call 工具调用 / 意图分析 / 多模态消息  |
| 编程语言     | Python 3.10+                   |

***

## 项目结构 / Project Structure

```
VisionMind/
├── core/                        # 核心框架
│   ├── backend/                 # AI 后端基础
│   │   ├── formats/             # 标注格式（LabelMe/COCO/VOC/YOLO/SA1B/Mask）
│   │   ├── models/              # 模型基类与结果容器（ModelOutput 等）
│   │   └── providers/           # 推理后端（本地/远端）
│   ├── agent/                     # AI 智能体
│   │   ├── qml_sidebar.py         # 对话侧栏（QML）
│   │   ├── sidebar_core.py        # 对话侧栏状态与桥接逻辑
│   │   ├── qml/                   # 对话侧栏 QML 组件
│   │   ├── visionmind_agent.py    # LLM 智能体（意图分析 + 工具调用循环）
│   │   ├── multimodal.py          # 多模态编解码（读图/ROI/标注叠加）
│   │   ├── ui_index.py / ui_merge.py  # 界面知识索引与四来源合并
│   │   ├── tool_index.py / tool_strategy.py  # Agent 工具索引与分层暴露
│   │   ├── tools/                 # Agent 工具（状态/读图/Python 沙箱/提示词）
│   │   └── ...
│   ├── common/                  # 公共组件
│   │   ├── widgets/             # 通用控件（绘图/示例选择/规则配置/参数调节）
│   │   ├── action_registry.py   # 动作注册中心
│   │   ├── test_engine.py       # 自动化测试引擎
│   │   ├── ui_scanner.py / dialog_scan.py / shortcut_scan.py  # 界面/对话框/快捷键扫描
│   │   ├── ui_guide.py / ui_guide_service.py  # 界面知识声明与查询服务
│   │   ├── settings.py          # 全局设置
│   │   └── ...
│   ├── service/                 # 服务层（项目/数据集）
│   ├── view/                    # 核心界面（模型管理、系统配置、主壳）
│   ├── qml_support/             # QML 页面宿主/主题/截图支持
│   ├── mcp/                     # MCP 桥接
│   ├── qml/                     # 内置 Shadcn 组件与 Lucide 图标
│   ├── corecoder/               # Agent 内核（工具调用循环/上下文压缩）
│   ├── lifecycle/               # 退出协调
│   ├── server/                  # 远端推理服务端（core/server/run.py 入口）
│   ├── event_bus.py             # 事件总线
│   ├── plugin_api.py            # 插件协议与 manifest 校验
│   ├── plugin_registry.py       # 13 类贡献点登记
│   ├── plugin_pack.py           # plugin.vm 打包/校验/安装
│   ├── extension_points.py      # 标注消费点/扩展点
│   ├── plugin_manager.py        # 插件管理器
│   ├── main_window.py           # 主窗口
│   └── main.py                  # 启动入口
├── plugins/                     # 随程序发布的内置插件（只读；升级时整体替换）
│   ├── annotation/              # 手动标注（含内置标注格式解析/导出）
│   ├── dashboard/               # 项目大厅
│   ├── version/                 # 版本管理
│   ├── testing/                 # 自动化测试（编辑器 / 录制 / 回放）
│   ├── quality/                 # 图像质检（教程示例）
│   ├── hello_demo/              # 最小 Hello 示例（教程示例）
│   ├── example_model/           # 模型插件示例
│   ├── example_task/            # 任务类型插件示例
│   ├── models_sam/ / models_sam2/ / models_sam_onnx/ / models_sam3/ / models_refine/  # SAM 系列模型插件
│   ├── models_wevision/         # WeViSion 多任务示范模型
│   ├── .backup/                 # 安装或升级前的旧版本备份
│   └── ...                      # 更多插件陆续开放（系统配置为核心内置模块）
├── resources/                   # 资源文件（图标、主题、示例、配方）
├── scripts/                     # 辅助脚本（run_dialog.py / run_replay.py）
└── docs/                        # 文档
```

> 默认项目数据目录为当前用户主目录下的 `VisionMindProjects/`（如 `C:\Users\<用户名>\VisionMindProjects`），可在配置界面「项目根目录」选择，或通过环境变量 `VISIONMIND_PROJECTS_DIR` 覆盖。
> 用户设置统一位于用户数据目录的 `settings/` 下：`core.json` 保存界面修改的核心设置，`plugins.json` 保存插件启停状态与来源标记，`plugins/<插件ID>/config.json` 保存各插件自己的配置。仓库里的 `core/core.json`、`core/plugins.json`、`plugins/*/config.json` 只是随版本发布的只读模板，升级覆盖模板不会丢用户配置。
> 所有可写运行数据统一在用户数据目录（Windows 默认 `%LOCALAPPDATA%\VisionMind`，开发态与安装版一致，可用 `VISIONMIND_USERDATA` 覆盖）：`settings/`（核心设置、插件开关与插件配置）、`flow_configs/`（录制、回放与自动化测试流程）、`plugins/`（用户安装的插件，按需创建）、`agent_sessions/`（Agent 对话记录）、`logs/`（崩溃与运行日志）、`runtime_state/`（首启记录、远程服务器清单、MCP 服务状态与令牌）、`cache/`（模型与界面缓存）、`.env`。源码目录不存放运行数据。
>
> 自动化测试产物不属于软件内容，统一写入仓库根 `_test_outputs/`（`VISIONMIND_TEST_OUTPUTS_DIR` 可覆盖）。`.gitignore` 的 `_*/` 规则会自动忽略任意层级下划线开头的目录。
> 开发期临时产物放
> `external/tmp/`（例如流程测试项目 `external/tmp/flowtests/projects`）。
> `external/`（视频工程、安装器、插件包等外围项目）、`docs/not-exposed/`、`tests/` 不随主仓库发布。

***

## 快速开始 / Getting Started

### 环境要求

- Python 3.10+

- CUDA 11.8+（GPU 推理）

- Windows 10/11

### 安装

```bash
# 克隆项目
git clone https://github.com/li554/VisionMind.git
cd VisionMind

# 创建并激活 Conda 环境
conda create -n visionmind python=3.10 -y
conda activate visionmind

# 安装依赖
pip install -r requirements.txt
```

可选依赖（按需安装）：`pip install libllie` 启用「增强图」显示；未安装时该功能自动降级，不影响其它功能。

### 启动

```bash
# 启动主程序
python -m core.main

# 以自动化测试模式启动（流程文件在用户数据目录的 flow_configs/ 下）
python -m core.main --test scenario_annotation.json
```

远端推理服务端（可选，独立进程，不依赖 Qt）：

```bash
pip install -r core/server/requirements-server.txt
python core/server.py --core-config core/core.json \
    --host 0.0.0.0 --port 8000 --token xxx
```

客户端在「设置 → 远程服务器」里登记这台机器的地址并点「刷新」，模型菜单就会出现它提供的模型；
服务端装了新插件后客户端刷新即可看到，客户端本身不需要改配置。服务端就在本机时，
直接点同一张卡片上的「启动本机服务器」，会在本机拉起 `core/server` 并自动登记地址。

> 远端模型**只在本机本次运行确认服务器在线后**才出现在菜单和「模型管理 → 云端推理」里：
> 磁盘上的目录缓存只是上次看到的快照，不会让已停掉的服务器继续挂出模型。内置模型（含插件
> 自带权重的型号，例如 `models_wevision` 的权重目录）永远是本地模型，不需要任何服务端。

模型菜单里内置模型和远端模型是**并列**的：菜单只对内置型号应用「管理模型…」里的启用白名单，
远端模型单独列在末尾并标注服务器名。如果白名单里存着已经卸载/停用的型号（插件关了、权重搬走），
菜单会自动回退成显示当前全部内置模型，不会出现「开了服务器之后一个内置模型都看不到」。

***

## 架构概览 / Architecture

VisionMind 采用**插件化架构**，核心框架提供基础服务，所有业务功能通过插件扩展：

```
┌──────────────────────────────────────────────┐
│                  MainWindow                   │
├──────────────────────────────────────────────┤
│  PluginManager  │  EventBus  │ ActionRegistry │
├──────────────────────────────────────────────┤
│              PluginContext                    │
│  ┌─────────┐ ┌──────────┐ ┌───────────────┐ │
│  │Project  │ │Dataset   │ │License        │ │
│  │Service  │ │Service   │ │Manager        │ │
│  └─────────┘ └──────────┘ └───────────────┘ │
├──────────────────────────────────────────────┤
│                 Plugins                       │
│  ┌────┐ ┌────┐ ┌────┐ ┌────┐                │
│  │Anno│ │Dash│ │Vers│ │Conf │  ...陆续开放   │
│  └────┘ └────┘ └────┘ └────┘                │
└──────────────────────────────────────────────┘
```

### 核心组件

| 组件                | 职责                                           |
| ----------------- | -------------------------------------------- |
| `PluginManager`   | 插件发现、依赖排序、加载/卸载                              |
| `PluginContext`   | 插件运行上下文，注入主窗口、事件总线、服务                        |
| `EventBus`        | 插件间松耦合事件通信                                   |
| `ActionRegistry`  | 统一注册与调用 `@action` 方法，支撑自动化测试（后续将支持 AI 智能体调用） |
| `TestEngine`      | JSON 配置驱动的 UI 自动化测试引擎                        |
| `ProjectService`  | 项目与数据集管理                                     |
| `VisionMindAgent` | LLM 智能体：意图分析、工具调用循环、多模态消息管理                  |

### 插件开发

每个插件实现 `IPlugin` 接口，包含以下核心方法：

```python
class IPlugin(ABC):
    @staticmethod
    @abstractmethod
    def plugin_id() -> str: ...      # 唯一标识

    @staticmethod
    @abstractmethod
    def plugin_name() -> str: ...    # 显示名称

    @staticmethod
    @abstractmethod
    def plugin_icon() -> str: ...    # 图标名（core/common/icons.py 的 AppIcon）

    @abstractmethod
    def on_load(self, ctx: PluginContext): ...   # 加载回调

    @abstractmethod
    def on_unload(self, ctx: PluginContext): ... # 卸载回调
```

> 详细的插件开发指南请参考 [插件开发教程](docs/plugin-tutorial/README.md)、
> [插件协议：贡献点](docs/architecture/visionmind/03-contribution-points.md) 和项目内嵌 Skill（`visionmind-plugin-guide`）。

***

## 使用指南 / Usage

### 标注工作流

1. **创建项目** — 在项目大厅（Dashboard）中新建项目，导入图像数据
2. **选择标注模式** — 矩形框 / 多边形 / OBB / SAM 交互式分割
3. **标注与编辑** — 手动标注或使用 AI 辅助（官方 SAM 点击/框分割、SAM 3 文本提示或 ONNX 模型推理）
4. **导出结果** — 支持 LabelMe / COCO / VOC / YOLO / SA1B / Mask 多格式导出

### AI 辅助标注

- **交互式分割**：安装官方 Meta 包后，SAM / SAM 2 在点击或框提示下自动生成掩码

- **示例分割与文本引导分割**：SAM 3 支持框/几何示例与自然语言概念提示（权重需自行从 Meta 申请下载）

- **少样本标注**：提供示例图像，模型自动学习并标注相似目标

- **自动标注流程**：配置检测模型 + 推理规则，批量自动标注

### AI 智能体（自然语言标注）

1. 在 **设置 → AI 助手** 中填写提供商、 API Key、接口地址与模型
2. 点击标题栏星芒按钮打开 **Agent 侧栏**
3. 用自然语言下指令，例如：

   - 「帮我自动标注当前图片」

   - 「批量标注前 10 张，用切片推理」

   - 「把 object 类别的颜色改成绿色」
4. 添加图片或文件，Agent 可直接读图分析，支持自主读图
5. 支持程序内图片、标注、标注区域、ROI区域添加到对话
6. 支持plan指令和compact指令、支持读写工具
7. 支持意图分析，属于试验功能，暂不完善

### 自动化测试

编写 JSON 流程文件（放在 `flow_configs/`，文件名以 `scenario_` 开头），启动时通过 `--test` 参数加载：

```json
{
  "test_scenarios": [
    {
      "name": "标注流程测试",
      "steps": [
        { "action": "annotation.add_annotation", "label": "object", "bbox": [100, 100, 200, 150] },
        { "action": "assert", "check": "lambda e: len(e.annotation_interface.draw_area.annotations) > 0", "message": "画布上应有 1 个标注" }
      ]
    }
  ]
}
```

文件名以 `scenario_` 开头（旧 `test_` 开头的配置仍可加载）。`--test` 只写文件名即可，
程序从用户数据目录的 `flow_configs/`（默认 `%LOCALAPPDATA%\VisionMind\flow_configs\`）解析；也可直接传绝对路径。

- 单测回归：`python -u tests/run_all.py`
- 全量七层（单测 / 配置校验 / 场景回放 / 界面知识问答 / 一致性 / 对话扩展 / 工具检索）：
  `python -u tests/tools/run_full_suite.py`（`--layers l1,l2` 只跑部分，`--no-judge` 跳过 LLM 判分）
- 界面知识问答：`gen_knowledge_scenarios.py` 生成场景 → `core/main.py --test` → `knowledge_runner.py` 按金标准判分
- 录制/回放对齐：`python -u tests/tools/record_replay_roundtrip.py`（录制产物→回放→状态一致、对话框自动执行）

详细说明见 [自动化测试指南](docs/testing-guide.md)。

内置 `testing` 插件提供可视化测试编辑器（动作工具箱 / 步骤列表 / 步骤属性面板）与录制、回放：
录制结果直接保存为用户数据目录下的 `flow_configs/scenario_*.json`，与 `--test` 使用同一格式；在文件列表选中配置文件即可回放。

***

## TODO

- [x] Action 工具化：将 @action 体系暴露为 AI 可调用的工具（Tool Schema）

- [x] AI 智能体接入：API Key 填写接口，接入大语言模型（Agent 侧栏已实现）

- [x] 自然语言驱动标注：用户通过对话式指令控制软件完成标注任务

- [ ] 开发DSH插件版：将标注能力接入 DeepSeek Harness（DSH），在 DSH 中直接交互打标

- [ ] 更多插件陆续开放（训练平台等 ... ）

- [ ] 开发Web端版本

- [x] 支持云端推理（远端推理服务器与模型管理器的「云端推理」区）

***

## 贡献指南 / Contributing

欢迎贡献！请遵循以下流程：

1. Fork 本仓库
2. 创建功能分支（`git checkout -b feature/your-feature`）
3. 提交更改（`git commit -m "feat: add your feature"`）
4. 推送到分支（`git push origin feature/your-feature`）
5. 创建 Pull Request

### 提交规范

| 前缀         | 说明      |
| ---------- | ------- |
| `feat`     | 新功能     |
| `fix`      | 修复缺陷    |
| `docs`     | 文档更新    |
| `refactor` | 代码重构    |
| `test`     | 测试相关    |
| `chore`    | 构建/工具变更 |

### 插件开发

如需开发自定义插件，请参考以下资源：

- 项目内嵌 Skill：`visionmind-plugin-guide`、`visionmind-testing-guide`（`.agents/skills/`）

- 现有插件示例：`plugins/annotation/`、`plugins/dashboard/`、`plugins/quality/`、`plugins/hello_demo/`

***

## 致谢 / Acknowledgments

本项目借鉴并致敬以下优秀开源项目：

- [CoreCoder](https://github.com/he-yufeng/CoreCoder)（MIT）— 内置 Agent 内核（`core/corecoder/`）的 LLM 工具调用循环、上下文压缩、子代理等核心模式源自 CoreCoder 对 Claude Code 的精简重实现。

- [X-AnyLabeling](https://github.com/CVHub520/X-AnyLabeling)（GPL-3.0）— 本项目部分 SAM / MobileSAM / SAM2 **ONNX 权重**的公开下载索引指向其 Release（见 `weights/README.md`）；其代码未复制进本项目，标注工具链的设计提供了重要参考。

- [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness)（DSH，MIT）— Agent 侧栏（`core/agent/qml/`）的视觉与交互设计参照 DSH 前端实现。

感谢以上项目作者与社区的出色工作。

***

## 许可证 / License

VisionMind 自有代码与插件采用 **[MIT License](LICENSE)**。第三方依赖与可选模型各自保留上游许可，详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 与 [NOTICE](NOTICE)。

> - PySide6 / Qt 6 采用 **LGPL-3.0**（或 GPLv3 / 商业许可），分发时应遵守 Qt 动态库替换及许可文本附随义务。
> - Meta **segment-anything（SAM）** 与 **SAM 2** 官方包为 Apache-2.0；**SAM 3** 官方包与权重采用自定义 **SAM License**。本软件不提供也不托管权重，仅提供官方页面/链接，请自行确认并遵守对应模型许可。
> - 软件不依赖 Ultralytics，也不包含其运行时代码、YOLO 权重或 SAM / SAM2 / SAM3 权重。模型权重、第三方依赖和用户上传数据仍受各自条款保护。

***

<p align="center">
  Built with ❤️ by li554
</p>
