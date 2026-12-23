# SPDX-License-Identifier: MIT
"""评测器注册表 + 数据集视图（纯 Python，不依赖 Qt）。

评测拆成两半：
    DatasetView   负责"真值从哪来"（读 dataset_split.json / annotations/*.json）
    EvaluatorSpec 负责"怎么打分"（内置 det_map50；插件可注册自己的）

调用方只提供"预测函数"：
    predict(image_path) -> [{"label": "cat", "bbox": [x1,y1,x2,y2], "score": 0.9}, ...]

因此评测器与模型后端解耦：本地 transformer、远端 HTTP、YOLO 都能评。
"""
import os
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

from core.common.model_output import ModelOutput
from core.common.task_registry import task_registry


# ----------------------------------------------------------------------
# 数据集视图
# ----------------------------------------------------------------------
class DatasetView:
    """一个项目的评测样本（默认取 val 集）。

    project_dir 结构（与 DatasetService 的产出一致）::

        images/            <stem>.png
        annotations/       <stem>.json（labelme 格式）
        dataset_split.json  {"<image_path>": "train"|"val"|"test"}
    """

    def __init__(self, project_dir: str, split: str = "val", task_type: str = ""):
        self.project_dir = project_dir
        self.split = (split or "val").strip().lower()
        # 默认任务由注册表决定（插件可改默认），不写死 det
        self.task_type = task_type or task_registry.default_task_id()
        self._samples: Optional[List[dict]] = None
        #: 无法参与"框检出"评测的标注计数（按 shape_type 归组），如 point/无点 polygon
        self._skipped: Dict[str, int] = {}

    # -- 真值 ----------------------------------------------------------
    def _read_splits(self) -> Dict[str, str]:
        path = os.path.join(self.project_dir, "dataset_split.json")
        if not os.path.exists(path):
            return {}
        try:
            import json
            with open(path, "r", encoding="utf-8-sig") as fp:
                data = json.load(fp)
            return {str(k): str(v).strip().lower() for k, v in (data or {}).items()}
        except Exception as exc:  # noqa: BLE001
            print("[Evaluator] 读取 dataset_split.json 失败: %s" % exc)
            return {}

    def _iter_images(self) -> List[str]:
        images_dir = os.path.join(self.project_dir, "images")
        exts = (".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff")
        if not os.path.isdir(images_dir):
            return []
        return [os.path.join(images_dir, f) for f in sorted(os.listdir(images_dir))
                if f.lower().endswith(exts)]

    def _note_skipped(self, shape_type: str) -> None:
        key = (shape_type or "unknown")
        self._skipped[key] = self._skipped.get(key, 0) + 1

    def _objects_of(self, image_path: str) -> List[dict]:
        """读同 stem 的 labelme 标注，转成 [{"label","bbox"}]（xyxy）。

        只有"能变成外接框"的标注才参与检测评测：
          * rectangle / rotation / obb -> 直接用 bbox（labelme 的 [x, y, w, h]）
          * polygon / mask             -> 用顶点求外接框（没有顶点时退回 bbox）
          * point / 其它               -> 无法作为检出真值，计入 skipped_objects
        """
        from core.backend.formats import load_annotations

        stem = os.path.splitext(os.path.basename(image_path))[0]
        ann_path = os.path.join(self.project_dir, "annotations", stem + ".json")
        if not os.path.exists(ann_path):
            return []
        try:
            loaded = load_annotations(ann_path) or []
        except Exception as exc:  # noqa: BLE001
            print("[Evaluator] 读取标注失败 %s: %s" % (ann_path, exc))
            return []
        # load_annotations 返回 {"annotations": [...], "image_info": ..., ...}
        annotations = loaded.get("annotations", []) if isinstance(loaded, dict) else list(loaded)
        objects = []
        for ann in annotations:
            if not isinstance(ann, dict):
                continue
            shape_type = str(ann.get("shape_type") or "rectangle").strip().lower()
            if shape_type == "point":
                self._note_skipped(shape_type)
                continue
            box = self._box_of(ann)
            if box is None:
                self._note_skipped(shape_type)
                continue
            # labelme 的 bbox 是 [x, y, w, h]，评测统一成 xyxy
            x, y, w, h = box
            if w <= 0 or h <= 0:
                self._note_skipped(shape_type)
                continue
            objects.append({"label": str(ann.get("label") or ""),
                            "bbox": [x, y, x + w, y + h]})
        return objects

    @staticmethod
    def _box_of(ann: dict) -> Optional[List[float]]:
        """取标注的 [x, y, w, h]：优先 bbox，其次用顶点求外接框。"""
        bbox = ann.get("bbox")
        if bbox and len(bbox) >= 4:
            try:
                return [float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])]
            except (TypeError, ValueError):
                pass
        xs: List[float] = []
        ys: List[float] = []
        for point in ann.get("points") or []:
            try:
                xs.append(float(point[0]))
                ys.append(float(point[1]))
            except (TypeError, ValueError, IndexError):
                continue
        if len(xs) < 2 or len(ys) < 2:
            return None
        return [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]

    def samples(self) -> List[dict]:
        """[{"image": path, "objects": [{"label","bbox"}]}]，按 split 过滤。"""
        if self._samples is not None:
            return self._samples
        splits = self._read_splits()
        rows = []
        for image_path in self._iter_images():
            if splits:
                # dataset_split.json 的键可能是绝对路径，也可能只是文件名
                split = (splits.get(image_path)
                         or splits.get(os.path.abspath(image_path))
                         or splits.get(os.path.basename(image_path))
                         or "")
                if split and split != self.split:
                    continue
            rows.append({"image": image_path, "objects": self._objects_of(image_path)})
        self._samples = rows
        return rows

    def class_names(self) -> List[str]:
        names: List[str] = []
        for sample in self.samples():
            for obj in sample["objects"]:
                if obj["label"] and obj["label"] not in names:
                    names.append(obj["label"])
        return names

    def summary(self) -> dict:
        samples = self.samples()
        return {"project_dir": self.project_dir, "split": self.split,
                "task_type": self.task_type, "images": len(samples),
                "objects": sum(len(s["objects"]) for s in samples),
                "classes": self.class_names(),
                "skipped_objects": dict(self._skipped)}


