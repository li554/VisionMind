# SPDX-License-Identifier: MIT
"""内置导入源：把 DatasetService 里原有的过程式发现逻辑搬成可注册对象。

四个内置源覆盖导入界面提示里承诺的目录形态：
    labelme_dir  每图一个 .json（labelme / visionmind v1 导出）
    coco_json    一个 *_annotations.json（images/annotations/categories）
    yolo_dir     data.yaml + labels/*.txt（YOLO 检测/分割）
    format_dir   其它标注格式插件声明的目录（voc_annotations、masks 等，优先级最低）

它们只负责「发现」：找图、找标注、猜类别与 split。标注解析与落盘仍由
DatasetService 通过 `load_annotations` / `save_annotations` 完成，
因此导入结果与改造前保持一致。
"""
import glob
import json
import os
from typing import Callable, List, Optional

from core.common.importers import ImportBundle, ImportSource

_IMAGE_EXTS = ('.jpg', '.jpeg', '.png', '.bmp', '.tiff', '.tif')

#: labelme 目录里常见的类别文件位置
_CLASS_FILES = (
    "classes.txt",
    os.path.join("labels", "classes.txt"),
    os.path.join("train", "classes.txt"),
    os.path.join("train", "labels", "classes.txt"),
)


def _walk_files(source_dir: str, exts) -> List[str]:
    out: List[str] = []
    for root_walk, _dirs, files in os.walk(source_dir):
        for fname in files:
            if fname.lower().endswith(exts):
                out.append(os.path.join(root_walk, fname))
    return out


def _split_of(path: str, source_dir: str) -> str:
    rel = os.path.relpath(path, source_dir).lower()
    if 'train' in rel:
        return 'train'
    if 'val' in rel:
        return 'val'
    if 'test' in rel:
        return 'test'
    return 'train'


def _rel_name(path: str, source_dir: str) -> str:
    return os.path.relpath(path, source_dir).replace("\\", "/")


def _read_classes(source_dir: str) -> List[str]:
    for rel in _CLASS_FILES:
        path = os.path.join(source_dir, rel)
        if not os.path.exists(path):
            continue
        try:
            with open(path, 'r', encoding='utf-8') as fp:
                names = [line.strip() for line in fp if line.strip()]
            if names:
                return names
        except Exception:  # noqa: BLE001
            continue
    return []


def _yaml_names(source_dir: str) -> List[str]:
    path = os.path.join(source_dir, "data.yaml")
    if not os.path.exists(path):
        return []
    try:
        import yaml
        with open(path, 'r', encoding='utf-8') as fp:
            data = yaml.safe_load(fp) or {}
        names = data.get("names")
        if isinstance(names, list):
            return [str(n) for n in names]
        if isinstance(names, dict):
            return [str(names[k]) for k in sorted(names.keys())]
    except Exception:  # noqa: BLE001
        return []
    return []


def _find_coco_json(source_dir: str) -> Optional[str]:
    for path in _walk_files(source_dir, ('.json',)):
        try:
            with open(path, 'r', encoding='utf-8-sig') as fp:
                data = json.load(fp)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(data, dict) and 'images' in data and 'annotations' in data and 'categories' in data:
            return path
    return None


class LabelMeDirImporter(ImportSource):
    """每图一个 .json 的目录（labelme 原生 / 本项目导出）。"""

    id = "labelme_dir"
    label = "LabelMe 目录"
    priority = 500

    def detect(self, source_dir: str) -> int:
        if not os.path.isdir(source_dir):
            return 0
        images = _walk_files(source_dir, _IMAGE_EXTS)
        if not images:
            return 0
        jsons = [p for p in _walk_files(source_dir, ('.json',))
                 if os.path.basename(p).lower() not in ("dataset_split.json", "project.json")]
        if not jsons:
            return 60 if _read_classes(source_dir) else 0
        return 80

    def load(self, source_dir: str, progress: Optional[Callable[[int], None]] = None) -> ImportBundle:
        from core.backend.utils import find_label_file
        images = _walk_files(source_dir, _IMAGE_EXTS)
        bundle = ImportBundle(importer=self.id, categories=_read_classes(source_dir))
        for i, path in enumerate(images):
            name = _rel_name(path, source_dir)
            bundle.images[name] = path
            bundle.splits[name] = _split_of(path, source_dir)
            bundle.labels[name] = find_label_file(path)
            if progress and i % 50 == 0:
                progress(int((i + 1) / max(1, len(images)) * 100))
        return bundle


