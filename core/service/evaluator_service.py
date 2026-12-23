# SPDX-License-Identifier: MIT
"""评测服务：把"数据集 + 模型 + 评测器"串起来，供 Agent 调用。

    eval.run(project_name="demo", model_id="vitmatte", evaluator="det_map50")
    eval.list(project_name="demo")

预测统一走 ModelFactory.create(model_id).predict(image_path)，因此本地权重、
远端后端、插件自带后端都能评（只要 predict 返回带 .boxes 的结果）。
"""
import json
import os
import time
from typing import List, Optional

from core.common.action_registry import action
from core.common.evaluators import (DatasetView, ensure_builtin_evaluators,
                                    evaluators, to_objects)


class EvaluatorService:
    """评测服务（注册为 eval.* action）。"""

    def __init__(self, project_service=None):
        self.project_service = project_service

    # ---- 路径解析 ----
    def _resolve_project_dir(self, project_name: str = "", project_dir: str = "") -> str:
        if project_dir:
            return os.path.abspath(project_dir)
        if not project_name:
            raise ValueError("请指定 project_dir 或 project_name")
        if self.project_service is None:
            raise ValueError("未接入项目服务，无法按 project_name 解析路径")
        from core.common.settings import settings
        base = getattr(self.project_service, "base_dir", "")
        candidates = [os.path.join(base, project_name)] if base else []
        output_root = settings.get("output_dir", "") or ""
        if output_root:
            candidates.append(os.path.join(output_root, project_name))
        for path in candidates:
            if path and os.path.isdir(path):
                return os.path.abspath(path)
        raise ValueError("未找到项目 %r（已尝试: %s）" % (project_name, candidates))

    @staticmethod
    def _evaluations_dir(project_dir: str) -> str:
        return os.path.join(project_dir, ".visionmind", "evaluations")

    # ---- Agent actions ----
    @action("eval.run", description="在项目 val 集上评测一个模型，返回 P/R/F1/AP50 并落盘",
            category="评测", scope="agent")
    def run(self, project_name: str = "", project_dir: str = "", model_id: str = "",
            evaluator: str = "det_map50", split: str = "val",
            task_type: str = "det", iou: float = 0.5) -> dict:
        ensure_builtin_evaluators()
        try:
            root = self._resolve_project_dir(project_name, project_dir)
        except ValueError as exc:
            return {"status": "error", "message": str(exc)}
        if not model_id:
            return {"status": "error", "message": "请指定 model_id（模型类型 id 或自定义实例名）"}
        if evaluators.get(evaluator) is None:
            return {"status": "error",
                    "message": "未知评测器 %r（可用: %s）" % (evaluator, evaluators.ids())}

        view = DatasetView(root, split=split, task_type=task_type)
        summary = view.summary()
        if summary["images"] == 0:
            return {"status": "error",
                    "message": "项目 %s 的 %s 集没有样本" % (os.path.basename(root), split)}

        from core.backend.core import ModelFactory
        from core.backend.model_runtime import runtime as model_runtime

        model = model_runtime.acquire(model_id, "evaluator",
                                      factory=lambda: ModelFactory.create(model_id))
        if model is None:
            return {"status": "error", "message": "模型 %r 加载失败（见启动日志）" % model_id}

        def predict(image_path: str) -> List[dict]:
            with model_runtime.inference_lock(model_id):
                result = model.predict(image_path)
            return to_objects(result)

        started = time.time()
        try:
            metrics = evaluators.run(evaluator, view, predict, iou_threshold=iou)
        except Exception as exc:  # noqa: BLE001
            return {"status": "error", "message": "评测失败: %s" % exc}
        finally:
            model_runtime.release(model_id, "evaluator")
            model_runtime.trim()

        skipped = metrics.get("skipped_objects") or {}
        if skipped:
            print("[Eval] 有 %d 个标注无法参与框检出评测，已跳过: %s" %
                  (sum(skipped.values()),
                   ", ".join("%s×%d" % (k, v) for k, v in sorted(skipped.items()))))

        record = {
            "evaluated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "project": os.path.basename(root),
            "project_dir": root,
            "model_id": model_id,
            "evaluator": evaluator,
            "split": split,
            "task_type": task_type,
            "iou": iou,
            "dataset": summary,
            "metrics": metrics,
            "elapsed_ms": int((time.time() - started) * 1000),
        }
        saved = self._save_record(root, record)
        return {"status": "success", "message": "评测完成：AP50=%.4f" % metrics.get("ap50", 0.0),
                "record": record, "saved_to": saved}

    @action("eval.list", description="列出项目的历史评测记录", category="评测", scope="agent")
    def list(self, project_name: str = "", project_dir: str = "", limit: int = 20) -> dict:
        try:
            root = self._resolve_project_dir(project_name, project_dir)
        except ValueError as exc:
            return {"status": "error", "message": str(exc)}
        folder = self._evaluations_dir(root)
        if not os.path.isdir(folder):
            return {"status": "success", "message": "还没有评测记录", "records": []}
        rows = []
        for fname in sorted(os.listdir(folder), reverse=True):
            if not fname.endswith(".json"):
                continue
            try:
                with open(os.path.join(folder, fname), "r", encoding="utf-8") as fp:
                    record = json.load(fp)
            except Exception:  # noqa: BLE001
                continue
            metrics = record.get("metrics") or {}
            rows.append({
                "file": fname,
                "evaluated_at": record.get("evaluated_at", ""),
                "model_id": record.get("model_id", ""),
                "evaluator": record.get("evaluator", ""),
                "split": record.get("split", ""),
                "ap50": metrics.get("ap50"),
                "f1": metrics.get("f1"),
                "images": (record.get("dataset") or {}).get("images"),
            })
            if len(rows) >= max(1, int(limit or 20)):
                break
        return {"status": "success", "message": "共 %d 条记录" % len(rows), "records": rows}

    # ---- 落盘 ----
    def _save_record(self, project_dir: str, record: dict) -> str:
        folder = self._evaluations_dir(project_dir)
        try:
            os.makedirs(folder, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            path = os.path.join(folder, "%s_%s.json" % (stamp, record.get("model_id", "model")))
            with open(path, "w", encoding="utf-8") as fp:
                json.dump(record, fp, ensure_ascii=False, indent=2)
            return path
        except Exception as exc:  # noqa: BLE001
            print("[Evaluator] 保存评测记录失败: %s" % exc)
            return ""
