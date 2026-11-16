# SPDX-License-Identifier: AGPL-3.0-or-later
"""MCP Core 服务：无 GUI 的项目数据 + 模型推理 + 渲染工具集。"""
from __future__ import annotations

import json
import os
import threading
from typing import Any, Dict, List, Optional

from .core_data import CoreData
from .core_inference import CoreInference, McpError
from .core_render import render_annotated_image

SERVER_NAME = "visionmind-mcp-core"
SERVER_VERSION = "1.0.0"

_MODEL_SCHEMA = {
    "oneOf": [
        {"type": "string", "description": "内置/已注册模型名，如 sam3、mobilesam_onnx"},
        {"type": "object", "description": "任意本地权重",
         "properties": {
             "weight_path": {"type": "string", "description": "本地权重绝对路径（任意路径）"},
             "model_type": {"type": "string", "description": "模型家族名，如 sam3 / mobilesam_onnx / yolo11n-seg"},
             "role": {"type": "string", "enum": ["interactive", "example", "plain", "refine"]},
         },
         "required": ["weight_path", "model_type", "role"],
         "additionalProperties": False},
    ]
}

_SELECTOR_SCHEMA = {
    "type": "object",
    "description": "选图方式；与 images 二选一。",
    "properties": {
        "mode": {"type": "string", "enum": ["all", "unlabeled", "paths"], "default": "all"},
        "keyword": {"type": "string"},
        "annotated": {"type": "boolean"},
        "split": {"type": "string"},
        "paths": {"type": "array", "items": {"type": "string"}},
    },
    "additionalProperties": False,
}

_BATCH_PROPS = {
    "images": {"type": "array", "items": {"type": "string"},
               "description": "显式图片列表（项目内文件名或绝对路径）；留空时用 selector"},
    "selector": _SELECTOR_SCHEMA,
    "save": {"type": "boolean", "default": True, "description": "默认直接写回标注"},
    "write_mode": {"type": "string", "enum": ["replace", "append"], "default": "replace"},
    "skip_existing": {"type": "boolean", "default": False},
    "include_results": {"type": "boolean", "default": False,
                        "description": "是否在响应中返回逐图标注（大数据量慎用）"},
    "max_images": {"type": "integer", "default": 0, "description": "0=全部"},
    "fail_fast": {"type": "boolean", "default": False},
}


def _tool(name, title, description, schema, read_only=False):
    return {"name": name, "title": title,
            "description": ("[read] " if read_only else "[write] ") + description,
            "inputSchema": schema,
            "annotations": {"readOnlyHint": read_only,
                            "destructiveHint": False,
                            "idempotentHint": read_only}}


