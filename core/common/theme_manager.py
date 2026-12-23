# SPDX-License-Identifier: MIT
"""
主题管理器 - 管理应用程序的白天/夜晚主题切换

主题状态由本模块自持，不再依赖 qfluentwidgets 的全局 qconfig：切换时只做三件事
——改自身状态、同步 QApplication 调色板（apply_app_palette）、发 theme_changed。
QSS 由 MainWindow._on_theme_changed 重新加载；QML 侧的 ThemeBridge / DshTokens
订阅本信号刷新色板。
"""
from PySide6.QtCore import QObject, Signal

from .settings import settings


class ThemeManager(QObject):
    """
    主题管理器，负责管理应用程序的白天/夜晚主题切换
    """
    theme_changed = Signal(str)  # 主题改变时发出的信号，参数为主题名称 'light' 或 'dark'

    def __init__(self):
        super().__init__()
        self._current_theme = 'dark'  # 默认主题
        self._load_theme()

    def _load_theme(self):
        """从设置中加载主题配置"""
        saved_theme = settings.get('theme', 'dark')
        self._current_theme = saved_theme if saved_theme in ['light', 'dark'] else 'dark'
        self._apply_theme(self._current_theme, save=False)

    def _apply_theme(self, theme: str, save: bool = True):
        """
        应用主题
        
        Args:
            theme: 主题名称，'light' 或 'dark'
            save: 是否保存到设置文件
        """
        self._current_theme = theme
        
        if save:
            settings.set('theme', theme)
        
        # 把应用调色板也切过来：Windows 系统深色模式下 Qt 的默认调色板是深色，
        # 只换 QSS 会让没写颜色的控件变成白字白底（对话框里出现过）。
        # 显式传主题：本模块初始化时全局实例还没赋值，apply_app_palette 内部
        # 再走 is_dark() 会循环导入失败并被当成亮色。
        try:
            from .widgets.theme_colors import apply_app_palette
            apply_app_palette(self._current_theme)
        except Exception as exc:  # noqa: BLE001
            print('[ThemeManager] 应用调色板同步失败: %s' % exc)

        # 发出主题改变信号
        self.theme_changed.emit(theme)

    def set_theme(self, theme: str):
        """
        设置主题
        
        Args:
            theme: 主题名称，'light' 或 'dark'
        """
        if theme not in ['light', 'dark']:
            theme = 'dark'
        
        if theme != self._current_theme:
            self._apply_theme(theme)

    def toggle_theme(self):
        """切换主题（白天/夜晚）"""
        new_theme = 'light' if self._current_theme == 'dark' else 'dark'
        self.set_theme(new_theme)

    def get_current_theme(self) -> str:
        """
        获取当前主题
        
        Returns:
            当前主题名称，'light' 或 'dark'
        """
        return self._current_theme

    def is_dark_theme(self) -> bool:
        """
        判断当前是否为暗色主题
        
        Returns:
            True 如果是暗色主题，否则 False
        """
        return self._current_theme == 'dark'

    def is_light_theme(self) -> bool:
        """
        判断当前是否为亮色主题
        
        Returns:
            True 如果是亮色主题，否则 False
        """
        return self._current_theme == 'light'


# 全局主题管理器实例
theme_manager = ThemeManager()


def is_dark() -> bool:
    """当前是否深色主题。

    全局唯一入口：图标、卡片、对话框等不再 import qfluentwidgets 的
    isDarkTheme，统一问这里。
    """
    return theme_manager.is_dark_theme()
