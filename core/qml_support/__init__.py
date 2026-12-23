# SPDX-License-Identifier: MIT
"""QML 页面公共设施：装载器、色表桥、通用列表模型、截图助手。

为什么单独成包：自动化测试页验证过的 QML 方案（QQuickWidget + core/qml/Shadcn）
现在要给其它页面复用。每页自己写一遍 QQuickWidget 创建、导入路径、主题注入、
场景清理很容易漏（漏一次就是 QML 报 null 或 import 失败），集中在这里只写一遍。
"""

from .host import QmlHost
from .theme import ThemeBridge
from .models import DictListModel
from .screenshot import grab_page

__all__ = ['QmlHost', 'ThemeBridge', 'DictListModel', 'grab_page']
