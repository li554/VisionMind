# SPDX-License-Identifier: MIT
"""Agent 侧栏工厂：只建 QML 实现（core/agent/qml_sidebar.py）。

侧栏曾经有 QML（QtQuick）和 Web（QWebEngineView + QWebChannel）两套实现，
调用面完全同构。QML 版补齐消息复制、轮次收尾等业务逻辑后，Web 版已删除：
进程内少一个 Chromium，主题/字体缩放/高 DPI 也只走一套渲染栈。

工厂保留是有意的：main_window 只拿一个对象，装载失败的检查与报错集中在这里，
以后真要再换实现也不用动主窗口。
"""


def create_agent_sidebar(parent=None):
    """返回侧栏控件（QML 单一实现；装载失败直接抛错）。"""
    from core.agent.qml_sidebar import AgentQmlSidebar

    sidebar = AgentQmlSidebar(parent)
    if not getattr(sidebar, 'load_ok', False):
        error = getattr(sidebar, 'load_error', '')
        try:
            sidebar.deleteLater()
        except Exception:  # noqa: BLE001 - 清理失败不影响报错
            pass
        raise RuntimeError('QML 侧栏装载失败: %s' % error)
    return sidebar
