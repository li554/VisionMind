# SPDX-License-Identifier: AGPL-3.0-or-later
"""MCP Core 数据面：直接读写项目/图片/标注文件，不依赖 Qt 与主窗口。"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from core.common.config import Config
from core.backend.model_store import load_manifest
from core.backend.core import ModelFactory

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}


def _read_json(path: str) -> dict:
    with open(path, "r", encoding="utf-8-sig") as f:
        return json.load(f) or {}


def _write_json(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


class CoreData:
    def __init__(self, projects_dir: Optional[str] = None):
        self.root = Path(projects_dir or Config.PROJECTS_DIR)

    # ------------------------------------------------------------------ 项目
    def project_dir(self, project: str) -> Path:
        name = str(project or "").strip()
        if not name or "/" in name or "\\" in name or name in (".", ".."):
            raise ValueError("project 必须是项目名称（不能是路径）")
        path = self.root / name
        if not path.is_dir():
            raise FileNotFoundError(f"项目不存在: {name}")
        return path

    def projects(self) -> List[Dict[str, Any]]:
        rows = []
        if not self.root.is_dir():
            return rows
        for entry in sorted(self.root.iterdir(), key=lambda p: p.name):
            if not entry.is_dir() or entry.name.startswith("."):
                continue
            info = self._project_info(entry)
            images = self._images(entry)
            rows.append({
                "name": entry.name,
                "path": str(entry),
                "task_type": info.get("task_type", "detection"),
                "image_count": len(images),
                "annotation_count": len(list((entry / "annotations").glob("*.json"))) if (entry / "annotations").is_dir() else 0,
                "updated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(entry.stat().st_mtime)),
            })
        return rows

    def _project_info(self, pdir: Path) -> dict:
        path = pdir / "project_info.json"
        return _read_json(str(path)) if path.is_file() else {}

    def _images(self, pdir: Path) -> List[Path]:
        d = pdir / "images"
        if not d.is_dir():
            return []
        return sorted([p for p in d.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXTS],
                      key=lambda p: p.name.lower())

    def _categories(self, info: dict) -> List[Dict[str, Any]]:
        cats = info.get("categories") or {}
        if isinstance(cats, dict):
            return [{"id": int(k), "name": str(v)} for k, v in cats.items() if str(k).isdigit()]
        if isinstance(cats, list):
            return [{"id": i, "name": str(v)} for i, v in enumerate(cats)]
        return []

    def _splits(self, pdir: Path) -> Dict[str, str]:
        path = pdir / "dataset_split.json"
        if not path.is_file():
            return {}
        try:
            raw = _read_json(str(path))
        except Exception:
            return {}
        images_dir = str(pdir / "images")
        out = {}
        for k, v in (raw or {}).items():
            name = os.path.basename(str(k))
            out[name] = str(v)
        return out

    def project_get(self, project: str) -> Dict[str, Any]:
        pdir = self.project_dir(project)
        info = self._project_info(pdir)
        images = self._images(pdir)
        ann_dir = pdir / "annotations"
        annotated = len(list(ann_dir.glob("*.json"))) if ann_dir.is_dir() else 0
        versions = []
        vdir = pdir / "versions"
        if vdir.is_dir():
            for v in sorted(vdir.iterdir()):
                if v.is_dir():
                    versions.append({
                        "name": v.name,
                        "path": str(v),
                        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(v.stat().st_mtime)),
                    })
        return {
            "name": project,
            "path": str(pdir),
            "task_type": info.get("task_type", "detection"),
            "task_mode": info.get("task_mode", "det"),
            "rules": info.get("rules", {}),
            "categories": self._categories(info),
            "image_count": len(images),
            "annotated_images": annotated,
            "unannotated_images": max(0, len(images) - annotated),
            "versions": versions,
            "support_sets": len(list((pdir / "support_sets").glob("set_*"))) if (pdir / "support_sets").is_dir() else 0,
        }

    def _annotated_stem(self, pdir: Path, image_name: str) -> bool:
        stem = os.path.splitext(image_name)[0]
        return (pdir / "annotations" / f"{stem}.json").is_file()

    def list_images(self, project: str, keyword: str = "", annotated: Optional[bool] = None,
                    split: Optional[str] = None, limit: int = 100, offset: int = 0) -> Dict[str, Any]:
        pdir = self.project_dir(project)
        images = self._images(pdir)
        splits = self._splits(pdir)
        kw = (keyword or "").strip().lower()
        rows = []
        for i, p in enumerate(images):
            if kw and kw not in p.name.lower():
                continue
            has_ann = self._annotated_stem(pdir, p.name)
            sp = splits.get(p.name, "")
            if annotated is not None and bool(has_ann) != bool(annotated):
                continue
            if split is not None and str(sp) != str(split):
                continue
            rows.append({"index": i, "name": p.name, "path": str(p), "annotated": has_ann, "split": sp})
        total = len(rows)
        limit = max(1, min(int(limit or 100), 1000))
        offset = max(0, int(offset or 0))
        return {"total": total, "limit": limit, "offset": offset, "items": rows[offset:offset + limit]}

    def image_path(self, project: str, image: str) -> Path:
        p = Path(str(image))
        if p.is_absolute():
            if not p.is_file():
                raise FileNotFoundError(f"图片不存在: {image}")
            return p
        pdir = self.project_dir(project)
        for cand in (pdir / "images" / str(image), pdir / str(image)):
            if cand.is_file():
                return cand
        raise FileNotFoundError(f"项目 {project} 中找不到图片: {image}")

    def image_info(self, project: str, image: str, thumb_width: int = 0) -> Dict[str, Any]:
        path = self.image_path(project, image)
        from core.backend.utils import imread_unicode
        img = imread_unicode(str(path))
        if img is None:
            raise ValueError(f"图片读取失败: {path}")
        h, w = img.shape[:2]
        ann = self.read_annotations(project, image)
        return {"name": path.name, "path": str(path), "width": int(w), "height": int(h),
                "annotation_count": len(ann["annotations"]), "split": self._splits(self.project_dir(project)).get(path.name, "")}

    # ------------------------------------------------------------------ 标注
    def annotation_path(self, project: str, image: str) -> Path:
        img_path = self.image_path(project, image)
        pdir = self.project_dir(project)
        return pdir / "annotations" / f"{img_path.stem}.json"

    def read_annotations(self, project: str, image: str) -> Dict[str, Any]:
        img_path = self.image_path(project, image)
        ann_path = self.annotation_path(project, image)
        if not ann_path.is_file():
            return {"image": img_path.name, "path": str(ann_path), "annotations": [], "revision": 0}
        raw = _read_json(str(ann_path))
        anns = []
        for idx, shape in enumerate(raw.get("shapes") or []):
            pts = shape.get("points") or []
            if not pts:
                continue
            xs = [float(p[0]) for p in pts]
            ys = [float(p[1]) for p in pts]
            x1, y1, x2, y2 = min(xs), min(ys), max(xs), max(ys)
            st = shape.get("shape_type") or ("polygon" if len(pts) > 2 else "rectangle")
            anns.append({
                "id": idx,
                "label": shape.get("label", "object"),
                "shape_type": st,
                "points": pts,
                "bbox": [int(round(x1)), int(round(y1)), int(round(max(1, x2 - x1))), int(round(max(1, y2 - y1)))],
                "polygons": [[[float(p[0]), float(p[1])] for p in pts]] if st == "polygon" else [],
                "conf": float((shape.get("flags") or {}).get("conf", 1.0)),
                "flags": shape.get("flags") or {},
            })
        return {"image": img_path.name, "path": str(ann_path), "annotations": anns,
                "revision": int(ann_path.stat().st_mtime_ns)}

    def write_annotations(self, project: str, image: str, annotations: Iterable[dict],
                          mode: str = "append") -> Dict[str, Any]:
        img_path = self.image_path(project, image)
        ann_path = self.annotation_path(project, image)
        from core.backend.utils import imread_unicode
        img = imread_unicode(str(img_path))
        if img is None:
            raise ValueError(f"图片读取失败: {img_path}")
        h, w = img.shape[:2]
        existing = _read_json(str(ann_path)) if ann_path.is_file() else {}
        task_mode = str((self._project_info(self.project_dir(project)) or {}).get("task_mode") or "det")
        shapes = [] if mode == "replace" else list(existing.get("shapes") or [])
        new_shapes = []
        for ann in annotations:
            bbox = ann.get("bbox") or []
            polygons = ann.get("polygons") or []
            label = str(ann.get("label") or "object")
            flags = {"conf": round(float(ann.get("conf", 1.0)), 4)}
            shape_type = ann.get("shape_type") or ("polygon" if polygons else "rectangle")
            if task_mode == "det":
                shape_type = "rectangle"
            if shape_type == "polygon" and polygons:
                pts = [[float(x), float(y)] for x, y in polygons[0]]
            elif len(bbox) == 4:
                x, y, bw, bh = [float(v) for v in bbox]
                pts = [[x, y], [x + bw, y + bh]]
                shape_type = "rectangle"
            else:
                continue
            shape = {"label": label, "points": pts, "group_id": None,
                     "shape_type": shape_type, "flags": flags}
            new_shapes.append(shape)
            shapes.append(shape)
        if mode == "merge":
            seen = {(s.get("label"), tuple(map(tuple, s.get("points") or []))) for s in shapes}
            uniq = []
            for s in shapes:
                key = (s.get("label"), tuple(map(tuple, s.get("points") or [])))
                if key not in seen or key in {(x.get("label"), tuple(map(tuple, x.get("points") or []))) for x in uniq}:
                    uniq.append(s)
            shapes = uniq
        payload = {
            "version": existing.get("version", "5.0.1"),
            "flags": existing.get("flags", {}),
            "shapes": shapes,
            "imagePath": img_path.name,
            "imageData": None,
            "imageHeight": int(h),
            "imageWidth": int(w),
        }
        _write_json(str(ann_path), payload)
        return {"saved": len(new_shapes), "total": len(shapes), "path": str(ann_path),
                "revision": int(ann_path.stat().st_mtime_ns)}

    def annotation_stats(self, project: str, limit_images: int = 0) -> Dict[str, Any]:
        pdir = self.project_dir(project)
        images = self._images(pdir)
        splits = self._splits(pdir)
        per_cat: Dict[str, int] = {}
        annotated = 0
        total_shapes = 0
        for i, p in enumerate(images):
            if limit_images and i >= limit_images:
                break
            ann_path = pdir / "annotations" / f"{p.stem}.json"
            if not ann_path.is_file():
                continue
            annotated += 1
            try:
                shapes = _read_json(str(ann_path)).get("shapes") or []
            except Exception:
                continue
            total_shapes += len(shapes)
            for s in shapes:
                lab = s.get("label", "object")
                per_cat[lab] = per_cat.get(lab, 0) + 1
        split_counts = {"train": 0, "val": 0, "test": 0, "unassigned": 0}
        for p in images:
            sp = splits.get(p.name, "")
            if sp in split_counts:
                split_counts[sp] += 1
            else:
                split_counts["unassigned"] += 1
        return {"images": len(images), "annotated_images": annotated,
                "unannotated_images": max(0, len(images) - annotated),
                "annotations": total_shapes, "by_category": per_cat, "by_split": split_counts}

    # ------------------------------------------------------------------ 数据集版本
    def list_versions(self, project: str) -> Dict[str, Any]:
        pdir = self.project_dir(project)
        vdir = pdir / "versions"
        rows = []
        if vdir.is_dir():
            for v in sorted(vdir.iterdir(), key=lambda p: p.name):
                if not v.is_dir():
                    continue
                info = {}
                for fn in ("info.json", "version.json", "metadata.json"):
                    if (v / fn).is_file():
                        try:
                            info = _read_json(str(v / fn))
                        except Exception:
                            info = {}
                        break
                rows.append({"name": v.name, "path": str(v), "info": info,
                             "updated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(v.stat().st_mtime))})
        return {"project": project, "versions": rows}

    # ------------------------------------------------------------------ 模型清单
    def model_list(self) -> Dict[str, Any]:
        manifest = load_manifest()
        caps = {
            "interactive": {"prompt_types": ["boxes", "points"], "modes": ["prompt"]},
            "example": {"prompt_types": ["text", "examples"], "modes": ["text", "example", "fs"]},
            "plain": {"prompt_types": [], "modes": ["model"]},
            "refine": {"prompt_types": ["bbox"], "modes": ["refine"]},
        }
        rows = []
        for m in manifest.get("models") or []:
            role = m.get("role", "")
            files = []
            ready = True
            for f in m.get("files") or []:
                target = f.get("target", "")
                exists = bool(target) and os.path.exists(os.path.join(Config.WEIGHTS_DIR, target.replace("weights/", "", 1)))
                files.append({"target": target, "exists": exists})
                ready = ready and exists
            rows.append({"name": m.get("id"), "title": m.get("name"), "role": role,
                         "category": m.get("category"), "ready": ready, "files": files,
                         "capabilities": caps.get(role, {})})
        for name, role in getattr(ModelFactory, "_custom_roles", {}).items():
            rows.append({"name": name, "title": name, "role": role, "category": "custom",
                         "ready": os.path.exists(ModelFactory._custom_weight_paths.get(name, "")),
                         "files": [{"target": ModelFactory._custom_weight_paths.get(name, ""),
                                    "exists": os.path.exists(ModelFactory._custom_weight_paths.get(name, ""))}],
                         "capabilities": caps.get(role, {})})
        return {"models": rows, "count": len(rows)}