# ----------------------------------------------------------------------
# IoU / AP
# ----------------------------------------------------------------------
def to_objects(result, default_label: str = "object") -> List[dict]:
    """把模型预测结果统一成 [{"label","bbox","score"}]。

    只认 `ModelOutput(kind="annotations")` 的 payload（boxes/scores/classes/names）。
    """
    if result is None:
        return []
    results = result if isinstance(result, (list, tuple)) else [result]
    out: List[dict] = []
    for item in results:
        if not isinstance(item, ModelOutput) or item.kind != "annotations":
            continue
        payload = item.payload or {}
        rows = list(payload.get("boxes") or [])
        conf = payload.get("scores")
        cls = payload.get("classes")
        names = payload.get("names") or {}
        for index, row in enumerate(rows):
            try:
                bbox = [float(v) for v in list(row)[:4]]
            except (TypeError, ValueError):
                continue
            score = 1.0
            if conf is not None and index < len(conf):
                try:
                    score = float(conf[index])
                except (TypeError, ValueError):
                    score = 1.0
            label = default_label
            if cls is not None and index < len(cls):
                class_id = int(cls[index])
                if isinstance(names, dict) and class_id in names:
                    label = str(names[class_id])
                elif isinstance(names, (list, tuple)) and class_id < len(names):
                    label = str(names[class_id])
            out.append({"label": label, "bbox": bbox, "score": score})
    return out


def normalize_predictions(preds, default_label: str = "object") -> List[dict]:
    """prediction 既可以是 dict 列表，也可以是 Results 对象（或其列表）。"""
    if preds is None:
        return []
    items = preds if isinstance(preds, (list, tuple)) else [preds]
    out: List[dict] = []
    for item in items:
        if isinstance(item, dict):
            out.append(item)
            continue
        out.extend(to_objects(item, default_label))
    return out


