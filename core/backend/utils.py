# SPDX-License-Identifier: MIT
import json
import os
import time
from typing import List, Dict, Any, Tuple, Optional

import cv2
import numpy as np
import requests
from tqdm import tqdm

from core.common.model_output import ModelOutput


def imread_unicode(path: str, flags: int = cv2.IMREAD_COLOR) -> Optional[np.ndarray]:
    """读取图像，支持中文路径"""
    try:
        data = np.fromfile(path, dtype=np.uint8)
        image = cv2.imdecode(data, flags)
        return image
    except Exception as e:
        print(f"[imread_unicode] Failed to read image {path}: {e}")
        return None

def imwrite_unicode(path: str, image: np.ndarray, params: list = None,
                    ext: str = None) -> bool:
    """保存图像，支持中文路径。

    `ext` 用于显式指定编码格式（如 '.png'）。原子写入时临时文件的扩展名结尾与
    目标不同（见 core/common/atomic_io.py），此时必须显式传入 ext，因为本函数
    默认用路径扩展名推断格式。
    """
    try:
        ext = (ext or os.path.splitext(path)[1]).lower()
        if ext in ['.jpg', '.jpeg']:
            encode_param = cv2.IMWRITE_JPEG_QUALITY
            quality = 95
            if params and len(params) >= 2:
                quality = params[1]
            success, buffer = cv2.imencode(ext, image, [encode_param, quality])
        elif ext == '.png':
            encode_param = cv2.IMWRITE_PNG_COMPRESSION
            compression = 3
            if params and len(params) >= 2:
                compression = params[1]
            success, buffer = cv2.imencode(ext, image, [encode_param, compression])
        else:
            success, buffer = cv2.imencode(ext, image)
        
        if success:
            buffer.tofile(path)
            return True
        return False
    except Exception as e:
        print(f"[imwrite_unicode] Failed to write image {path}: {e}")
        return False

class _DownloadCancelled(Exception):
    """内部信号：调用方通过 cancel_check 主动取消下载（保留 .part 供续传）。"""


