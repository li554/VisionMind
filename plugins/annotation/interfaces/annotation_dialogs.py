# SPDX-License-Identifier: MIT
"""
标注插件对话框类

包含：类别选择、转换确认、添加自定义模型、模型管理对话框。
示例库管理 (ExampleLibraryDialog) 和 提示词管理 (PromptLibraryDialog) 已迁移到 core/common/widgets/。
"""

import os
import re

from PySide6.QtCore import Qt, QSize, QEvent
from PySide6.QtGui import QPixmap, QIcon
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QFileDialog,
                             QDialog, QWidget, QLabel, QTabWidget,
                             QListWidgetItem, QPushButton)
from core.common.widgets.compat import (BodyLabel, CaptionLabel, CheckBox, ComboBox,
                                        IconWidget, InfoBar, LineEdit, ListWidget,
                                        MessageBox, MessageBoxBase, PrimaryPushButton,
                                        PushButton, SubtitleLabel,
                                        TransparentToolButton)
from .ui_state import FIF

from core.common.widgets.base import BaseDialog, ProgressDialog
from core.backend.path_resolver import get_custom_models, save_custom_models
from core.common.settings import settings
from core.common.widgets.theme_colors import (border, brand, err, faint,
                                             hover_bg, soft_bg, sub)


class CategorySelectionDialog(BaseDialog):
    def __init__(self, categories, current_category=None, parent=None, recent_order=None):
        super().__init__(parent)
        self.setWindowTitle("选择类别")
        self.setMinimumWidth(300)
        self.selected_category = None

        layout = QVBoxLayout(self)
        self.list_widget = ListWidget()

        if recent_order:
            recent_cats = [c for c in recent_order if c in categories]
            remaining_cats = sorted([c for c in categories if c not in recent_order])
            ordered_cats = recent_cats + remaining_cats
        else:
            ordered_cats = sorted(categories.keys())

        for cat in ordered_cats:
            item = QListWidgetItem(cat)
            color = categories[cat]
            pixmap = QPixmap(16, 16)
            pixmap.fill(color)
            item.setIcon(QIcon(pixmap))
            self.list_widget.addItem(item)
            if cat == current_category:
                self.list_widget.setCurrentItem(item)

        self.list_widget.itemDoubleClicked.connect(self.on_item_double_clicked)
        layout.addWidget(self.list_widget)

        btn_layout = QHBoxLayout()
        self.ok_btn = PrimaryPushButton("确定")
        self.ok_btn.clicked.connect(self.accept)
        self.cancel_btn = PushButton("取消")
        self.cancel_btn.clicked.connect(self.reject)
        btn_layout.addStretch(1)
        btn_layout.addWidget(self.ok_btn)
        btn_layout.addWidget(self.cancel_btn)
        layout.addLayout(btn_layout)

    def on_item_double_clicked(self, item):
        self.accept()

    def get_selected_category(self):
        item = self.list_widget.currentItem()
        return item.text() if item else None


class ConversionDialog(MessageBox):
    def __init__(self, title, content, parent=None, mode='seg'):
        super().__init__(title, content, parent)
        self.yesButton.setText("AI 转换 (精准)")
        self.cancelButton.setText("取消 (不转换)")

        self.geo_button = PushButton("直接转换 (几何)", self)
        self.buttonLayout.insertWidget(1, self.geo_button)

        self.result_type = "cancel"

        self.yesButton.clicked.connect(self._on_ai_clicked)
        self.geo_button.clicked.connect(self._on_geo_clicked)
        self.cancelButton.clicked.connect(self.reject)

        if mode == 'seg':
            self.geo_button.setText("直接转换 (矩形)")
        else:
            self.geo_button.setText("直接转换 (几何)")

    def _on_ai_clicked(self):
        self.result_type = "agent"
        self.accept()

    def _on_geo_clicked(self):
        self.result_type = "geo"
        self.accept()


