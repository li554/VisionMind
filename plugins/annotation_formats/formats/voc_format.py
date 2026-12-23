# SPDX-License-Identifier: MIT
import logging
import os
import threading
import xml.etree.ElementTree as ET
from typing import List, Dict, Any, Optional
from core.backend.formats.base import AnnotationFormat, AnnotationData, SaveData, CategoryInfo, exportable_shapes
from core.common.atomic_io import atomic_writer_path

_log = logging.getLogger(__name__)

# 类别扫描缓存：VOC2012 这类数据集有上万个 XML，一次扫描就是上万次 ET.parse。
# 导入流程对每个图片调 load()，load() 走 get_or_create_categories()；一旦
# classes.txt 写不进去（只读数据集 / 权限不足），每个图片都会重扫整个目录，
# 总量 O(n²)（17125² ≈ 2.9 亿次解析），实测把进程拖到堆损坏（0xC0000374）。
_CATEGORY_CACHE: Dict[str, tuple] = {}
_CATEGORY_CACHE_MAX = 8
_CATEGORY_CACHE_LOCK = threading.Lock()
_SCAN_MAX_FILES = 2000


def _voc_dirs(dir_path: str) -> List[str]:
    """VOC 标注目录候选（与 scan_categories 的搜索顺序一致）。"""
    return [
        os.path.join(dir_path, "voc_annotations"),
        os.path.join(dir_path, "annotations"),
    ]


def _dir_signature(dir_path: str) -> tuple:
    """目录指纹：绝对路径 + 修改时间 + 文件数。任一变化即视为需要重扫。"""
    sig = []
    for d in _voc_dirs(dir_path):
        path = os.path.normcase(os.path.abspath(d))
        try:
            st = os.stat(d)
            sig.append((path, int(st.st_mtime_ns), len(os.listdir(d))))
        except OSError:
            sig.append((path, 0, 0))
    return tuple(sig)


def clear_category_cache() -> None:
    """清空类别缓存（测试或外部改了标注目录后调用）。"""
    with _CATEGORY_CACHE_LOCK:
        _CATEGORY_CACHE.clear()


