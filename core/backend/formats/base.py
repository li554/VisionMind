# SPDX-License-Identifier: MIT
from abc import ABC, abstractmethod
from typing import List, Dict, Any, Optional, TypedDict
import logging
import os
import time

from core.common.atomic_io import atomic_open

_log = logging.getLogger(__name__)


def debug_enabled() -> bool:
    """是否开启调试输出（与 Config.DEBUG 同源，但不引入配置文件的导入副作用）。"""
    return os.environ.get("VISIONMIND_DEBUG", "").strip().lower() in ("1", "true", "yes", "on")


#: 只有 labelme 能表达的标注形状：COCO/VOC/YOLO 没有对应字段，导出时会丢弃
UNSUPPORTED_SHAPE_TYPES = ("point",)


def exportable_shapes(annotations, fmt: str):
    """过滤掉 `fmt` 表达不了的标注，并在丢弃时打印一次汇总。

    形状（point，bbox 记作 [x, y, 0, 0]）与图像级标注（分类/描述）都不属于
    框/多边形，导出成 COCO/VOC/YOLO 只会得到 0 尺寸的垃圾框，因此这里统一
    跳过并提示一次；需要保留这些信息请导出 labelme 格式。
    """
    kept, skipped = [], {}
    for inst in annotations or []:
        if not isinstance(inst, dict):
            continue
        shape_type = str(inst.get("shape_type") or "").strip().lower()
        has_polygon = bool(inst.get("polygons") or inst.get("polygon") or
                           len(inst.get("points") or []) >= 3)
        empty_box = False
        bbox = inst.get("bbox") or []
        try:
            empty_box = len(bbox) < 4 or float(bbox[2]) <= 0 or float(bbox[3]) <= 0
        except (TypeError, ValueError):
            empty_box = True
        if shape_type in UNSUPPORTED_SHAPE_TYPES or (empty_box and not has_polygon):
            key = shape_type or "无 shape_type"
            skipped[key] = skipped.get(key, 0) + 1
            continue
        kept.append(inst)
    if skipped:
        print("[%s] 有 %d 个标注无法用本格式表达，已跳过: %s（关键点/图像级标注请改用 labelme 格式）" %
              (fmt.upper(), sum(skipped.values()),
               ", ".join("%s×%d" % (k, v) for k, v in sorted(skipped.items()))))
    return kept


class ImageInfo(TypedDict, total=False):
    """图像信息"""
    filename: str
    width: int
    height: int
    id: int


class CategoryInfo(TypedDict, total=False):
    """类别信息"""
    id: int
    name: str


class AnnotationData(TypedDict, total=False):
    """标注数据统一格式"""
    annotations: List[Dict[str, Any]]
    image_info: ImageInfo
    categories: List[CategoryInfo]


class SaveData(TypedDict, total=False):
    """保存数据统一格式"""
    annotations: List[Dict[str, Any]]
    image_info: ImageInfo
    categories: List[CategoryInfo]


