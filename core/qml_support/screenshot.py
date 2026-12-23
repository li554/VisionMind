# SPDX-License-Identifier: MIT
"""界面截图：离屏环境下抓 QWidget（含内嵌 QQuickWidget）存 PNG。

用途是给人看效果、给测试断言"页面确实渲染了"，不做图像比对。
"""

import os


def grab_page(widget, path, size=None):
    """抓取页面并保存为 PNG，返回保存后的绝对路径；失败返回空串。

    size 形如 (1280, 760)：给了就先 resize 再抓（离屏下尺寸不会自己来）。
    """
    try:
        if size:
            widget.resize(size[0], size[1])
        pixmap = widget.grab()
        if pixmap is None or pixmap.isNull():
            return ''
        out = os.path.abspath(path)
        parent = os.path.dirname(out)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        if not pixmap.save(out, 'PNG'):
            return ''
        return out
    except Exception as exc:  # noqa: BLE001
        print('[QmlHost] 截图失败: %s' % exc)
        return ''
