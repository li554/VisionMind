# SPDX-License-Identifier: MIT
import os
import json
from typing import List, Dict, Any, Optional, Tuple

import cv2
import numpy as np

from core.common.image_utils import imread_unicode
from .core import default_model_for, example_predict
from .utils import (
    grid_concatenate_mode, copy_paste_mode, imwrite_unicode
)

# 调试产物（拼接调试图）默认不生成；显式设置 VISIONMIND_DEBUG_DUMP=1 时才写出 debug_output/
DEBUG_DUMP_ENV = "VISIONMIND_DEBUG_DUMP"


def debug_dump_enabled() -> bool:
    """是否保存调试产物。默认关闭，避免在运行目录生成 debug_output/。"""
    return os.environ.get(DEBUG_DUMP_ENV, "").strip().lower() in ("1", "true", "yes", "on")


def _debug_print_enabled() -> bool:
    """面向开发者的 DEBUG 控制台打印默认关闭（VISIONMIND_DEBUG=1 打开）。"""
    return os.environ.get("VISIONMIND_DEBUG", "").strip().lower() in ("1", "true", "yes", "on")


def _supports_reuse(model_type: str) -> bool:
    """模型是否支持 reuse 模式：注册表声明 supportsReuse=false 的改走 grid。"""
    if not model_type:
        return True
    try:
        from core.backend.models import get_registry
        info = get_registry().get(str(model_type)) or {}
    except Exception:  # noqa: BLE001
        return True
    return info.get("supportsReuse") is not False


def unified_inference(support_images=None, support_infos=None, query_images=None,
                      texts=None, bboxes=None, points=None, labels=None,
                      conf=0.5, model_type=None, rules=None, mode="reuse",
                      verbose=True, refine=True, smooth=False,
                      smooth_epsilon=0.001, img_size=640, geom_label=None,
                      predictor=None, **kwargs):
    """统一推理编排：文本 / 示例 / 普通模型三类输入走同一入口。

    - 示例模式: 传 support_images + support_infos（支持集），内部按 mode 分派 reuse/grid/copy_paste
    - 文本模式: 不传支持集，仅传 texts
    - 普通模型模式: 不传支持集，仅传 model_type（普通模型名，权重由 ModelFactory 解析）
    - predictor: 可选，传入 BaseSegmentor 实例（如 ExamplePredictor）时用该实例推理，
      便于服务端按模型隔离（默认 None 时沿用桌面端全局单例）
    返回列表的列表: all_results[i] 为第 i 张查询图像的推理结果列表。
    """
    model_type = model_type or default_model_for("example")
    predict_fn = predictor.predict if predictor is not None else example_predict
    if _debug_print_enabled():
        print(f"DEBUG: unified_inference called. model_type={model_type}, mode={mode}")
    query_images = query_images or []

    # 无支持集直通分支：文本 / 普通模型模式，逐图转发 example_predict
    if not support_images:
        if verbose:
            print(f"开始统一推理（无支持集）: 模型={model_type}, 图像数={len(query_images)}")
        all_results = []
        for q_image in query_images:
            if q_image is None:
                print("[unified_inference] 错误: 图像为空")
                continue
            results = predict_fn(
                q_image, bboxes=bboxes, points=points, labels=labels, texts=texts,
                conf=conf, model_type=model_type, geom_label=geom_label,
                refine=refine, smooth=smooth, smooth_epsilon=smooth_epsilon,
                img_size=img_size, **kwargs
            )
            all_results.append(results)
        return all_results

    if verbose:
        print(f"开始自动标注, 模式: {mode}")

    # 模型是否支持 reuse 由注册表声明（supportsReuse），不再按型号名写死
    if mode == "reuse" and not _supports_reuse(model_type):
        if verbose:
            print("[auto_annotate] 模型 %s 不支持 reuse 模式，将自动切换为 grid 模式处理" % model_type)
        mode = "grid"

    all_results = []
    for i, query_image in enumerate(query_images):
        if verbose:
            print(f"[auto_annotate] 处理查询图像 {i + 1}/{len(query_images)}")
        if query_image is None:
            print(f"[auto_annotate] 错误: 图像 {i} 为空")
            continue

        img_h, img_w = query_image.shape[:2]
        if verbose:
            print(f"[auto_annotate] 查询图像尺寸: {img_w}x{img_h}, 模式: {mode}, 模型: {model_type}")

        if mode == "grid":
            concat_img, adjusted_bboxes, img_regions = grid_concatenate_mode(
                query_image, support_images, support_infos["boxes"]
            )
        else:  # copy_paste：reuse 在模型层无独立复用接口时与 copy_paste 等价
            concat_img, adjusted_bboxes, img_regions = copy_paste_mode(
                query_image, support_images, support_infos["boxes"]
            )

        # 拼接调试图仅用于排查坐标问题，默认不生成；需要时设置 VISIONMIND_DEBUG_DUMP=1
        if verbose and debug_dump_enabled():
            debug_dir = os.path.join(os.getcwd(), "debug_output")
            os.makedirs(debug_dir, exist_ok=True)
            debug_path = os.path.join(debug_dir, f"debug_concat_{mode}_{i}.jpg")
            # 在拼接图上画出提示框，确认坐标是否正确
            debug_vis = concat_img.copy()
            for bbox in adjusted_bboxes:
                x, y, w, h = bbox
                cv2.rectangle(debug_vis, (int(x), int(y)), (int(x+w), int(y+h)), (0, 255, 0), 2)
            imwrite_unicode(debug_path, debug_vis)
            print(f"[auto_annotate] 已保存拼接调试图: {debug_path}")

        if verbose:
            print(f"[auto_annotate] 正在进行拼接模式({mode})推理，拼接图尺寸: {concat_img.shape[1]}x{concat_img.shape[0]}, 提示框数: {len(adjusted_bboxes)}")

        # 示例模式只使用示例图与示例框作为视觉证据；类别名和规则文本不能
        # 偷换成 SAM3 的开放词表 prompt（那是 text 模式，不是示例推理）。
        results = predict_fn(
            concat_img, bboxes=adjusted_bboxes, texts=None, model_type=model_type,
            refine=refine, smooth=smooth, smooth_epsilon=smooth_epsilon,
            img_size=img_size, region=[0, 0, query_image.shape[1], query_image.shape[0]],
        )
        all_results.append(results)

        if verbose:
            if results and len(results) > 0:
                polygons = results[0].payload.get("polygons")
                num_polygons = len(polygons) if polygons is not None else 0
                print(f"[auto_annotate] 模型原始推理完成，检测到目标数：{num_polygons}")
            else:
                print(f"[auto_annotate] 模型原始推理完成，未返回任何结果")

    return all_results