class AddCustomModelDialog(BaseDialog):
    def __init__(self, model_role: str = "auto", parent=None):
        super().__init__(parent)
        self.model_role = model_role
        self.setWindowTitle("添加自定义模型")
        self.setMinimumWidth(450)
        self.result_data = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        title_label = SubtitleLabel("添加自定义模型")
        title_label.setStyleSheet("font-size: 16px; font-weight: 600; background: transparent;")
        layout.addWidget(title_label)

        desc_label = CaptionLabel("配置自定义模型的参数，添加到可用模型列表")
        desc_label.setStyleSheet("color: %s; font-size: 12px; background: transparent;" % faint())
        layout.addWidget(desc_label)

        from core.backend.model_instances import roles_of, tasks_of, type_entry
        from core.backend.models.registry import get_registry

        self._role_label = {}
        all_roles = ["interactive", "example", "refine", "plain"]
        try:
            from core import model_api
            specs = model_api.list_roles()
            self._role_label = {s.id: s.label for s in specs}
            all_roles = [s.id for s in specs]
        except Exception:  # noqa: BLE001
            pass

        def _role_text(rid):
            return self._role_label.get(rid, rid)

        self._types = sorted(get_registry().keys())

        type_label = CaptionLabel("模型类型")
        type_label.setStyleSheet("font-size: 12px; color: %s; background: transparent;" % sub())
        layout.addWidget(type_label)
        self.type_combo = ComboBox()
        for tid in self._types:
            info = type_entry(tid) or {}
            roles = "/".join(_role_text(r) for r in roles_of(info)) or "未声明角色"
            tasks = ",".join(tasks_of(info)) or "全部任务"
            self.type_combo.addItem(f"{tid}（{roles}｜{tasks}）", userData=tid)
        if self._types:
            prefer = 0
            for idx, tid in enumerate(self._types):
                if model_role in roles_of(type_entry(tid) or {}):
                    prefer = idx
                    break
            self.type_combo.setCurrentIndex(prefer)
        self.type_combo.setFixedHeight(34)
        layout.addWidget(self.type_combo)

        # 类型完全由模型插件贡献：models_* 全被禁用时下拉为空，此时直接禁用
        # "确定"，否则用户只能撞上一句"未知的模型类型"。
        self.empty_hint = None
        if not self._types:
            self.empty_hint = CaptionLabel("未发现可用模型类型，请先在插件管理中启用 models_* 模型插件")
            self.empty_hint.setStyleSheet("color: %s; font-size: 12px; background: transparent;" % err())
            layout.addWidget(self.empty_hint)

        name_label = CaptionLabel("模型名称")
        name_label.setStyleSheet("font-size: 12px; color: %s; background: transparent;" % sub())
        layout.addWidget(name_label)
        self.name_edit = LineEdit()
        self.name_edit.setPlaceholderText("输入模型名称，不可与已有模型重名")
        self.name_edit.setFixedHeight(34)
        layout.addWidget(self.name_edit)

        path_label = CaptionLabel("权重文件路径")
        path_label.setStyleSheet("font-size: 12px; color: %s; background: transparent;" % sub())
        layout.addWidget(path_label)
        path_layout = QHBoxLayout()
        path_layout.setSpacing(8)
        self.path_edit = LineEdit()
        self.path_edit.setPlaceholderText("选择权重文件 (.pt/.pth/.onnx/.engine)")
        self.path_edit.setFixedHeight(34)
        self.browse_btn = PushButton(FIF.FOLDER, " 浏览")
        self.browse_btn.setFixedHeight(34)
        self.browse_btn.setMinimumWidth(80)
        self.browse_btn.clicked.connect(self._browse_file)
        path_layout.addWidget(self.path_edit)
        path_layout.addWidget(self.browse_btn)
        layout.addLayout(path_layout)

        pick_label = CaptionLabel("角色与任务（不勾选 = 继承类型声明）")
        pick_label.setStyleSheet("font-size: 12px; color: %s; background: transparent;" % sub())
        layout.addWidget(pick_label)
        picks = QHBoxLayout()
        picks.setSpacing(24)

        roles_col = QVBoxLayout()
        roles_col.setSpacing(4)
        roles_col.addWidget(CaptionLabel("角色"))
        self.role_checks = {}
        for rid in all_roles:
            cb = CheckBox(_role_text(rid))
            self.role_checks[rid] = cb
            roles_col.addWidget(cb)
        roles_col.addStretch(1)

        tasks_col = QVBoxLayout()
        tasks_col.setSpacing(4)
        tasks_col.addWidget(CaptionLabel("任务"))
        self.task_checks = {}
        try:
            from core.common.task_registry import task_registry
            for t in task_registry.all():
                if not getattr(t, "annotatable", True):
                    continue
                cb = CheckBox(getattr(t, "name", None) or t.id)
                self.task_checks[t.id] = cb
                tasks_col.addWidget(cb)
        except Exception:  # noqa: BLE001
            pass
        tasks_col.addStretch(1)

        picks.addLayout(roles_col)
        picks.addLayout(tasks_col)
        layout.addLayout(picks)

        self.inherit_btn = PushButton("恢复继承（清空勾选）")
        self.inherit_btn.setFixedHeight(28)
        self.inherit_btn.clicked.connect(self._clear_picks)
        layout.addWidget(self.inherit_btn)

        layout.addStretch(1)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch(1)
        self.cancel_btn = PushButton("取消")
        self.cancel_btn.setFixedSize(80, 36)
        self.cancel_btn.setStyleSheet("font-size: 13px;")
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn = PrimaryPushButton("确定")
        self.ok_btn.setFixedSize(80, 36)
        self.ok_btn.setStyleSheet("font-size: 13px;")
        self.ok_btn.clicked.connect(self._on_accept)
        self.ok_btn.setEnabled(bool(self._types))
        btn_layout.addWidget(self.cancel_btn)
        btn_layout.addWidget(self.ok_btn)
        layout.addLayout(btn_layout)

    def _browse_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择权重文件", "",
            "模型文件 (*.pt *.pth *.onnx *.engine);;所有文件 (*)"
        )
        if path:
            self.path_edit.setText(path)

    def _clear_picks(self):
        for cb in list(self.role_checks.values()) + list(self.task_checks.values()):
            cb.setChecked(False)

    def _on_accept(self):
        name = self.name_edit.text().strip()
        weight_path = self.path_edit.text().strip()
        type_id = self.type_combo.currentData() if self._types else ""

        if not name:
            InfoBar.warning("提示", "模型名称不能为空", parent=self)
            return
        if not type_id:
            InfoBar.warning("提示", "请先选择模型类型（需启用 models_* 插件）", parent=self)
            return

        from ..services.model_provider import models
        if name in models.all_ids():
            InfoBar.warning("提示", f"模型名称 '{name}' 已存在，请使用其他名称", parent=self)
            return
        if not weight_path or not os.path.exists(weight_path):
            InfoBar.warning("提示", "权重文件路径无效或文件不存在", parent=self)
            return

        roles = [rid for rid, cb in self.role_checks.items() if cb.isChecked()]
        tasks = [tid for tid, cb in self.task_checks.items() if cb.isChecked()]
        self.result_data = {
            "name": name,
            "type": type_id,
            "category": type_id,
            "weight_path": weight_path,
            "roles": roles,
            "tasks": tasks,
        }
        self.accept()