class VOCFormat(AnnotationFormat):
    """VOC XML 格式处理器"""
    
    EXTENSIONS = ['.xml']
    
    @classmethod
    def can_load(cls, file_path: str) -> bool:
        return os.path.splitext(file_path)[1].lower() == '.xml'
    
    @classmethod
    def scan_categories(cls, dir_path: str,
                        max_files: int = _SCAN_MAX_FILES) -> List[CategoryInfo]:
        """扫描 VOC 目录中的标注文件，提取类别。

        结果按目录指纹做进程级缓存：同一目录在内容未变时重复调用只走一次解析。
        max_files 是解析上限（默认 2000）：类别通常在前几百个文件里就齐了，
        超过上限时只统计前 max_files 个并记一条告警，避免超大目录拖死导入。
        """
        key = os.path.normcase(os.path.abspath(dir_path))
        sig = _dir_signature(dir_path)
        with _CATEGORY_CACHE_LOCK:
            cached = _CATEGORY_CACHE.get(key)
            if cached is not None and cached[0] == sig:
                return [dict(c) for c in cached[1]]

        label_set = set()
        parsed = 0
        for voc_dir in _voc_dirs(dir_path):
            if not os.path.isdir(voc_dir):
                continue
            try:
                filenames = os.listdir(voc_dir)
            except OSError as exc:
                _log.warning("无法列出标注目录 %s: %s", voc_dir, exc)
                continue
            for filename in filenames:
                if not filename.endswith('.xml'):
                    continue
                if parsed >= max_files:
                    _log.warning(
                        "标注文件超过 %d 个，类别只统计前 %d 个：%s",
                        max_files, max_files, voc_dir)
                    break
                parsed += 1
                filepath = os.path.join(voc_dir, filename)
                try:
                    root = ET.parse(filepath).getroot()
                except (ET.ParseError, OSError) as exc:
                    _log.debug("跳过无法解析的标注 %s: %s", filepath, exc)
                    continue
                for obj in root.findall('object'):
                    name_elem = obj.find('name')
                    if name_elem is not None and name_elem.text:
                        label_set.add(name_elem.text)

        categories = [{"id": i, "name": label} for i, label in enumerate(sorted(label_set))]
        with _CATEGORY_CACHE_LOCK:
            _CATEGORY_CACHE[key] = (sig, categories)
            while len(_CATEGORY_CACHE) > _CATEGORY_CACHE_MAX:
                _CATEGORY_CACHE.pop(next(iter(_CATEGORY_CACHE)))
        return [dict(c) for c in categories]

    @classmethod
    def load(cls, file_path: str, **kwargs) -> AnnotationData:
        """
        从VOC格式文件加载标注

        Args:
            file_path: VOC格式XML文件路径
            **kwargs: 额外参数

        Returns:
            AnnotationData: 统一格式的标注数据
        """
        annotations: List[Dict[str, Any]] = []
        image_info: Dict[str, Any] = {}
        categories: List[Dict[str, Any]] = []

        if not os.path.exists(file_path):
            return {"annotations": annotations, "image_info": image_info, "categories": categories}
        
        try:
            tree = ET.parse(file_path)
            root = tree.getroot()

            filename_elem = root.find('filename')
            image_filename = filename_elem.text if filename_elem is not None else os.path.basename(file_path).replace('.xml', '.jpg')

            size_elem = root.find('size')
            img_w, img_h = 1920, 1080
            if size_elem is not None:
                width_elem = size_elem.find('width')
                height_elem = size_elem.find('height')
                if width_elem is not None:
                    img_w = int(width_elem.text)
                if height_elem is not None:
                    img_h = int(height_elem.text)

            image_info = {
                "filename": image_filename,
                "width": img_w,
                "height": img_h
            }

            dir_path = os.path.dirname(file_path)
            parent_dir = os.path.dirname(dir_path)
            categories = cls.get_or_create_categories(parent_dir)
            
            name_to_id = {cat["name"]: cat["id"] for cat in categories}

            for obj in root.findall('object'):
                name_elem = obj.find('name')
                label = name_elem.text if name_elem is not None else "unknown"
                
                bbox_elem = obj.find('bndbox')
                if bbox_elem is None:
                    continue
                
                xmin = bbox_elem.find('xmin')
                ymin = bbox_elem.find('ymin')
                xmax = bbox_elem.find('xmax')
                ymax = bbox_elem.find('ymax')
                
                if all(elem is not None for elem in [xmin, ymin, xmax, ymax]):
                    x1 = float(xmin.text)
                    y1 = float(ymin.text)
                    x2 = float(xmax.text)
                    y2 = float(ymax.text)
                    
                    bbox = [x1, y1, x2 - x1, y2 - y1]
                    
                    annotations.append({
                        'label': label,
                        'class_id': name_to_id.get(label, 0),
                        'bbox': bbox,
                        'polygons': [[[x1, y1], [x2, y1], [x2, y2], [x1, y2]]]
                    })

        except Exception as e:
            print(f"[VOCFormat] Failed to load: {e}")
        
        return {"annotations": annotations, "image_info": image_info, "categories": categories}
    
    @classmethod
    def save(cls, data: SaveData, output_path: str, **kwargs) -> None:
        """
        保存标注为VOC格式

        Args:
            data: 统一格式的保存数据
            output_path: 输出XML文件路径
            **kwargs: 额外参数
        """
        annotations = exportable_shapes(data.get("annotations", []), "voc")
        image_info = data.get("image_info", {})
        categories = data.get("categories", [])

        image_filename = image_info.get("filename", os.path.basename(output_path).replace('.xml', '.jpg'))
        img_w = image_info.get("width", 1920)
        img_h = image_info.get("height", 1080)
        
        annotation = ET.Element('annotation')
        
        folder = ET.SubElement(annotation, 'folder')
        folder.text = 'images'
        
        filename = ET.SubElement(annotation, 'filename')
        filename.text = image_filename
        
        size = ET.SubElement(annotation, 'size')
        width = ET.SubElement(size, 'width')
        width.text = str(img_w)
        height = ET.SubElement(size, 'height')
        height.text = str(img_h)
        depth = ET.SubElement(size, 'depth')
        depth.text = '3'
        
        for inst in annotations:
            label = inst.get('label') or f"class_{inst.get('class_id', 0)}"
            bbox = inst.get('bbox')
            
            if bbox:
                x, y, w, h = bbox
                # 坐标可能来自归一化往返（0.3*100 = 29.999999999999996），
                # 截断会平白丢 1px，按四舍五入取整
                x1, y1 = int(round(x)), int(round(y))
                x2, y2 = int(round(x + w)), int(round(y + h))
                
                obj = ET.SubElement(annotation, 'object')
                name = ET.SubElement(obj, 'name')
                name.text = label
                
                pose = ET.SubElement(obj, 'pose')
                pose.text = 'Unspecified'
                
                truncated = ET.SubElement(obj, 'truncated')
                truncated.text = '0'
                
                difficult = ET.SubElement(obj, 'difficult')
                difficult.text = '0'
                
                bndbox = ET.SubElement(obj, 'bndbox')
                xmin = ET.SubElement(bndbox, 'xmin')
                xmin.text = str(x1)
                ymin = ET.SubElement(bndbox, 'ymin')
                ymin.text = str(y1)
                xmax = ET.SubElement(bndbox, 'xmax')
                xmax.text = str(x2)
                ymax = ET.SubElement(bndbox, 'ymax')
                ymax.text = str(y2)
        
        tree = ET.ElementTree(annotation)
        os.makedirs(os.path.dirname(output_path) if os.path.dirname(output_path) else '.', exist_ok=True)
        with atomic_writer_path(output_path) as _tmp:
            tree.write(_tmp, encoding='utf-8', xml_declaration=True)

        if categories:
            dir_path = os.path.dirname(output_path)
            parent_dir = os.path.dirname(dir_path)
            cls.save_classes_txt(parent_dir, categories)

    @classmethod
    def update_category(cls, dir_path: str, old_label: str, new_label: str) -> int:
        """更新VOC目录中的所有标注文件的类别名称
        
        Args:
            dir_path: 包含 .xml 标注文件的目录
        """
        try:
            if not os.path.exists(dir_path):
                return 0

            total_processed = 0
            for filename in os.listdir(dir_path):
                if not filename.endswith('.xml'):
                    continue

                filepath = os.path.join(dir_path, filename)
                tree = ET.parse(filepath)
                root = tree.getroot()

                changed = False
                for obj in root.findall('object'):
                    name_elem = obj.find('name')
                    if name_elem is not None and name_elem.text == old_label:
                        name_elem.text = new_label
                        changed = True

                if changed:
                    with atomic_writer_path(filepath) as _tmp:
                        tree.write(_tmp, encoding='utf-8', xml_declaration=True)
                    total_processed += 1

            return total_processed
        except Exception as e:
            print(f"[VOCFormat] Failed to update category: {e}")
            return 0

    @classmethod
    def remove_category(cls, dir_path: str, category_name: str) -> int:
        """从VOC目录中删除指定类别的所有标注
        
        Args:
            dir_path: 包含 .xml 标注文件的目录
        """
        try:
            if not os.path.exists(dir_path):
                return 0

            total_processed = 0
            for filename in os.listdir(dir_path):
                if not filename.endswith('.xml'):
                    continue

                filepath = os.path.join(dir_path, filename)
                tree = ET.parse(filepath)
                root = tree.getroot()

                objects_to_remove = []
                for obj in root.findall('object'):
                    name_elem = obj.find('name')
                    if name_elem is not None and name_elem.text == category_name:
                        objects_to_remove.append(obj)

                removed_count = len(objects_to_remove)
                for obj in objects_to_remove:
                    root.remove(obj)

                if removed_count > 0:
                    with atomic_writer_path(filepath) as _tmp:
                        tree.write(_tmp, encoding='utf-8', xml_declaration=True)
                    total_processed += 1

            return total_processed
        except Exception as e:
            print(f"[VOCFormat] Failed to remove category: {e}")
            return 0