def box_iou(a, b) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    iw, ih = max(0.0, ix2 - ix1), max(0.0, iy2 - iy1)
    inter = iw * ih
    if inter <= 0:
        return 0.0
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def _ap_from_pairs(pairs: List[tuple], num_gt: int) -> Optional[float]:
    """pairs=[(score, is_tp)]：按分数降序做全点插值 AP。"""
    if num_gt <= 0:
        return None
    pairs = sorted(pairs, key=lambda item: -float(item[0]))
    cum_tp = 0
    precisions = []
    recalls = []
    for idx, (_score, is_tp) in enumerate(pairs, start=1):
        cum_tp += 1 if is_tp else 0
        precisions.append(cum_tp / idx)
        recalls.append(cum_tp / num_gt)
    ap = 0.0
    prev_recall = 0.0
    for precision, recall in zip(precisions, recalls):
        if recall > prev_recall:
            ap += (recall - prev_recall) * precision
            prev_recall = recall
    return ap


# ----------------------------------------------------------------------
# 内置评测器：检测 mAP@0.5
# ----------------------------------------------------------------------
def evaluate_det_map50(view: DatasetView, predict: Callable[[str], List[dict]],
                       iou_threshold: float = 0.5, **kwargs) -> dict:
    """检测评测：IoU 贪心匹配，输出 precision/recall/f1/ap50/per_class。"""
    started = time.time()
    per_class: Dict[str, dict] = {}
    total_gt = total_pred = 0

    def bucket(name: str) -> dict:
        return per_class.setdefault(name, {"tp": 0, "fp": 0, "gt": 0, "pairs": []})

    for sample in view.samples():
        try:
            preds = predict(sample["image"]) or []
        except Exception as exc:  # noqa: BLE001
            print("[Evaluator] 预测失败 %s: %s" % (os.path.basename(sample["image"]), exc))
            preds = []
        preds = [p for p in normalize_predictions(preds) if p.get("bbox")]
        total_gt += len(sample["objects"])
        total_pred += len(preds)

        gt_by_class: Dict[str, List[dict]] = {}
        for obj in sample["objects"]:
            gt_by_class.setdefault(obj["label"], []).append(obj)
            bucket(obj["label"])["gt"] += 1

        for label, gt_list in gt_by_class.items():
            preds_of_class = [p for p in preds if str(p.get("label") or "") == label]
            preds_of_class.sort(key=lambda p: -float(p.get("score", 1.0) or 0.0))
            used = set()
            for pred in preds_of_class:
                best_iou, best_index = 0.0, -1
                for index, gt in enumerate(gt_list):
                    if index in used:
                        continue
                    iou = box_iou(pred["bbox"], gt["bbox"])
                    if iou > best_iou:
                        best_iou, best_index = iou, index
                is_tp = best_iou >= iou_threshold and best_index >= 0
                if is_tp:
                    used.add(best_index)
                    bucket(label)["tp"] += 1
                else:
                    bucket(label)["fp"] += 1
                bucket(label)["pairs"].append((float(pred.get("score", 1.0) or 0.0), is_tp))

        # 预测了某个类、但本图没有该类真值 → 全部算误检
        for pred in preds:
            label = str(pred.get("label") or "")
            if label in gt_by_class:
                continue
            bucket(label)["fp"] += 1
            bucket(label)["pairs"].append((float(pred.get("score", 1.0) or 0.0), False))

    total_tp = sum(row["tp"] for row in per_class.values())
    total_fp = sum(row["fp"] for row in per_class.values())
    precision = total_tp / (total_tp + total_fp) if (total_tp + total_fp) else 0.0
    recall = total_tp / total_gt if total_gt else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0

    class_rows = {}
    aps = []
    for label, row in sorted(per_class.items()):
        ap = _ap_from_pairs(row["pairs"], row["gt"])
        if ap is not None:
            aps.append(ap)
        class_rows[label] = {
            "precision": row["tp"] / (row["tp"] + row["fp"]) if (row["tp"] + row["fp"]) else 0.0,
            "recall": row["tp"] / row["gt"] if row["gt"] else 0.0,
            "tp": row["tp"], "fp": row["fp"], "gt": row["gt"],
            "ap50": ap,
        }

    return {
        "evaluator": "det_map50",
        "precision": round(precision, 6),
        "recall": round(recall, 6),
        "f1": round(f1, 6),
        "ap50": round(sum(aps) / len(aps), 6) if aps else 0.0,
        "per_class": class_rows,
        "total_gt": total_gt,
        "total_pred": total_pred,
        "skipped_objects": dict(getattr(view, "_skipped", {}) or {}),
        "elapsed_ms": int((time.time() - started) * 1000),
    }