class ModelSelectionDialog(BaseDialog):
    def __init__(self, model_role: str = "auto", parent=None):
        super().__init__(parent)
        self.model_role = model_role
        self.setWindowTitle("管理%s" % self._role_label(model_role))
        self.setMinimumSize(560, 520)
        self._selected_model = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        title_label = SubtitleLabel(self.windowTitle())
        title_label.setStyleSheet("font-size: 16px; font-weight: 600; background: transparent;")
        layout.addWidget(title_label)

        desc_text = "选择要在菜单中显示的%s，或管理自定义模型" % self._role_label(model_role)
        desc_label = CaptionLabel(desc_text)
        desc_label.setStyleSheet("color: %s; font-size: 12px; background: transparent;" % faint())
        layout.addWidget(desc_label)

        self.tab_widget = QTabWidget()
        self.tab_widget.setStyleSheet("""
            QTabWidget::pane {
                border: none;
                background: transparent;
            }
            QTabBar::tab {
                background: transparent;
                padding: 8px 16px;
                margin: 0 2px;
                border-bottom: 2px solid transparent;
                color: %s;
                font-size: 13px;
            }
            QTabBar::tab:selected {
                color: %s;
                border-bottom: 2px solid %s;
            }
            QTabBar::tab:hover {
                color: %s;
            }
        """ % (faint(), brand(), brand(), sub()))

        builtin_tab = QWidget()
        builtin_layout = QVBoxLayout(builtin_tab)
        builtin_layout.setContentsMargins(0, 8, 0, 0)
        builtin_layout.setSpacing(8)

        builtin_toolbar = QHBoxLayout()
        builtin_toolbar.setSpacing(12)
        self.builtin_select_all = CheckBox("全选")
        self.builtin_select_all.setChecked(True)
        self.builtin_select_all.setStyleSheet("font-size: 13px; background: transparent;")
        self.builtin_select_all.stateChanged.connect(self._on_builtin_select_all)
        builtin_toolbar.addWidget(self.builtin_select_all)
        builtin_toolbar.addStretch(1)

        count_label = CaptionLabel()
        count_label.setStyleSheet("color: %s; font-size: 11px; background: transparent;" % faint())
        self._builtin_count_label = count_label
        builtin_toolbar.addWidget(count_label)
        builtin_layout.addLayout(builtin_toolbar)

        self.builtin_list = ListWidget()
        self.builtin_list.setStyleSheet("""
            QListWidget {
                border: none;
                background: transparent;
            }
            QListWidget::item {
                padding: 6px 8px;
            }
            QListWidget::item:selected {
                background: rgba(0, 120, 212, 0.15);
            }
            QListWidget::item:hover {
                background: %s;
            }
        """ % (hover_bg()))
        builtin_layout.addWidget(self.builtin_list)

        self.tab_widget.addTab(builtin_tab, "内置模型")

        custom_tab = QWidget()
        custom_layout = QVBoxLayout(custom_tab)
        custom_layout.setContentsMargins(0, 8, 0, 0)
        custom_layout.setSpacing(8)

        self.custom_list = ListWidget()
        self.custom_list.setMouseTracking(True)  # itemEntered 需要鼠标追踪
        self.custom_list.setStyleSheet("""
            QListWidget {
                border: none;
                background: transparent;
            }
            QListWidget::item {
                border: none;
            }
            QListWidget::item:selected {
                background: rgba(0, 120, 212, 0.15);
            }
            QListWidget::item:hover {
                background: transparent;
            }
        """)
        self.custom_list.itemEntered.connect(self._on_custom_item_entered)
        self.custom_list.installEventFilter(self)
        custom_layout.addWidget(self.custom_list)

        self.tab_widget.addTab(custom_tab, "自定义模型")

        layout.addWidget(self.tab_widget, 1)

        bottom_layout = QHBoxLayout()
        bottom_layout.addStretch(1)
        self.cancel_btn = PushButton("取消")
        self.cancel_btn.setFixedSize(80, 36)
        self.cancel_btn.setStyleSheet("font-size: 13px;")
        self.cancel_btn.clicked.connect(self.reject)
        self.ok_btn = PrimaryPushButton("确定")
        self.ok_btn.setFixedSize(80, 36)
        self.ok_btn.setStyleSheet("font-size: 13px;")
        self.ok_btn.clicked.connect(self._on_accept)
        bottom_layout.addWidget(self.cancel_btn)
        bottom_layout.addWidget(self.ok_btn)
        layout.addLayout(bottom_layout)

        self._refresh_builtin_list()
        self._refresh_custom_list()

    @staticmethod
    def _role_label(role: str) -> str:
        """角色显示名统一取注册表（插件新增角色也不会漏）。"""
        try:
            from core import model_api
            return model_api.role_label(role)
        except Exception:  # noqa: BLE001
            return role or "模型"

    def _role_settings_key(self) -> str:
        """角色白名单设置键（RoleSpec.enabledKey 优先，历史键名回退）。"""
        try:
            from core import model_api
            return model_api.role_enabled_key(self.model_role)
        except Exception:  # noqa: BLE001
            return "enabled_%s_models" % (self.model_role or "auto")

    def _rebuild_parent_menu(self):
        """模型列表变化后重建父界面菜单（内置四类与插件角色都覆盖）。"""
        parent = self.parent()
        if parent is None:
            return
        fn = getattr(parent, "_rebuild_model_menu_for_role", None)
        if callable(fn):
            fn(self.model_role)
            return
        from core.backend.models.registry import canonical_role

        rid = canonical_role(self.model_role or "")
        rebuild_map = {
            "interactive": "_rebuild_interactive_model_menu",
            "example": "_rebuild_auto_model_menu",
            "plain": "_rebuild_plain_model_menu",
            "refine": "_rebuild_refine_model_menu",
        }
        method = rebuild_map.get(rid) or rebuild_map.get((self.model_role or "").strip())
        if method and hasattr(parent, method):
            getattr(parent, method)()
        elif hasattr(parent, "_rebuild_role_model_menu"):
            parent._rebuild_role_model_menu(rid)

    def _refresh_builtin_list(self):
        self.builtin_list.clear()
        from ..services.model_provider import models
        all_models = models.list_ids(self.model_role)
        # 远端服务器的模型也会出现在 list_ids 里，但它们不是「内置型号」，
        # 不能进这一页（勾选后会写进白名单，服务器下线就变成过期 id，
        # 反过来把内置模型全过滤掉）。远端模型在页面下方单独列出。
        local_models = [m for m in all_models if not models.remote_of([m])]
        builtin = models.builtin_of(local_models)

        settings_key = self._role_settings_key()
        enabled = settings.get(settings_key, None)
        if enabled is not None:
            if isinstance(enabled, str):
                enabled = [enabled]
            wanted = set(str(x) for x in enabled if str(x).strip())
            kept = [m for m in builtin if m in wanted]
            enabled = kept or builtin[:]
        else:
            enabled = builtin[:]

        enabled_count = len([m for m in builtin if m in enabled])
        self._builtin_count_label.setText(f"已选 {enabled_count}/{len(builtin)}")

        for i, name in enumerate(builtin):
            item = QListWidgetItem()
            container = QWidget()
            container.setStyleSheet("background: transparent;")
            h_layout = QHBoxLayout(container)
            h_layout.setContentsMargins(8, 6, 8, 6)
            h_layout.setSpacing(12)

            checkbox = CheckBox()
            checkbox.setChecked(name in enabled)
            checkbox.setProperty("model_name", name)
            checkbox.setStyleSheet("background: transparent;")
            def on_checkbox_changed(state, item_ref=item):
                data = item_ref.data(Qt.ItemDataRole.UserRole)
                data["enabled"] = (state == Qt.CheckState.Checked.value)
                item_ref.setData(Qt.ItemDataRole.UserRole, data)
                self._update_select_all_state()
            checkbox.stateChanged.connect(on_checkbox_changed)
            h_layout.addWidget(checkbox)

            icon_label = QLabel()
            icon_label.setFixedSize(28, 28)
            icon_label.setStyleSheet("""
                QLabel {
                    background: rgba(0, 120, 212, 0.15);
                    border-radius: 6px;
                    color: #0078d4;
                    font-size: 12px;
                    font-weight: bold;
                }
            """)
            icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            icon_label.setText(name[0].upper() if name else "M")
            h_layout.addWidget(icon_label)

            info_layout = QVBoxLayout()
            info_layout.setSpacing(2)
            info_layout.setContentsMargins(0, 0, 0, 0)

            name_label = BodyLabel(name)
            name_label.setStyleSheet("font-size: 13px; background: transparent;")
            info_layout.addWidget(name_label)

            type_label = CaptionLabel("内置模型")
            type_label.setStyleSheet("color: %s; font-size: 11px; background: transparent;" % faint())
            info_layout.addWidget(type_label)

            h_layout.addLayout(info_layout, 1)

            item.setSizeHint(container.sizeHint())
            item.setData(Qt.ItemDataRole.UserRole, {"name": name, "enabled": name in enabled})
            self.builtin_list.addItem(item)
            self.builtin_list.setItemWidget(item, container)

        self._update_select_all_state()

    def _refresh_custom_list(self):
        self.custom_list.clear()

        # 顶部"假模型行"：与模型行同构（相同容器/边距/sizeHint 计算方式），
        # 保证左右对齐与行高一致；新添加的模型出现在它下方
        add_container = QWidget()
        add_container.setStyleSheet("background: transparent;")
        add_layout = QHBoxLayout(add_container)
        add_layout.setContentsMargins(8, 6, 8, 6)
        add_layout.setSpacing(12)
        add_layout.addWidget(self._build_add_custom_row())

        add_item = QListWidgetItem()
        add_item.setSizeHint(add_container.sizeHint())
        add_item.setFlags(Qt.ItemFlag.ItemIsEnabled)
        self.custom_list.addItem(add_item)
        self.custom_list.setItemWidget(add_item, add_container)

        from core.backend.model_instances import instance_store
        custom_models = []
        for rec in instance_store.by_role(self.model_role):
            item = dict(rec)
            item["category"] = rec.get("type", "")
            custom_models.append(item)
        for i, info in enumerate(custom_models):
            item = QListWidgetItem()
            container = QWidget()
            container.setStyleSheet("background: transparent;")
            h_layout = QHBoxLayout(container)
            h_layout.setContentsMargins(8, 6, 8, 6)
            h_layout.setSpacing(12)

            icon_label = QLabel()
            icon_label.setFixedSize(28, 28)
            icon_label.setStyleSheet("""
                QLabel {
                    background: rgba(16, 185, 129, 0.15);
                    border-radius: 6px;
                    color: #10b981;
                    font-size: 12px;
                    font-weight: bold;
                }
            """)
            icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            icon_label.setText(info['name'][0].upper() if info.get('name') else "C")
            h_layout.addWidget(icon_label)

            info_layout = QVBoxLayout()
            info_layout.setSpacing(2)
            info_layout.setContentsMargins(0, 0, 0, 0)

            name_label = BodyLabel(info['name'])
            name_label.setStyleSheet("font-size: 13px; background: transparent;")
            info_layout.addWidget(name_label)

            category_label = CaptionLabel(info['category'])
            category_label.setStyleSheet("color: %s; font-size: 11px; background: transparent;" % faint())
            info_layout.addWidget(category_label)

            h_layout.addLayout(info_layout, 1)

            del_btn = TransparentToolButton(FIF.DELETE, container)
            del_btn.setFixedSize(24, 24)
            del_btn.setToolTip("删除该模型")
            del_btn.setVisible(False)  # 悬浮该行时显示
            del_btn.setStyleSheet("""
                QToolButton {
                    border-radius: 4px;
                    background: transparent;
                }
                QToolButton:hover {
                    background: rgba(255, 80, 80, 0.15);
                }
            """)
            del_btn.clicked.connect(lambda checked, idx=i: self._on_delete_custom_at(idx))
            h_layout.addWidget(del_btn)

            item.setSizeHint(container.sizeHint())
            item.setData(Qt.ItemDataRole.UserRole, info)
            self.custom_list.addItem(item)
            self.custom_list.setItemWidget(item, container)

    def _build_add_custom_row(self):
        """假模型添加行按钮：透明虚线框，居中加号图标 + 文字说明"""
        button = QPushButton("  添加自定义模型")
        button.setObjectName("AddCustomModelRow")
        button.setIcon(FIF.ADD.icon())
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setMinimumHeight(44)
        button.setStyleSheet("""
            QPushButton {
                background: %s;
                border: 1px dashed %s;
                border-radius: 8px;
                color: %s;
                font-size: 13px;
                padding: 8px;
            }
            QPushButton:hover {
                background: rgba(0, 120, 212, 0.10);
                border-color: rgba(0, 120, 212, 0.55);
                color: #4da2ff;
            }
            QPushButton:pressed {
                background: rgba(0, 120, 212, 0.18);
            }
        """ % (soft_bg(), border(), faint()))
        button.clicked.connect(self._on_add_custom)
        return button

    def _on_custom_item_entered(self, item):
        """悬浮某行时仅显示该行的删除图标按钮"""
        self._set_delete_buttons_visible(item)

    def _set_delete_buttons_visible(self, active_item):
        for i in range(self.custom_list.count()):
            widget = self.custom_list.itemWidget(self.custom_list.item(i))
            if widget is None:
                continue
            btn = widget.findChild(TransparentToolButton)
            if btn is not None:
                btn.setVisible(self.custom_list.item(i) is active_item)

    def eventFilter(self, obj, event):
        """鼠标离开自定义模型列表时隐藏所有删除按钮"""
        if obj is self.custom_list and event.type() == QEvent.Type.Leave:
            self._set_delete_buttons_visible(None)
        return super().eventFilter(obj, event)

    def _on_builtin_select_all(self, state):
        checked = state == Qt.CheckState.Checked.value
        for i in range(self.builtin_list.count()):
            item = self.builtin_list.item(i)
            container = self.builtin_list.itemWidget(item)
            checkbox = container.findChild(CheckBox)
            if checkbox:
                checkbox.blockSignals(True)
                checkbox.setChecked(checked)
                checkbox.blockSignals(False)
            data = item.data(Qt.ItemDataRole.UserRole)
            data["enabled"] = checked
            item.setData(Qt.ItemDataRole.UserRole, data)
        self._update_builtin_count()

    def _update_select_all_state(self):
        all_checked = True
        for i in range(self.builtin_list.count()):
            item = self.builtin_list.item(i)
            data = item.data(Qt.ItemDataRole.UserRole)
            if not data.get("enabled", True):
                all_checked = False
                break
        self.builtin_select_all.blockSignals(True)
        self.builtin_select_all.setChecked(all_checked)
        self.builtin_select_all.blockSignals(False)
        self._update_builtin_count()

    def _update_builtin_count(self):
        enabled_count = 0
        total_count = self.builtin_list.count()
        for i in range(total_count):
            item = self.builtin_list.item(i)
            data = item.data(Qt.ItemDataRole.UserRole)
            if data.get("enabled", True):
                enabled_count += 1
        self._builtin_count_label.setText(f"已选 {enabled_count}/{total_count}")

    def _on_accept(self):
        enabled = []
        for i in range(self.builtin_list.count()):
            item = self.builtin_list.item(i)
            data = item.data(Qt.ItemDataRole.UserRole)
            if data.get("enabled", True):
                name = data["name"]
                # 只保存内置型号，远端模型不写进白名单（否则服务器下线后
                # 白名单全是过期 id，内置模型会被过滤光）。
                if ":" not in name:
                    enabled.append(name)

        settings_key = self._role_settings_key()
        settings.set(settings_key, enabled)

        rebuild_map = {
            "interactive": "_rebuild_interactive_model_menu",
            "refine": "_rebuild_refine_model_menu",
            "plain": "_rebuild_plain_model_menu",
            "auto": "_rebuild_auto_model_menu",
        }
        rebuild_method = rebuild_map.get(self.model_role)
        if rebuild_method and hasattr(self.parent(), rebuild_method):
            getattr(self.parent(), rebuild_method)()

        self.accept()

    def _on_add_custom(self):
        dialog = AddCustomModelDialog(self.model_role, self)
        if dialog.exec_() == QDialog.DialogCode.Accepted and dialog.result_data:
            data = dialog.result_data

            from core.backend.model_instances import instance_store
            ok, message = instance_store.add(
                data["name"], data.get("type") or data.get("category", ""),
                data["weight_path"], roles=data.get("roles") or [],
                tasks=data.get("tasks") or [])
            if not ok:
                InfoBar.warning("添加失败", message, parent=self)
                return

            self._refresh_custom_list()

            self._rebuild_parent_menu()

            InfoBar.success("成功", f"已添加自定义模型: {data['name']}", parent=self)

    def _on_delete_custom_at(self, index):
        from core.backend.model_instances import instance_store
        models = instance_store.by_role(self.model_role)
        if index >= len(models):
            return
        info = models[index]
        instance_store.remove(info["name"])

        self._refresh_custom_list()

        rebuild_map = {
            "interactive": "_rebuild_interactive_model_menu",
            "auto": "_rebuild_auto_model_menu",
            "plain": "_rebuild_plain_model_menu",
            "refine": "_rebuild_refine_model_menu",
        }
        rebuild_method = rebuild_map.get(self.model_role)
        if rebuild_method and hasattr(self.parent(), rebuild_method):
            getattr(self.parent(), rebuild_method)()

        InfoBar.success("成功", f"已删除自定义模型: {info['name']}", parent=self)

    def get_selected_model(self):
        return self._selected_model


