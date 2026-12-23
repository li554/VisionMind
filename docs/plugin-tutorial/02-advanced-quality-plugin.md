# 02 · 进阶：完整案例「图像质检」插件

本部分以 `plugins/quality` 为案例，把插件体系的完整链路走一遍：

```text
@action 注册与 scope 分层
  → 参数定义与校验
  → 事件发布与事件驱动刷新
  → 配置页 / 配置卡片
  → PLUGIN.md 加载为知识段 + 手写知识段 + 按需注入
  → 工具化后被 Agent 调用
```

案例不依赖大模型和 GPU，只用 OpenCV 统计指标，纯 CPU 可跑。

## 0. 前置条件与命令约定

照着做之前先确认四件事：

1. **工作目录**：以下所有命令都在项目根目录执行：

   ```powershell
   cd <仓库根目录>
   ```

2. **Python 环境**：使用项目的 `sam3` conda 环境，并确认 OpenCV / NumPy 可用：

   ```powershell
   conda run -n sam3 python -c "import cv2, numpy; print(cv2.__version__)"
   ```

3. **插件开关（先启用）**：`quality` 和 `hello_demo` 都是教学示例插件，
   仓库 `core/plugins.json` 中**默认关闭**（`false`）。照本文操作前，先打开
   「系统配置 → 插件管理」启用「图像质检」，或按
   [2.3](#23-在-corepluginsjson-中启用插件) 把 `quality` 改为 `true`，然后重启软件。
   没启用时启动日志只会出现 `[PluginManager] 插件 quality 已禁用，跳过`，导航页也不会出现。

4. **测试依赖**：本文第 10.2 节给出的测试配置同时引用了 `hello_demo` 插件
   （来自 [01-hello-world.md](01-hello-world.md)）。跑完整测试需要两个教程插件都启用；
   只做 `quality` 时，请使用 10.2 末尾的「只验证 quality」版本，否则
   `HelloInterface` 断言会失败（测试会明确报错，不会静默跳过）。

本案例会新增/修改这些文件：

```text
plugins/quality/...                  # 插件本体（本文逐文件给出）
core/plugins.json                    # 把 "quality" 改为 true（教程插件默认 false）
flow_configs/scenario_plugin_tutorial.json     # 自动化测试配置（本文 10.2 给出完整内容）
```

## 1. 场景与指标

**需求**：数据集清洗时，快速找出模糊、过曝/欠曝、分辨率不足的图片。

| 指标 | 算法 | 异常标记 |
|------|------|----------|
| 清晰度 | 灰度图 Laplacian 方差 | 低于 `blur_threshold` → `blur` |
| 曝光 | 灰度均值 | 低于 `brightness_min` → `dark`；高于 `brightness_max` → `bright` |
| 分辨率 | 宽高 | 低于 `min_width` / `min_height` → `low_resolution` |

评分：

```text
score = 100 × (0.55 × 清晰度比 + 0.25 × 曝光比 + 0.20 × 分辨率比)
verdict：score < 60 → fail；60-80 → warn；≥ 80 → pass
```

> 局限：纯色、低对比度图片的 Laplacian 方差天然偏低，可能被判为“模糊”。
> 这是统计方法的固有局限，案例在 PLUGIN.md 与 `quality.metrics` 知识段里都写明：
> Agent 不得据此建议删除图片。

## 2. 文件清单

```text
plugins/quality/
├── plugin.json                 # 元信息
├── plugin.py                   # 注册入口 + 事件订阅
├── PLUGIN.md                   # 插件级提示词（加载与注入机制见第 8 节）
├── config.json                 # 配置页 schema + 默认值
├── __init__.py
├── services/
│   ├── __init__.py
│   └── quality_service.py      # 纯数据：指标计算、报告、事件发布
└── interfaces/
    ├── __init__.py
    └── quality_interface.py    # 界面 + QThread + _ui 包装（本文示例写法）
```

> 本文示例用 QWidget 写界面，方便逐行讲解。项目里的图像质检插件已改成 QML 页
> （`plugins/quality/interfaces/quality_qml_page.py` + `quality_actions.py`），
> 控件名来自 `core/common/widgets/compat.py`；界面层怎么写不影响 service 与 action 的约定。

三个 `__init__.py` 内容可以完全相同，也可以留空：

```python
# SPDX-License-Identifier: MIT
```

### 2.1 创建目录

```powershell
cd <仓库根目录>
New-Item -ItemType Directory -Force plugins\quality\services
New-Item -ItemType Directory -Force plugins\quality\interfaces
```

然后按上面的树创建三个 `__init__.py`、`plugin.json`、`plugin.py`、
`PLUGIN.md`、`config.json`。后文的每个代码块都标明了目标文件路径。

### 2.2 plugin.json 完整内容

`plugins/quality/plugin.json`：

```json
{
    "id": "quality",
    "name": "图像质检",
    "version": "1.0.0",
    "description": "纯 CPU 的图像质量检查：模糊、曝光、分辨率",
    "icon": "SEARCH",
    "order": 4,
    "dependencies": ["dashboard"],
    "entry": "plugin.py:QualityPlugin"
}
```

| 字段 | 必填 | 含义 | 本案例取值 |
|------|------|------|------------|
| `id` | 是 | 插件唯一标识；建议与目录名、`plugin_id()` 一致 | `quality` |
| `name` | 是 | 插件列表/配置页显示名，也是加载日志里的名字 | `图像质检` |
| `version` | 是 | 插件版本，便于排查加载的是哪一版 | `1.0.0` |
| `description` | 否 | 插件说明，显示在插件列表 | 纯 CPU 图像质量检查 |
| `icon` | 否 | 插件列表用的图标名（`core/common/icons.py` 的 `AppIcon`）；导航栏图标以 `register_interface` 的参数为准 | `SEARCH` |
| `order` | 否 | **插件列表**排序，越小越靠前；导航栏顺序由 `register_interface(order=...)` 决定 | `4` |
| `dependencies` | 否 | 依赖插件 id；`dashboard` 提供项目服务 | `["dashboard"]` |
| `entry` | 是 | `文件名:类名`，PluginManager 动态导入 | `plugin.py:QualityPlugin` |

`plugin.json` 与 `plugin.py` 里的静态方法必须一致：

```python
@staticmethod
def plugin_id(): return "quality"

@staticmethod
def plugin_name(): return "图像质检"

@staticmethod
def plugin_icon(): return "SEARCH"

@staticmethod
def dependencies(): return ["dashboard"]
```

不一致时，导航页和日志可能显示其中一个来源的值，排查会很困难。

### 2.3 在 core/plugins.json 中启用插件

仓库的 `core/plugins.json` 里 `quality` 和 `hello_demo` 默认都是 `false`（教学示例不进入
正式用户的功能列表）。照本文做时，把 `quality` 改成 `true`；要跑 10.2 的完整测试，
再把 `hello_demo` 也改成 `true`。改完后文件应类似：

```json
{
  "dashboard": true,
  "annotation": true,
  "version": true,
  "quality": true,
  "hello_demo": true,
  "flow": false,
  "generation": false,
  "inference": false,
  "kachi": false,
  "testing": false,
  "training": false,
  "unsupervised": false
}
```

- `true`：加载；
- `false`：跳过，不注册 action、不显示导航页、不生成配置页；
- 新目录未写入时 PluginManager 会发现并默认 `true`；
- 只改自己需要的键，**不要用上面这份覆盖本地文件**：`annotation` 等正式插件要保持原值。

> 最后一条意味着：如果你用只含 5 个键的 JSON 覆盖了整个文件，
> 其余插件目录会被自动当成 `true` 加载，可能引入无关报错。
> 所以要么保留完整文件只加一行，要么把不需要的插件显式写 `false`。

改完 `plugins.json` 必须重启软件才生效。

## 3. 分层与数据流

```text
用户点击「扫描项目」
        │
        ▼
QualityInterface.scan_project_ui        scope="ui"
        │  只收集项目名/参数，起 QThread
        ▼
QualityScanWorker.run                  子线程
        │
        ▼
QualityService.scan_project             scope="agent"（纯数据）
        │  读 config.json → 遍历 images/ → 计算 → 聚合报告
        │  event_bus.publish_state("quality.scan_completed", report)
        ▼
EventBus / StateRouter                 回到主线程
        │
        ▼
QualityPlugin.on_scan_completed
        │
        ▼
QualityInterface.on_scan_completed     刷新统计卡片和列表
```

Agent 直接调用 `quality.scan_project` 时，走的是同一条 service 路径，同样会发布事件，
所以界面也会自动刷新——这就是“事件驱动刷新”的价值：**UI 不关心调用方是谁**。

## 4. config.json：配置页 schema

`plugins/quality/config.json` 顶层是字段数组。设置页（QML，`core/view/config_qml_page.py`）
启动时读取它，自动生成「系统配置 → 插件配置 → 图像质检」页面：

```json
[
    {
        "key": "blur_threshold",
        "title": "模糊阈值（Laplacian 方差）",
        "type": "float",
        "min": 1.0,
        "max": 1000.0,
        "default": 80.0,
        "value": 80.0,
        "description": "灰度图 Laplacian 方差低于该值判定为模糊；阈值越高越严格。"
    },
    {
        "key": "brightness_min",
        "title": "亮度下限",
        "type": "float",
        "min": 0.0,
        "max": 255.0,
        "default": 35.0,
        "value": 35.0,
        "description": "灰度均值低于该值判定为欠曝。"
    },
    {
        "key": "brightness_max",
        "title": "亮度上限",
        "type": "float",
        "min": 0.0,
        "max": 255.0,
        "default": 225.0,
        "value": 225.0,
        "description": "灰度均值高于该值判定为过曝。"
    },
    {
        "key": "min_width",
        "title": "最小宽度",
        "type": "int",
        "min": 1,
        "max": 10000,
        "default": 320,
        "value": 320,
        "description": "图片宽度低于该值判定为分辨率不足。"
    },
    {
        "key": "min_height",
        "title": "最小高度",
        "type": "int",
        "min": 1,
        "max": 10000,
        "default": 240,
        "value": 240,
        "description": "图片高度低于该值判定为分辨率不足。"
    },
    {
        "key": "max_images",
        "title": "单次最多扫描张数",
        "type": "int",
        "min": 1,
        "max": 100000,
        "default": 500,
        "value": 500,
        "description": "limit=0 时按该上限截断，避免大项目一次扫描过久。"
    }
]
```

### 4.1 每个字段的含义

| 字段 | 必填 | 含义 | 缺省行为 |
|------|------|------|----------|
| `key` | 是 | 配置键名，`PluginConfig.get(key)` 用它取值 | 无 `key` 的项会被配置页跳过 |
| `title` | 否 | 配置页显示的名称 | 缺失时回退为 `key` |
| `type` | 否 | 控件类型：`bool` / `combo` / `int` / `float` / `string` | 缺失或未知值按 `string` 处理 |
| `options` | combo 必填 | 下拉选项字符串数组 | 缺失时下拉为空 |
| `min` / `max` | int/float 建议填 | 数值范围 | 缺失时使用控件默认范围 |
| `default` | 建议填 | 出厂默认值；`value` 缺失时用它 | 缺失时为 `None` |
| `value` | 建议填 | 当前值；配置页保存时写回这里 | 缺失时 `get()` 返回 `default` |
| `description` | 否 | 配置项说明，显示在标题下方 | 缺失时回退为 `title` |

`type` 与控件、保存值的对应关系：

| `type` | 控件 | `PluginConfig.get()` 返回 |
|--------|------|----------------------------|
| `bool` | 「打开 / 关闭」下拉框 | `True` / `False` |
| `combo` | 下拉框 | 选中项的字符串 |
| `int` | 整数 SpinBox | `int` |
| `float` | 整数 SpinBox（内部按 ×100 缩放） | 数值 |
| `string` | 单行输入框 | 字符串 |

### 4.2 新增一个配置项的完整步骤

以增加“并发线程数”为例：

1. 在 `config.json` 数组末尾追加一项（注意逗号）：

   ```json
   {
       "key": "max_workers",
       "title": "扫描并发线程数",
       "type": "int",
       "min": 1,
       "max": 16,
       "default": 4,
       "value": 4,
       "description": "扫描项目时同时处理的图片数，越大越快但更占 CPU。"
   }
   ```

2. 在 service 里读取（`get_thresholds` 已经 `load()` 过，可直接 `get`）：

   ```python
   workers = max(1, int(self._config.get("max_workers", 4)))
   ```

3. 重启软件，配置页才会出现新字段（配置页在启动时按 schema 构建）。
   保存后的值不需要重启即可被 service 读到，因为 `get_thresholds()` 每次都会 `load()`。

### 4.3 `value` 与 `default` 的区别

- `default` 是出厂值，用于“从未保存过”时兜底；
- `value` 是当前生效值，配置页每次修改都会覆写它；
- `PluginConfig.get()` 读的是 `value`，`value` 不存在时用 `default`；
- 想恢复默认：把 `value` 改回与 `default` 相同，或删掉 `value` 字段。

### 4.4 float 字段的编辑

设置页（QML）对 `float` 字段用浮点输入框，`min`/`max` 直接就是小数边界：

- `int` 字段（`min_width` / `min_height` / `max_images`）与 `float` 字段（模糊阈值、亮度上下限）
  都按原值显示与保存，`80.0` 就显示为 `80.0`；
- 修改即写回 `plugins/quality/config.json` 的 `value`，需要批量调整时也可以直接编辑文件。

无论用哪种方式，service 读取都不受影响：`get_thresholds()` 每次都重新 `load()`。

Service 侧用 `PluginConfig` 读取，并且**每次扫描都重新 `load()`**，
所以配置页保存后无需重启插件：

```python
self._config.load()
blur = float(self._config.get("blur_threshold", 80.0))
```

> 插件设置统一由 `config.json` 的 schema 生成「图像质检 配置」一页。
> 自定义配置卡片（`register_config_card`）只用于 schema 表达不了的界面，
> 本插件**没有注册**它：同一批设置注册两套界面会出现两个页面，且手写页
> 往往只覆盖少数几项。只有 schema 表达不了的界面（例如远程服务器列表）才用
> `PluginContext.register_config_card`。

## 5. Service 层完整代码

`plugins/quality/services/quality_service.py`：

> 代码里的 `imread_unicode`（`core/common/image_utils.py`）是项目自带的读图函数，
> 用于兼容中文/空格路径，不需要自己实现；`PluginConfig`、`action` 同样来自 core。

```python
# SPDX-License-Identifier: MIT
"""QualityService — 图像质检纯数据服务。

职责边界：
- 只做图像读取、指标计算、报告聚合与事件发布；
- 不导入任何 Qt 组件，可以被 Agent 直接调用；
- 阈值来自插件目录下的 config.json（由系统配置页写入）。
"""

import os
from typing import Callable, Dict, List, Optional

import cv2

from core.common.action_registry import action
from core.common.image_utils import imread_unicode
from core.common.plugin_config import PluginConfig
from core.common.settings import settings
from core.service.project_service import ProjectService

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".bmp", ".webp")

DEFAULT_THRESHOLDS = {
    "blur_threshold": 80.0,
    "brightness_min": 35.0,
    "brightness_max": 225.0,
    "min_width": 320,
    "min_height": 240,
    "max_images": 500,
}


class QualityService:
    def __init__(self, project_service=None, plugin_dir=None, event_bus=None):
        self.service = project_service or ProjectService()
        self.plugin_dir = plugin_dir or os.path.dirname(
            os.path.dirname(os.path.abspath(__file__)))
        self._config = PluginConfig(self.plugin_dir)
        self._event_bus = event_bus
        self._last_report: Optional[Dict] = None

    # ------------------------------------------------------------------
    # 基础设施
    # ------------------------------------------------------------------

    @property
    def base_dir(self):
        return self.service.base_dir

    def set_event_bus(self, bus):
        """由 plugin.py 注入事件总线，用于发布 quality.scan_completed。"""
        self._event_bus = bus

    def current_project_name(self) -> str:
        if self.service.current_project:
            return self.service.current_project.get("name", "") or ""
        return settings.get("current_project_name", "") or ""

    def get_thresholds(self) -> Dict:
        """每次重新读取 config.json，保证系统配置页修改后立即生效。"""
        self._config.load()

        def _num(key, default):
            try:
                return float(self._config.get(key, default))
            except (TypeError, ValueError):
                return float(default)

        blur = _num("blur_threshold", DEFAULT_THRESHOLDS["blur_threshold"])
        if blur <= 0:
            blur = DEFAULT_THRESHOLDS["blur_threshold"]

        bmin = max(0.0, min(255.0, _num("brightness_min", DEFAULT_THRESHOLDS["brightness_min"])))
        bmax = max(0.0, min(255.0, _num("brightness_max", DEFAULT_THRESHOLDS["brightness_max"])))
        if bmin >= bmax:
            bmin = DEFAULT_THRESHOLDS["brightness_min"]
            bmax = DEFAULT_THRESHOLDS["brightness_max"]

        return {
            "blur_threshold": blur,
            "brightness_min": bmin,
            "brightness_max": bmax,
            "min_width": max(1, int(_num("min_width", DEFAULT_THRESHOLDS["min_width"]))),
            "min_height": max(1, int(_num("min_height", DEFAULT_THRESHOLDS["min_height"]))),
            "max_images": max(1, int(_num("max_images", DEFAULT_THRESHOLDS["max_images"]))),
        }

    def _publish_report(self, report: Dict):
        if self._event_bus is not None:
            # 统一状态事件：type 使用 {plugin_id}.{event}，由 StateRouter 分发
            self._event_bus.publish_state("quality.scan_completed", report)

    def _resolve_image_path(self, image_path: str) -> str:
        path = os.path.expanduser((image_path or "").strip().strip('"'))
        if not path:
            return ""
        if not os.path.isabs(path):
            project = self.current_project_name()
            if project:
                path = os.path.join(self.base_dir, project, "images", path)
        return os.path.abspath(path)

    # ------------------------------------------------------------------
    # 指标计算
    # ------------------------------------------------------------------

    def _analyze_image(self, path: str, thresholds: Dict) -> Dict:
        name = os.path.basename(path)
        image = imread_unicode(path, cv2.IMREAD_COLOR)
        if image is None:
            return {
                "name": name,
                "path": path,
                "width": 0,
                "height": 0,
                "laplacian_var": 0.0,
                "brightness": 0.0,
                "score": 0.0,
                "verdict": "fail",
                "issues": ["unreadable"],
                "message": "图片无法读取",
            }

        height, width = image.shape[:2]
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        lap_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        brightness = float(gray.mean())

        blur_ratio = min(1.0, lap_var / thresholds["blur_threshold"])
        if brightness < thresholds["brightness_min"]:
            exposure_ratio = max(
                0.0, 1.0 - (thresholds["brightness_min"] - brightness) / max(thresholds["brightness_min"], 1.0))
        elif brightness > thresholds["brightness_max"]:
            exposure_ratio = max(
                0.0, 1.0 - (brightness - thresholds["brightness_max"]) / max(255.0 - thresholds["brightness_max"], 1.0))
        else:
            exposure_ratio = 1.0
        resolution_ratio = min(
            1.0, min(width / thresholds["min_width"], height / thresholds["min_height"]))

        score = round(
            100.0 * (0.55 * blur_ratio + 0.25 * exposure_ratio + 0.20 * resolution_ratio), 1)

        issues: List[str] = []
        if lap_var < thresholds["blur_threshold"]:
            issues.append("blur")
        if brightness < thresholds["brightness_min"]:
            issues.append("dark")
        elif brightness > thresholds["brightness_max"]:
            issues.append("bright")
        if resolution_ratio < 1.0:
            issues.append("low_resolution")

        if score < 60:
            verdict = "fail"
        elif score < 80:
            verdict = "warn"
        else:
            verdict = "pass"

        return {
            "name": name,
            "path": path,
            "width": width,
            "height": height,
            "laplacian_var": round(lap_var, 2),
            "brightness": round(brightness, 2),
            "score": score,
            "verdict": verdict,
            "issues": issues,
        }

    # ------------------------------------------------------------------
    # Agent actions
    # ------------------------------------------------------------------

    @action(
        "quality.check_image",
        description=(
            "检查单张图片的质量（模糊/曝光/分辨率），纯 CPU，不修改文件。\n"
            "- image_path：图片绝对路径；相对路径按当前项目 images/ 解析\n"
            "- 返回 status、score(0-100)、verdict(pass/warn/fail)、issues 与各项指标"
        ),
        category="图像质检",
        params={
            "image_path": {
                "type": "str",
                "required": True,
                "description": "图片路径；相对路径按当前项目 images/ 解析",
            }
        },
        scope="agent",
        read_only=True,
        background=True,
    )
    def check_image(self, image_path=""):
        path = self._resolve_image_path(image_path)
        if not path:
            return {"status": "error", "message": "缺少 image_path"}
        if not os.path.isfile(path):
            return {"status": "error", "message": f"图片不存在: {path}"}

        thresholds = self.get_thresholds()
        result = self._analyze_image(path, thresholds)
        return {"status": "success", "thresholds": thresholds, **result}

    @action(
        "quality.scan_project",
        description=(
            "扫描项目的 images/ 目录并生成图像质检报告（纯 CPU，不修改图片）。\n"
            "- project_name：项目名；留空使用当前项目\n"
            "- only：结果过滤，all=全部 / fail=仅不合格 / warn=仅警告 / pass=仅合格\n"
            "- limit：最多扫描张数，0 表示使用配置上限 max_images\n"
            "- 返回 summary 统计与 items 明细；扫描完成后会发布 quality.scan_completed 事件"
        ),
        category="图像质检",
        params={
            "project_name": {"type": "str", "description": "项目名；留空使用当前项目"},
            "only": {
                "type": "str",
                "enum": ["all", "fail", "warn", "pass"],
                "description": "结果过滤；默认 all",
            },
            "limit": {"type": "int", "description": "最多扫描张数，0=使用配置上限"},
        },
        scope="agent",
        read_only=True,
        background=True,
    )
    def scan_project(self, project_name="", only="all", limit=0,
                     progress_callback: Optional[Callable[[int], None]] = None):
        # ---- 参数校验 ----
        name = (project_name or self.current_project_name() or "").strip()
        if not name:
            return {"status": "error", "message": "缺少 project_name，且当前没有已加载项目"}
        if only not in ("all", "fail", "warn", "pass"):
            return {"status": "error", "message": f"不支持的 only 值: {only}"}
        try:
            limit = int(limit)
        except (TypeError, ValueError):
            return {"status": "error", "message": "limit 必须是整数"}
        if limit < 0:
            return {"status": "error", "message": "limit 不能为负数"}

        project_path = os.path.join(self.base_dir, name)
        images_dir = os.path.join(project_path, "images")
        if not os.path.isdir(images_dir):
            return {"status": "error", "message": f"项目或 images 目录不存在: {project_path}"}

        thresholds = self.get_thresholds()
        cap = limit or thresholds["max_images"]
        file_names = sorted(
            f for f in os.listdir(images_dir) if f.lower().endswith(IMAGE_EXTS))
        total = len(file_names)
        selected = file_names[:cap]

        items = []
        for index, file_name in enumerate(selected):
            items.append(self._analyze_image(os.path.join(images_dir, file_name), thresholds))
            if progress_callback:
                progress_callback(int((index + 1) * 100 / max(1, len(selected))))

        summary = {
            "total": total,
            "scanned": len(items),
            "truncated": total > len(items),
            "pass": sum(1 for item in items if item["verdict"] == "pass"),
            "warn": sum(1 for item in items if item["verdict"] == "warn"),
            "fail": sum(1 for item in items if item["verdict"] == "fail"),
            "blur": sum(1 for item in items if "blur" in item["issues"]),
            "exposure": sum(
                1 for item in items if "dark" in item["issues"] or "bright" in item["issues"]),
            "low_resolution": sum(
                1 for item in items if "low_resolution" in item["issues"]),
            "avg_score": round(sum(item["score"] for item in items) / len(items), 1)
            if items else 0.0,
        }

        visible_items = items if only == "all" else [
            item for item in items if item["verdict"] == only]

        report = {
            "status": "success",
            "project_name": name,
            "thresholds": thresholds,
            "summary": summary,
            "items": visible_items,
        }
        self._last_report = report
        self._publish_report(report)
        return report

    @action(
        "quality.get_last_report",
        read_only=True,
        description=(
            "获取本插件最近一次扫描生成的质检报告。\n"
            "- project_name：可选；传入时必须与最近报告的项目一致\n"
            "- 尚无报告时返回 status=error"
        ),
        category="图像质检",
        params={"project_name": {"type": "str", "description": "可选，校验报告所属项目"}},
        scope="agent",
    )
    def get_last_report(self, project_name=""):
        if not self._last_report:
            return {"status": "error",
                    "message": "尚无扫描报告，请先调用 quality.scan_project"}
        if project_name and project_name != self._last_report.get("project_name"):
            return {
                "status": "error",
                "message": f"最近报告属于项目 {self._last_report.get('project_name')}，不是 {project_name}",
            }
        return self._last_report
```

### 5.1 scope 分层的检查清单

| 检查项 | 本案例 |
|--------|--------|
| service 是否 import Qt？ | 没有；只 import cv2 / core 数据层 |
| `scope="agent"` 是否只在 service？ | 是，3 个 action |
| interface 是否有 `scope="agent"`？ | 没有，只有 `scope="ui"` |
| UI 包装是否 `_ui` 后缀？ | `scan_project_ui` / `check_image_ui` |
| service 是否弹窗？ | 没有；错误通过 `{status:"error"}` 返回 |
| 路径 action 是否双模式？ | `check_image_ui` 传参直接用，不传弹文件对话框 |

### 5.2 参数校验的三个层次

1. **schema 层**：`params` 里的 `type` / `enum` / `required` 会进入 Agent 工具 schema，
   模型按此生成参数。
2. **service 层**：不能假设调用方一定守规矩。`scan_project` 对空项目、非法 `only`、
   负数 `limit` 都显式返回 `status="error"`。
3. **配置层**：`get_thresholds()` 对越界配置做兜底（亮度上限/下限反转、负数尺寸）。

### 5.3 事件发布位置

事件在 service 里发布，而不是在 interface：

```python
self._last_report = report
self._publish_report(report)
```

原因：Agent 调用 service 时没有经过界面，如果事件由界面发，Agent 触发的扫描就不会刷新 UI。
发布的是**结果数据**，不是“请刷新”指令，订阅方自己决定怎么展示。

## 6. Interface 层完整代码

`plugins/quality/interfaces/quality_interface.py`（示例写法；项目内已改为 QML 页）：

```python
# SPDX-License-Identifier: MIT
"""QualityInterface — 图像质检界面与 UI 包装 action。

分层约定：
- 真正的计算在 QualityService（scope="agent"）；
- 本文件只负责收集界面参数、后台线程调度、刷新列表和 InfoBar；
- 数据变化通过 quality.scan_completed 事件驱动刷新。
"""

from PySide6.QtCore import QObject, QThread, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)
from core.common.widgets.compat import (
    CaptionLabel,
    ComboBox,
    FIF,
    InfoBar,
    ListWidget,
    PrimaryPushButton,
    ProgressBar,
    PushButton,
    StrongBodyLabel,
)

from core.common.action_registry import action
from core.common.custom_card import SolidCardWidget as CardWidget
from core.common.widgets.base import Interface

from ..services.quality_service import QualityService

VERDICT_TEXT = {"pass": "合格", "warn": "警告", "fail": "不合格"}
VERDICT_COLOR = {"pass": "#10b981", "warn": "#f59e0b", "fail": "#ef4444"}
ISSUE_TEXT = {
    "blur": "模糊",
    "dark": "欠曝",
    "bright": "过曝",
    "low_resolution": "分辨率不足",
    "unreadable": "无法读取",
}


class QualityScanWorker(QObject):
    """在子线程里执行扫描，避免阻塞主线程。"""

    progress = Signal(int)
    finished = Signal(dict)
    error = Signal(str)

    def __init__(self, service, project_name, only="all", limit=0):
        super().__init__()
        self.service = service
        self.project_name = project_name
        self.only = only
        self.limit = limit

    @Slot()
    def run(self):
        try:
            report = self.service.scan_project(
                self.project_name,
                self.only,
                self.limit,
                progress_callback=self.progress.emit,
            )
            self.finished.emit(report)
        except Exception as exc:  # 防御：worker 内异常不能让线程悬空
            self.error.emit(str(exc))


class QualityItemWidget(QWidget):
    """扫描结果列表项。"""

    def __init__(self, item, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(12)

        icon = CaptionLabel("IMG")
        icon.setFixedWidth(34)
        layout.addWidget(icon)

        text_layout = QVBoxLayout()
        text_layout.setSpacing(2)
        text_layout.addWidget(StrongBodyLabel(item.get("name", "")))

        metrics = (
            f"{item.get('width', 0)}×{item.get('height', 0)}  |  "
            f"清晰度 {item.get('laplacian_var', 0)}  |  "
            f"亮度 {item.get('brightness', 0)}"
        )
        text_layout.addWidget(CaptionLabel(metrics))
        layout.addLayout(text_layout, 1)

        issues = item.get("issues") or []
        issue_text = "、".join(ISSUE_TEXT.get(i, i) for i in issues) or "无问题"
        issue_label = CaptionLabel(issue_text)
        issue_label.setStyleSheet("color: #8a8a8a;")
        layout.addWidget(issue_label)

        verdict = item.get("verdict", "warn")
        verdict_label = StrongBodyLabel(f"{item.get('score', 0)}  {VERDICT_TEXT.get(verdict, verdict)}")
        verdict_label.setStyleSheet(f"color: {VERDICT_COLOR.get(verdict, '#8a8a8a')};")
        verdict_label.setFixedWidth(90)
        verdict_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(verdict_label)


class QualityInterface(Interface):
    def __init__(self, project_service=None, parent=None):
        super().__init__("QualityInterface", parent)
        self.quality_service = QualityService(project_service)
        self._thread = None
        self._worker = None
        self._busy = False
        self._ui_scan = False
        self._last_report = None
        self._init_ui()

    # ------------------------------------------------------------------
    # UI 构建
    # ------------------------------------------------------------------

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(30, 15, 30, 30)
        layout.setSpacing(14)

        header = QHBoxLayout()
        header.addWidget(StrongBodyLabel("图像质检"))
        header.addStretch()

        header.addWidget(CaptionLabel("项目:"))
        self.project_combo = ComboBox()
        self.project_combo.setMinimumWidth(200)
        self.project_combo.currentIndexChanged.connect(self._on_project_combo_changed)
        header.addWidget(self.project_combo)

        self.scan_btn = PrimaryPushButton(FIF.SEARCH, "扫描项目")
        self.scan_btn.clicked.connect(lambda: self.scan_project_ui())
        header.addWidget(self.scan_btn)

        self.check_btn = PushButton(FIF.PHOTO, "检查单张图片")
        self.check_btn.clicked.connect(lambda: self.check_image_ui())
        header.addWidget(self.check_btn)
        layout.addLayout(header)

        # 统计卡片
        self.stats_card = CardWidget()
        self.stats_card.setFixedHeight(80)
        stats_layout = QHBoxLayout(self.stats_card)
        stats_layout.setContentsMargins(20, 10, 20, 10)
        stats_layout.setSpacing(30)
        self.stat_total = self._add_stat(stats_layout, "已扫描", "0")
        self.stat_pass = self._add_stat(stats_layout, "合格", "0")
        self.stat_warn = self._add_stat(stats_layout, "警告", "0")
        self.stat_fail = self._add_stat(stats_layout, "不合格", "0")
        stats_layout.addStretch()
        self.threshold_label = CaptionLabel("")
        stats_layout.addWidget(self.threshold_label)
        layout.addWidget(self.stats_card)

        self.progress = ProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        self.progress.hide()
        layout.addWidget(self.progress)

        self.result_list = ListWidget()
        self.result_list.setObjectName("QualityResultList")
        layout.addWidget(self.result_list, 1)

        self.status_label = CaptionLabel("尚未扫描。点击“扫描项目”开始质检。")
        layout.addWidget(self.status_label)

    def _add_stat(self, layout, title, value):
        box = QVBoxLayout()
        box.setSpacing(2)
        value_label = StrongBodyLabel(value)
        box.addWidget(value_label, 0, Qt.AlignmentFlag.AlignCenter)
        box.addWidget(CaptionLabel(title), 0, Qt.AlignmentFlag.AlignCenter)
        layout.addLayout(box)
        return value_label

    # ------------------------------------------------------------------
    # 项目与展示
    # ------------------------------------------------------------------

    @action(
        "quality.refresh_projects",
        description="刷新图像质检界面的项目下拉列表。",
        category="图像质检",
        scope="ui",
    )
    def refresh_project_list(self):
        projects = self.quality_service.service.get_all_projects()
        current = self.quality_service.current_project_name()
        self.project_combo.blockSignals(True)
        self.project_combo.clear()
        for project in projects:
            self.project_combo.addItem(project.get("name", ""))
        index = self.project_combo.findText(current)
        if index >= 0:
            self.project_combo.setCurrentIndex(index)
        else:
            self.project_combo.setCurrentIndex(-1)
        self.project_combo.blockSignals(False)
        self._update_threshold_text()

    def set_project(self, project_info):
        """由 plugin.py 在 project.project_selected 时调用。"""
        if not project_info:
            return
        name = project_info.get("name", "")
        if not name:
            return
        index = self.project_combo.findText(name)
        if index < 0:
            self.project_combo.addItem(name)
            index = self.project_combo.findText(name)
        self.project_combo.blockSignals(True)
        self.project_combo.setCurrentIndex(index)
        self.project_combo.blockSignals(False)
        self._clear_results()
        self._update_threshold_text()

    def _on_project_combo_changed(self, _index):
        self._clear_results()
        self._update_threshold_text()

    def _update_threshold_text(self):
        thresholds = self.quality_service.get_thresholds()
        self.threshold_label.setText(
            f"模糊阈值 {thresholds['blur_threshold']:.0f}  |  "
            f"亮度 {thresholds['brightness_min']:.0f}-{thresholds['brightness_max']:.0f}  |  "
            f"最小 {thresholds['min_width']}×{thresholds['min_height']}"
        )

    def _clear_results(self):
        self.result_list.clear()
        self.stat_total.setText("0")
        self.stat_pass.setText("0")
        self.stat_warn.setText("0")
        self.stat_fail.setText("0")
        self.status_label.setText("尚未扫描。点击“扫描项目”开始质检。")

    def _set_busy(self, busy):
        self._busy = busy
        self.scan_btn.setEnabled(not busy)
        self.check_btn.setEnabled(not busy)
        self.progress.setVisible(busy)
        if busy:
            self.progress.setValue(0)

    @Slot(dict)
    def on_scan_completed(self, report):
        """由 plugin.py 订阅 quality.scan_completed 后调用（事件驱动刷新）。"""
        self._last_report = report
        if report.get("status") != "success":
            self.status_label.setText(report.get("message", "扫描失败"))
            return

        summary = report.get("summary", {})
        self.stat_total.setText(str(summary.get("scanned", 0)))
        self.stat_pass.setText(str(summary.get("pass", 0)))
        self.stat_warn.setText(str(summary.get("warn", 0)))
        self.stat_fail.setText(str(summary.get("fail", 0)))

        self.result_list.clear()
        for item in report.get("items", []):
            list_item = QListWidgetItem(self.result_list)
            widget = QualityItemWidget(item)
            list_item.setSizeHint(widget.sizeHint())
            self.result_list.addItem(list_item)
            self.result_list.setItemWidget(list_item, widget)

        truncated = "（已达单次扫描上限）" if summary.get("truncated") else ""
        self.status_label.setText(
            f"扫描 {summary.get('scanned', 0)}/{summary.get('total', 0)} 张{truncated}，"
            f"平均分 {summary.get('avg_score', 0)}"
        )
        self._update_threshold_text()

    # ------------------------------------------------------------------
    # UI 包装 actions
    # ------------------------------------------------------------------

    @action(
        "quality.scan_project_ui",
        description=(
            "UI 包装：在后台线程扫描项目图片并刷新质检列表。\n"
            "- project_name：项目名；留空读取界面下拉框\n"
            "- only：all/fail/warn/pass\n"
            "- limit：最多扫描张数，0=配置上限"
        ),
        category="图像质检",
        params={
            "project_name": {"type": "str"},
            "only": {
                "type": "str",
                "enum": ["all", "fail", "warn", "pass"],
            },
            "limit": {"type": "int"},
        },
        scope="ui",
    )
    def scan_project_ui(self, project_name="", only="all", limit=0):
        if self._busy:
            return {"status": "error", "message": "扫描进行中，请稍候"}
        name = (project_name or self.project_combo.currentText()).strip()
        if not name:
            InfoBar.warning("无法扫描", "请先在项目大厅选择项目", parent=self)
            return {"status": "error", "message": "缺少 project_name"}

        self._ui_scan = True
        self._set_busy(True)
        self.status_label.setText("正在扫描...")

        self._thread = QThread()
        self._worker = QualityScanWorker(
            self.quality_service, name, only=only, limit=limit)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.progress.connect(self.progress.setValue)
        self._worker.finished.connect(self._on_scan_finished)
        self._worker.error.connect(self._on_scan_error)
        self._worker.finished.connect(self._thread.quit)
        self._worker.error.connect(self._thread.quit)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.finished.connect(self._thread.deleteLater)
        self._thread.finished.connect(self._on_thread_finished)
        self._thread.start()
        return {"status": "started", "project_name": name}

    @Slot(dict)
    def _on_scan_finished(self, report):
        self._set_busy(False)
        if report.get("status") != "success":
            InfoBar.error("扫描失败", report.get("message", "未知错误"), parent=self)
            return
        if self._ui_scan:
            summary = report.get("summary", {})
            InfoBar.success(
                "扫描完成",
                f"合格 {summary.get('pass', 0)} / 警告 {summary.get('warn', 0)} / "
                f"不合格 {summary.get('fail', 0)}",
                parent=self,
            )
        self._ui_scan = False

    @Slot(str)
    def _on_scan_error(self, message):
        self._set_busy(False)
        self._ui_scan = False
        InfoBar.error("扫描出错", message, parent=self)

    @Slot()
    def _on_thread_finished(self):
        self._thread = None
        self._worker = None

    @action(
        "quality.check_image_ui",
        description=(
            "UI 包装：检查单张图片质量。\n"
            "- image_path：图片路径；留空弹出文件选择对话框"
        ),
        category="图像质检",
        params={"image_path": {"type": "str"}},
        scope="ui",
    )
    def check_image_ui(self, image_path=""):
        if not image_path:
            image_path, _ = QFileDialog.getOpenFileName(
                self, "选择图片", "", "图片 (*.png *.jpg *.jpeg *.bmp *.webp)")
            if not image_path:
                return {"status": "error", "message": "已取消"}

        result = self.quality_service.check_image(image_path)
        if result.get("status") != "success":
            InfoBar.error("质检失败", result.get("message", "未知错误"), parent=self)
            return result

        issues = "、".join(
            ISSUE_TEXT.get(issue, issue) for issue in result.get("issues", [])) or "无问题"
        text = (
            f"{result.get('name')} 得分 {result.get('score')}"
            f"（{VERDICT_TEXT.get(result.get('verdict'), result.get('verdict'))}），{issues}"
        )
        if result.get("verdict") == "pass":
            InfoBar.success("质检通过", text, parent=self)
        else:
            InfoBar.warning("质检提醒", text, parent=self)
        return result

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_project_list()
        self._update_threshold_text()
```

### 6.1 为什么用 QThread + moveToThread

扫描 500 张图需要几秒，直接在按钮回调里跑会冻结界面。案例采用
`QObject + moveToThread`，而不是继承 `QThread`：

- `QualityScanWorker` 只包含业务调用，线程归属清晰；
- `progress/finished/error` 三个信号把结果送回主线程；
- `finished/error → thread.quit()`，`thread.finished → deleteLater()`，
  保证线程自然退出，避免 `QThread: Destroyed while thread is still running`。

### 6.2 事件驱动刷新的闭环

```python
# service（任意线程）
self._event_bus.publish_state("quality.scan_completed", report)

# plugin.py（主线程）
ctx.register_state_handlers({
    "quality.scan_completed": self.on_scan_completed,
})

# interface
def on_scan_completed(self, report):
    ...刷新统计卡片和列表...
```

关键点：

- `publish_state` 由 EventBus 切回主线程，**不要在 worker 里直接操作控件**。
- 事件名用 `{plugin_id}.{event}`，本项目实际使用 `quality.scan_completed`。
- 一份数据、一个事件，UI 和 Agent 两条调用路径共用。

### 6.3 `_ui` 包装的职责边界

`scan_project_ui` 只做四件事：

1. 从界面读取 `project_name`；
2. 启动后台线程；
3. 处理忙状态（禁用按钮、显示进度）；
4. 结果提示（InfoBar）。

它**不计算指标、不拼报告、不直接改 service 状态**。这样录制回放时，
一个 `quality.scan_project_ui` 步骤就能复现完整 UI 行为。

### 6.4 双路径约定

`check_image_ui(image_path="")`：

- 传了路径（录制回放/测试）→ 直接使用；
- 没传路径（人工点击）→ 弹 `QFileDialog`。

这是项目规则里“路径相关 action 需支持双路径模式”的具体实现。

## 7. plugin.py：注册与事件订阅

`plugins/quality/plugin.py`：

```python
# SPDX-License-Identifier: MIT
from core.plugin_manager import IPlugin, PluginContext


class QualityPlugin(IPlugin):
    @staticmethod
    def plugin_id(): return "quality"

    @staticmethod
    def plugin_name(): return "图像质检"

    @staticmethod
    def plugin_icon(): return "SEARCH"

    @staticmethod
    def dependencies(): return ["dashboard"]

    def on_load(self, ctx: PluginContext):
        from core.event_bus import StateType
        from .interfaces.quality_qml_page import QualityQmlPage

        self.interface = QualityQmlPage(ctx.project_service)
        # service 发布 quality.scan_completed 需要事件总线
        self.interface.quality_service.set_event_bus(ctx.event_bus)

        # 1. 先注册领域服务：scope="agent" 的 action 对 Agent 可见
        ctx.register_service(self.interface.quality_service, prefix="quality")

        # 2. 在 register_interface 之前注册同名域知识段，
        #    避免自动聚合生成英文标题（自动逻辑遇到已存在 section_id 会跳过）
        ctx.register_prompt_section(
            section_id="quality.quality",
            title="图像质检操作",
            description="图像质检 action 的使用方式",
            content=(
                "## 图像质检操作\n\n"
                "### quality.check_image\n"
                "检查单张图片的模糊、曝光、分辨率，返回 score/verdict/issues。\n\n"
                "### quality.scan_project\n"
                "扫描项目 images/ 目录并生成报告。only 可取 all/fail/warn/pass；"
                "limit=0 时按配置上限截断，返回 summary.truncated 表示是否截断。\n\n"
                "### quality.get_last_report\n"
                "读取最近一次扫描报告，用于在同一轮对话中继续分析。"
            ),
            category="guide",
            keywords=["质检", "模糊", "曝光", "分辨率", "清晰度"],
            scenes=["quality_check"],
            priority=7,
        )
        ctx.register_prompt_section(
            section_id="quality.metrics",
            title="图像质检指标与评分",
            description="Laplacian 方差、亮度、分辨率与评分公式",
            content=(
                "## 指标定义\n\n"
                "- laplacian_var：灰度图 Laplacian 方差，越大越清晰；"
                "低于 blur_threshold 记 blur。\n"
                "- brightness：灰度均值；低于 brightness_min 记 dark，"
                "高于 brightness_max 记 bright。\n"
                "- 分辨率：width/height 低于 min_width/min_height 记 low_resolution。\n\n"
                "## 评分\n\n"
                "score = 100 × (0.55×清晰度比 + 0.25×曝光比 + 0.20×分辨率比)。\n"
                "verdict：score<60 为 fail，60-80 为 warn，≥80 为 pass。\n\n"
                "## 注意\n\n"
                "纯色、低对比度图片的 Laplacian 方差天然偏低，可能被误判为模糊，"
                "需要结合业务确认，不要直接建议删除。"
            ),
            category="concept",
            keywords=["Laplacian", "方差", "评分", "阈值"],
            scenes=["quality_check"],
            priority=6,
        )

        # 3. 注册界面：自动注册 scope="ui" 的 action，并挂到导航栏
        ctx.register_interface(self.interface, "SEARCH", "图像质检", order=4)

        # 4. 插件设置由 config.json 的 schema 自动生成配置页，
        #    不再注册手写卡片，避免同一批阈值出现两个页面

        # 5. 统一状态事件订阅（事件驱动刷新）
        self._handlers = {
            StateType.PROJECT_SELECTED: self.on_project_changed,
            StateType.PROJECTS_CHANGED: self.on_projects_changed,
            "quality.scan_completed": self.on_scan_completed,
        }
        ctx.register_state_handlers(self._handlers)

    def on_unload(self, ctx: PluginContext):
        ctx.unregister_state_handlers(self._handlers)
        ctx.remove_interface(self.interface)
        self.interface = None

    def on_project_changed(self, project_info):
        if hasattr(self.interface, "set_project"):
            self.interface.set_project(project_info)

    def on_projects_changed(self, _data):
        if hasattr(self.interface, "refresh_project_list"):
            self.interface.refresh_project_list()

    def on_scan_completed(self, report):
        """service 发布 quality.scan_completed 后，驱动界面刷新。"""
        if hasattr(self.interface, "on_scan_completed"):
            self.interface.on_scan_completed(report)
```

### 7.1 注册顺序

```text
register_service        → 先占住 quality.* 的 agent action
register_prompt_section → 再注册质量指标知识段
register_interface      → 自动注册 ui action + 导航页 + 自动提示词段
（配置页由 config.json 生成） → 无需注册卡片
register_state_handlers → 订阅项目/扫描事件
```

顺序的两个原因：

1. `register_service` 在前，确保 service 的 agent action 优先；
2. `register_prompt_section` 在 `register_interface` 前，自动聚合逻辑遇到已存在的
   `quality.quality` section_id 会跳过，从而保留中文标题和手写内容。

### 7.2 生命周期清理

`on_unload` 必须清理：

- `unregister_state_handlers`：否则重载插件后旧回调仍指向已销毁控件；
- `remove_interface`：移除导航页；
- 置空引用，便于 GC。

## 8. PLUGIN.md 与提示词知识段

先看本案例的提示词文件。它会在插件加载时自动注册为知识段（`AGENTS.md` 优先、
`PLUGIN.md` 回退，代码证据见 8.1）；此外 `plugin.py` 还用
`register_prompt_section` 手写了两段更细的知识段。

`plugins/quality/PLUGIN.md`：

````markdown
# quality — 图像质检插件

## 角色与定位

你是 Quality 插件，负责对项目图片做纯 CPU 质量体检：模糊、曝光、分辨率。
所有判断都基于 OpenCV 统计指标，不依赖大模型或 GPU。

## 能力范围

- **单图检查**：`quality.check_image` 检查一张图片的指标、得分与问题列表
- **项目扫描**：`quality.scan_project` 批量扫描项目 `images/` 目录并生成报告
- **报告查询**：`quality.get_last_report` 读取最近一次扫描报告

## 行为规则

1. **先扫描再过滤**：用户要“只看不合格/警告”时，调用
   `quality.scan_project(only="fail")`，不要逐张调用 `check_image`。
2. **只读**：本插件不修改、不删除、不移动任何图片；需要处置时提示用户自行操作。
3. **项目来源**：未传 `project_name` 时使用当前项目；没有当前项目时必须先让用户
   在项目大厅选择或加载项目，不要猜测项目名。
4. **扫描上限**：`limit=0` 时使用配置的 `max_images` 截断；返回
   `summary.truncated=true` 时，回复中要告知用户只扫描了前 N 张。
5. **不要武断判定废图**：纯色、低对比度图片的 Laplacian 方差天然偏低，可能被
   判为模糊；应结合业务确认，禁止直接建议删除图片。
6. **阈值来自配置**：`blur_threshold`、`brightness_min/max`、`min_width/min_height`
   由系统配置页写入 `plugins/quality/config.json`；Agent 不要自行编造阈值。

## 核心概念与数据格式

### 指标

| 字段 | 含义 | 异常标记 |
|------|------|----------|
| `laplacian_var` | 灰度图 Laplacian 方差，越大越清晰 | 低于阈值 → `blur` |
| `brightness` | 灰度均值（0-255） | 低于下限 → `dark`；高于上限 → `bright` |
| `width` / `height` | 图片尺寸 | 低于最小尺寸 → `low_resolution` |

### 评分

```
score = 100 × (0.55 × 清晰度比 + 0.25 × 曝光比 + 0.20 × 分辨率比)
verdict: score < 60 → fail；60 ≤ score < 80 → warn；score ≥ 80 → pass
```

### 返回示例

```json
{
  "status": "success",
  "project_name": "demo",
  "thresholds": {"blur_threshold": 80.0, "brightness_min": 35.0,
                 "brightness_max": 225.0, "min_width": 320,
                 "min_height": 240, "max_images": 500},
  "summary": {"total": 120, "scanned": 120, "truncated": false,
              "pass": 98, "warn": 15, "fail": 7,
              "blur": 9, "exposure": 6, "low_resolution": 2, "avg_score": 83.4},
  "items": [
    {"name": "img_0001.jpg", "path": "...", "width": 1280, "height": 720,
     "laplacian_var": 156.3, "brightness": 128.6, "score": 92.1,
     "verdict": "pass", "issues": []}
  ]
}
```
````

### 8.1 运行时到底读哪个文件（代码证据）

先给结论：**插件加载时会读取插件目录的提示词文件——`AGENTS.md` 优先，
没有则读 `PLUGIN.md`**，读到的内容注册为 `section_id=<plugin_id>` 的知识段。
这不是推断，可以直接在代码里核对：

| 行为 | 代码位置 | 实际读取的文件 |
|------|----------|----------------|
| 读取 core 基础提示词 | `core/agent/system_prompt.py:29-37` | 固定 `core/PLUGIN.md` |
| 插件加载后注册提示词知识段 | `core/plugin_manager.py:545-571` | `AGENTS.md` 优先，回退 `PLUGIN.md` |
| 按 `@action` 描述自动聚合知识段 | `core/plugin_manager.py:138-232` | 不读文件，读 action 元数据 |
| 构建系统提示词 | `core/agent/system_prompt.py:40-59` | 拼接 `PromptManager.get_active_formatted()` |

关键代码（`core/plugin_manager.py:545-551`）：

```python
# 加载插件提示词知识段：优先 AGENTS.md，其次 PLUGIN.md（插件约定载体）
prompt_file = ""
for fname in ("AGENTS.md", "PLUGIN.md"):
    cand = os.path.join(folder_path, fname)
    if os.path.exists(cand):
        prompt_file = cand
        break
```

文件名写死在代码里，没有配置项；**兼容的文件名是 `AGENTS.md` 和 `PLUGIN.md`
两个，按此顺序取第一个存在的**。注册时 `priority=4`、`category="guide"`、
关键词为 `["knowledge", <plugin_id>, <显示名>]`——显示名通常是中文
（如“手动标注”），使中文对话能命中 `auto_inject`。

> 历史背景：修复前这里只检查 `AGENTS.md`，导致仓库中 5 个插件的 `PLUGIN.md`
> 全部处于“写了但不加载”的死状态（插件目录里只有 `PLUGIN.md`，没有
> `AGENTS.md`）。修复即上面这段回退逻辑。如果你的环境里插件提示词完全
> 不生效，先核对 `core/plugin_manager.py` 是否包含这段代码。

当前仓库插件目录的实际分布（修复后全部会加载）：

| 插件 | `PLUGIN.md` | `AGENTS.md` | 运行时读到的 |
|------|-------------|-------------|--------------|
| annotation | 有 | 无 | `PLUGIN.md` |
| dashboard | 有 | 无 | `PLUGIN.md` |
| hello_demo | 有 | 无 | `PLUGIN.md` |
| quality | 有 | 无 | `PLUGIN.md` |
| version | 有 | 无 | `PLUGIN.md` |

运行时实测的 section 列表（给 `PromptManager.register_section` 包一层打印、
跑一次 10.2 的 `--test` 得到，可自行复现）：

```text
dashboard.dashboard  dashboard   ← action 描述聚合（len=436）
dashboard            项目大厅     ← PLUGIN.md（len=370, kw=[knowledge, dashboard, 项目大厅]）
annotation.manual / annotate / resource / batch / interact / edit
                     …           ← action 描述聚合（6 段）
annotation           手动标注     ← PLUGIN.md（len=2646, kw=[knowledge, annotation, 手动标注]）
hello.hello          hello       ← action 描述聚合
hello_demo           Hello 示例   ← PLUGIN.md（len=198）
quality.quality / quality.metrics ← plugin.py 手写 register_prompt_section
quality              图像质检     ← PLUGIN.md（len=1841, kw=[knowledge, quality, 图像质检]）
version.version / version.resource ← action 描述聚合
version              版本管理     ← PLUGIN.md（len=408）
```

四条通道各有来源：`PLUGIN.md` 自动注册段、`@action` 描述自动聚合段、
`register_prompt_section` 手写段、`core/PLUGIN.md` 全局基础提示词。

#### 加载 ≠ 注入

`PLUGIN.md` 被注册只是“进了知识库”，每轮对话还要过 `auto_inject` 的门槛
（`core/agent/prompt_manager.py:330-398`）：

- 评分 = 场景匹配（+2）+ 每个命中关键词（+1），再乘 category 权重和
  `priority`；**score 必须 > 0 才可能被注入**；
- 由 `core/agent/visionmind_agent.py` 每轮用户输入调用，最多注入 3 段；
- 注入后受 token 预算约束，超限时按 LRU 淘汰。

所以判断“提示词是否生效”分两步：先看上面的 section 列表里有没有它
（加载），再看对话日志里的 `[VisionMindAgent] 自动注入知识段: [...]`
（注入）。用户输入需要命中关键词——`PLUGIN.md` 段的关键词含插件显示名
（中文），因此“帮我标注一下”这类对话能命中 annotation 段；如果提示词
希望在特定场景必被注入，应改用 `register_prompt_section` 显式声明
`keywords` / `scenes` / `priority`（见 8.2，本案例的 `quality.quality`
就是这么做的）。

#### 两种文件同时存在时

- 只读第一个存在的：`AGENTS.md` 优先，`PLUGIN.md` 回退；**不合并**；
- 注册参数完全相同：`section_id=<plugin_id>`、`priority=4`、`category="guide"`；
- 在 `on_load` **之后**注册（`plugin_manager.py:542` → `545`）：
  若插件在 `on_load` 里已注册了同 ID 的段，按 `PromptManager.register_section`
  的“重复 ID 静默忽略”规则（`prompt_manager.py:90-95`），文件段会被忽略——
  手写注册优先于文件自动注册；
- 所有段彼此独立、不合并，注入按上面的评分机制逐轮选择。

#### 四种载体的分工

| 载体 | 何时生效 | 适合写什么 |
|------|----------|------------|
| `PLUGIN.md` | 插件加载时自动注册（无 `AGENTS.md` 时）；按关键词/场景注入 | 角色设定、行为红线、整体工作流 |
| `AGENTS.md` | 与 `PLUGIN.md` 同机制，但优先级更高（存在则取代） | 同上，适合用 `AGENTS.md` 约定的环境 |
| `register_prompt_section` | 代码显式注册；关键词/场景/优先级可控 | 指标公式、参数细节、返回格式、示例 |
| `@action` 的 `description` | 注册界面时自动聚合；按关键词/场景注入 | 单个工具的使用说明和前置条件 |

不要给同一个 `section_id` 注册两次：`PromptManager.register_section`
遇到已存在的 ID 会静默忽略，后写的内容不会覆盖先写的。

### 8.2 `register_prompt_section` 的参数

```python
ctx.register_prompt_section(
    section_id="quality.metrics",   # 建议 <plugin_id>.<domain>，全局唯一
    title="图像质检指标与评分",
    content="Markdown 正文",
    description="一句话说明，用于检索预览",
    category="concept",             # concept/guide/example/reference/rule
    keywords=["Laplacian", "评分"],  # 参与关键词匹配
    scenes=["quality_check"],        # 适用场景标签
    priority=6,                      # 数值越大越优先保留
)
```

| 参数 | 必填 | 含义 | 缺省值 |
|------|------|------|--------|
| `section_id` | 是 | 知识段唯一 ID；`plugin_id` 自动取第一个点之前的部分 | 无 |
| `title` | 是 | 知识段标题 | 无 |
| `content` | 是 | Markdown 正文，注入到系统提示 | 无 |
| `description` | 否 | 检索预览用的简短说明 | `""` |
| `category` | 否 | `concept` / `guide` / `example` / `reference` / `rule` | `"guide"` |
| `keywords` | 否 | 关键词列表，供按关键词检索 | `[]` |
| `scenes` | 否 | 场景标签，如 `quality_check`、`batch` | `[]` |
| `priority` | 否 | 注入优先级，越大越不易被淘汰 | `0` |

两个容易踩的点：

- **同 `section_id` 重复注册会被静默忽略**：`PromptManager.register_section`
  遇到已存在的 ID 直接返回，所以 `quality.quality` 必须写在
  `register_interface` 之前，否则自动聚合会先占位。
- **自动聚合只收 `scope="agent"` 的 action**：`_ui` 包装不会进入知识段，
  写了也不会被 Agent 当成工具。

## 9. 配置卡片

下面是一份自定义配置卡片示例（示例写法；项目内已随 QWidget 设置页一起删除）：

```python
# SPDX-License-Identifier: MIT
"""配置卡片示例（当前未注册）。

说明：插件的配置页面统一由设置页（QML）读取 plugins/quality/config.json
的 schema 自动生成（设置 → 插件管理 → 图像质检 配置）；register_config_card
只用于 schema 表达不了的自定义界面（例如远程服务器列表）。本卡片保留为
「怎么写自定义配置页」的示例，不再注册，否则同一批阈值会出现两个页面。
"""

import os

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QGridLayout, QVBoxLayout
from core.common.widgets.compat import (
    CaptionLabel,
    DoubleSpinBox,
    FIF,
    PushButton,
    SpinBox,
    StrongBodyLabel,
)

from core.common.custom_card import SimpleSolidCardWidget as SimpleCardWidget
from core.common.plugin_config import PluginConfig

PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class QualitySettingsCard(SimpleCardWidget):
    settings_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.config = PluginConfig(PLUGIN_DIR)
        self._init_ui()
        self.load_settings()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        layout.addWidget(StrongBodyLabel("图像质检设置"))

        grid = QGridLayout()
        grid.setSpacing(8)

        grid.addWidget(CaptionLabel("模糊阈值"), 0, 0)
        self.blur_spin = DoubleSpinBox()
        self.blur_spin.setRange(1.0, 1000.0)
        self.blur_spin.setSingleStep(5.0)
        grid.addWidget(self.blur_spin, 0, 1)

        grid.addWidget(CaptionLabel("亮度下限"), 1, 0)
        self.bright_min_spin = DoubleSpinBox()
        self.bright_min_spin.setRange(0.0, 255.0)
        grid.addWidget(self.bright_min_spin, 1, 1)

        grid.addWidget(CaptionLabel("亮度上限"), 2, 0)
        self.bright_max_spin = DoubleSpinBox()
        self.bright_max_spin.setRange(0.0, 255.0)
        grid.addWidget(self.bright_max_spin, 2, 1)

        grid.addWidget(CaptionLabel("最小宽度"), 3, 0)
        self.min_width_spin = SpinBox()
        self.min_width_spin.setRange(1, 10000)
        grid.addWidget(self.min_width_spin, 3, 1)

        grid.addWidget(CaptionLabel("最小高度"), 4, 0)
        self.min_height_spin = SpinBox()
        self.min_height_spin.setRange(1, 10000)
        grid.addWidget(self.min_height_spin, 4, 1)

        grid.addWidget(CaptionLabel("单次最多扫描"), 5, 0)
        self.max_images_spin = SpinBox()
        self.max_images_spin.setRange(1, 100000)
        grid.addWidget(self.max_images_spin, 5, 1)

        layout.addLayout(grid)

        self.save_btn = PushButton(FIF.SAVE, "保存")
        self.save_btn.clicked.connect(lambda: self.save_settings())
        layout.addWidget(self.save_btn)

    def load_settings(self):
        self.blur_spin.setValue(float(self.config.get("blur_threshold", 80.0)))
        self.bright_min_spin.setValue(float(self.config.get("brightness_min", 35.0)))
        self.bright_max_spin.setValue(float(self.config.get("brightness_max", 225.0)))
        self.min_width_spin.setValue(int(self.config.get("min_width", 320)))
        self.min_height_spin.setValue(int(self.config.get("min_height", 240)))
        self.max_images_spin.setValue(int(self.config.get("max_images", 500)))

    def save_settings(self):
        if self.bright_min_spin.value() >= self.bright_max_spin.value():
            self.bright_max_spin.setValue(self.bright_min_spin.value() + 1.0)

        self.config.set("blur_threshold", self.blur_spin.value())
        self.config.set("brightness_min", self.bright_min_spin.value())
        self.config.set("brightness_max", self.bright_max_spin.value())
        self.config.set("min_width", self.min_width_spin.value())
        self.config.set("min_height", self.min_height_spin.value())
        self.config.set("max_images", self.max_images_spin.value())
        self.config.save()
        self.settings_changed.emit()
```

### 9.1 配置写入后的生效路径

```text
配置页 / 卡片保存 → plugins/quality/config.json
        ↓
QualityService.get_thresholds() 每次 scan 前 load()
        ↓
下一次扫描立即使用新阈值，无需重启
```

### 9.2 为什么还要 `config.json`

「设置 → 插件管理 → 图像质检 配置」页面由 `config.json` 的字段数组自动生成；
`register_config_card` 只用于 schema 表达不了的自定义界面，本插件没有注册卡片。
因此：

- 至少要提供一种 schema：`config.json`（本案例）、`config_schema.json`
  或 `config.py` 里的 `CONFIG_SCHEMA`；三者都没有时配置页不会出现该插件；
- 自定义配置卡片只用于 schema 表达不了的界面（例如远程服务器列表），本插件没有注册，不产生页面。

## 10. 运行与验证

### 10.1 启动软件

```powershell
conda run -n sam3 python core/main.py
```

启动日志应包含：

```text
[ActionRegistry] 注册 3 个 action 来自 QualityService: ['quality.check_image', 'quality.scan_project', 'quality.get_last_report']
[ActionRegistry] 注册 3 个 action 来自 QualityInterface: ['quality.refresh_projects', 'quality.scan_project_ui', 'quality.check_image_ui']
[PluginManager] 插件 quality (图像质检) 加载成功
```

以上是**启用后**的日志。若还没把 `quality` 改成 `true`，这里只会看到
`[PluginManager] 插件 quality 已禁用，跳过`，设置页里也不会出现「图像质检」的配置条目。

### 10.2 自动化测试

测试流程放在 `flow_configs/` 下（文件名以 `scenario_` 开头）。
本案例的文件是 `flow_configs/scenario_plugin_tutorial.json`，完整内容：

> **运行前必读**：两个教程插件（`quality`、`hello_demo`）在 `core/plugins.json` 中默认
> `false`。本测试依赖它们已加载，请先都改为 `true` 并重启软件；否则第一个断言会直接
> 提示“教程插件加载检查：quality 与 hello_demo 需已启用”并让测试失败
> （`fail_on_error: true` + 非 0 退出码），不会静默跳过。

```json
{
    "test_scenarios": [
        {
            "name": "01-插件教程示例",
            "description": "验证 hello_demo 与 quality 插件加载、action 注册与参数校验（运行前需先启用两个教程插件）",
            "enabled": true,
            "steps": [
                { "action": "wait", "duration": 2500, "description": "等待插件加载" },
                { "action": "assert", "check": "lambda e: e.main_window.find_interface('QualityInterface') is not None and e.main_window.find_interface('HelloInterface') is not None", "message": "教程插件加载检查：quality 与 hello_demo 需已启用（core/plugins.json 改 true 后重启）" },
                { "action": "assert", "check": "lambda e: e.main_window.find_interface('QualityInterface') is not None", "message": "图像质检界面应已加载（quality 需在 core/plugins.json 中启用）" },
                { "action": "assert", "check": "lambda e: e.main_window.find_interface('HelloInterface') is not None", "message": "Hello 示例界面应已加载（hello_demo 需在 core/plugins.json 中启用）" },
                { "action": "assert", "check": "lambda e: e.main_window.find_interface('QualityInterface').quality_service.get_thresholds()['blur_threshold'] > 0", "message": "质检阈值应从 config.json 正常读取" },
                { "action": "hello.say", "name": "Tutorial", "description": "调用最小示例插件的 agent action" },
                { "action": "hello.say_ui", "name": "Tutorial", "description": "调用最小示例插件的 UI 包装 action" },
                { "action": "assert", "check": "lambda e: e.main_window.find_interface('QualityInterface').quality_service.scan_project('__not_exist__')['status'] == 'error'", "message": "不存在的项目应返回 error" },
                { "action": "assert", "check": "lambda e: e.main_window.find_interface('QualityInterface').quality_service.check_image('__not_exist__.png')['status'] == 'error'", "message": "不存在的图片应返回 error" },
                { "action": "assert", "check": "lambda e: e.main_window.find_interface('QualityInterface').quality_service.get_last_report()['status'] == 'error'", "message": "尚无报告时应返回 error" }
            ],
            "on_complete": { "action": "print_result", "message": "插件教程示例验证完成" }
        }
    ],
    "settings": {
        "auto_close_on_complete": true,
        "fail_on_error": true,
        "default_wait_after_action": 100
    }
}
```

文件结构：

| 层级 | 字段 | 含义 |
|------|------|------|
| 顶层 | `test_scenarios` | 场景数组，每个元素是一个独立测试场景 |
| 顶层 | `settings` | 全局执行设置 |
| 场景 | `name` / `description` | 场景名与说明 |
| 场景 | `enabled` | `false` 时跳过该场景 |
| 场景 | `steps` | 顺序执行的步骤数组 |
| 场景 | `on_complete` | 场景结束后执行的动作，可选 |
| 步骤 | `action` | 要执行的 action 名 |
| 步骤 | `description` | 控制台输出的步骤说明 |
| 步骤 | `wait_after` | 本步执行后等待毫秒数，缺省用 `default_wait_after_action` |
| 步骤 | 其他键 | 直接作为该 action 的参数传入 |

`settings` 支持：

| 键 | 默认值 | 作用 |
|----|--------|------|
| `auto_close_on_complete` | `false` | 全部完成后自动关闭软件 |
| `fail_on_error` | `false` | 某步失败后是否立即终止当前场景 |
| `default_wait_after_action` | `200` | 步骤默认等待毫秒数 |
| `auto_accept_delay` | `800` | 回放时自动确认对话框的延迟毫秒数 |

步骤里可以直接写短名，测试引擎会自动补全前缀：

| 短名 | 实际 action |
|------|-------------|
| `wait` | `control.wait` |
| `assert` | `assert.generic` |
| `print_result` | `control.print_result` |
| `switch_to` | `nav.switch_to` |
| `say` | `hello.say`（自动取 `hello.say` 去掉一级前缀） |

> 短名别名是“去掉第一段前缀”动态生成的。不同插件有同名 action 时，
> 先注册的会占用短名；测试配置里建议直接用完整名，只有
> `wait` / `assert` / `print_result` 这类内置动作适合用短名。

断言写法：

```json
{ "action": "assert",
  "check": "lambda e: e.main_window.find_interface('QualityInterface') is not None",
  "message": "图像质检界面应已加载" }
```

- `check` 必须是 `"lambda e: <表达式>"` 形式的字符串，表达式为假即失败；
- `e` 是 `TestEngine` 实例，`e.main_window` 是主窗口；
- `find_interface('<objectName>')` 按界面 `objectName` 找插件页，
  quality 是 `QualityInterface`，hello_demo 是 `HelloInterface`；
- 断言环境只放行安全内置函数（`len/str/int/float/bool/list/dict/set/tuple/abs/min/max/sum/range/enumerate/zip/isinstance/hasattr/getattr/normpath`），
  **不能用 `__import__`**，所以不要在断言里 `import` 模块；
- 复杂逻辑应写成 service 的可测试方法，再在断言里调用，而不是堆长表达式。

运行：

```powershell
conda run -n sam3 python -u core/main.py --test scenario_plugin_tutorial.json
```

> `--test` 只接受**文件名**或**绝对路径**。传 `flow_configs/scenario_plugin_tutorial.json`
> 会被拼成 `flow_configs/flow_configs/scenario_plugin_tutorial.json` 而报“配置文件不存在”。

实测输出（10 步全部通过；前提是两个教程插件都已启用）：

```text
[TestRunner] 已加载测试配置: ...\flow_configs/scenario_plugin_tutorial.json
...
    [Assert OK] 图像质检界面应已加载
    [Assert OK] Hello 示例界面应已加载
    [Assert OK] 质检阈值应从 config.json 正常读取
...
步骤总数: 10
步骤失败: 0
步骤成功率: 100.0%
[TestRunner] 测试完成: 1/1
```

如果两个教程插件仍是默认的 `false`，输出会是：

```text
    [Assert FAIL] 教程插件加载检查：quality 与 hello_demo 需已启用（core/plugins.json 改 true 后重启）
...
步骤失败: 1
[TestEngine] 自动关闭程序...
```

退出码非 0，CI 或脚本能感知失败。

#### 只验证 quality 的版本

上面的配置引用了 `hello_demo`，没做 [01-hello-world.md](01-hello-world.md) 时会失败。
前提仍是 `quality` 已改为 `true` 并重启。只装了 `quality` 时，
用下面这份替换 `flow_configs/scenario_plugin_tutorial.json`：

```json
{
    "test_scenarios": [
        {
            "name": "01-quality-only",
            "description": "只验证 quality 插件加载、配置读取与错误返回",
            "enabled": true,
            "steps": [
                { "action": "wait", "duration": 2500, "description": "等待插件加载" },
                { "action": "assert", "check": "lambda e: e.main_window.find_interface('QualityInterface') is not None", "message": "图像质检界面应已加载（quality 需在 core/plugins.json 中启用）" },
                { "action": "assert", "check": "lambda e: e.main_window.find_interface('QualityInterface').quality_service.get_thresholds()['blur_threshold'] > 0", "message": "质检阈值应正常读取" },
                { "action": "assert", "check": "lambda e: e.main_window.find_interface('QualityInterface').quality_service.scan_project('__not_exist__')['status'] == 'error'", "message": "不存在的项目应返回 error" },
                { "action": "assert", "check": "lambda e: e.main_window.find_interface('QualityInterface').quality_service.check_image('__not_exist__.png')['status'] == 'error'", "message": "不存在的图片应返回 error" },
                { "action": "assert", "check": "lambda e: e.main_window.find_interface('QualityInterface').quality_service.get_last_report()['status'] == 'error'", "message": "尚无报告时应返回 error" }
            ],
            "on_complete": { "action": "print_result", "message": "quality 插件验证完成" }
        }
    ],
    "settings": {
        "auto_close_on_complete": true,
        "fail_on_error": true,
        "default_wait_after_action": 100
    }
}
```

这份是 6 步，预期 `步骤总数: 6`、`步骤失败: 0`。若 `quality` 仍是 `false`，
第一个断言会提示「图像质检界面应已加载（quality 需在 core/plugins.json 中启用）」并失败。

### 10.3 手工验收

前提：至少有一个项目。项目目录结构是 `projects/<项目名>/images/`，
把几张图片放进去即可（`ProjectService` 发现 `images/` 会自动补 `project_info.json`）：

```powershell
New-Item -ItemType Directory -Force projects\demo\images
# 把 你的图片 换成实际目录；没有现成图片时，放任意几张 jpg/png 即可
Copy-Item 你的图片\*.jpg projects\demo\images\
```

然后：

1. 在项目大厅选择（或刷新出）`demo` 项目；
2. 打开「图像质检」，项目下拉框应自动选中当前项目；
3. 点击「扫描项目」，进度条走完后列表出现每张图的指标；
4. 点击「检查单张图片」，选择一张图，InfoBar 显示得分与问题；
5. 修改阈值：`int` 字段可直接在配置页改；`float` 字段（模糊阈值、亮度上下限）
   建议直接编辑 `plugins/quality/config.json` 的 `value`（原因见 4.4）；
6. 重新扫描，阈值摘要与判定结果应随之变化。

> 自动化回放切页时，`nav.switch_to` 的 `target` 用 objectName：
> `QualityInterface`（Hello 示例为 `HelloInterface`）。

### 10.4 合成图片验证结论

不启动界面也能验证 service。把下面内容保存为 `scripts/verify_quality.py`：

```python
# SPDX-License-Identifier: MIT
"""用 3 张合成图离线验证 QualityService，不启动 Qt。"""

import os
import shutil
import sys
import tempfile

import cv2
import numpy as np

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

from plugins.quality.services.quality_service import QualityService


class FakeBus:
    """只记录发布过哪些状态事件。"""

    def __init__(self):
        self.events = []

    def publish_state(self, type_, data=None, extra=None):
        self.events.append(type_)


class FakeProjectService:
    """QualityService 只用到 base_dir 和 current_project。"""

    def __init__(self, base_dir, name):
        self.base_dir = base_dir
        self.current_project = {"name": name}


def main():
    tmp = tempfile.mkdtemp()
    try:
        images_dir = os.path.join(tmp, "demo", "images")
        os.makedirs(images_dir)

        # 1) 棋盘格：清晰、亮度适中、尺寸达标 → pass
        checker = (np.indices((480, 640)).sum(axis=0) % 2 * 255).astype(np.uint8)
        cv2.imwrite(os.path.join(images_dir, "sharp.png"),
                    cv2.cvtColor(checker, cv2.COLOR_GRAY2BGR))

        # 2) 纯暗图：模糊 + 欠曝 → fail
        dark = np.full((480, 640, 3), 15, np.uint8)
        cv2.imwrite(os.path.join(images_dir, "dark_blur.png"),
                    cv2.GaussianBlur(dark, (31, 31), 0))

        # 3) 小尺寸纯白图：分辨率不足 + 过曝 → fail
        small = np.full((100, 120, 3), 240, np.uint8)
        cv2.imwrite(os.path.join(images_dir, "small.png"), small)

        bus = FakeBus()
        service = QualityService(
            FakeProjectService(tmp, "demo"),
            plugin_dir=os.path.join(PROJECT_ROOT, "plugins", "quality"),
            event_bus=bus,
        )

        report = service.scan_project("demo")
        print(report["summary"])
        for item in report["items"]:
            print(item["name"], item["verdict"], item["issues"], item["score"])
        print("events:", bus.events)

        assert report["status"] == "success"
        assert report["summary"]["scanned"] == 3
        assert any("blur" in item["issues"] for item in report["items"])
        assert any("low_resolution" in item["issues"] for item in report["items"])
        assert bus.events == ["quality.scan_completed"]
        assert service.get_last_report("demo")["summary"]["scanned"] == 3
        print("VERIFY_OK")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
```

运行：

```powershell
conda run -n sam3 python scripts/verify_quality.py
```

实测输出：

```text
{'total': 3, 'scanned': 3, 'truncated': False,
 'pass': 1, 'warn': 0, 'fail': 2,
 'blur': 2, 'exposure': 2, 'low_resolution': 1, 'avg_score': 50.2}
dark_blur.png fail ['blur', 'dark'] 30.7
sharp.png pass [] 100.0
small.png fail ['blur', 'bright', 'low_resolution'] 20.0
events: ['quality.scan_completed']
VERIFY_OK
```

这段脚本同时验证了四件事：指标计算、`scan_project` 聚合、
事件发布、`get_last_report` 缓存。加到 CI 或提交前自检都只需这一条命令。

## 11. 工具化：Agent 如何调用

### 11.1 进入工具表的条件

- action 的 `scope="agent"`（`DynamicToolManager` 会过滤掉 `scope="ui"`）；
- 已被注册到 `ActionRegistry`（本案例经 `ctx.register_service` 注册；
  项目规则要求 `scope="agent"` 只写在 service 层）；
- `params` 能转换为 JSON Schema。

`ActionRegistry.get_tool_schema()` 会生成 OpenAI Function Calling 格式，
`quality.scan_project` 的目标结构：

```json
{
  "type": "function",
  "function": {
    "name": "quality.scan_project",
    "description": "扫描项目的 images/ 目录并生成图像质检报告（纯 CPU，不修改图片）。...",
    "parameters": {
      "type": "object",
      "properties": {
        "project_name": {"type": "string", "description": "项目名；留空使用当前项目"},
        "only": {"type": "string", "enum": ["all", "fail", "warn", "pass"]},
        "limit": {"type": "integer", "description": "最多扫描张数，0=使用配置上限"}
      },
      "required": []
    }
  }
}
```

### 11.2 描述怎么写才好用

- 第一行写“做什么 + 是否修改数据”；
- 参数逐条列含义和默认值；
- 返回结构写清楚关键字段；
- 明确边界（如“大项目会被 max_images 截断”）。

Agent 选择工具主要看 `description` 和参数 schema，描述含糊会导致该调不调、乱调参数。

### 11.3 自测

```powershell
# 列出当前可被 Agent 调用的 action（无 GUI 时只能列出内置 action）
conda run -n sam3 python tests/tools/test_agent_action.py --list

# 真实对话自测（需已配置 AI Key）
conda run -n sam3 python tests/tools/test_agent_action.py --name quality.scan_project
conda run -n sam3 python tests/tools/test_agent_action.py --name quality.check_image --hint
```

`tests/tools/test_agent_action.py` 是项目自带脚本，无需自己创建。
它会把一个 `agent.test_action` 场景写入临时文件 `flow_configs/scenario_agent_action_auto.json`，
再交给 `core/main.py --test` 在真实软件窗口里跑一遍对话。

常用参数：

| 参数 | 作用 |
|------|------|
| `--list` / `-l` | 只列出 `scope="agent"` 的 action 后退出 |
| `--name` / `-n` | 指定要测的 action 完整名 |
| `--all` | 遍历全部 agent action（耗时长） |
| `--hint` | 在指令里**点名**工具名，只测“调用链路是否通”，不测“模型能否自己找到” |
| `--instruction` | 用自定义自然语言指令覆盖自动生成的指令 |
| `--plan` | 强制要求“按计划执行”检查（默认不强制） |
| `--out` | 报告输出目录，默认 `_test_outputs/action_test_<时间>` |

`--hint` 的区别：不加时指令只描述任务，考察模型能否从工具表里**检索**到目标工具；
加了以后指令里直接出现 action 名，考察的是**调用参数和链路**是否正确。

没有配置 AI Key 时脚本会打印 `Agent 初始化失败` 并跳过，这不是插件问题。

### 11.4 在本项目里写 Agent 测试场景

除了直接调用 action，还可以用 `agent.test_action` 验证“模型能否自己找到工具”：

```json
{
  "action": "agent.test_action",
  "name": "quality.scan_project",
  "instruction": "扫描当前项目并告诉我哪些图片不合格",
  "hint": false,
  "save_report": ""
}
```

参数与默认值：

| 参数 | 默认值 | 含义 |
|------|--------|------|
| `name` | 必填 | 目标 action 完整名；必须 `scope="agent"` |
| `instruction` | `""` | 自定义指令；留空时按 action 描述自动生成 |
| `hint` | `false` | `true` 时在指令中点名工具，只测调用链路 |
| `expect_tool` | `""` | 期望命中的工具名，留空取 `name` 去掉一级前缀 |
| `require_plan` | `false` | 是否强制检查“先计划再执行” |
| `self_stop` | `false` | `false` 时**必须命中** `expect_tool` 才算通过；`true` 时只要 Agent 自主完整执行到停止即可，适合多步任务 |
| `save_report` | `""` | 会话报告落盘路径，留空不落盘 |
| `max_wait` | `600000` | 等待 Agent 空闲的超时毫秒数 |
| `strategy` | `""` | 工具调度策略；留空保持当前策略 |

判定口径：

- `self_stop=false`（默认，单步精确测试）：目标工具被调用 + 无调用错误 +
  有最终回答，缺一不可；
- `self_stop=true`（多步任务）：允许模型调用多个工具，只要求完整执行到自停、
  无失控、有最终回答。

所以测“单个 action 是否可用”用默认值；测“一句复杂需求能否端到端完成”时
把 `self_stop` 设为 `true`，否则会因为没命中某一个工具而误判失败。

运行前需要已在系统配置里填好 AI API Key，否则 `agent.initialize` 失败直接 Skip。

## 12. 常见坑

| 现象 | 原因 | 修复 |
|------|------|------|
| 插件完全没加载，日志无记录 | `core/plugins.json` 里是 `false` 或没写 | 改为 `true` 并重启 |
| `ModuleNotFoundError: plugins.quality` | 缺 `plugins/quality/__init__.py` 或 `services/interfaces` 下的 `__init__.py` | 按 2.1 补齐三个空文件 |
| 插件加载报 `entry` 找不到 | `plugin.json` 的 `entry` 与类名/文件名不一致 | 必须是 `plugin.py:QualityPlugin` |
| 配置页没有「图像质检」 | `config.json` 不是顶层数组，或字段缺 `key/type` | 对照第 4 节 schema |
| 改配置不生效 | service 缓存了阈值 | 每次操作前 `self._config.load()` |
| 配置页里浮点阈值显示不对 | 配置页对 `float` 用整数 SpinBox（×100） | 直接改 `config.json` 的 `value`，或用 `QualitySettingsCard` |
| 扫描时界面卡死 | 在按钮回调里直接跑 service | QThread + moveToThread |
| 扫描完成界面不刷新 | 事件只在 UI 分支发布，或没订阅 | service 发布 + `register_state_handlers` |
| 报 `QThread: Destroyed while thread is still running` | 线程未 quit / 引用被提前释放 | `finished/error → quit`，`finished → deleteLater` |
| Agent 调用后界面不刷新 | service 没注入 event_bus | `set_event_bus(ctx.event_bus)` |
| 事件重复触发 | 同一 handler 注册多次 | 重载时先 `unregister_state_handlers` |
| 写了 `PLUGIN.md` 但 Agent 不遵守 | 已加载但当轮没被注入：`auto_inject` 要求关键词/场景命中（score>0） | 给关键词补上中文显示名，或改用 `register_prompt_section` 声明 `keywords`/`scenes` |
| 插件提示词完全不出现 | 环境里的 `core/plugin_manager.py` 只读 `AGENTS.md`（旧版） | 核对是否含 `("AGENTS.md", "PLUGIN.md")` 回退逻辑（8.1） |
| 手写知识段被自动生成的英文段顶掉 | `register_interface` 的自动聚合先注册了同名 ID | 把 `register_prompt_section` 放到 `register_interface` 之前 |
| `quality.scan_project` 不在工具表 | 写成了 `scope="ui"` 或 service 未注册 | service + `scope="agent"` |
| 中文路径读图失败 | 直接用 `cv2.imread` | 用 `imread_unicode` |
| `--test` 找不到配置 | 传了 `flow_configs\...` 相对路径 | 只传文件名或绝对路径 |
| 测试卡在 `HelloInterface` 断言 | 只装了 quality，但用了含 hello 的测试配置 | 换用 10.2 末尾的 quality-only 版本 |
| 测试里 `ImportError` / `NameError` | 断言 lambda 里 `import` 或用了未放行的内置函数 | 断言只调用 service 方法，复杂逻辑写进 service |

## 13. 扩展练习

1. **重复图检测**：对灰度图做 dHash，距离 ≤ 2 视为重复，新增
   `quality.find_duplicates`（仍然 scope="agent"，纯 CPU）。
2. **批量导出报告**：新增 `quality.export_report`（写 JSON 属于数据修改，
   不要标 `read_only`），interface 加 `export_report_ui`，用
   `QFileDialog.getSaveFileName` 实现双路径。
3. **只扫描异常图**：在界面加一个 `ComboBox` 选择 `all/fail/warn/pass`，
   把值传给 `scan_project_ui(only=...)`。
4. **扫描进度细化**：把 `progress` 信号从百分比改成
   `Signal(int, int)`（当前/总数），进度条文案显示“正在检查 12/500”。
5. **取消扫描**：worker 增加 `cancel()`，每张图检查前判断标志位；
   注意取消后仍要走 `quit()` 和清理。

## 14. 用 testing 插件沉淀回归用例

`plugins/testing` 是内置插件（`order=11`，默认启用），左侧导航「自动化测试」。它读写的
就是本文 10.2 节用的 `flow_configs/scenario_*.json`，所以手写配置和可视化编辑可以混用：

1. 打开「自动化测试」→ 点「录制」，在质检页点一次「扫描项目」，点「停止」，即得到
   `flow_configs/scenario_quality_record.json`；
2. 中间步骤列表里补一个 `assert`（例如判断结果表行数大于 0），右侧属性面板填期望值，
   保存成 `flow_configs/scenario_quality.json`；
3. 选中该文件点「回放」直接运行；也可以继续用
   `python core/main.py --test scenario_quality.json` 在 CI 里跑。

面板分工：左侧动作工具箱按 `ActionRegistry` 分类列出可用 action，中间是步骤列表，右侧是
选中步骤的属性。配方（recipe）可保存、导入导出，适合把一组常用步骤复用到多个测试文件。
录制/回放的报告在 `agent_sessions/`，日志在 `logs/`；需要临时项目目录时放
`external/tmp/`（例如 `external/tmp/flowtests/projects`），不要污染 `flow_configs/` 与项目目录。

完成后可以对照 [插件开发指南技能](../../.agents/skills/visionmind-plugin-guide/SKILL.md)
检查是否覆盖了项目约定。