class CocoJsonImporter(ImportSource):
    """单个 COCO json（图片可在同目录或 images/ 子目录）。"""

    id = "coco_json"
    label = "COCO JSON"
    priority = 400

    def detect(self, source_dir: str) -> int:
        if not os.path.isdir(source_dir):
            return 0
        return 90 if _find_coco_json(source_dir) else 0

    def load(self, source_dir: str, progress: Optional[Callable[[int], None]] = None) -> ImportBundle:
        from core.backend.utils import find_label_file
        coco_path = _find_coco_json(source_dir)
        bundle = ImportBundle(importer=self.id)
        if not coco_path:
            return bundle
        try:
            with open(coco_path, 'r', encoding='utf-8-sig') as fp:
                data = json.load(fp)
        except Exception as exc:  # noqa: BLE001
            bundle.notes.append("读取 COCO 失败: %s" % exc)
            return bundle
        bundle.categories = [str(c.get("name")) for c in data.get("categories") or []
                             if isinstance(c, dict) and c.get("name")]
        base = os.path.dirname(coco_path)
        for i, item in enumerate(data.get("images") or []):
            fname = (item or {}).get("file_name") or ""
            if not fname:
                continue
            candidates = [os.path.join(base, fname), os.path.join(source_dir, fname),
                          os.path.join(base, "images", fname)]
            path = next((p for p in candidates if os.path.exists(p)), "")
            if not path:
                continue
            name = _rel_name(path, source_dir)
            bundle.images[name] = path
            bundle.splits[name] = _split_of(path, source_dir)
            bundle.labels[name] = find_label_file(path)
            if progress and i % 50 == 0:
                progress(int((i + 1) / max(1, len(data.get("images") or [])) * 100))
        return bundle


class YoloDirImporter(ImportSource):
    """YOLO 目录：data.yaml（或 classes.txt）+ labels/*.txt。"""

    id = "yolo_dir"
    label = "YOLO 目录"
    priority = 450

    def detect(self, source_dir: str) -> int:
        if not os.path.isdir(source_dir):
            return 0
        images = _walk_files(source_dir, _IMAGE_EXTS)
        if not images:
            return 0
        has_yaml = os.path.exists(os.path.join(source_dir, "data.yaml"))
        has_txt = bool(_walk_files(source_dir, ('.txt',)))
        if has_yaml and has_txt:
            return 85
        if has_txt:
            return 70
        return 0

    def _label_for(self, image_path: str) -> Optional[str]:
        """YOLO 约定：labels/<同 stem>.txt 或同目录 <stem>.txt。"""
        stem, _ = os.path.splitext(image_path)
        candidates = [stem + ".txt"]
        parts = image_path.replace("\\", "/").split("/")
        if "images" in parts:
            idx = parts.index("images")
            parts[idx] = "labels"
            candidates.insert(0, os.sep.join(parts) + ".txt")
            candidates.insert(0, "/".join(parts) + ".txt")
        for candidate in candidates:
            if os.path.exists(candidate):
                return candidate
        return None

    def load(self, source_dir: str, progress: Optional[Callable[[int], None]] = None) -> ImportBundle:
        images = _walk_files(source_dir, _IMAGE_EXTS)
        bundle = ImportBundle(importer=self.id, categories=_yaml_names(source_dir) or _read_classes(source_dir))
        for i, path in enumerate(images):
            name = _rel_name(path, source_dir)
            bundle.images[name] = path
            bundle.splits[name] = _split_of(path, source_dir)
            bundle.labels[name] = self._label_for(path)
            if progress and i % 50 == 0:
                progress(int((i + 1) / max(1, len(images)) * 100))
        return bundle