class AnnotationFormat(ABC):
    """标注格式基类，定义统一的 load 和 save 接口

    落盘粒度由 SCOPE 声明：
    - "image"（默认）：每张图一个标注文件，走 save()。
    - "dataset"：整个划分（train/val/test）合并成一个文件，必须额外实现
      save_dataset(annotations_by_image, output_path, categories, image_info, info=None)，
      其中 annotations_by_image 为 {图片名: [标注条目, ...]}。版本导出按此约定调用，
      未实现时直接报错，而不是静默写出错误格式。
    """
    
    EXTENSIONS: List[str] = []
    CLASSES_FILE: str = "classes.txt"

    #: 落盘粒度："image" 每张图一个标注文件（默认），"dataset" 整个划分合并成一个
    SCOPE: str = "image"
    #: SCOPE == "dataset" 时的固定文件名；留空则回落到 "<format_id>.json"
    OUTPUT_FILENAME: str = ""
    
    @classmethod
    @abstractmethod
    def load(cls, file_path: str, **kwargs) -> AnnotationData:
        """
        从文件加载标注
        
        Args:
            file_path: 标注文件路径
            **kwargs: 额外参数
                - image_path: 图像文件路径（用于获取图像尺寸和匹配）
        
        Returns:
            AnnotationData: 统一格式的标注数据
            {
                "annotations": [
                    {
                        "label": str,           # 类别名称
                        "class_id": int,        # 类别ID（可选）
                        "bbox": [x, y, w, h],   # 边界框（可选）
                        "polygons": [[x,y],...],# 多边形点列表（可选）
                        "mask": np.ndarray,     # 掩码（可选）
                        "conf": float,          # 置信度（可选）
                    },
                    ...
                ],
                "image_info": {
                    "filename": str,
                    "width": int,
                    "height": int,
                    "id": int  # 可选，用于COCO格式
                },
                "categories": [  # 可选
                    {"id": int, "name": str},
                    ...
                ]
            }
        """
        pass
    
    @classmethod
    @abstractmethod
    def save(cls, data: SaveData, output_path: str, **kwargs) -> None:
        """
        保存标注到文件
        
        Args:
            data: 统一格式的保存数据
            {
                "annotations": [...],
                "image_info": {
                    "filename": str,
                    "width": int,
                    "height": int
                },
                "categories": [
                    {"id": int, "name": str},
                    ...
                ]
            }
            output_path: 输出文件路径
            **kwargs: 额外参数
                - mode: 任务模式 ('det', 'seg', 'obb')
        """
        pass
    
    @classmethod
    @abstractmethod
    def scan_categories(cls, dir_path: str) -> List[CategoryInfo]:
        """
        扫描目录中所有标注文件，提取类别信息
        
        Args:
            dir_path: 目录路径
            
        Returns:
            类别列表 [{"id": int, "name": str}, ...]
        """
        pass
    
    @classmethod
    def can_load(cls, file_path: str) -> bool:
        """检查是否可以加载该文件格式"""
        return False
    
    @classmethod
    def get_extensions(cls) -> List[str]:
        """获取支持的文件扩展名列表"""
        return cls.EXTENSIONS
    
    @classmethod
    def load_classes_txt(cls, dir_path: str) -> List[CategoryInfo]:
        """
        从目录中加载 classes.txt 文件
        
        Args:
            dir_path: 目录路径
            
        Returns:
            类别列表 [{"id": int, "name": str}, ...]，如果文件不存在则返回空列表
        """
        classes_path = os.path.join(dir_path, cls.CLASSES_FILE)
        if not os.path.exists(classes_path):
            return []
        
        try:
            with open(classes_path, 'r', encoding='utf-8') as f:
                lines = f.readlines()
            
            categories = []
            for i, line in enumerate(lines):
                name = line.strip()
                if name:
                    categories.append({"id": i, "name": name})
            return categories
        except Exception as e:
            print(f"[{cls.__name__}] Failed to load classes.txt: {e}")
            return []
    
    @classmethod
    def save_classes_txt(cls, dir_path: str, categories: List[CategoryInfo]) -> None:
        """
        保存类别到 classes.txt 文件
        
        Args:
            dir_path: 目录路径
            categories: 类别列表 [{"id": int, "name": str}, ...]
        """
        if not categories:
            return
        
        classes_path = os.path.join(dir_path, cls.CLASSES_FILE)
        try:
            os.makedirs(dir_path, exist_ok=True)
            sorted_categories = sorted(categories, key=lambda x: x.get("id", 0))
            with atomic_open(classes_path, 'w', encoding='utf-8') as f:
                for cat in sorted_categories:
                    f.write(f"{cat.get('name', '')}\n")
        except Exception as e:  # noqa: BLE001
            # 写不进去不是致命错：调用方仍能用扫描结果，但必须留痕，
            # 否则会退化成「每个文件重扫一遍目录」的 O(n²) 而无人察觉。
            _log.warning("[%s] classes.txt 写入失败（本次仍用扫描结果）: %s",
                         cls.__name__, e)
    
    #: classes.txt 缺失时 scan_categories 的结果缓存：key -> (过期时刻, 类别)
    _categories_memo: Dict[str, tuple] = {}
    _categories_memo_ttl = 60.0

    @classmethod
    def get_or_create_categories(cls, dir_path: str) -> List[CategoryInfo]:
        """
        获取类别列表：优先从 classes.txt 加载，如果不存在则扫描标注文件并生成

        classes.txt 不存在时每次调用都要扫一遍标注目录。导入流程对每个图片都会
        调到这里，若 classes.txt 又写不进去（只读数据集 / 权限不足），就退化成
        O(n²)：VOC2012 的 17125 个 XML × 17125 次调用 ≈ 2.9 亿次解析。因此给
        扫描结果加 60 秒 memo；classes.txt 一旦存在就优先走它，memo 自然失效。
        """
        categories = cls.load_classes_txt(dir_path)
        if categories:
            return categories

        key = "%s|%s" % (cls.__name__, os.path.normcase(os.path.abspath(dir_path)))
        now = time.monotonic()
        memo = AnnotationFormat._categories_memo
        hit = memo.get(key)
        if hit is not None and hit[0] > now:
            return [dict(c) for c in hit[1]]

        categories = cls.scan_categories(dir_path)
        if categories:
            cls.save_classes_txt(dir_path, categories)
        memo[key] = (now + cls._categories_memo_ttl, [dict(c) for c in categories])
        if len(memo) > 64:
            for stale in [k for k, v in memo.items() if v[0] <= now]:
                memo.pop(stale, None)
        return categories
    
    @classmethod
    def update_category(cls, dir_path: str, old_label: str, new_label: str) -> int:
        """
        更新目录中所有标注文件的类别名称

        Args:
            dir_path: 目录路径
            old_label: 旧类别名称
            new_label: 新类别名称

        Returns:
            处理的文件数量
        """
        return 0

    @classmethod
    def remove_category(cls, dir_path: str, category_name: str) -> int:
        """
        从目录中删除指定类别的所有标注

        Args:
            dir_path: 目录路径
            category_name: 要删除的类别名称

        Returns:
            处理的文件数量
        """
        return 0
