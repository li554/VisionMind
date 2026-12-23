# SPDX-License-Identifier: MIT
import os
import shutil
import cv2
import numpy as np
import json
import logging
import time
from typing import List, Dict, Any, Optional
from core.common.settings import settings
from core.common import breadcrumb
from core.backend.utils import find_label_file
from core.backend.formats import (
    load_annotations, save_annotations
)
from core.service.class_registry import ClassRegistry

def _report(progress_callback, percent: int) -> None:
    """进度回调容错：界面已关闭时回调可能抛异常，不能让它中断导入。"""
    if not progress_callback:
        return
    try:
        progress_callback(max(0, min(100, int(percent))))
    except Exception:  # noqa: BLE001
        pass


def _stage(stage_callback, text: str) -> None:
    """阶段文字回调容错：进度条上的文字只是提示，出错不能中断导入。"""
    if not stage_callback:
        return
    try:
        stage_callback(str(text))
    except Exception:  # noqa: BLE001
        pass


class DatasetService:
    def __init__(self, output_root=None):
        if output_root is None:
            try:
                output_root = settings.get("output_dir", "") or ""
            except:
                if settings.DEBUG:
                    raise
                output_root = ""
        self.output_root = output_root

    def import_and_normalize(self, source_dir: str, project_name: str = None, output_root: str = None, force=False, progress_callback=None, stage_callback=None):
        """
        Imports a dataset from source_dir into <output_root>/<project_name>.

        必须指定项目输出根目录（output_root 或已激活项目的 output_dir），
        不再写入全局 outputs/ 兜底目录；没有项目时返回错误。
        """
        if not project_name:
            project_name = os.path.basename(source_dir)

        # 1. Define base output paths
        root = output_root or self.output_root or ""
        if not root:
            return {"status": "error", "message": "未指定项目目录，请先创建或激活项目后再导入。"}
        project_output_dir = os.path.join(root, project_name)

        # Check if project already exists
        if os.path.exists(project_output_dir) and not force:
            # If it's a valid project, we might still want to proceed with importing more data
            pass

        # 2. 发现阶段：交给导入源注册表（内置 labelme_dir / yolo_dir / coco_json）
        #    返回 (图片列表, {图: 标注或None}, {图: split}, 类别, 导入源 id)
        _stage(stage_callback, "正在扫描图片…")
        _t_discover = time.monotonic()
        image_files, label_map, split_map, bundle_categories, importer_id = self._discover(source_dir)
        breadcrumb.mark("import.phase", phase="discover",
                        secs=round(time.monotonic() - _t_discover, 3))
        _report(progress_callback, 1)  # 发现阶段完成

        if not image_files:
            return {"status": "error", "message": "未在选择的目录中找到图片。"}

        # 3. 类别不再预先扫描标注：改成边导入边登记（ClassRegistry 只追加不重排）。
        #    这里只读几个 O(1) 的小文件；旧路径会解析全部标注（VOC2012 的 1.7 万个
        #    XML 实测 6.7s），进度条在那段时间停在 3% 不动，用户看到的就是卡死。
        existing_categories = self._load_existing_project_categories(project_output_dir)
        initial_names = list(existing_categories or [])
        for name in list(bundle_categories or []) + self._load_class_names(source_dir):
            if name not in initial_names:
                initial_names.append(name)
        registry = ClassRegistry(initial_names)
        print(f"[DatasetImport] 初始类别 {len(registry)} 个: {registry.names()}")
        _report(progress_callback, 2)  # 发现与类别初始化完成，立即进入逐图转换
        _stage(stage_callback, "正在转换图片…")

        # 4. Process each image and track splits
        processed_count = 0
        labeled_count = 0
        total_count = len(image_files)
        image_splits = {}
        all_found_ids = set()

        last_stage_rev = registry.revision
        last_stage_ts = 0.0
        for i, img_path in enumerate(image_files):
            # Determine split (train/val/test)：导入源给出则用它的，否则按路径猜
            split = split_map.get(img_path) or self._determine_split(img_path, source_dir)

            # Find corresponding label：导入源给出则用它的（含"确实没有标注"），否则自动查找
            if img_path in label_map:
                label_path = label_map[img_path]
            else:
                label_path = find_label_file(img_path)
            # 逐图打日志在万级数据集上本身就是瓶颈（3 万行 stdout），改为每 200 张
            # 汇总一条；单张明细降级到 DEBUG。
            if label_path:
                labeled_count += 1
            if (i + 1) % 200 == 0:
                print(f"[DatasetImport] 进度 {i + 1}/{total_count}（有标注 {labeled_count}，类别 {len(registry)}）")

            # Copy and convert (Now saves to flat structure)
            # Returns the final destination path of the image and found class IDs
            dest_img_path, found_ids = self._process_single_image(
                img_path, label_path, project_output_dir, registry, split)

            if found_ids:
                all_found_ids.update(found_ids)

            # 类别是边导入边长出来的：让它在进度条上可见，否则用户只看到数字在爬。
            if registry.revision != last_stage_rev:
                last_stage_rev = registry.revision
                now = time.monotonic()
                if now - last_stage_ts >= 0.3:
                    last_stage_ts = now
                    _stage(stage_callback, "已识别 %d 个类别：%s" % (
                        len(registry), "、".join(registry.names()[-6:])))

            # Record split in memory
            if dest_img_path:
                image_splits[dest_img_path] = split
                processed_count += 1

            if (i + 1) % 500 == 0:
                breadcrumb.mark("import.progress", done=i + 1, total=total_count,
                                classes=len(registry))

            # 2-100%：第一张图处理完进度条就会动
            _report(progress_callback, 2 + int((i + 1) / total_count * 98))


        # 全程没识别出类别（例如纯图片数据集）：按出现过的 id 生成占位类别
        if len(registry) == 0 and all_found_ids:
            for cid in range(max(all_found_ids) + 1):
                registry.add(f"class_{cid}")

        # 5. Save dataset_split.json
        split_path = os.path.join(project_output_dir, "dataset_split.json")
        try:
            # Merge with existing splits if file already exists
            if os.path.exists(split_path):
                with open(split_path, 'r', encoding='utf-8-sig') as f:
                    existing_splits = json.load(f)
                    existing_splits.update(image_splits)
                    image_splits = existing_splits

            with open(split_path, 'w', encoding='utf-8') as f:
                json.dump(image_splits, f, indent=2, ensure_ascii=False)
        except Exception as e:
            if settings.DEBUG:
                raise
            print(f"Error saving dataset_split.json: {e}")

        # 6. Generate configuration files for both tasks
        _stage(stage_callback, "正在写入配置…")
        self._generate_configs(project_output_dir, registry.names())
        breadcrumb.mark("import.phase", phase="config", classes=len(registry),
                        processed=processed_count)

        return {
            "status": "success",
            "message": f"成功导入 {processed_count} 张图片至 {project_output_dir}",
            "output_dir": project_output_dir,
            "project_name": project_name
        }

    def _discover(self, source_dir: str):
        """用导入源注册表发现数据集；无匹配或加载失败时回退到目录遍历。

        返回值固定为五元组，回退分支的 label_map 只对图片键存在，
        交给主循环的 `if img_path in label_map` 判断决定是否再用 find_label_file。
        """
        try:
            from core.backend.importers import ensure_builtin_importers
            from core.common.importers import importers
            ensure_builtin_importers()
            picked = importers.select(source_dir)
        except Exception as exc:  # noqa: BLE001
            print(f"[DatasetImport] 导入源探测失败，回退内置扫描: {exc}")
            picked = None

        if picked is not None:
            source, score = picked
            try:
                bundle = source.load(source_dir)
                if len(bundle) > 0:
                    print(f"[DatasetImport] 使用导入源 '{source.id}'（匹配度 {score}）：{len(bundle)} 张图片")
                    label_map = {}
                    split_map = {}
                    for name, path in bundle.images.items():
                        label_map[path] = bundle.label_of(name)
                        split_map[path] = bundle.split_of(name)
                    return (list(bundle.images.values()), label_map, split_map,
                            list(bundle.categories or []), source.id)
                print(f"[DatasetImport] 导入源 '{source.id}' 未发现可用数据，回退内置扫描")
            except Exception as exc:  # noqa: BLE001
                print(f"[DatasetImport] 导入源 '{source.id}' 加载失败，回退内置扫描: {exc}")

        image_extensions = ('.jpg', '.png', '.jpeg', '.bmp')
        image_files = []
        for root_walk, dirs, files in os.walk(source_dir):
            for f in files:
                if f.lower().endswith(image_extensions):
                    image_files.append(os.path.join(root_walk, f))
        return (image_files, {}, {}, [], "")

    def _load_class_names(self, source_dir: str) -> List[str]:
        # Search for classes.txt in various possible locations
        search_paths = [
            os.path.join(source_dir, "classes.txt"),
            os.path.join(source_dir, "labels", "classes.txt"),
            os.path.join(source_dir, "train", "classes.txt"),
            os.path.join(source_dir, "train", "labels", "classes.txt"),
            os.path.join(source_dir, "data.yaml"), # YOLOv5/v8 sometimes has names in yaml
        ]

        for path in search_paths:
            if not os.path.exists(path): continue

            if path.endswith(".yaml"):
                try:
                    import yaml
                    with open(path, 'r', encoding='utf-8') as f:
                        data = yaml.safe_load(f)
                        if 'names' in data:
                            if isinstance(data['names'], list):
                                return data['names']
                            elif isinstance(data['names'], dict):
                                return [data['names'][i] for i in sorted(data['names'].keys())]
                except: pass
            else:
                with open(path, 'r', encoding='utf-8') as f:
                    return [line.strip() for line in f if line.strip()]

        # 不再回退到「解析全部标注提取类别」：VOC2012 的 17125 个 XML 实测 6.7s，
        # 而这段发生在进度条动起来之前，用户看到的就是卡死。类别改由导入循环里的
        # ClassRegistry 边导入边登记（见 _process_single_image）。
        # _extract_class_names_from_annotations 保留给诊断与旧调用方，导入流程不再用它。
        return []

    def _load_existing_project_categories(self, project_dir: str) -> List[str]:
        """加载项目已存在的类别名称（用于合并导入）"""
        # 尝试从det或seg目录下的classes.txt加载
        from core.common.task_registry import task_registry
        for task in [t.id for t in task_registry.all()]:
            classes_path = os.path.join(project_dir, task, "classes.txt")
            if os.path.exists(classes_path):
                try:
                    with open(classes_path, 'r', encoding='utf-8') as f:
                        return [line.strip() for line in f if line.strip()]
                except:
                    pass

        # 尝试从project_info.json加载
        info_path = os.path.join(project_dir, "project_info.json")
        if os.path.exists(info_path):
            try:
                with open(info_path, 'r', encoding='utf-8-sig') as f:
                    info = json.load(f)
                    categories = info.get('categories', {})
                    if categories:
                        # 处理 {id: name} 格式
                        if all(isinstance(v, str) for v in categories.values()):
                            sorted_ids = sorted([int(k) for k in categories.keys() if str(k).isdigit()])
                            return [categories[str(i)] for i in sorted_ids]
            except:
                pass

        return []

    def _extract_class_names_from_annotations(self, source_dir: str) -> List[str]:
        """从标注文件中提取类别名称列表（支持所有格式）"""

        class_set = set()

        print(f"[DatasetImport] Scanning for annotation files in: {source_dir}")

        coco_paths = []
        for root_walk, dirs, files in os.walk(source_dir):
            for f in files:
                if f.lower().endswith('.json'):
                    json_path = os.path.join(root_walk, f)
                    if self._is_coco_format(json_path):
                        coco_paths.append(json_path)

        if coco_paths:
            print(f"[DatasetImport] Found {len(coco_paths)} COCO format files")
            for coco_path in coco_paths:
                try:
                    with open(coco_path, 'r', encoding='utf-8') as fp:
                        data = json.load(fp)
                    categories = data.get('categories', [])
                    for cat in categories:
                        name = cat.get('name')
                        if name:
                            class_set.add(name)
                except Exception as e:
                    print(f"[DatasetImport] Error reading COCO file {coco_path}: {e}")

            if class_set:
                print(f"[DatasetImport] Extracted {len(class_set)} classes from COCO: {sorted(list(class_set))}")
                return sorted(list(class_set))

        ann_extensions = ('.jpg', '.jpeg', '.png', '.bmp', '.tiff', '.tif')
        ann_count = 0
        processed_ann_paths = set()

        for root_walk, dirs, files in os.walk(source_dir):
            for f in files:
                if f.lower().endswith(ann_extensions):
                    ann_count += 1
                    img_path = os.path.join(root_walk, f)
                    ann_path = find_label_file(img_path)

                    if ann_path and ann_path not in processed_ann_paths:
                        processed_ann_paths.add(ann_path)
                        try:
                            result = load_annotations(ann_path)
                            instances = result.get("annotations", [])
                            for inst in instances:
                                label = inst.get('label')
                                if label:
                                    class_set.add(label)
                        except Exception as e:
                            if settings.DEBUG:
                                raise
                            print(f"[DatasetImport] Error parsing {ann_path}: {e}")
                            continue

        print(f"[DatasetImport] Scanned {ann_count} images, {len(processed_ann_paths)} unique annotation files, extracted {len(class_set)} classes: {sorted(list(class_set))}")

        if class_set:
            return sorted(list(class_set))
        return []

    def _is_coco_format(self, json_path: str) -> bool:
        """检查JSON文件是否为COCO格式"""
        try:
            with open(json_path, 'r', encoding='utf-8-sig') as f:
                data = json.load(f)
            return 'images' in data and 'annotations' in data and 'categories' in data
        except:
            return False

    def _determine_split(self, img_path: str, source_root: str) -> str:
        rel_path = os.path.relpath(img_path, source_root).lower()
        if 'train' in rel_path: return 'train'
        if 'val' in rel_path: return 'val'
        if 'test' in rel_path: return 'test'
        return 'train'

    def _process_single_image(self, img_path, label_path, project_dir, registry, split="train"):
        """复制图片，并把标注转成项目内的 labelme 格式。

        类别在这里边导入边登记：遇到新名字就追加到 registry 末尾（已有 id 永不改变），
        所以既不必预先扫描全部标注，也不会让先前写出的文件失效。
        """
        img_name = os.path.basename(img_path)
        found_ids = []

        # 1. Save Image to project_dir/images (common for both det and seg)
        img_dest_dir = os.path.join(project_dir, "images")
        os.makedirs(img_dest_dir, exist_ok=True)

        dest_path = os.path.join(img_dest_dir, img_name)

        # Handle filename collisions (e.g., same name in different split folders)
        if os.path.exists(dest_path):
            # If it's the exact same file (same path), we don't need to do anything
            # But usually it's a different file with the same name.
            # We prefix with split name to distinguish.
            img_name = f"{split}_{img_name}"
            dest_path = os.path.join(img_dest_dir, img_name)

            # If it still exists, add a counter as a last resort
            counter = 1
            base, ext = os.path.splitext(img_name)
            while os.path.exists(dest_path):
                img_name = f"{base}_{counter}{ext}"
                dest_path = os.path.join(img_dest_dir, img_name)
                counter += 1

        if not os.path.exists(dest_path):
            try:
                shutil.copy2(img_path, dest_path)
            except Exception as e:
                if settings.DEBUG:
                    raise
                print(f"Error copying image {img_path} to {dest_path}: {e}")
                return None, []

        base_name = os.path.splitext(img_name)[0]

        if not label_path:
            return dest_path, []

        try:
            img_array = np.fromfile(img_path, dtype=np.uint8)
            img = cv2.imdecode(img_array, cv2.IMREAD_UNCHANGED)
            if img is None: return dest_path, []
            h, w = img.shape[:2]
        except Exception as e:
            if settings.DEBUG:
                raise
            print(f"Error reading image {img_path}: {e}")
            return dest_path, []

        try:
            result = load_annotations(label_path)
            instances = result.get("annotations", [])
            if not instances:
                return dest_path, []

            for inst in instances:
                label = inst.get("label")
                if not label:
                    # 只有 class_id 的老格式：按当前快照还原名字，越界则占位
                    cid = inst.get("class_id", 0)
                    try:
                        cid = int(cid)
                    except (TypeError, ValueError):
                        cid = 0
                    label = registry.name_of(cid) or f"class_{cid}"
                    inst["label"] = label
                # 用 add 而不是 list.index：源目录的 classes.txt 与标注对不上时，
                # 旧写法 class_names.index(label) 会抛 ValueError（这里当时不在 try 内），
                # 一张图的意外类别就能让整批导入中断。add 幂等，新名字自动登记。
                inst["class_id"] = registry.add(inst["label"])

            found_ids = [inst.get('class_id', 0) for inst in instances]

            save_data = {
                "annotations": instances,
                "image_info": {"filename": img_name, "width": w, "height": h},
                "categories": registry.snapshot(),
            }

            # 统一保存为labelme格式到annotations/目录
            ann_dir = os.path.join(project_dir, "annotations")
            os.makedirs(ann_dir, exist_ok=True)
            save_annotations(save_data, os.path.join(ann_dir, f"{base_name}.json"),
                             format_type="labelme")
        except Exception as e:  # noqa: BLE001
            # 单张图出问题不能让整批导入中断：17125 张里丢一张好过全丢。
            logging.warning("[DatasetImport] 转换失败，已跳过 %s: %s", img_path, e)
            breadcrumb.mark("import.skip", image=os.path.basename(img_path),
                            error=str(e)[:80])
            return dest_path, found_ids

        return dest_path, found_ids




    def _generate_configs(self, project_dir, class_names):
        if not class_names:
            class_names = ["class_0"] # Default to class_0 if none found

        # 统一在annotations/目录下保存classes.txt
        ann_dir = os.path.join(project_dir, "annotations")
        if not os.path.exists(ann_dir):
            os.makedirs(ann_dir, exist_ok=True)

        # Save classes.txt in annotations root
        with open(os.path.join(ann_dir, "classes.txt"), 'w', encoding='utf-8') as f:
            f.write('\n'.join(class_names))

        # Also save classes.txt at project root for compatibility
        with open(os.path.join(project_dir, "classes.txt"), 'w', encoding='utf-8') as f:
            f.write('\n'.join(class_names))

        # Also update project_info.json if it exists
        from core.service.project_service import ProjectService
        project_name = os.path.basename(project_dir)
        service = ProjectService()

        # Determine categories
        categories = {str(i): name for i, name in enumerate(class_names)}

        # Use project service to update info safely
        service._update_project_info(project_name, {"categories": categories})