def _format_patterns() -> List[dict]:
    """标注格式插件声明的目录/文件模式；注册表为空时先按清单引导。"""
    try:
        from core.backend.formats.registry import format_registry
        if not format_registry.handlers():
            from core.plugin_bootstrap import bootstrap_manifest_contributions
            bootstrap_manifest_contributions(kinds=("formats",))
        return list(format_registry.scan_patterns() or [])
    except Exception:  # noqa: BLE001
        return []


def _match_patterns(source_dir: str) -> List[dict]:
    """返回在 source_dir 下真正命中文件的 pattern 条目。"""
    hits: List[dict] = []
    seen = set()
    for pat in _format_patterns():
        subdir = str(pat.get("subdir") or "").strip()
        expr = str(pat.get("glob") or "").strip()
        if not expr:
            continue
        base = os.path.join(source_dir, subdir) if subdir else source_dir
        if not os.path.isdir(base):
            continue
        try:
            if not glob.glob(os.path.join(base, expr)):
                continue
        except Exception:  # noqa: BLE001
            continue
        key = (subdir, expr, str(pat.get("format") or ""))
        if key in seen:
            continue
        seen.add(key)
        hits.append(pat)
    return hits


class FormatDirImporter(ImportSource):
    """按标注格式插件声明的 patterns 发现目录（voc_annotations、masks 等）。

    内置三个源只认各自的固定形态；插件新增格式后，目录布局由该格式自己声明，
    这里复用同一份声明做发现，因此新格式导入无需再改代码。
    优先级最低（700），只有内置源都不认时才被选中。
    """

    id = "format_dir"
    label = "格式目录（按插件声明的 patterns 发现）"
    priority = 700

    def detect(self, source_dir: str) -> int:
        if not os.path.isdir(source_dir):
            return 0
        if not _walk_files(source_dir, _IMAGE_EXTS):
            return 0
        hits = _match_patterns(source_dir)
        if not hits:
            return 0
        formats = {str(p.get("format") or "") for p in hits}
        return 40 + min(len(formats) * 5, 15)

    def _categories(self, source_dir: str, hits) -> List[str]:
        names = _read_classes(source_dir)
        if names:
            return names
        out: List[str] = []
        for pat in hits:
            fmt = str(pat.get("format") or "")
            handler = None
            try:
                from core.backend.formats.registry import format_registry
                handler = format_registry.get_by_id(fmt) if fmt else None
            except Exception:  # noqa: BLE001
                handler = None
            if handler is None:
                continue
            try:
                cats = handler.scan_categories(source_dir) or []
            except Exception:  # noqa: BLE001
                continue
            for cat in cats:
                name = getattr(cat, "name", None)
                if name is None and isinstance(cat, dict):
                    name = cat.get("name")
                if name and str(name) not in out:
                    out.append(str(name))
        return out

    def load(self, source_dir: str, progress: Optional[Callable[[int], None]] = None) -> ImportBundle:
        from core.backend.utils import find_label_file
        images = _walk_files(source_dir, _IMAGE_EXTS)
        hits = _match_patterns(source_dir)
        bundle = ImportBundle(importer=self.id, categories=self._categories(source_dir, hits))
        for i, path in enumerate(images):
            name = _rel_name(path, source_dir)
            bundle.images[name] = path
            bundle.splits[name] = _split_of(path, source_dir)
            bundle.labels[name] = find_label_file(path)
            if progress and i % 50 == 0:
                progress(int((i + 1) / max(1, len(images)) * 100))
        return bundle


_BUILTIN = (LabelMeDirImporter(), YoloDirImporter(), CocoJsonImporter(), FormatDirImporter())


def ensure_builtin_importers() -> int:
    """把内置导入源注册进全局表（幂等）。返回本次新注册数量。"""
    from core.common.importers import importers
    added = 0
    for source in _BUILTIN:
        if importers.get(source.id) is None and importers.register(source, owner="core"):
            added += 1
    return added