# ----------------------------------------------------------------------
# 注册表
# ----------------------------------------------------------------------
@dataclass
class EvaluatorSpec:
    """一个评测器：func(view, predict, **kwargs) -> dict。"""

    id: str
    label: str = ""
    func: Optional[Callable] = None
    owner: str = "core"
    description: str = ""

    def run(self, view: DatasetView, predict: Callable, **kwargs) -> dict:
        if self.func is None:
            raise RuntimeError("评测器 %s 没有实现" % self.id)
        return self.func(view, predict, **kwargs)


class EvaluatorRegistry:
    """全局评测器表（先注册者赢，内置 det_map50 启动早期占位）。"""

    def __init__(self) -> None:
        self._specs: Dict[str, EvaluatorSpec] = {}

    def register(self, spec: EvaluatorSpec) -> bool:
        eid = (getattr(spec, "id", "") or "").strip()
        if not eid:
            print("[Evaluators] 跳过评测器：id 为空")
            return False
        existing = self._specs.get(eid)
        if existing is not None and existing.owner != spec.owner:
            print("[Evaluators] 跳过评测器 %r：已被 %s 占用（先注册者赢）" % (eid, existing.owner))
            return False
        self._specs[eid] = spec
        return True

    def unregister(self, evaluator_id: str, owner: Optional[str] = None) -> bool:
        spec = self._specs.get((evaluator_id or "").strip())
        if spec is None:
            return False
        if owner is not None and spec.owner != owner:
            return False
        self._specs.pop(spec.id, None)
        return True

    def unregister_owner(self, owner: str) -> int:
        ids = [eid for eid, spec in self._specs.items() if spec.owner == owner]
        for eid in ids:
            self._specs.pop(eid, None)
        return len(ids)

    def get(self, evaluator_id: str) -> Optional[EvaluatorSpec]:
        return self._specs.get((evaluator_id or "").strip())

    def ids(self) -> List[str]:
        return sorted(self._specs)

    def list(self) -> List[EvaluatorSpec]:
        return [self._specs[k] for k in sorted(self._specs)]

    def run(self, evaluator_id: str, view: DatasetView, predict: Callable, **kwargs) -> dict:
        spec = self.get(evaluator_id)
        if spec is None:
            raise KeyError("未知评测器: %s（可用: %s）" % (evaluator_id, self.ids()))
        return spec.run(view, predict, **kwargs)

    def describe(self) -> dict:
        return {eid: {"label": s.label, "owner": s.owner, "description": s.description}
                for eid, s in self._specs.items()}


#: 全局评测器注册表
evaluators = EvaluatorRegistry()

_BUILTIN_SPECS = (
    EvaluatorSpec(id="det_map50", label="检测 mAP@0.5", func=evaluate_det_map50,
                  description="矩形框 IoU 0.5 贪心匹配，输出 P/R/F1/AP50"),
)


def ensure_builtin_evaluators() -> int:
    """注册内置评测器（幂等），返回本次新增数量。"""
    added = 0
    for spec in _BUILTIN_SPECS:
        if evaluators.get(spec.id) is None and evaluators.register(spec):
            added += 1
    return added