class CustomSizeFilterDialog(MessageBoxBase):
    """自定义大小范围筛选对话框（供搜索框 @大小 引用使用）

    支持两种范围：
    - 面积范围：如 100-5000（像素²），生成 token "@大小:面积100-5000"
    - 宽高范围：如 100-800x50-600（像素），生成 token "@大小:宽高100-800x50-600"
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.result_token = None

        self.titleLabel = SubtitleLabel("自定义大小范围")
        self.viewLayout.addWidget(self.titleLabel)

        self.type_combo = ComboBox()
        self.type_combo.addItems(["面积范围 (像素²)", "宽高范围 (像素)"])
        self.viewLayout.addWidget(self.type_combo)

        self.area_edit = LineEdit()
        self.area_edit.setPlaceholderText("面积范围，如 100-5000")
        self.viewLayout.addWidget(self.area_edit)

        self.wh_edit = LineEdit()
        self.wh_edit.setPlaceholderText("宽高范围，如 100-800x50-600")
        self.wh_edit.setVisible(False)
        self.viewLayout.addWidget(self.wh_edit)

        self.type_combo.currentIndexChanged.connect(self._on_type_changed)

        self.yesButton.setText("确定")
        self.cancelButton.setText("取消")
        widget = getattr(self, "widget", None)
        if widget is not None:
            widget.setMinimumWidth(380)

    def _on_type_changed(self, index):
        self.area_edit.setVisible(index == 0)
        self.wh_edit.setVisible(index == 1)

    def validate(self) -> bool:
        """点击确定时校验输入，通过则生成 @大小 token"""
        if self.type_combo.currentIndex() == 0:
            text = self.area_edit.text().strip()
            match = re.fullmatch(r"(\d+)-(\d+)", text)
            if not match:
                InfoBar.warning("格式错误", "面积范围格式应为 最小-最大，如 100-5000", parent=self)
                return False
            self.result_token = f"@大小:面积{match.group(1)}-{match.group(2)}"
        else:
            text = self.wh_edit.text().strip()
            match = re.fullmatch(r"(\d+)-(\d+)x(\d+)-(\d+)", text)
            if not match:
                InfoBar.warning("格式错误", "宽高范围格式应为 宽最小-宽最大x高最小-高最大，如 100-800x50-600",
                                parent=self)
                return False
            self.result_token = (f"@大小:宽高{match.group(1)}-{match.group(2)}"
                                 f"x{match.group(3)}-{match.group(4)}")
        return True


class FitCheckDialog(BaseDialog):
    """贴合度检查结果应用对话框：勾选要替换为 hybrid 分割结果的标注。

    results 为 manual.fit_check_current 返回的 results 列表；
    已检出的标注默认勾选（可替换），未检出的禁用。
    selected_indices() 返回用户勾选的标注序号列表。
    """

    def __init__(self, results, parent=None):
        super().__init__(parent)
        self.setWindowTitle("标注贴合度检查")
        self.setMinimumWidth(520)
        self._results = results or []

        layout = QVBoxLayout(self)
        title = SubtitleLabel("选择要替换为 Hybrid 分割结果的标注")
        layout.addWidget(title)

        self.list_widget = ListWidget()
        self._item_indices = []
        for r in self._results:
            label = str(r.get('label', ''))
            idx = r.get('idx', '')
            detected = bool(r.get('detected'))
            if detected:
                method = r.get('method', '')
                ar = r.get('area_ratio', '')
                iou = r.get('bbox_iou', '')
                off = r.get('centroid_offset', '')
                text = f"{label} #{idx}  [{method}]  area_ratio={ar}  bbox_iou={iou}  centroid_offset={off}"
            else:
                text = f"{label} #{idx}  [未检出]"
            item = QListWidgetItem(text)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if detected else Qt.CheckState.Unchecked)
            if not detected:
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
            self._item_indices.append(idx)
            self.list_widget.addItem(item)
        layout.addWidget(self.list_widget, 1)

        tip = CaptionLabel("提示：已检出的标注将用 hybrid 分割轮廓替换原标注框，替换后自动保存")
        layout.addWidget(tip)

        btn_layout = QHBoxLayout()
        btn_layout.addStretch(1)
        self.cancel_btn = PushButton("取消")
        self.cancel_btn.clicked.connect(self.reject)
        self.apply_btn = PrimaryPushButton("应用")
        self.apply_btn.clicked.connect(self._on_apply)
        btn_layout.addWidget(self.cancel_btn)
        btn_layout.addWidget(self.apply_btn)
        layout.addLayout(btn_layout)

    def _on_apply(self):
        self.accept()

    def selected_indices(self):
        selected = []
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            if item.checkState() == Qt.CheckState.Checked and i < len(self._item_indices):
                selected.append(self._item_indices[i])
        return selected