TOOL_SPECS: List[Dict[str, Any]] = [
    _tool("project_list", "列出项目",
          "列出工作区所有项目：名称、路径、图片数、已标注图片数。",
          {"type": "object", "properties": {}, "additionalProperties": False}, True),
    _tool("project_get", "获取项目详情",
          "获取项目信息：任务类型、类别、规则、图片/标注统计、数据集版本列表。",
          {"type": "object", "properties": {"project": {"type": "string"}},
           "required": ["project"], "additionalProperties": False}, True),
    _tool("dataset_summary", "数据集统计",
          "统计图片数、已标注/未标注、按类别分布、按 train/val/test 划分数量。",
          {"type": "object", "properties": {"project": {"type": "string"}},
           "required": ["project"], "additionalProperties": False}, True),
    _tool("image_list", "列出图片",
          "按关键字/是否已标注/划分分页列出项目图片。",
          {"type": "object", "properties": {
              "project": {"type": "string"},
              "keyword": {"type": "string"},
              "annotated": {"type": "boolean"},
              "split": {"type": "string"},
              "limit": {"type": "integer", "default": 100},
              "offset": {"type": "integer", "default": 0},
          }, "required": ["project"], "additionalProperties": False}, True),
    _tool("image_get", "获取图片信息",
          "返回图片宽高、路径、标注数量、数据集划分。",
          {"type": "object", "properties": {
              "project": {"type": "string"}, "image": {"type": "string"}},
           "required": ["project", "image"], "additionalProperties": False}, True),
    _tool("annotation_get", "读取标注",
          "读取指定图片的标注（label、bbox、polygons、conf）。",
          {"type": "object", "properties": {
              "project": {"type": "string"}, "image": {"type": "string"}},
           "required": ["project", "image"], "additionalProperties": False}, True),
    _tool("annotation_stats", "标注统计",
          "统计项目标注：已标注图片、标注总数、类别分布、划分分布。",
          {"type": "object", "properties": {"project": {"type": "string"},
                                            "limit_images": {"type": "integer", "default": 0}},
           "required": ["project"], "additionalProperties": False}, True),
    _tool("dataset_version_list", "数据集版本列表",
          "列出项目 versions/ 下的数据集版本及元数据。",
          {"type": "object", "properties": {"project": {"type": "string"}},
           "required": ["project"], "additionalProperties": False}, True),
    _tool("model_list", "模型清单",
          "列出内置/自定义模型：角色（interactive/example/plain/refine）、能力、权重是否就绪。",
          {"type": "object", "properties": {}, "additionalProperties": False}, True),
    _tool("annotate_text", "文本标注",
          "用文本提示模型（sam3/yoloe 等）对一张或多张图推理并写回标注。批量一次跑完。",
          {"type": "object", "properties": {
              "project": {"type": "string"},
              "text": {"type": "string"},
              "model": _MODEL_SCHEMA,
              "label": {"type": "string", "description": "写回标注的类别名；默认用 text"},
              "conf": {"type": "number", "default": 0.3},
              "max_objects": {"type": "integer", "default": 0},
              **_BATCH_PROPS,
          }, "required": ["project", "text"], "additionalProperties": False}),
    _tool("annotate_example", "示例标注",
          "用示例图片 + bbox 作为参考，对一张或多张图推理并写回标注（示例只支持 bbox）。",
          {"type": "object", "properties": {
              "project": {"type": "string"},
              "examples": {"type": "array", "items": {"type": "object", "properties": {
                  "image": {"type": "string"}, "bbox": {"type": "array", "items": {"type": "number"}},
                  "label": {"type": "string"}}, "required": ["image", "bbox"],
                  "additionalProperties": False}},
              "model": _MODEL_SCHEMA,
              "label": {"type": "string"},
              "conf": {"type": "number", "default": 0.3},
              "example_mode": {"type": "string", "enum": ["grid", "reuse", "copy_paste"], "default": "grid"},
              **_BATCH_PROPS,
          }, "required": ["project", "examples"], "additionalProperties": False}),
    _tool("annotate_interactive", "交互标注",
          "用点/框提示（SAM/SAM2/HQ-SAM/MobileSAM）逐图推理并写回。每张图需要自己的 boxes 或 points。",
          {"type": "object", "properties": {
              "project": {"type": "string"},
              "targets": {"type": "array", "items": {"type": "object", "properties": {
                  "image": {"type": "string"},
                  "boxes": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
                  "points": {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
                  "labels": {"type": "array", "items": {"type": "integer"}}},
                  "required": ["image"], "additionalProperties": False}},
              "model": _MODEL_SCHEMA,
              "label": {"type": "string"},
              "save": {"type": "boolean", "default": True},
              "write_mode": {"type": "string", "enum": ["replace", "append"], "default": "replace"},
              "include_results": {"type": "boolean", "default": False},
              "fail_fast": {"type": "boolean", "default": False},
          }, "required": ["project", "targets"], "additionalProperties": False}),
    _tool("annotate_plain", "普通模型标注",
          "用用户训练的普通检测/分割模型（YOLO 等）批量推理并写回，不需要提示词。",
          {"type": "object", "properties": {
              "project": {"type": "string"},
              "model": _MODEL_SCHEMA,
              "label": {"type": "string"},
              "conf": {"type": "number", "default": 0.5},
              **_BATCH_PROPS,
          }, "required": ["project", "model"], "additionalProperties": False}),
    _tool("refine_annotations", "细化标注",
          "用细化模型（vitmatte/cascadepsp）对 bbox 区域生成精细 mask，并可选写回标注。",
          {"type": "object", "properties": {
              "project": {"type": "string"},
              "targets": {"type": "array", "items": {"type": "object", "properties": {
                  "image": {"type": "string"},
                  "bbox": {"type": "array", "items": {"type": "number"}}},
                  "required": ["image", "bbox"], "additionalProperties": False}},
              "model": _MODEL_SCHEMA,
              "label": {"type": "string", "default": "object"},
              "save": {"type": "boolean", "default": True},
              "write_mode": {"type": "string", "enum": ["replace", "append"], "default": "append"},
          }, "required": ["project", "targets"], "additionalProperties": False}),
    _tool("render_annotated_image", "渲染标注图",
          "把图片与标注渲染成带框/标签/掩码的预览图，返回图片内容（base64）和保存路径。",
          {"type": "object", "properties": {
              "project": {"type": "string"},
              "image": {"type": "string"},
              "annotations": {"type": "array", "items": {"type": "object"},
                              "description": "可选：直接渲染这组标注；缺省从磁盘读取"},
              "output_path": {"type": "string"},
              "max_width": {"type": "integer", "default": 1600},
              "crop": {"type": "object", "properties": {
                  "bbox": {"type": "array", "items": {"type": "number"}},
                  "padding": {"type": "number"}}, "additionalProperties": False},
              "style": {"type": "object", "additionalProperties": True},
              "save": {"type": "boolean", "default": True},
              "response_mode": {"type": "string", "enum": ["auto", "inline", "path"], "default": "auto"},
          }, "required": ["project", "image"], "additionalProperties": False}),
]


class CoreMcpService:
    server_name = SERVER_NAME
    server_version = SERVER_VERSION
    supports_request_cancel = True
    instructions = (
        "VisionMind 本地项目数据/标注服务。先 project_get / dataset_summary / image_list 了解数据；"
        "标注用 annotate_text / annotate_example / annotate_interactive / annotate_plain，"
        "模型会在工具内部自动加载（也支持 model={weight_path,model_type,role} 直接传本地权重）；"
        "标注默认写回，渲染用 render_annotated_image；批量调用会一次跑完并返回汇总。"
    )

    def __init__(self, projects_dir: Optional[str] = None):
        self.data = CoreData(projects_dir)
        self.infer = CoreInference(self.data)
        self.host = "127.0.0.1"
        self.port = 8792
        self.status = "stopped"
        self._lock = threading.Lock()
        self._cancel_events: Dict[Any, threading.Event] = {}

    # ------------------------------------------------------------------ MCP 元信息
    def tool_definitions(self) -> List[Dict[str, Any]]:
        return TOOL_SPECS

    def health(self) -> Dict[str, Any]:
        return {"status": "ok" if self.status == "running" else self.status,
                "server": SERVER_NAME, "version": SERVER_VERSION,
                "endpoint": f"http://{self.host}:{self.port}/mcp",
                "projects_dir": str(self.data.root), "tools": len(TOOL_SPECS)}

    # ------------------------------------------------------------------ 调度
    def cancel(self, request_id: Any) -> None:
        with self._lock:
            ev = self._cancel_events.get(request_id)
        if ev is not None:
            ev.set()

    def call_tool(self, name: str, arguments: Any, request_id: Any = None) -> Dict[str, Any]:
        event = None
        if request_id is not None:
            event = threading.Event()
            with self._lock:
                self._cancel_events[request_id] = event
        try:
            return self._call_tool(name, arguments, event)
        finally:
            if request_id is not None:
                with self._lock:
                    self._cancel_events.pop(request_id, None)

    def _call_tool(self, name: str, arguments: Any, event=None) -> Dict[str, Any]:
        args = arguments or {}
        if not isinstance(args, dict):
            return {"ok": False, "tool": name, "error": "arguments 必须是对象"}
        try:
            if name == "project_list":
                result = self.data.projects()
            elif name == "project_get":
                result = self.data.project_get(args["project"])
            elif name == "dataset_summary":
                result = self.data.annotation_stats(args["project"], int(args.get("limit_images") or 0))
            elif name == "image_list":
                result = self.data.list_images(args["project"], keyword=args.get("keyword", ""),
                                               annotated=args.get("annotated"),
                                               split=args.get("split"),
                                               limit=int(args.get("limit") or 100),
                                               offset=int(args.get("offset") or 0))
            elif name == "image_get":
                result = self.data.image_info(args["project"], args["image"])
            elif name == "annotation_get":
                result = self.data.read_annotations(args["project"], args["image"])
            elif name == "annotation_stats":
                result = self.data.annotation_stats(args["project"], int(args.get("limit_images") or 0))
            elif name == "dataset_version_list":
                result = self.data.list_versions(args["project"])
            elif name == "model_list":
                result = self.data.model_list()
            elif name == "annotate_text":
                result = self.infer.annotate_text(args["project"], args["text"],
                                                  **self._batch_kwargs(args), cancel_event=event)
            elif name == "annotate_example":
                result = self.infer.annotate_example(args["project"], args["examples"],
                                                     **self._batch_kwargs(args), cancel_event=event)
            elif name == "annotate_plain":
                kw = self._batch_kwargs(args)
                kw.pop("model", None)
                kw.pop("label", None)
                kw.pop("conf", None)
                result = self.infer.annotate_plain(args["project"], model=args.get("model"),
                                                   label=args.get("label", ""),
                                                   conf=float(args.get("conf", 0.5)),
                                                   **kw, cancel_event=event)
            elif name == "annotate_interactive":
                result = self.infer.annotate_interactive(
                    args["project"], args["targets"], model=args.get("model"),
                    label=args.get("label", ""), save=bool(args.get("save", True)),
                    write_mode=args.get("write_mode", "replace"),
                    include_results=bool(args.get("include_results", False)),
                    fail_fast=bool(args.get("fail_fast", False)), cancel_event=event)
            elif name == "refine_annotations":
                result = self.infer.refine_annotations(
                    args["project"], args["targets"], model=args.get("model"),
                    label=args.get("label", "object"), save=bool(args.get("save", True)),
                    write_mode=args.get("write_mode", "append"))
            elif name == "render_annotated_image":
                return self._render(args)
            else:
                return {"ok": False, "tool": name, "error": f"未知工具: {name}"}
            return {"ok": True, "tool": name, "result": result}
        except McpError as e:
            return {"ok": False, "tool": name, "error": e.message, "detail": e.to_dict()}
        except KeyError as e:
            return {"ok": False, "tool": name, "error": f"缺少参数: {e}"}
        except Exception as e:
            import traceback
            traceback.print_exc()
            return {"ok": False, "tool": name, "error": f"{type(e).__name__}: {e}"}

    @staticmethod
    def _batch_kwargs(args: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "images": args.get("images"),
            "selector": args.get("selector"),
            "model": args.get("model"),
            "label": args.get("label", ""),
            "conf": float(args.get("conf", 0.3)),
            "save": bool(args.get("save", True)),
            "write_mode": args.get("write_mode", "replace"),
            "skip_existing": bool(args.get("skip_existing", False)),
            "include_results": bool(args.get("include_results", False)),
            "max_images": int(args.get("max_images") or 0),
            "fail_fast": bool(args.get("fail_fast", False)),
        }

    def _render(self, args: Dict[str, Any]) -> Dict[str, Any]:
        project = args["project"]
        image = args["image"]
        pdir = self.data.project_dir(project)
        img_path = self.data.image_path(project, image)
        annotations = args.get("annotations")
        if annotations is None:
            annotations = self.data.read_annotations(project, img_path.name)["annotations"]
        mode = args.get("response_mode", "auto")
        save = bool(args.get("save", True))
        result = render_annotated_image(
            pdir, img_path, annotations,
            output_path=args.get("output_path"),
            max_width=int(args.get("max_width") or 1600),
            crop=args.get("crop"), save=save, style=args.get("style"))
        content = [{"type": "text", "text": json.dumps(
            {k: v for k, v in result.items() if k not in ("base64",)},
            ensure_ascii=False)}]
        if mode in ("auto", "inline") and result.get("base64"):
            content.append({"type": "image", "mimeType": result.get("mimeType", "image/jpeg"),
                            "data": result["base64"]})
        structured = {"ok": True, "tool": "render_annotated_image",
                      "result": {k: v for k, v in result.items() if k != "base64"}}
        return {"ok": True, "tool": "render_annotated_image",
                "result": structured["result"], "content": content,
                "structuredContent": structured}
