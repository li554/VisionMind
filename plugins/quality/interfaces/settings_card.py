# SPDX-License-Identifier: AGPL-3.0-or-later
"""配置卡片示例。

说明：当前版本的「系统配置 → 插件配置」页面由 ConfigInterface 读取
plugins/quality/config.json 的 schema 自动生成；register_config_card 是
PluginContext 保留的扩展钩子。本卡片同时提供一套可直接复用的自定义
配置控件，便于宿主版本接入或后续扩展。
"""

import os

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QGridLayout, QVBoxLayout
from qfluentwidgets import (
    CaptionLabel,
    DoubleSpinBox,
    FluentIcon,
    PushButton,
    SpinBox,
    StrongBodyLabel,
)

from core.common.custom_card import SimpleSolidCardWidget as SimpleCardWidget
from core.common.plugin_config import PluginConfig

PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class QualitySettingsCard(SimpleCardWidget):
    settings_changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.config = PluginConfig(PLUGIN_DIR)
        self._init_ui()
        self.load_settings()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        layout.addWidget(StrongBodyLabel("图像质检设置"))

        grid = QGridLayout()
        grid.setSpacing(8)

        grid.addWidget(CaptionLabel("模糊阈值"), 0, 0)
        self.blur_spin = DoubleSpinBox()
        self.blur_spin.setRange(1.0, 1000.0)
        self.blur_spin.setSingleStep(5.0)
        grid.addWidget(self.blur_spin, 0, 1)

        grid.addWidget(CaptionLabel("亮度下限"), 1, 0)
        self.bright_min_spin = DoubleSpinBox()
        self.bright_min_spin.setRange(0.0, 255.0)
        grid.addWidget(self.bright_min_spin, 1, 1)

        grid.addWidget(CaptionLabel("亮度上限"), 2, 0)
        self.bright_max_spin = DoubleSpinBox()
        self.bright_max_spin.setRange(0.0, 255.0)
        grid.addWidget(self.bright_max_spin, 2, 1)

        grid.addWidget(CaptionLabel("最小宽度"), 3, 0)
        self.min_width_spin = SpinBox()
        self.min_width_spin.setRange(1, 10000)
        grid.addWidget(self.min_width_spin, 3, 1)

        grid.addWidget(CaptionLabel("最小高度"), 4, 0)
        self.min_height_spin = SpinBox()
        self.min_height_spin.setRange(1, 10000)
        grid.addWidget(self.min_height_spin, 4, 1)

        grid.addWidget(CaptionLabel("单次最多扫描"), 5, 0)
        self.max_images_spin = SpinBox()
        self.max_images_spin.setRange(1, 100000)
        grid.addWidget(self.max_images_spin, 5, 1)

        layout.addLayout(grid)

        self.save_btn = PushButton(FluentIcon.SAVE, "保存")
        self.save_btn.clicked.connect(lambda: self.save_settings())
        layout.addWidget(self.save_btn)

    def load_settings(self):
        self.blur_spin.setValue(float(self.config.get("blur_threshold", 80.0)))
        self.bright_min_spin.setValue(float(self.config.get("brightness_min", 35.0)))
        self.bright_max_spin.setValue(float(self.config.get("brightness_max", 225.0)))
        self.min_width_spin.setValue(int(self.config.get("min_width", 320)))
        self.min_height_spin.setValue(int(self.config.get("min_height", 240)))
        self.max_images_spin.setValue(int(self.config.get("max_images", 500)))

    def save_settings(self):
        if self.bright_min_spin.value() >= self.bright_max_spin.value():
            self.bright_max_spin.setValue(self.bright_min_spin.value() + 1.0)

        self.config.set("blur_threshold", self.blur_spin.value())
        self.config.set("brightness_min", self.bright_min_spin.value())
        self.config.set("brightness_max", self.bright_max_spin.value())
        self.config.set("min_width", self.min_width_spin.value())
        self.config.set("min_height", self.min_height_spin.value())
        self.config.set("max_images", self.max_images_spin.value())
        self.config.save()
        self.settings_changed.emit()
