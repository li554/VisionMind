# SPDX-License-Identifier: MIT
"""标注格式插座：处理器接口 + 注册表 + 工厂。

具体格式（LabelMe / COCO / YOLO / VOC / Mask / SA-1B）由插件 `annotation_formats`
在 `plugin.json` 的 `contributes.formats` 里声明，本包不 import 任何实现；
注册表为空时工厂会按清单补登记一次（见 `factory._handlers`）。
"""
from .base import AnnotationFormat
from .factory import load_annotations, save_annotations, get_format, update_category, remove_category

__all__ = [
    'AnnotationFormat',
    'load_annotations',
    'save_annotations',
    'get_format',
    'update_category',
    'remove_category'
]
