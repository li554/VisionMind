# SPDX-License-Identifier: MIT
import json
import os
from typing import List, Dict, Any, Optional
from core.backend.formats.base import AnnotationFormat, AnnotationData, SaveData, CategoryInfo, debug_enabled
from core.common.atomic_io import atomic_open


class LabelMeFormat(AnnotationFormat):
    """LabelMe 格式处理器"""

    EXTENSIONS = ['.json']

    @classmethod
    def _looks_like_labelme(cls, data: Any) -> bool:
        """判断已解析的 JSON 是否真的是 LabelMe 文档。

        不能只看是否是 dict 且带 shapes：同族新版应用写出的
        visionmind.annotation/2 文档同样带 shapes，但每个 shape 用
        geometry:{x,y,w,h} 表示、没有 points。误判会让 load 的 polygon
        分支对空点集求 min()，抛
        "ValueError: min() iterable argument is empty"，并把整份文件的标注
        一起丢掉。
        """
        if not isinstance(data, dict):
            return False
        if data.get('schemaVersion'):
            return False
        if 'annotations' in data:
            return False
        shapes = data.get('shapes')
        if not isinstance(shapes, list):
            return False
        for shape in shapes:
            if isinstance(shape, dict) and 'points' in shape:
                return True
        # 保存过但一个框都没画的合法 LabelMe 文件（shapes: []）也要认
        return not shapes

    @classmethod
    def can_load(cls, file_path: str) -> bool:
        """检查是否为LabelMe格式文件"""
        if os.path.splitext(file_path)[1].lower() != '.json':
            return False

        try:
            with open(file_path, 'r', encoding='utf-8-sig') as f:
                data = json.load(f)
            return cls._looks_like_labelme(data)
        except:
            return False

    @staticmethod
    def _clean_points(raw: Any) -> List[List[float]]:
        """把 labelme 的 points 清洗成 [[x, y], ...]；非法条目直接丢弃。

        返回值可能为空列表——调用方必须把它当作「这个 shape 无效」处理，
        而不是拿空序列去求 min()/max()。
        """
        if not isinstance(raw, (list, tuple)):
            return []
        cleaned: List[List[float]] = []
        for point in raw:
            if not isinstance(point, (list, tuple)) or len(point) < 2:
                continue
            try:
                cleaned.append([float(point[0]), float(point[1])])
            except (TypeError, ValueError):
                continue
        return cleaned

    @staticmethod
    def _normalize_description(raw: Any) -> str:
        """把顶层 imageAnnotations 归一化成一句描述文本。

        LabelMe 本身没有"图像描述"字段，不同工具会写成字符串、对象
        （{"description": ...}）或数组；读侧统一取第一条可用文本，
        保证"读得回来"而不是把形状丢掉。
        """
        if isinstance(raw, str):
            return raw.strip()
        if isinstance(raw, dict):
            for key in ("description", "caption", "text", "value"):
                text = raw.get(key)
                if isinstance(text, str) and text.strip():
                    return text.strip()
            for value in raw.values():
                text = LabelMeFormat._normalize_description(value)
                if text:
                    return text
            return ""
        if isinstance(raw, (list, tuple)):
            for item in raw:
                text = LabelMeFormat._normalize_description(item)
                if text:
                    return text
        return ""

    @staticmethod
    def _point_of(inst: Dict[str, Any]) -> Optional[List[float]]:
        """取关键点标注的 [x, y]；优先 points，其次用 bbox 中心。"""
        points = inst.get('points')
        if isinstance(points, (list, tuple)):
            for point in points:
                if isinstance(point, (list, tuple)) and len(point) >= 2:
                    try:
                        return [float(point[0]), float(point[1])]
                    except (TypeError, ValueError):
                        continue
        bbox = inst.get('bbox')
        if isinstance(bbox, (list, tuple)) and len(bbox) == 4:
            try:
                x, y, w, h = [float(v) for v in bbox]
                return [x + w / 2.0, y + h / 2.0]
            except (TypeError, ValueError):
                return None
        return None

    @classmethod
    def scan_categories(cls, dir_path: str) -> List[CategoryInfo]:
        """扫描LabelMe目录中所有标注文件，提取类别信息"""
        categories = []
        label_set = set()
        
        ann_dir = os.path.join(dir_path, "annotations")
        if not os.path.exists(ann_dir):
            ann_dir = dir_path
        
        try:
            for filename in os.listdir(ann_dir):
                if not filename.endswith('.json'):
                    continue
                
                filepath = os.path.join(ann_dir, filename)
                try:
                    with open(filepath, 'r', encoding='utf-8-sig') as f:
                        data = json.load(f)
                    
                    if not cls._looks_like_labelme(data):
                        continue
                    
                    for shape in data.get('shapes', []):
                        if not isinstance(shape, dict):
                            continue
                        label = shape.get('label')
                        if label:
                            label_set.add(label)
                except:
                    continue
            
            categories = [{"id": i, "name": label} for i, label in enumerate(sorted(label_set))]
        except Exception as e:
            print(f"[LabelMeFormat] Failed to scan categories: {e}")
        
        return categories

    @classmethod
    def load(cls, file_path: str, **kwargs) -> AnnotationData:
        """
        从LabelMe格式文件加载标注

        Args:
            file_path: LabelMe格式JSON文件路径
            **kwargs: 额外参数

        Returns:
            AnnotationData: 统一格式的标注数据
        """
        annotations: List[Dict[str, Any]] = []
        image_info: Dict[str, Any] = {}
        categories: List[Dict[str, Any]] = []
        # 图像级信息（顶层 flags / 图像描述）的默认值：提前返回与异常路径
        # 也必须能安全取用，因此必须在 try 之前初始化
        image_flags: Dict[str, Any] = {}
        description: Any = ""

        empty_meta = {"image_meta": {"flags": {}, "description": ""}}
        if not os.path.exists(file_path):
            return {"annotations": annotations, "image_info": image_info,
                    "categories": categories, **empty_meta}

        try:
            with open(file_path, 'r', encoding='utf-8-sig') as f:
                data = json.load(f)

            if not cls._looks_like_labelme(data):
                # 非 LabelMe 文档（如新版应用的 visionmind.annotation/2）：静默跳过，
                # 既不猜也不报错，更不改动原文件
                return {"annotations": annotations, "image_info": image_info,
                        "categories": categories, **empty_meta}

            image_info = {
                "filename": data.get("imagePath", os.path.basename(file_path).replace('.json', '.jpg')),
                "width": data.get("imageWidth", 0),
                "height": data.get("imageHeight", 0)
            }

            # 顶层图像级信息：整图 flags 与描述（图像分类/描述任务用，属于可选键）
            raw_flags = data.get('flags')
            image_flags = dict(raw_flags) if isinstance(raw_flags, dict) else {}
            description = cls._normalize_description(data.get('imageAnnotations'))

            dir_path = os.path.dirname(file_path)
            parent_dir = os.path.dirname(dir_path)
            categories = cls.get_or_create_categories(parent_dir)
            
            name_to_id = {cat["name"]: cat["id"] for cat in categories}

            shapes = data.get('shapes')
            if not isinstance(shapes, list):
                shapes = []

            skipped: List[str] = []
            for shape in shapes:
                if not isinstance(shape, dict):
                    skipped.append('shape 不是对象')
                    continue

                label = shape.get('label')
                shape_type = shape.get('shape_type') or 'polygon'
                points = cls._clean_points(shape.get('points'))
                if not points:
                    # 缺 points / 空点集 / 点格式非法：只跳过这一个被画坏的框，
                    # 绝不让整份文件的标注一起丢（历史缺陷：min() 空序列崩溃后
                    # 异常被 except 吞掉，整图标注退化为 0 个）
                    skipped.append('%s 无有效 points' % shape_type)
                    continue

                if shape_type == 'rectangle':
                    # rectangle类型：2个点 [[x1,y1],[x2,y2]]，或兼容4个点
                    if len(points) == 2:
                        (x1, y1), (x2, y2) = points[0], points[1]
                        bbox = [x1, y1, x2 - x1, y2 - y1]
                    elif len(points) == 4:
                        xs = [p[0] for p in points]
                        ys = [p[1] for p in points]
                        x1, y1 = min(xs), min(ys)
                        x2, y2 = max(xs), max(ys)
                        bbox = [x1, y1, x2 - x1, y2 - y1]
                    else:
                        skipped.append('rectangle 点数 %d 非法' % len(points))
                        continue
                    annotations.append({
                        'label': label,
                        'class_id': name_to_id.get(label, 0),
                        'bbox': bbox,
                        'polygons': [],
                        'shape_type': 'rectangle'
                    })
                elif shape_type == 'polygon':
                    # polygon类型：多边形点列表（包括旋转矩形4个点）
                    if len(points) < 3:
                        skipped.append('polygon 点数 %d 不足 3' % len(points))
                        continue
                    poly = [[p[0], p[1]] for p in points]
                    xs = [p[0] for p in poly]
                    ys = [p[1] for p in poly]
                    bbox = [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]
                    ann_dict = {
                        'label': label,
                        'class_id': name_to_id.get(label, 0),
                        'bbox': bbox,
                        'polygons': [poly],
                        'shape_type': 'polygon'
                    }
                    # 旋转矩形：4个点且不是轴对齐的，标记为rotation
                    if len(poly) == 4:
                        # 检查是否为轴对齐矩形（兼容旧数据中polygon存储的普通矩形）
                        is_axis_aligned = (abs(xs[1] - xs[0]) < 1 or abs(ys[1] - ys[0]) < 1 or
                                           (abs(poly[0][0] - poly[1][0]) < 1 and abs(poly[1][1] - poly[2][1]) < 1) or
                                           (abs(poly[0][1] - poly[1][1]) < 1 and abs(poly[1][0] - poly[2][0]) < 1))
                        if not is_axis_aligned:
                            ann_dict['shape_type'] = 'rotation'
                    annotations.append(ann_dict)
                elif shape_type == 'point':
                    # 关键点：一个 shape 承载一个点（labelme 约定 points=[[x, y]]）；
                    # bbox 置零尺寸以保持与 rectangle/polygon 相同的键结构
                    x, y = points[0]
                    annotations.append({
                        'label': label,
                        'class_id': name_to_id.get(label, 0),
                        'bbox': [x, y, 0.0, 0.0],
                        'polygons': [],
                        'points': [[x, y]],
                        'shape_type': 'point'
                    })
                else:
                    skipped.append('未知 shape_type: %s' % shape_type)

            if skipped and debug_enabled():
                print('[LabelMeFormat] %s 跳过 %d 个无效 shape: %s'
                      % (os.path.basename(file_path), len(skipped), '; '.join(skipped[:5])))

        except Exception as e:
            # 真正读不了（JSON 截断、编码/权限异常等）：不让调用方崩，但只在
            # 调试模式下输出，避免启动时刷屏；消息带文件名便于定位
            if debug_enabled():
                print('[LabelMeFormat] Failed to load %s: %s: %s'
                      % (os.path.basename(file_path), type(e).__name__, e))

        # 图像级信息用可选键暴露：老调用方只读 annotations/image_info/categories，
        # 不会被多出来的键影响；同时给一份聚合的 image_meta 便于新代码取用
        result = {"annotations": annotations, "image_info": image_info,
                  "categories": categories,
                  "image_meta": {"flags": image_flags, "description": description}}
        if image_flags:
            result["flags"] = dict(image_flags)
        if description:
            result["description"] = description
        return result

    @classmethod
    def save(cls, data: SaveData, output_path: str, **kwargs) -> None:
        """
        保存标注为LabelMe格式

        Args:
            data: 统一格式的保存数据
            output_path: 输出JSON文件路径
            **kwargs: 额外参数
        """
        annotations = data.get("annotations", [])
        image_info = data.get("image_info", {})
        categories = data.get("categories", [])

        img_w = image_info.get("width", 1920)
        img_h = image_info.get("height", 1080)
        image_filename = image_info.get("filename", os.path.basename(output_path).replace('.json', '.jpg'))

        label_to_id = {cat["name"]: cat["id"] for cat in categories} if categories else {}

        # 图像级信息：优先 data["image_meta"]，其次 kwargs（调用方两种传法都收）
        image_meta = data.get("image_meta") if isinstance(data, dict) else None
        if not isinstance(image_meta, dict):
            image_meta = {}
        image_flags = image_meta.get("flags")
        if not isinstance(image_flags, dict):
            # 兼容调用方直接放 data 顶层或走关键字参数两种传法
            image_flags = data.get("flags") if isinstance(data, dict) else None
        if not isinstance(image_flags, dict):
            image_flags = kwargs.get("flags")
        image_flags = dict(image_flags) if isinstance(image_flags, dict) else {}
        description = image_meta.get("description")
        if description is None and isinstance(data, dict):
            description = data.get("description")
        if description is None:
            description = kwargs.get("description")
        if isinstance(description, str):
            description = description.strip()

        shapes = []
        for inst in annotations:
            label = inst.get('label') or f"class_{inst.get('class_id', 0)}"
            polys = inst.get('polygons') or ([inst.get('polygon')] if inst.get('polygon') else [])
            inst_shape_type = inst.get('shape_type', '')

            # 关键点：points 是唯一权威表达，形状类型固定为 point（labelme 约定）
            point = cls._point_of(inst) if inst_shape_type == 'point' else None
            if point is not None:
                shapes.append({
                    "label": label,
                    "points": [[float(point[0]), float(point[1])]],
                    "group_id": None,
                    "shape_type": "point",
                    "flags": dict(inst.get('flags') or {})
                })
                continue

            # rectangle类型即使有polygons也使用bbox保存为rectangle格式（2个点）
            if polys and inst_shape_type == 'rectangle' and 'bbox' in inst:
                x, y, w, h = inst['bbox']
                shapes.append({
                    "label": label,
                    "points": [[float(x), float(y)], [float(x + w), float(y + h)]],
                    "group_id": None,
                    "shape_type": "rectangle",
                    "flags": {}
                })
            elif polys:
                for poly in polys:
                    if len(poly) < 3:
                        continue
                    points = [[float(p[0]), float(p[1])] for p in poly]
                    # 根据shape_type决定保存类型
                    # rotation → polygon（4个旋转点）
                    # polygon → polygon
                    # 其他（无polygons的bbox走elif分支）
                    shapes.append({
                        "label": label,
                        "points": points,
                        "group_id": None,
                        "shape_type": "polygon",
                        "flags": {}
                    })
            elif 'bbox' in inst:
                x, y, w, h = inst['bbox']
                # 有shape_type='rotation'标记且无polygons时，从task_mode推导
                if inst_shape_type == 'rotation' and 'task_mode' in kwargs and kwargs['task_mode'] == 'obb':
                    # OBB模式下bbox是轴对齐的，不保存为rotation
                    # 这种情况理论上不应出现（obb应有polygons）
                    points = [[x, y], [x + w, y], [x + w, y + h], [x, y + h]]
                    shapes.append({
                        "label": label,
                        "points": points,
                        "group_id": None,
                        "shape_type": "polygon",
                        "flags": {}
                    })
                else:
                    # 普通矩形框 → rectangle类型，2个点
                    shapes.append({
                        "label": label,
                        "points": [[float(x), float(y)], [float(x + w), float(y + h)]],
                        "group_id": None,
                        "shape_type": "rectangle",
                        "flags": {}
                    })

        labelme_data = {
            "version": "5.0.1",
            "flags": image_flags,
            "shapes": shapes,
            "imagePath": image_filename,
            "imageData": None,
            "imageHeight": img_h,
            "imageWidth": img_w
        }
        # 图像描述：字符串或对象都原样写入，读侧 _normalize_description 都能取回
        if description:
            labelme_data["imageAnnotations"] = description

        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        with atomic_open(output_path, 'w', encoding='utf-8') as f:
            json.dump(labelme_data, f, indent=2, ensure_ascii=False)

        if categories:
            dir_path = os.path.dirname(output_path)
            parent_dir = os.path.dirname(dir_path)
            cls.save_classes_txt(parent_dir, categories)

    @classmethod
    def update_category(cls, dir_path: str, old_label: str, new_label: str) -> int:
        """更新LabelMe目录中的所有标注文件的类别名称
        
        Args:
            dir_path: 标注文件所在目录（直接包含JSON文件的目录）
        """
        try:
            if not os.path.exists(dir_path):
                return 0
            
            total_processed = 0
            for filename in os.listdir(dir_path):
                if not filename.endswith('.json'):
                    continue

                filepath = os.path.join(dir_path, filename)
                try:
                    with open(filepath, 'r', encoding='utf-8-sig') as f:
                        data = json.load(f)

                    if 'annotations' in data:
                        continue

                    changed = False
                    for shape in data.get('shapes', []):
                        if shape.get('label') == old_label:
                            shape['label'] = new_label
                            changed = True

                    if changed:
                        with atomic_open(filepath, 'w', encoding='utf-8') as f:
                            json.dump(data, f, ensure_ascii=False, indent=2)
                        total_processed += 1
                except Exception as e:
                    pass

            return total_processed
        except Exception as e:
            print(f"[LabelMeFormat] Failed to update category: {e}")
            return 0

    @classmethod
    def remove_category(cls, dir_path: str, category_name: str) -> int:
        """从LabelMe目录中删除指定类别的所有标注
        
        Args:
            dir_path: 标注文件所在目录（直接包含JSON文件的目录）
        """
        try:
            if not os.path.exists(dir_path):
                return 0
            
            total_processed = 0
            for filename in os.listdir(dir_path):
                if not filename.endswith('.json'):
                    continue

                filepath = os.path.join(dir_path, filename)
                try:
                    with open(filepath, 'r', encoding='utf-8-sig') as f:
                        data = json.load(f)

                    if 'annotations' in data and 'categories' in data:
                        continue

                    original_count = len(data.get('shapes', []))
                    data['shapes'] = [s for s in data.get('shapes', []) if s.get('label') != category_name]
                    new_count = len(data['shapes'])

                    if new_count < original_count:
                        with atomic_open(filepath, 'w', encoding='utf-8') as f:
                            json.dump(data, f, ensure_ascii=False, indent=2)
                        total_processed += 1
                except Exception as e:
                    pass

            return total_processed
        except Exception as e:
            print(f"[LabelMeFormat] Failed to remove category: {e}")
            return 0
