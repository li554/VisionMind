# SPDX-License-Identifier: MIT
"""示例任务校验器：图像分类任务只接受矩形框，且每张图最多一个。"""


def validate_cls(shapes, image_size=None):
    """返回问题列表；空列表表示通过。

    Args:
        shapes: 当前图像的形状列表（每个元素含 type/points 等字段）
        image_size: (w, h)，可选
    """
    problems = []
    rectangles = [s for s in shapes if (s.get("type") or s.get("shape_type")) in ("rectangle", "rect")]
    if len(rectangles) != len(shapes):
        problems.append("图像分类任务只接受矩形框")
    if len(rectangles) > 1:
        problems.append("图像分类任务每张图最多一个框，当前 %d 个" % len(rectangles))
    return problems