def download_file(url, save_path, retries: int = 3, timeout: int = 60,
                  cancel_check=None) -> bool:
    """下载文件到 save_path，支持重试、断点续传与主动取消，并显示进度条。

    先写入 `save_path + '.part'`，全部完成后原子重命名为 save_path；失败或取消时
    保留 `.part` 供下次续传。因此 save_path 一旦存在即为完整文件，不会出现半截文件。

    `cancel_check`：可选无参回调，返回 True 时中断下载（视为暂停，返回 False），
    用于模型管理页"暂停"——与失败同样保留 .part，下次继续。
    """
    filename = os.path.basename(save_path)
    parent = os.path.dirname(os.path.abspath(save_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    part_path = save_path + ".part"

    last_err = None
    for attempt in range(1, retries + 1):
        if cancel_check is not None and cancel_check():
            print(f"[download] {filename} 已暂停，保留 .part 待续传")
            return False
        try:
            downloaded = os.path.getsize(part_path) if os.path.exists(part_path) else 0
            headers = {"Range": f"bytes={downloaded}-"} if downloaded > 0 else {}
            print(f"[download] 正在下载 {filename}（第 {attempt}/{retries} 次，已有 {downloaded} 字节）...")
            response = requests.get(url, stream=True, timeout=timeout, headers=headers)
            if response.status_code == 416:
                # 请求范围越界，说明 .part 已包含完整内容
                os.replace(part_path, save_path)
                print(f"[download] {filename} 已完整，跳过下载")
                return True
            response.raise_for_status()

            # 仅当服务端返回 206 时才续写，否则重头写，避免文件损坏
            mode = "ab" if downloaded > 0 and response.status_code == 206 else "wb"
            if mode == "wb":
                downloaded = 0
            content_length = int(response.headers.get("content-length", 0))
            total = (content_length + downloaded) if content_length else None

            with open(part_path, mode) as f, tqdm(
                desc=filename,
                total=total,
                initial=downloaded,
                unit="iB",
                unit_scale=True,
                unit_divisor=1024,
            ) as bar:
                for data in response.iter_content(1024 * 64):
                    if cancel_check is not None and cancel_check():
                        raise _DownloadCancelled()
                    f.write(data)
                    bar.update(len(data))
            os.replace(part_path, save_path)
            print(f"[download] {filename} 下载完成")
            return True
        except _DownloadCancelled:
            print(f"[download] {filename} 已暂停，保留 .part 待续传")
            return False
        except Exception as e:
            last_err = e
            print(f"[download] {filename} 第 {attempt} 次下载失败: {e}")
            if attempt < retries and not (cancel_check and cancel_check()):
                # packaging-plan §10：5xx / 超时 / 连接重置退避 1s / 2s / 4s
                time.sleep(2 ** (attempt - 1))

    print(f"[download] {filename} 下载失败: {last_err}")
    return False

def generate_distinct_colors(n):
    """生成n个视觉上区分明显的颜色"""
    if n <= 0:
        return []
    
    colors = []
    predefined_colors = [
        [255, 0, 0], [0, 255, 0], [0, 0, 255], [255, 255, 0],
        [255, 0, 255], [0, 255, 255], [255, 165, 0], [128, 0, 128],
    ]
    
    if n <= len(predefined_colors):
        return predefined_colors[:n]
    
    for i in range(n):
        hue = int(i * (180 / n))
        saturation = 200 + (i % 3) * 20 if (i % 3) != 0 else 255
        value = 200 + (i % 2) * 50 if (i % 2) != 0 else 255
        saturation = min(saturation, 255)
        value = min(value, 255)
        hsv = np.array([[[hue, saturation, value]]], dtype=np.uint8)
        rgb = cv2.cvtColor(hsv, cv2.COLOR_HSV2RGB)[0][0]
        colors.append(rgb.tolist())
    
    return colors

def create_class_colored_mask(instances: List[Dict[str, Any]], image_shape: Tuple, num_classes: int = 80) -> np.ndarray:
    """按类别着色的多类别语义分割掩码，使用 polygons"""
    if not instances:
        return np.zeros((*image_shape[:2], 3), dtype=np.uint8)
    
    colored_mask = np.zeros((*image_shape[:2], 3), dtype=np.uint8)
    class_colors = generate_distinct_colors(num_classes)
    
    for inst in instances:
        class_id = inst.get('class_id', 0)
        color = class_colors[class_id % num_classes]
        
        if 'polygons' in inst and inst['polygons']:
            for poly in inst['polygons']:
                pts = np.array(poly, dtype=np.int32).reshape((-1, 1, 2))
                cv2.fillPoly(colored_mask, [pts], color)
        
    return colored_mask

def create_visualization(image: np.ndarray, instances: List[Dict[str, Any]], alpha: float = 0.5) -> np.ndarray:
    """在原图上叠加掩码进行可视化渲染"""
    if not instances:
        return image.copy()
    
    overlay = image.copy()
    colored_mask = create_class_colored_mask(instances, image.shape)
    
    mask_indices = np.any(colored_mask > 0, axis=-1)
    
    overlay[mask_indices] = cv2.addWeighted(image[mask_indices], 1 - alpha, colored_mask[mask_indices], alpha, 0)
    
    for inst in instances:
        color = generate_distinct_colors(80)[inst.get('class_id', 0) % 80]
        
        if 'polygons' in inst and inst['polygons']:
            poly = inst['polygons'][0]
            if len(poly) >= 4:
                pts = np.array(poly, dtype=np.int32).reshape((-1, 1, 2))
                cv2.polylines(overlay, [pts], True, color, 2)
            else:
                x, y, w, h = inst['bbox']
                cv2.rectangle(overlay, (x, y), (x + w, y + h), color, 2)
        else:
            x, y, w, h = inst['bbox']
            cv2.rectangle(overlay, (x, y), (x + w, y + h), color, 2)
        
    return overlay

def merge_multi_contours(contours: List[np.ndarray]) -> np.ndarray:
    """
    将多个分离的轮廓合并为一个单一的多边形点集。
    使用桥接技术：寻找最近点对并插入路径，不增加额外面积。
    优化版本：使用简化轮廓和空间索引加速最近邻搜索。
    """
    if not contours:
        return np.array([], dtype=np.float32)
    if len(contours) == 1:
        return contours[0].reshape(-1, 2).astype(np.float32)

    simplified_contours = []
    for c in contours:
        pts = c.reshape(-1, 2)
        if len(pts) > 100:
            perimeter = cv2.arcLength(c, True)
            epsilon = 0.002 * perimeter
            approx = cv2.approxPolyDP(c, epsilon, True)
            simplified_contours.append(approx.reshape(-1, 2))
        else:
            simplified_contours.append(pts)

    main_poly = simplified_contours[0].tolist()
    others = [c.tolist() for c in simplified_contours[1:]]

    while others:
        min_dist = float('inf')
        best_pair = None

        main_pts = np.array(main_poly)
        
        for o_idx, other in enumerate(others):
            other_pts = np.array(other)
            
            for i in range(0, len(main_poly), max(1, len(main_poly) // 20)):
                p1 = main_poly[i]
                diffs = other_pts - p1
                dists = np.sum(diffs ** 2, axis=1)
                j = np.argmin(dists)
                dist = dists[j]
                
                if dist < min_dist:
                    min_dist = dist
                    best_pair = (i, j, o_idx)

        if best_pair:
            m_idx, o_idx, other_list_idx = best_pair
            other = others.pop(other_list_idx)
            
            rotated_other = other[o_idx:] + other[:o_idx+1]
            new_poly = main_poly[:m_idx+1] + rotated_other + main_poly[m_idx:]
            main_poly = new_poly

    return np.array(main_poly, dtype=np.float32)

def create_colored_combined_mask(masks: List[np.ndarray], image_shape: Tuple) -> np.ndarray:
    """创建彩色合并掩码，为每个实例分配不同颜色"""
    if not masks:
        return np.zeros((*image_shape[:2], 3), dtype=np.uint8)

    colored_combined_mask = np.zeros((*image_shape[:2], 3), dtype=np.uint8)
    colors = generate_distinct_colors(len(masks))

    for j, (mask, color) in enumerate(zip(masks, colors)):
        colored_instance = np.zeros_like(colored_combined_mask)
        colored_instance[mask > 0] = color
        colored_combined_mask = np.where(mask[..., None] > 0, colored_instance, colored_combined_mask)

    return colored_combined_mask

def apply_rules(instances: List[Dict[str, Any]], rules: Optional[Dict[str, Any]] = None,
                support_info: Optional[Dict[str, Any]] = None,
                image: Optional[np.ndarray] = None) -> List[Dict[str, Any]]:
    """根据规则过滤实例（全部为绝对值规则）

    规则「启用」由字段是否存在决定，字段值一律为绝对范围：
        - conf_threshold:    置信度下限 (0~1)
        - max_instances:     最大保留数量（按 conf 降序截断）
        - area_range:        面积范围 [min, max]，单位：像素²
        - width_range:       宽度范围 [min, max]，单位：像素
        - height_range:      高度范围 [min, max]，单位：像素
        - aspect_ratio_range: 宽高比 W/H 范围 [min, max]，绝对比值
        - gray_range:        区域平均灰度范围 [min, max] (0~255)

    Args:
        instances: 实例列表
        rules: 过滤规则字典
        support_info: 旧版「相对参考示例」过滤用的参考信息；绝对规则不再使用，
            保留参数仅为兼容既有调用方
        image: 原始图像（灰度过滤需要）
    """
    if rules is None:
        rules = {}

    for inst in instances:
        has_polygons = 'polygons' in inst and inst['polygons'] and len(inst['polygons']) > 0

        if has_polygons:
            all_polys = []
            for p in inst['polygons']:
                pts = np.array(p, dtype=np.int32).reshape((-1, 1, 2))
                all_polys.append(pts)

            poly_areas = [cv2.contourArea(p) for p in all_polys]
            if poly_areas:
                inst['bbox'] = cv2.boundingRect(np.vstack(all_polys))
                inst['bbox'] = [int(inst['bbox'][0]), int(inst['bbox'][1]), int(inst['bbox'][2]), int(inst['bbox'][3])]
                inst['_calc_area'] = sum(poly_areas)
        else:
            inst['bbox'] = [0, 0, 0, 0]
            inst['_calc_area'] = 0

    filtered = [i for i in instances if i.get('_calc_area', 0) > 0 and i.get('bbox', [0,0,0,0])[2] >= 2]

    conf_thres = rules.get('conf_threshold', rules.get('conf_thres'))
    if conf_thres is not None:
        filtered = [i for i in filtered if i.get('conf', 1.0) >= conf_thres]

    if 'area_range' in rules:
        l, h = rules['area_range']
        filtered = [i for i in filtered if l <= i['_calc_area'] <= h]

    if 'width_range' in rules:
        l, h = rules['width_range']
        filtered = [i for i in filtered if l <= i['bbox'][2] <= h]

    if 'height_range' in rules:
        l, h = rules['height_range']
        filtered = [i for i in filtered if l <= i['bbox'][3] <= h]

    if 'aspect_ratio_range' in rules:
        l, h = rules['aspect_ratio_range']
        filtered = [i for i in filtered
                    if l <= (i['bbox'][2] / i['bbox'][3] if i['bbox'][3] else 0) <= h]

    if 'gray_range' in rules:
        l, h = rules['gray_range']
        if image is not None:
            gray_image = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if len(image.shape) == 3 else image
            img_h, img_w = gray_image.shape[:2]
            new_filtered = []
            for i in filtered:
                x, y, w, ht = i['bbox']
                x1, y1 = max(0, int(x)), max(0, int(y))
                x2, y2 = min(img_w, int(x + w)), min(img_h, int(y + ht))
                if x2 <= x1 or y2 <= y1:
                    continue
                region = gray_image[y1:y2, x1:x2]
                # 若有多边形，仅计算多边形内的灰度均值
                has_polys = 'polygons' in i and i['polygons'] and len(i['polygons']) > 0
                if has_polys:
                    mask = np.zeros((y2 - y1, x2 - x1), dtype=np.uint8)
                    for poly in i['polygons']:
                        pts = np.array(poly, dtype=np.int32).reshape((-1, 1, 2))
                        pts_shifted = pts - np.array([[[x1, y1]]])
                        cv2.fillPoly(mask, [pts_shifted], 255)
                    if np.any(mask > 0):
                        avg_gray = float(np.mean(region[mask > 0]))
                    else:
                        avg_gray = float(np.mean(region))
                else:
                    avg_gray = float(np.mean(region))
                if l <= avg_gray <= h:
                    new_filtered.append(i)
            filtered = new_filtered

    if 'max_instances' in rules:
        filtered.sort(key=lambda x: x.get('conf', 0), reverse=True)
        filtered = filtered[:rules['max_instances']]

    for i in filtered:
        if '_calc_area' in i: del i['_calc_area']

    return filtered

def create_grid_from_images(images: List[np.ndarray], 
                            bboxes_list: Optional[List[List[List[int]]]] = None,
                            target_width: Optional[int] = None,
                            first_at_top_left: bool = False) -> Tuple[np.ndarray, List[List[int]], List[Tuple[int, int, int, int]]]:
    """更紧凑的图像拼接函数（最小面积方式）"""
    if not images:
        return np.zeros((0, 0, 3), dtype=np.uint8), [], []
        
    indexed_images = []
    for i, img in enumerate(images):
        h, w = img.shape[:2]
        indexed_images.append({
            'index': i,
            'img': img,
            'h': h,
            'w': w,
            'bboxes': bboxes_list[i] if bboxes_list and i < len(bboxes_list) else []
        })
    
    if first_at_top_left:
        anchor = indexed_images[0]
        others = indexed_images[1:]
        others.sort(key=lambda x: x['h'], reverse=True)
        to_pack = others
    else:
        indexed_images.sort(key=lambda x: x['h'], reverse=True)
        anchor = None
        to_pack = indexed_images

    max_single_w = max(item['w'] for item in indexed_images)
    
    if target_width is None:
        total_area = sum(item['h'] * item['w'] for item in indexed_images)
        ideal_side = int(np.sqrt(total_area))
        target_width = max(ideal_side, max_single_w)
        
        if first_at_top_left:
            target_width = max(target_width, indexed_images[0]['w'])

    best_rows = []
    best_ratio_diff = float('inf')
    
    search_step = max(10, max_single_w // 4)
    search_range = [target_width + i * search_step for i in range(5)]
    
    for trial_w in search_range:
        current_rows = []
        if first_at_top_left:
            current_rows.append({'h': anchor['h'], 'w': anchor['w'], 'items': [anchor]})
        
        for item in to_pack:
            placed = False
            for row in current_rows:
                if row['w'] + item['w'] <= trial_w:
                    row['items'].append(item)
                    row['w'] += item['w']
                    if item['h'] > row['h']: row['h'] = item['h']
                    placed = True
                    break
            if not placed:
                current_rows.append({'h': item['h'], 'w': item['w'], 'items': [item]})
        
        cur_h = sum(r['h'] for r in current_rows)
        cur_w = max(r['w'] for r in current_rows)
        ratio = cur_w / cur_h if cur_h > 0 else 1
        diff = abs(ratio - 1.0)
        
        if diff < best_ratio_diff:
            best_ratio_diff = diff
            best_rows = current_rows
            if diff < 0.05: break
            
    rows = best_rows
    
    final_w = max(row['w'] for row in rows)
    final_h = sum(row['h'] for row in rows)
    
    grid_img = np.zeros((final_h, final_w, 3), dtype=np.uint8)
    adjusted_bboxes = []
    regions = [None] * len(images)
    
    current_y = 0
    for row in rows:
        current_x = 0
        for item in row['items']:
            h, w = item['h'], item['w']
            grid_img[current_y:current_y + h, current_x:current_x + w] = item['img']
            
            regions[item['index']] = (current_x, current_y, w, h)
            
            for bbox in item['bboxes']:
                bx, by, bw, bh = bbox
                adjusted_bboxes.append([bx + current_x, by + current_y, bw, bh])
            
            current_x += w
        current_y += row['h']
                
    return grid_img, adjusted_bboxes, regions

def grid_concatenate_mode(query_image: np.ndarray,
                          support_images: List[np.ndarray],
                          support_bboxes: List[List[List[int]]]) -> Tuple[np.ndarray, List[List[int]], List[Tuple[int, int, int, int]]]:
    """网格拼接模式：将查询图像和支持图像拼接成一张图片"""
    all_images = [query_image] + support_images
    support_bboxes.insert(0, [])
    return create_grid_from_images(all_images, support_bboxes, first_at_top_left=True)

def copy_paste_mode(query_image: np.ndarray,
                    support_images: List[np.ndarray],
                    support_bboxes: List[List[List[int]]],
                    pad_ratio: float = 0.30) -> Tuple[np.ndarray, List[List[int]], List[Tuple[int, int, int, int]]]:
    """复制粘贴模式"""
    obj_regions = []
    obj_bboxes_list = []
    
    for i, bboxes in enumerate(support_bboxes):
        img = support_images[i]
        for bbox in bboxes:
            x, y, w, h = bbox
            
            pad_w = int(w * pad_ratio)
            pad_h = int(h * pad_ratio)
            
            x1, y1 = int(max(0, x - pad_w)), int(max(0, y - pad_h))
            x2, y2 = int(min(img.shape[1], x + w + pad_w)), int(min(img.shape[0], y + h + pad_h))

            obj_regions.append(img[y1:y2, x1:x2])
            obj_bboxes_list.append([[x - x1, y - y1, w, h]])

    if not obj_regions:
        h, w = query_image.shape[:2]
        return query_image, [0, 0, 0, 0], [(0, 0, w, h)]

    total_obj_area = sum(img.shape[0] * img.shape[1] for img in obj_regions)
    query_h, query_w = query_image.shape[:2]
    target_grid_w = max(int(total_obj_area / query_h), max(img.shape[1] for img in obj_regions))
    
    support_grid, grid_bboxes, _ = create_grid_from_images(obj_regions, obj_bboxes_list, target_width=target_grid_w)

    grid_h, grid_w = support_grid.shape[:2]
    
    canvas_h = max(query_h, grid_h)
    canvas_w = query_w + grid_w
    concatenated_image = np.zeros((canvas_h, canvas_w, 3), dtype=np.uint8)
    
    concatenated_image[:query_h, :query_w] = query_image
    concatenated_image[:grid_h, query_w:query_w + grid_w] = support_grid
    
    adjusted_bboxes = []
    
    for bbox in grid_bboxes:
        gx, gy, gw, gh = bbox
        adjusted_bboxes.append([
            int(query_w + gx),
            int(gy),
            int(gw),
            int(gh)
        ])

    image_regions = [
        (0, 0, query_w, query_h),
        (query_w, 0, grid_w, grid_h)
    ]

    return concatenated_image, adjusted_bboxes, image_regions

#: 格式清单只需 bootstrap 一次：find_label_file 会被批量导入逐图调用，
#: 每次都重新扫描插件清单会让导入变成 O(n × 插件数)。
_BOOTSTRAP_DONE = False


def _ensure_format_bootstrap() -> None:
    """确保格式插件已注册（进程内只做一次）。"""
    global _BOOTSTRAP_DONE
    if _BOOTSTRAP_DONE:
        return
    from core.backend.formats.registry import format_registry
    if not format_registry.handlers():
        from core.plugin_bootstrap import bootstrap_manifest_contributions
        bootstrap_manifest_contributions(kinds=("formats",))
    _BOOTSTRAP_DONE = True


def _label_subdirs() -> List[str]:
    """格式插件声明的标注子目录（annotations / labels / voc_annotations ...）。

    这些目录名是格式自身的事实（plugin.json 的 patterns.subdir），硬编码一份会在
    新增格式后漏掉它的目录，导致导入时找不到标注。注册表不可用时返回空列表，
    调用方退回内置清单。
    """
    out: List[str] = []
    try:
        from core.backend.formats.registry import format_registry
        _ensure_format_bootstrap()
        for pat in format_registry.scan_patterns():
            sub = (pat.get("subdir") or "").strip()
            if sub:
                out.append(sub)
    except Exception:  # noqa: BLE001 - 取不到声明不应让导入发现直接失败
        return []
    return out


def _label_exts() -> List[str]:
    """格式插件声明的标注文件扩展名（来自 patterns 的 glob 与 EXTENSIONS）。"""
    out: List[str] = []
    try:
        from core.backend.formats.registry import format_registry
        _ensure_format_bootstrap()
        for pat in format_registry.scan_patterns():
            glob = (pat.get("glob") or "").strip().lower()
            dot = glob.rfind(".")
            if glob.startswith("*") and dot >= 0:
                out.append(glob[dot:])
        for handler in format_registry.handlers():
            for ext in (getattr(handler, "EXTENSIONS", None) or []):
                out.append(str(ext).lower())
    except Exception:  # noqa: BLE001
        return []
    return [ext for ext in out if ext.startswith(".")]


def find_label_file(image_path: str, label_format: str = "auto") -> Optional[str]:
    """
    寻找图像对应的标签文件

    搜索策略（按优先级）：
    1. 同级目录下的标注子目录（内置 labels/Annotations/masks/coco_annotations，
       并合并格式插件声明的 annotations / voc_annotations 等目录）
    2. 父目录下的同名标注子目录
    3. 图像所在目录本身（排除图像扩展名，避免把原图当标注）
    4. 对于 train/val/test 分割结构，在同级目录下搜索
    5. 统一的 COCO 标注文件 _annotations.coco.json
    6. 掩码图像文件（不等于输入图本身）
    """
    base = os.path.splitext(os.path.basename(image_path))[0]
    abs_image_path = os.path.abspath(image_path)
    img_dir = os.path.dirname(abs_image_path)
    parent_dir = os.path.dirname(img_dir)
    grandparent_dir = os.path.dirname(parent_dir)

    # 标注子目录：内置常见约定 + 格式插件声明的目录（annotations / voc_annotations ...）
    ann_subdirs = ["labels", "Annotations", "masks", "coco_annotations"]
    _seen_sub = {sub.lower() for sub in ann_subdirs}
    for sub in _label_subdirs():
        if sub.lower() not in _seen_sub:
            ann_subdirs.append(sub)
            _seen_sub.add(sub.lower())

    search_dirs = []

    # 1. 图像所在目录的标注子目录
    search_dirs.extend(os.path.join(img_dir, sub) for sub in ann_subdirs)

    # 2. 父目录下的标注目录（适用于 images/labels 平行结构）
    search_dirs.extend(os.path.join(parent_dir, sub) for sub in ann_subdirs)

    # 3. 图像所在目录本身
    search_dirs.append(img_dir)

    # 4. 处理 train/val/test 分割结构
    # 如果图像路径包含这些分割名称，尝试在同级目录中搜索
    img_dir_name = os.path.basename(img_dir).lower()
    split_names = ["train", "val", "test", "training", "validation", "testing"]

    if img_dir_name in split_names:
        # 在同级其他分割目录中搜索标注
        for split in split_names:
            sibling_img_dir = os.path.join(parent_dir, split)
            if sibling_img_dir != img_dir:
                search_dirs.extend(
                    os.path.join(sibling_img_dir, sub) for sub in ann_subdirs)

    # 去重并过滤不存在的目录
    valid_dirs = []
    seen = set()
    for d in search_dirs:
        if not d:
            continue
        abs_d = os.path.abspath(d)
        if os.path.exists(abs_d) and abs_d not in seen:
            valid_dirs.append(abs_d)
            seen.add(abs_d)

    # 搜索标注文件（按优先级）：内置常见扩展名 + 插件声明的扩展名
    annotation_exts = ['.txt', '.json', '.xml']
    for _declared in _label_exts():
        if _declared not in annotation_exts:
            annotation_exts.append(_declared)
    if label_format != "auto":
        # 如果指定了格式，优先搜索该格式
        priority_ext = f".{label_format}" if not label_format.startswith('.') else label_format
        if priority_ext in annotation_exts:
            annotation_exts.remove(priority_ext)
            annotation_exts.insert(0, priority_ext)

    image_exts = {'.png', '.bmp', '.tif', '.tiff', '.jpg', '.jpeg'}
    img_dir_abs = os.path.abspath(img_dir)
    for s_dir in valid_dirs:
        for ext in annotation_exts:
            # 图像目录本身用图像扩展名会命中输入图本身（掩码与原图同名同目录）
            if ext in image_exts and os.path.abspath(s_dir) == img_dir_abs:
                continue
            p = os.path.join(s_dir, base + ext)
            if os.path.exists(p):
                return p

    # 搜索统一的 COCO 标注文件 _annotations.coco.json
    for s_dir in valid_dirs:
        coco_file = os.path.join(s_dir, "_annotations.coco.json")
        if os.path.exists(coco_file):
            return coco_file

    # 搜索掩码图像文件
    mask_exts = ['.png', '.jpg']
    for s_dir in valid_dirs:
        for ext in mask_exts:
            p = os.path.join(s_dir, base + ext)
            if os.path.exists(p):
                # 确保找到的文件不是输入图像本身
                abs_p = os.path.abspath(p)
                if abs_p != abs_image_path:
                    return p

    return None


def polygons_to_mask(polygons: List[List[List[int]]], bbox: List[int], padding: int = 10) -> Tuple[np.ndarray, Tuple[int, int]]:
    """
    将多边形转换为掩码（仅在bbox周边区域）

    Args:
        polygons: list of list of points
        bbox: [x, y, w, h]
        padding: 边缘填充像素

    Returns:
        mask: numpy array
        offset: (x_offset, y_offset) 掩码相对于原图的偏移
    """
    x, y, w, h = bbox
    # 添加padding
    x_min = max(0, int(x) - padding)
    y_min = max(0, int(y) - padding)
    x_max = int(x + w) + padding
    y_max = int(y + h) + padding

    mask_w = x_max - x_min
    mask_h = y_max - y_min

    mask = np.zeros((mask_h, mask_w), dtype=np.uint8)

    for poly in polygons:
        if not poly:
            continue
        # 将多边形坐标转换为掩码坐标
        pts = np.array([[p[0] - x_min, p[1] - y_min] for p in poly], dtype=np.int32)
        cv2.fillPoly(mask, [pts], 1)

    return mask, (x_min, y_min)


def mask_to_polygons(mask: np.ndarray, x_offset: int, y_offset: int, epsilon_factor: float = 0.001) -> List[List[List[int]]]:
    """
    将掩码转换为多边形

    Args:
        mask: numpy array
        x_offset, y_offset: 掩码相对于原图的偏移
        epsilon_factor: 多边形简化因子

    Returns:
        polygons: list of list of points
    """
    # 找到轮廓
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    polygons = []
    for contour in contours:
        if len(contour) < 3:
            continue

        # 简化多边形
        epsilon = epsilon_factor * cv2.arcLength(contour, True)
        approx = cv2.approxPolyDP(contour, epsilon, True)

        # 转换回原始坐标
        points = [[int(p[0][0] + x_offset), int(p[0][1] + y_offset)] for p in approx]
        polygons.append(points)

    return polygons


def clip_polygon_to_bbox(polygon: List[List[float]], bbox: List[int]) -> Optional[List[List[float]]]:
    """
    将多边形裁剪到bbox范围内
    使用Sutherland-Hodgman算法

    Args:
        polygon: 多边形点列表 [[x, y], ...]
        bbox: [x, y, w, h]

    Returns:
        裁剪后的多边形，如果点数少于3则返回None
    """
    if polygon is None or len(polygon) < 3:
        return polygon

    x, y, w, h = bbox
    xmin, ymin = x, y
    xmax, ymax = x + w, y + h

    # 定义裁剪边界的四条边 (左, 右, 上, 下)
    edges = [
        (xmin, 'left'),
        (xmax, 'right'),
        (ymin, 'top'),
        (ymax, 'bottom')
    ]

    def inside(p, val, edge_type):
        """检查点是否在裁剪边内部"""
        if edge_type == 'left':
            return p[0] >= val
        elif edge_type == 'right':
            return p[0] <= val
        elif edge_type == 'top':
            return p[1] >= val
        elif edge_type == 'bottom':
            return p[1] <= val
        return True

    def intersect(p1, p2, val, edge_type):
        """计算线段与裁剪边的交点"""
        x1, y1 = p1
        x2, y2 = p2

        if edge_type in ('left', 'right'):
            x = val
            if x2 != x1:
                y = y1 + (y2 - y1) * (x - x1) / (x2 - x1)
            else:
                y = y1
            return [x, y]
        else:  # top or bottom
            y = val
            if y2 != y1:
                x = x1 + (x2 - x1) * (y - y1) / (y2 - y1)
            else:
                x = x1
            return [x, y]

    # 当前多边形顶点列表
    output_list = polygon[:]

    # 对每条边进行裁剪
    for val, edge_type in edges:
        input_list = output_list
        output_list = []

        if input_list is None or len(input_list) == 0:
            break

        s = input_list[-1]  # 上一个点

        for p in input_list:
            if inside(p, val, edge_type):
                if not inside(s, val, edge_type):
                    # 从外到内，添加交点
                    output_list.append(intersect(s, p, val, edge_type))
                output_list.append(p)
            elif inside(s, val, edge_type):
                # 从内到外，添加交点
                output_list.append(intersect(s, p, val, edge_type))
            s = p

    return output_list if len(output_list) >= 3 else None


def process_mask_results(results, label: Optional[str] = None, bbox: Optional[List[int]] = None,
                        rules: Optional[Dict] = None, single_result: bool = False,
                        support_info=None, image: Optional[np.ndarray] = None,
                        texts: Optional[List[str]] = None) -> Dict[str, Any]:
    """
    Unified function to process segmentation results.
    Process polygons directly from results (mask-based processing is deprecated).

    Args:
        results: 分割模型返回的结果
        label: 指定的标签
        bbox: 指定的边界框
        rules: 过滤规则
        single_result: 是否只返回单个结果
        support_info: 旧版相对规则的参考信息；绝对规则不再使用，保留仅为兼容
        image: 原始图像（灰度过滤需要）
        texts: 文本提示词列表。当传入时，每个实例按其命中的提示词索引(cls)映射到对应类别，
            实现多提示词时"哪个提示词命中的结果就归哪个类别"。

    Returns:
        处理后的标注结果字典
    """
    if results:
        first = results[0]
        if not isinstance(first, ModelOutput):
            raise ValueError(
                "process_mask_results 只接受 ModelOutput 结果，收到: %s" % type(first).__name__
            )
        if first.kind != "annotations":
            raise ValueError(
                "process_mask_results 只接受 kind='annotations' 的结果，收到: %s" % first.kind
            )

    if results and results[0].payload.get("polygons") is not None and len(results[0].payload.get("polygons")) > 0:
        annotations = []

        def _as_numpy(value):
            if value is None:
                return None
            if hasattr(value, "detach"):
                return value.detach().cpu().numpy()
            return np.asarray(value)

        payload = results[0].payload
        boxes_xyxy = _as_numpy(payload.get("boxes"))
        boxes = None
        if boxes_xyxy is not None and len(boxes_xyxy) > 0:
            b = np.asarray(boxes_xyxy, dtype=np.float32)
            boxes = np.stack([
                (b[:, 0] + b[:, 2]) / 2,
                (b[:, 1] + b[:, 3]) / 2,
                b[:, 2] - b[:, 0],
                b[:, 3] - b[:, 1],
            ], axis=1)
        cls_data = _as_numpy(payload.get("classes"))
        conf_data = _as_numpy(payload.get("scores"))
        names = payload.get("names") or {}

        all_polygons = payload.get("polygons")

        if all_polygons is None:
            return {"status": "error", "message": "No polygons found in results"}

        num_masks = 1 if single_result else len(all_polygons)

        for i in range(num_masks):
            polygons_list = all_polygons[i]

            if not polygons_list or len(polygons_list) == 0:
                continue

            polygon = polygons_list[0]

            if len(polygon) == 0:
                continue

            if i == 0 and bbox is not None:
                curr_bbox = bbox
            elif boxes is not None and i < len(boxes):
                cx, cy, w, h = boxes[i]
                curr_bbox = [int(cx - w / 2), int(cy - h / 2), int(w), int(h)]
            else:
                x, y, bw, bh = cv2.boundingRect(polygon.astype(np.float32))
                curr_bbox = [int(x), int(y), int(bw), int(bh)]

            # 如果是单结果模式且有指定bbox，裁剪多边形到bbox范围内
            if single_result and bbox is not None:
                polygon = clip_polygon_to_bbox(polygon, bbox)
                if polygon is None or len(polygon) < 3:
                    continue
                # 更新bbox为裁剪后的多边形bbox
                x, y, bw, bh = cv2.boundingRect(np.array(polygon, dtype=np.float32))
                curr_bbox = [int(x), int(y), int(bw), int(bh)]

            ann = {
                "polygons": [polygon],
                "bbox": curr_bbox,
                "conf": float(conf_data[i]) if conf_data is not None and i < len(conf_data) else 1.0
            }

            final_label = label
            # 传入 texts 时优先按实例命中的提示词索引(cls)映射到对应提示词类别
            if not final_label and texts is not None:
                if cls_data is not None and i < len(cls_data):
                    class_id = int(cls_data[i])
                    if 0 <= class_id < len(texts):
                        final_label = texts[class_id]
                # clss 无效但只有一个提示词时，直接使用该提示词
                if not final_label and len(texts) == 1:
                    final_label = texts[0]
            # 未显式指定 label / texts 时才回退到模型 names
            if not final_label and texts is None and cls_data is not None and i < len(cls_data):
                class_id = int(cls_data[i])
                if hasattr(names, 'get'):
                    final_label = names.get(class_id, f"class_{class_id}")
                elif isinstance(names, (list, tuple)) and 0 <= class_id < len(names):
                    final_label = names[class_id]
                else:
                    final_label = f"class_{class_id}"

            if final_label:
                ann["label"] = final_label
            annotations.append(ann)

        if rules:
            annotations = apply_rules(annotations, rules, support_info, image)

        return {"status": "success", "annotations": annotations}

    return {"status": "error", "message": "No objects found"}


def convert_bbox_to_polygon(image: np.ndarray, bbox: List[int], model_type: str,
                           refine: bool = True, smooth: bool = False,
                           smooth_epsilon: float = 0.001) -> Dict[str, Any]:
    """
    Convert a single bounding box to polygon using interactive segmentation model.

    Args:
        image: 输入图像
        bbox: 边界框 [x, y, w, h]
        model_type: 模型类型
        refine: 是否细化
        smooth: 是否平滑
        smooth_epsilon: 平滑因子

    Returns:
        处理后的标注结果字典
    """
    try:
        from .core import interactive_predict

        results = interactive_predict(image, bboxes=[bbox], model_type=model_type, refine=refine,
                         smooth=smooth, smooth_epsilon=smooth_epsilon)

        # segment() already processes masks and extracts polygons in BaseSegmentor.predict()
        # Use process_mask_results to handle the results consistently
        return process_mask_results(
            results,
            bbox=bbox,
            single_result=True
        )
    except Exception as e:
        return {
            'status': 'error',
            'message': str(e)
        }


def calculate_iou(bbox1, bbox2) -> float:
    """
    计算两个边界框的IOU (Intersection over Union)
    
    Args:
        bbox1: [x, y, w, h] 格式边界框
        bbox2: [x, y, w, h] 格式边界框
        
    Returns:
        IOU值，范围[0, 1]
    """
    x1, y1, w1, h1 = bbox1
    x2, y2, w2, h2 = bbox2
    
    # 计算交集区域
    xi1 = max(x1, x2)
    yi1 = max(y1, y2)
    xi2 = min(x1 + w1, x2 + w2)
    yi2 = min(y1 + h1, y2 + h2)
    
    inter_width = max(0, xi2 - xi1)
    inter_height = max(0, yi2 - yi1)
    inter_area = inter_width * inter_height
    
    # 计算并集区域
    union_area = (w1 * h1) + (w2 * h2) - inter_area
    
    if union_area <= 0:
        return 0.0
    
    return inter_area / union_area
