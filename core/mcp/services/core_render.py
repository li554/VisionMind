# SPDX-License-Identifier: MIT
"""MCP Core 渲染：把标注画到图片上，返回图片内容与保存路径。"""
from __future__ import annotations

import base64
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

from .path_guard import (PathGuardError, ensure_within, is_within,
                         reject_parent_reference)

FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
]


def _font(size: int):
    for path in FONT_CANDIDATES:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _color(label: str) -> Tuple[int, int, int]:
    palette = [
        (34, 211, 238), (251, 146, 60), (74, 222, 128), (167, 139, 250),
        (244, 114, 182), (250, 204, 21), (96, 165, 250), (248, 113, 113),
    ]
    return palette[sum(ord(c) for c in str(label)) % len(palette)]


def _resolve_output(project_dir: Path, image_name: str, output_path: Optional[str]) -> Path:
    renders = project_dir / ".renders"
    if output_path:
        raw = str(output_path).strip()
        if not raw:
            raise ValueError("output_path 不能为空")
        reject_parent_reference(raw, "output_path")
        p = Path(raw)
        candidate = p if p.is_absolute() else renders / p
    else:
        candidate = renders / f"{Path(image_name).stem}_annotated.jpg"
    resolved = ensure_within(project_dir, candidate, what="output_path")
    renders_real = ensure_within(project_dir, renders, what="renders 目录")
    if not is_within(renders_real, resolved):
        raise PathGuardError("output_path 越界：必须位于项目 .renders 目录内")
    if resolved.suffix.lower() not in (".jpg", ".jpeg"):
        raise ValueError("output_path 仅支持 .jpg/.jpeg")
    return resolved


def render_annotated_image(project_dir: Path, image_path: Path, annotations: List[dict],
                           output_path: Optional[str] = None, max_width: int = 1600,
                           crop: Optional[dict] = None, save: bool = True,
                           style: Optional[dict] = None) -> Dict[str, Any]:
    style = style or {}
    show_boxes = bool(style.get("show_boxes", True))
    show_masks = bool(style.get("show_masks", True))
    show_labels = bool(style.get("show_labels", True))
    fill_alpha = float(style.get("fill_alpha", 0.22))
    line_width = int(style.get("line_width", 3))
    font_size = int(style.get("font_size", 18))

    image_path = ensure_within(project_dir, image_path, what="image")
    img = Image.open(image_path).convert("RGB")
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font = _font(max(12, font_size))

    for ann in annotations:
        label = str(ann.get("label", "object"))
        rgb = _color(label)
        polygons = ann.get("polygons") or []
        if show_masks and polygons:
            for poly in polygons:
                pts = [(float(x), float(y)) for x, y in poly]
                if len(pts) >= 3:
                    draw.polygon(pts, fill=rgb + (int(255 * fill_alpha),),
                                 outline=rgb + (255,))
        if show_boxes and ann.get("bbox"):
            x, y, w, h = [float(v) for v in ann["bbox"]]
            draw.rectangle([x, y, x + w, y + h], outline=rgb + (255,), width=line_width)
        if show_labels:
            x, y, w, h = [float(v) for v in (ann.get("bbox") or [0, 0, 0, 0])]
            text = label
            bbox = draw.textbbox((0, 0), text, font=font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            ty = max(0, y - th - 8)
            draw.rectangle([x, ty, x + tw + 10, ty + th + 8], fill=rgb + (235,))
            draw.text((x + 5, ty + 3), text, font=font, fill=(10, 14, 20, 255))

    out = Image.alpha_composite(img.convert("RGBA"), overlay)
    if crop and crop.get("bbox"):
        bx = [float(v) for v in crop["bbox"]]
        pad = float(crop.get("padding", 0))
        box = (max(0, bx[0] - pad), max(0, bx[1] - pad),
               min(out.width, bx[0] + bx[2] + pad), min(out.height, bx[1] + bx[3] + pad))
        out = out.crop(tuple(int(v) for v in box))
    if max_width and out.width > max_width:
        ratio = max_width / float(out.width)
        out = out.resize((max_width, max(1, int(out.height * ratio))), Image.LANCZOS)

    result = {"width": out.width, "height": out.height, "annotation_count": len(annotations)}
    if save:
        path = _resolve_output(project_dir, image_path.name, output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        out.convert("RGB").save(path, "JPEG", quality=88)
        result["path"] = str(path)
        with open(path, "rb") as f:
            result["base64"] = base64.b64encode(f.read()).decode("ascii")
        result["mimeType"] = "image/jpeg"
    return result