def prepare_support_sets(support_paths, read_image_fn=None):
    """
    准备示例推理的支持集数据
    
    从支持集文件夹中读取 info.json 和图像，提取标注信息，
    计算统计规则（平均面积、宽高比、中心点），供 unified_inference 使用。
    
    Args:
        support_paths: 支持集路径列表（每个路径指向一个包含 info.json 的文件夹）
        read_image_fn: 图像读取函数，默认使用 imread_unicode
    
    Returns:
        tuple: (support_images, support_infos, support_rules)
            - support_images: 支持集图像列表
            - support_infos: dict，包含 boxes 和 polygons
            - support_rules: dict，包含 avg_area, avg_width, avg_height, avg_aspect_ratio, image_size
        （示例统计仅为界面参考值；过滤规则已全部改为绝对阈值，不再依赖这些统计）
        如果失败返回 (None, None, None)
    """
    if read_image_fn is None:
        read_image_fn = imread_unicode

    support_infos = {"boxes": [], "polygons": []}
    support_images = []
    all_bboxes = []
    all_polygons = []
    all_areas = []
    all_widths = []
    all_heights = []
    all_aspect_ratios = []
    image_sizes = []

    for support_path in support_paths:
        info_path = os.path.join(support_path, "info.json")
        if not os.path.exists(info_path):
            continue

        with open(info_path, 'r', encoding='utf-8-sig') as f:
            info = json.load(f)

        # 确定要读取的图像路径
        if info.get('is_sliced') and 'slice' in info:
            image_path = info['slice']['image_path']
        else:
            image_path = info['image_path']

        # 读取支持集图像
        support_img = read_image_fn(image_path)
        if support_img is None:
            continue
        support_images.append(support_img)
        image_sizes.append((support_img.shape[1], support_img.shape[0]))

        # 提取标注信息
        # 如果是切片模式，优先使用 slice 中的标注信息
        if info.get('is_sliced') and 'slice' in info:
            slice_info = info['slice']
            # 使用调整后的标注（相对于切片坐标）
            bbox = slice_info.get('slice_bbox')
            polygons = slice_info.get('slice_polygons', [])
        else:
            annotation = info.get('annotation', {})
            bbox = annotation.get('bbox')
            polygons = annotation.get('polygons', [])

        if bbox:
            all_bboxes.append([bbox])
            # 计算面积和宽高比
            x, y, w, h = bbox
            area = w * h
            all_areas.append(area)
            all_widths.append(w)
            all_heights.append(h)
            aspect_ratio = w / h if h > 0 else 1.0
            all_aspect_ratios.append(aspect_ratio)
        else:
            all_bboxes.append([])

        all_polygons.append(polygons if polygons else [])

    if not support_images:
        return (None, None, None)

    support_infos["boxes"] = all_bboxes
    support_infos["polygons"] = all_polygons

    # 计算支持集参考统计（仅供智能调参界面展示参考值，不再参与规则过滤）
    support_rules = {}
    if all_areas:
        support_rules["avg_area"] = sum(all_areas) / len(all_areas)
        support_rules["avg_width"] = sum(all_widths) / len(all_widths)
        support_rules["avg_height"] = sum(all_heights) / len(all_heights)
        support_rules["avg_aspect_ratio"] = sum(all_aspect_ratios) / len(all_aspect_ratios)
        support_rules["image_size"] = image_sizes[0] if image_sizes else None

    return (support_images, support_infos, support_rules)
