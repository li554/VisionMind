# SPDX-License-Identifier: MIT
import os
from typing import List, Dict, Any, Optional, Type
from .base import AnnotationFormat, AnnotationData, SaveData, debug_enabled as _debug_enabled


#: 兼容旧引用：内容由 format_registry 在首次访问时同步刷新。
#: 新增格式请走 plugin.json 的 contributes.formats，而不是改这里。
FORMAT_HANDLERS: List[Type[AnnotationFormat]] = []


def _handlers() -> List[Type[AnnotationFormat]]:
    """当前生效的格式处理器（由插件 contributes.formats 声明，按 priority/注册序）。"""
    from .registry import format_registry
    handlers = format_registry.handlers()
    if not handlers:
        # 插件尚未装载（服务端/MCP/启动早期）：按清单补一次，失败则保持空表
        try:
            from core.plugin_bootstrap import bootstrap_manifest_contributions
            bootstrap_manifest_contributions(kinds=("formats",))
        except Exception:  # noqa: BLE001 - 引导失败不应掩盖调用方自己的错误处理
            pass
        handlers = format_registry.handlers()
    FORMAT_HANDLERS[:] = handlers
    return handlers


def _require_handlers(action: str) -> List[Type[AnnotationFormat]]:
    handlers = _handlers()
    if not handlers:
        raise RuntimeError("标注格式未装载（%s）：请确认插件 annotation_formats 已加载" % action)
    return handlers


def get_format(file_path: str) -> Optional[Type[AnnotationFormat]]:
    """
    根据文件路径自动检测标注格式

    Args:
        file_path: 标注文件路径

    Returns:
        对应的格式处理器类，如果无法识别则返回 None
    """
    for handler in _handlers():
        if handler.can_load(file_path):
            return handler
    return None


def load_annotations(file_path: str, **kwargs) -> AnnotationData:
    """
    自动检测格式并加载标注

    Args:
        file_path: 标注文件路径
        **kwargs: 额外参数
            - image_path: 图像文件路径（用于获取图像尺寸和匹配）

    Returns:
        AnnotationData: 统一格式的标注数据
        {
            "annotations": [...],
            "image_info": {"filename": str, "width": int, "height": int},
            "categories": [{"id": int, "name": str}, ...]
        }
    """
    handler = get_format(file_path)
    if handler:
        return handler.load(file_path, **kwargs)

    ext = os.path.splitext(file_path)[1].lower()
    # 无法识别的格式（例如别的应用写出的 v2 文档）属于预期情况，默认静默；
    # 需要排查时打开 VISIONMIND_DEBUG
    if _debug_enabled():
        print(f"[factory] Unsupported format: {ext} -> {os.path.basename(file_path)}")
    return {"annotations": [], "image_info": {}, "categories": []}


def save_annotations(
    data: SaveData,
    output_path: str,
    format_type: Optional[str] = None,
    **kwargs
) -> None:
    """
    保存标注到文件

    Args:
        data: 统一格式的保存数据
        {
            "annotations": [...],
            "image_info": {"filename": str, "width": int, "height": int},
            "categories": [{"id": int, "name": str}, ...]
        }
        output_path: 输出文件路径
        format_type: 指定格式类型 ('labelme', 'coco', 'yolo', 'yoloseg', 'yoloobb', 'voc', 'mask', 'sa1b')
        **kwargs: 额外参数
            - mode: 任务模式 ('det', 'seg', 'obb')，用于YOLO格式
            - mask_type: Mask类型 ('grayscale', 'colored', 'binary', 'both')
    """
    handler = _get_handler(output_path, format_type)

    if handler:
        handler.save(data, output_path, **kwargs)
    else:
        _require_handlers("保存 %s" % output_path)
        print(f"[factory] Cannot determine format for: {output_path}")


def update_category(dir_path: str, old_label: str, new_label: str) -> int:
    """
    更新目录中所有格式的类别名称

    Args:
        dir_path: 目录路径
        old_label: 旧类别名称
        new_label: 新类别名称

    Returns:
        处理的文件数量
    """
    total_processed = 0
    for handler in _handlers():
        total_processed += handler.update_category(dir_path, old_label, new_label)
    return total_processed


def remove_category(dir_path: str, category_name: str) -> int:
    """
    从目录中删除所有格式的指定类别标注

    Args:
        dir_path: 目录路径
        category_name: 要删除的类别名称

    Returns:
        处理的文件数量
    """
    total_processed = 0
    for handler in _handlers():
        total_processed += handler.remove_category(dir_path, category_name)
    return total_processed


def scan_categories(dir_path: str, format_type: Optional[str] = None) -> List[Dict[str, Any]]:
    """
    扫描目录中的类别信息

    Args:
        dir_path: 目录路径
        format_type: 指定格式类型，如果为None则扫描所有格式

    Returns:
        类别列表 [{"id": int, "name": str}, ...]
    """
    if format_type:
        handler = _get_handler("", format_type)
        if handler:
            return handler.scan_categories(dir_path)
        return []
    
    all_categories = {}
    for handler in _handlers():
        categories = handler.scan_categories(dir_path)
        for cat in categories:
            name = cat.get("name", "")
            if name and name not in all_categories:
                all_categories[name] = cat
    
    return list(all_categories.values())


def _get_handler(output_path: str, format_type: Optional[str] = None) -> Optional[Type[AnnotationFormat]]:
    """获取格式处理器。

    注册表为空时先按插件清单引导一次：服务端/MCP 进程可能从未走过启动引导，
    否则按 id 查格式会全部落空（保存被静默跳过）。
    """
    from .registry import format_registry
    if not format_registry.handlers():
        _handlers()
    if format_type:
        # 先查注册表：插件贡献的格式以其 id 直接可用
        try:
            from .registry import format_registry
            by_id = format_registry.get_by_id(format_type.lower())
        except Exception:  # noqa: BLE001
            by_id = None
        if by_id is not None:
            return by_id

        # 兼容历史写法：yoloseg/yoloobb 归 YOLO 家族；json/txt/xml/png 等按扩展名匹配
        try:
            from .registry import format_registry
            family = format_registry.family(format_type)
            if family and family != format_type.lower():
                by_family = format_registry.get_by_id(family)
                if by_family is not None:
                    return by_family
            return format_registry.get_by_extension(format_type)
        except Exception:  # noqa: BLE001
            return None

    return get_format(output_path)
