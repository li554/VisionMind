# SPDX-License-Identifier: MIT
"""MCP Core 推理编排：模型解析/加载 + 按角色校验 + 推理 + 写回，全程无 Qt 主窗口依赖。"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import numpy as np

from core.backend.core import ModelFactory, interactive_predict
from core.backend.defaults import resolve_example_params, resolve_interactive_params
from core.backend.unified_inference import unified_inference
from core.backend.utils import imread_unicode, process_mask_results
from core.common.config import Config
from core.common.task_registry import canonical_task_id, task_registry
from core.backend.models.registry import get_registry

from .core_data import CoreData
from .path_guard import is_within, reject_parent_reference


class McpError(Exception):
    def __init__(self, code: str, message: str, detail: Any = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, "detail": self.detail}


def _role_default_model(role: str) -> str:
    """角色默认模型型号（设置 → 内置默认 → 空）；与推理入口共用同一来源，不在此写死型号。"""
    from core.backend.defaults import role_default_model
    return role_default_model(role)

ROLE_TOOLS = {
    "annotate_interactive": "interactive",
    "annotate_text": "example",
    "annotate_example": "example",
    "annotate_plain": "plain",
    "refine_annotations": "refine",
}


def _bbox_from_points(points) -> List[int]:
    xs = [float(p[0]) for p in points]
    ys = [float(p[1]) for p in points]
    x1, y1, x2, y2 = min(xs), min(ys), max(xs), max(ys)
    return [int(round(x1)), int(round(y1)), int(round(max(1, x2 - x1))), int(round(max(1, y2 - y1)))]


def _rect_polygon(bbox) -> List[List[float]]:
    x, y, w, h = [float(v) for v in bbox]
    return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]


def _normalize_annotations(anns: Iterable[dict], default_label: str = "object") -> List[dict]:
    out = []
    for a in anns or []:
        polygons = a.get("polygons") or []
        bbox = a.get("bbox")
        if (not bbox) and polygons:
            bbox = _bbox_from_points(polygons[0])
        if not bbox:
            continue
        clean_polys = []
        for poly in polygons or []:
            try:
                clean_polys.append([[float(pt[0]), float(pt[1])] for pt in poly])
            except Exception:
                continue
        out.append({
            "label": str(a.get("label") or default_label),
            "bbox": [int(v) for v in bbox],
            "polygons": clean_polys,
            "conf": float(a.get("conf", 1.0)),
            "shape_type": a.get("shape_type") or ("polygon" if clean_polys else "rectangle"),
        })
    return out


class CoreInference:
    def __init__(self, data: CoreData):
        self.data = data
        self._svc = None

    # ------------------------------------------------------------------ 基础
    @property
    def svc(self):
        if self._svc is None:
            from plugins.annotation.services.auto_annotation_service import AutoAnnotationService
            from plugins.annotation.services.project_context import ProjectContext
            from core.service.project_service import ProjectService
            self._svc = AutoAnnotationService(context=ProjectContext())
            self._svc.project_service = ProjectService()
        return self._svc

    def _context(self, project: str) -> Dict[str, Any]:
        pdir = self.data.project_dir(project)
        info = self.data._project_info(pdir)
        ctx = self.svc.context
        ctx.current_project_name = project
        _task_id = canonical_task_id(info.get("task_type")) or task_registry.default_task_id()
        ctx.task_mode = info.get("task_mode") or _task_id
        ctx.task_type = _task_id
        ctx.current_project_rules = info.get("rules", {})
        ctx.categories = info.get("categories", {}) or {}
        ctx.current_category = info.get("current_category", "") or next(iter(ctx.categories.values()), "object")
        ctx.project_has_own_categories = bool(ctx.categories)
        return info

    @staticmethod
    def _weight_roots() -> List[Path]:
        roots = [Path(Config.WEIGHTS_DIR)]
        extra = os.environ.get("VISIONMIND_MCP_WEIGHT_ROOTS", "")
        roots.extend(Path(p) for p in extra.split(os.pathsep) if p.strip())
        return [r.resolve() for r in roots]

    def _check_weight_path(self, weight: str) -> None:
        reject_parent_reference(weight, "weight_path")
        wp = Path(weight)
        if not wp.is_absolute() or not any(is_within(root, wp) for root in self._weight_roots()):
            raise McpError("weight_outside_allowed_roots",
                           "weight_path 越界：仅允许受管权重目录内的文件",
                           {"allowed_roots": [str(r) for r in self._weight_roots()]})

    def _resolve_model(self, model: Any, expected_role: str) -> Dict[str, Any]:
        if isinstance(model, dict):
            name = str(model.get("model_type") or "").strip()
            weight = str(model.get("weight_path") or "").strip()
            role = str(model.get("role") or expected_role).strip()
            if not name:
                raise McpError("model_type_required", "weight_path 需要同时提供 model_type（如 sam3 / yolov8-seg）")
            if not weight:
                raise McpError("weight_path_required", "model 对象缺少 weight_path")
            self._check_weight_path(weight)
            if not os.path.isfile(weight):
                raise McpError("weight_not_found", f"权重文件不存在: {weight}")
            if role != expected_role:
                raise McpError("model_capability_mismatch",
                               f"该工具需要 role={expected_role}，收到 role={role}",
                               {"tool_role": expected_role, "model_role": role})
            if expected_role == "plain":
                raise McpError("model_load_failed",
                               "自训练 YOLO .pt 加载器已移除（运行时不再依赖 Ultralytics），请使用 ONNX 或官方 SAM 模型")
            else:
                from core.backend.model_instances import instance_store, resolve_type_for_category
                category = ModelFactory.category_for_model_name(name)
                type_id = resolve_type_for_category(category) if category else None
                ok, msg = instance_store.add(name, type_id or name, weight, roles=[role])
                if not ok:
                    raise McpError("model_load_failed", f"无法注册模型 {name}: {msg}")
            return {"name": name, "weight_path": weight, "role": role, "custom": True}

        name = str(model or "").strip() or _role_default_model(expected_role)
        if not name:
            raise McpError("model_required", f"该工具必须指定 model（role={expected_role} 无默认模型）")
        info = get_registry().get(name)
        if not info:
            raise McpError("model_not_found", f"未知模型: {name}；可用模型见 model_list",
                           {"model": name})
        role = info.get("role", "")
        if role != expected_role:
            raise McpError("model_capability_mismatch",
                           f"{name} 的角色是 {role}，不能用于 {expected_role} 工具",
                           {"model": name, "model_role": role, "tool_role": expected_role})
        return {"name": name, "weight_path": "", "role": role, "custom": False}

    def _images(self, project: str, images: Optional[list], selector: Optional[dict], max_images: int = 0) -> List[Path]:
        if images:
            return [self.data.image_path(project, str(x)) for x in images]
        sel = selector or {"mode": "all"}
        mode = str(sel.get("mode") or "all")
        keyword = str(sel.get("keyword") or "")
        annotated = sel.get("annotated")
        split = sel.get("split")
        rows = self.data.list_images(project, keyword=keyword,
                                     annotated=bool(annotated) if annotated is not None else None,
                                     split=split, limit=1_000_000, offset=0)["items"]
        paths = [Path(r["path"]) for r in rows]
        if mode == "paths":
            return [self.data.image_path(project, str(x)) for x in (sel.get("paths") or [])]
        if max_images:
            paths = paths[: int(max_images)]
        return paths

    def _save(self, project: str, image_path: Path, anns: List[dict], save: bool, mode: str) -> Dict[str, Any]:
        if not save:
            return {"saved": 0, "total": len(anns)}
        return self.data.write_annotations(project, image_path.name, anns, mode=mode)

    @staticmethod
    def _err(e: Exception) -> Dict[str, Any]:
        if isinstance(e, McpError):
            return e.to_dict()
        return {"code": "inference_error", "message": str(e), "detail": type(e).__name__}

    # ------------------------------------------------------------------ 文本标注
    def annotate_text(self, project: str, text: str, images: Optional[list] = None,
                      selector: Optional[dict] = None, model: Any = None, label: str = "",
                      conf: float = 0.3, max_objects: int = 0, save: bool = True,
                      write_mode: str = "replace", skip_existing: bool = False,
                      include_results: bool = False, max_images: int = 0,
                      fail_fast: bool = False, cancel_event=None) -> Dict[str, Any]:
        text = str(text or "").strip()
        if not text:
            raise McpError("missing_text", "text 不能为空")
        model_info = self._resolve_model(model, "example")
        info = self._context(project)
        paths = self._images(project, images, selector, max_images)
        results, errors, saved, skipped = [], [], 0, 0
        cancelled = False
        processed_count = 0
        for path in paths:
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            processed_count += 1
            try:
                if skip_existing:
                    existing = self.data.read_annotations(project, path.name)
                    if existing["annotations"]:
                        skipped += 1
                        continue
                img = imread_unicode(str(path))
                if img is None:
                    raise McpError("image_read_failed", f"图片读取失败: {path}")
                rules = {"conf_threshold": float(conf), "mode": "grid", "text": text,
                         "max_instances": int(max_objects or 10)}
                res = self.svc.predict_current(str(path), texts=text, model_type=model_info["name"],
                                               rules=rules, task_mode=info.get("task_mode", "det"),
                                               current_category=label or text)
                if res.get("status") != "success":
                    raise McpError("inference_failed", str(res.get("message") or "推理失败"))
                anns = _normalize_annotations(res.get("annotations") or [], label or text)
                wr = self._save(project, path, anns, save, write_mode)
                saved += int(wr.get("saved", 0))
                if include_results:
                    results.append({"image": path.name, "annotations": anns})
            except Exception as e:
                errors.append({"image": path.name, **self._err(e)})
                if fail_fast:
                    break
        return {"processed": processed_count, "saved": saved, "failed": len(errors),
                "skipped": skipped, "errors": errors, "model": model_info,
                "cancelled": cancelled, "results": results if include_results else []}

    # ------------------------------------------------------------------ 示例标注
    def annotate_example(self, project: str, examples: List[dict], images: Optional[list] = None,
                         selector: Optional[dict] = None, model: Any = None, label: str = "",
                         conf: float = 0.3, example_mode: str = "grid", save: bool = True,
                         write_mode: str = "replace", skip_existing: bool = False,
                         include_results: bool = False, max_images: int = 0,
                         fail_fast: bool = False, cancel_event=None) -> Dict[str, Any]:
        if not examples:
            raise McpError("missing_examples", "examples 不能为空（每项含 image + bbox）")
        model_info = self._resolve_model(model, "example")
        info = self._context(project)
        support_images, support_boxes, support_polys = [], [], []
        example_label = label
        for i, ex in enumerate(examples):
            if not isinstance(ex, dict):
                raise McpError("invalid_example", f"examples[{i}] 必须是对象")
            ex_path = self.data.image_path(project, str(ex.get("image") or ""))
            img = imread_unicode(str(ex_path))
            if img is None:
                raise McpError("example_image_read_failed", f"示例图片读取失败: {ex_path}")
            bbox = ex.get("bbox")
            if not bbox or len(bbox) != 4:
                raise McpError("invalid_example_bbox", f"examples[{i}].bbox 必须是 [x,y,w,h]")
            x, y, w, h = [float(v) for v in bbox]
            ih, iw = img.shape[:2]
            if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > iw + 2 or y + h > ih + 2:
                raise McpError("example_bbox_out_of_bounds",
                               f"examples[{i}].bbox 超出图片范围 {iw}x{ih}: {bbox}")
            support_images.append(img)
            support_boxes.append([bbox])
            support_polys.append([_rect_polygon(bbox)])
            if not example_label:
                example_label = str(ex.get("label") or "")
        example_label = example_label or "object"
        support_infos = {"boxes": support_boxes, "polygons": support_polys}
        params = resolve_example_params(model_info["name"])
        params.pop("model_type", None)
        paths = self._images(project, images, selector, max_images)
        results, errors, saved, skipped = [], [], 0, 0
        cancelled = False
        processed_count = 0
        for path in paths:
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            processed_count += 1
            try:
                if skip_existing:
                    if self.data.read_annotations(project, path.name)["annotations"]:
                        skipped += 1
                        continue
                img = imread_unicode(str(path))
                if img is None:
                    raise McpError("image_read_failed", f"图片读取失败: {path}")
                rules = {"conf_threshold": float(conf), "mode": example_mode,
                         "max_instances": 10, "text": example_label}
                out = unified_inference(support_images=support_images, support_infos=support_infos,
                                        query_images=[img], mode=example_mode, rules=rules,
                                        model_type=model_info["name"], **params)
                processed = process_mask_results(out[0], rules=rules, image=img)
                anns = _normalize_annotations(processed.get("annotations") or [], example_label)
                for _a in anns:
                    _a["label"] = example_label
                wr = self._save(project, path, anns, save, write_mode)
                saved += int(wr.get("saved", 0))
                if include_results:
                    results.append({"image": path.name, "annotations": anns})
            except Exception as e:
                errors.append({"image": path.name, **self._err(e)})
                if fail_fast:
                    break
        return {"processed": processed_count, "saved": saved, "failed": len(errors),
                "skipped": skipped, "errors": errors, "model": model_info,
                "example_label": example_label, "results": results if include_results else []}

    # ------------------------------------------------------------------ 交互标注
    def annotate_interactive(self, project: str, targets: List[dict], model: Any = None,
                             label: str = "", save: bool = True, write_mode: str = "replace",
                             include_results: bool = False, fail_fast: bool = False, cancel_event=None) -> Dict[str, Any]:
        if not targets:
            raise McpError("missing_targets", "targets 不能为空（每项含 image 和 boxes/points）")
        model_info = self._resolve_model(model, "interactive")
        info = self._context(project)
        results, errors, saved = [], [], 0
        cancelled = False
        processed_count = 0
        for i, t in enumerate(targets):
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            processed_count += 1
            try:
                path = self.data.image_path(project, str(t.get("image") or ""))
                img = imread_unicode(str(path))
                if img is None:
                    raise McpError("image_read_failed", f"图片读取失败: {path}")
                points = t.get("points")
                boxes = t.get("boxes")
                labels = t.get("labels")
                if not points and not boxes:
                    raise McpError("missing_prompt", f"targets[{i}] 需要 points 或 boxes")
                pts = [[[float(p[0]), float(p[1])] for p in points]] if points else None
                lbls = [[int(v) for v in labels]] if labels else ([[1] * len(points)] if points else None)
                params = resolve_interactive_params(model_info["name"])
                raw = interactive_predict(img, bboxes=boxes, points=pts, labels=lbls, **params)
                processed = process_mask_results(raw, single_result=False)
                anns = _normalize_annotations(processed.get("annotations") or [], label or "object")
                if label:
                    for _a in anns:
                        _a["label"] = label
                wr = self._save(project, path, anns, save, write_mode)
                saved += int(wr.get("saved", 0))
                if include_results:
                    results.append({"image": path.name, "annotations": anns})
            except Exception as e:
                errors.append({"image": str((t or {}).get("image", "")), **self._err(e)})
                if fail_fast:
                    break
        return {"processed": processed_count, "saved": saved, "failed": len(errors),
                "errors": errors, "model": model_info, "cancelled": cancelled,
                "results": results if include_results else []}


    # ------------------------------------------------------------------ 细化标注
    def refine_annotations(self, project: str, targets: List[dict], model: Any = None,
                           label: str = "object", save: bool = True,
                           write_mode: str = "append") -> Dict[str, Any]:
        if not targets:
            raise McpError("missing_targets", "targets 不能为空（每项含 image 和 bbox）")
        model_info = self._resolve_model(model, "refine")
        wrapper = ModelFactory.create(model_info["name"])
        if wrapper is None:
            raise McpError("model_load_failed", f"细化模型加载失败: {model_info['name']}")
        import cv2
        results, errors, saved = [], [], 0
        processed_count = 0
        try:
            for i, t in enumerate(targets):
                processed_count += 1
                try:
                    path = self.data.image_path(project, str(t.get("image") or ""))
                    bbox = t.get("bbox")
                    if not bbox or len(bbox) != 4:
                        raise McpError("missing_bbox", f"targets[{i}].bbox 必须是 [x,y,w,h]")
                    img = imread_unicode(str(path))
                    if img is None:
                        raise McpError("image_read_failed", f"图片读取失败: {path}")
                    x, y, w, h = [int(round(float(v))) for v in bbox]
                    h_img, w_img = img.shape[:2]
                    mask = np.zeros((h_img, w_img), dtype=np.uint8)
                    cv2.rectangle(mask, (max(0, x), max(0, y)),
                                  (min(w_img - 1, x + w), min(h_img - 1, y + h)), 255, -1)
                    raw = wrapper.predict(img, masks=[mask], use_roi=True)
                    if not raw:
                        raise McpError("refine_failed", "细化模型没有返回结果")
                    mask_tensor = raw[0].payload.get("masks")
                    if mask_tensor is None:
                        raise McpError("refine_failed", "细化模型没有返回掩码")
                    if hasattr(mask_tensor, "detach"):
                        mask_tensor = mask_tensor.detach().cpu().numpy()
                    mask_data = np.asarray(mask_tensor)[0]
                    m = (mask_data * 255).astype(np.uint8) if mask_data.max() <= 1.0 else mask_data.astype(np.uint8)
                    contours, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                    if not contours:
                        raise McpError("refine_empty_mask", "细化结果为空")
                    contour = max(contours, key=cv2.contourArea)
                    approx = cv2.approxPolyDP(contour, 0.001 * cv2.arcLength(contour, True), True)
                    poly = [[float(pt[0][0]), float(pt[0][1])] for pt in approx]
                    if len(poly) < 3:
                        raise McpError("refine_empty_polygon", "细化多边形点数不足")
                    bx, by, bw, bh = cv2.boundingRect(approx)
                    ann = {"label": label, "bbox": [int(bx), int(by), int(bw), int(bh)],
                           "polygons": [poly], "conf": 1.0, "shape_type": "polygon"}
                    wr = self._save(project, path, [ann], save, write_mode)
                    saved += int(wr.get("saved", 0))
                    results.append({"image": path.name, "annotation": ann})
                except Exception as e:
                    errors.append({"image": str((t or {}).get("image", "")), **self._err(e)})
        finally:
            try:
                wrapper.release()
            except Exception:
                pass
        return {"processed": processed_count, "saved": saved, "failed": len(errors),
                "errors": errors, "model": model_info,
                "results": results}

    # ------------------------------------------------------------------ 普通模型标注
    def annotate_plain(self, project: str, model: Any = None, images: Optional[list] = None,
                       selector: Optional[dict] = None, label: str = "", conf: float = 0.5,
                       save: bool = True, write_mode: str = "replace", skip_existing: bool = False,
                       include_results: bool = False, max_images: int = 0,
                       fail_fast: bool = False, cancel_event=None) -> Dict[str, Any]:
        model_info = self._resolve_model(model, "plain")
        info = self._context(project)
        paths = self._images(project, images, selector, max_images)
        results, errors, saved, skipped = [], [], 0, 0
        cancelled = False
        processed_count = 0
        for path in paths:
            if cancel_event is not None and cancel_event.is_set():
                cancelled = True
                break
            processed_count += 1
            try:
                if skip_existing and self.data.read_annotations(project, path.name)["annotations"]:
                    skipped += 1
                    continue
                img = imread_unicode(str(path))
                if img is None:
                    raise McpError("image_read_failed", f"图片读取失败: {path}")
                out = unified_inference(query_images=[img], model_type=model_info["name"],
                                        conf=float(conf), iou=0.7, refine=False,
                                        img_size=640, smooth=False)
                processed = process_mask_results(out[0])
                anns = _normalize_annotations(processed.get("annotations") or [], label or "object")
                wr = self._save(project, path, anns, save, write_mode)
                saved += int(wr.get("saved", 0))
                if include_results:
                    results.append({"image": path.name, "annotations": anns})
            except Exception as e:
                errors.append({"image": path.name, **self._err(e)})
                if fail_fast:
                    break
        return {"processed": processed_count, "saved": saved, "failed": len(errors),
                "skipped": skipped, "errors": errors, "model": model_info,
                "cancelled": cancelled, "results": results if include_results else []}
