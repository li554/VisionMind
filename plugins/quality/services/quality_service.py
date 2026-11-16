# SPDX-License-Identifier: AGPL-3.0-or-later
"""QualityService — 图像质检纯数据服务。

职责边界：
- 只做图像读取、指标计算、报告聚合与事件发布；
- 不导入任何 Qt / qfluentwidgets 组件，可以被 Agent 直接调用；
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
