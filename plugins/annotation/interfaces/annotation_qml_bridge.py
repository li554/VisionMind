# SPDX-License-Identifier: MIT
"""标注界面的面板桥：把左图片列表与右标注管理面板交给 QML 渲染。

为什么只做两侧面板：画布（DrawingWidget）是几十个鼠标/键盘分支的 QGraphicsScene 交互，
顶部工具栏与横向模式工具栏密集承载模型下拉、示例库、提示词等入口 —— 这些保持 QWidget 原样，
只把「列表型、卡片型」的两侧栏换成 QML，业务状态仍由 AnnotationInterface 持有。

数据一律从父类现有状态读（image_files / file_list / draw_area.annotations / categories），
QML 侧不存状态：切图、增删标注、改类别之后调用 refresh_all() 即可整块重算。
"""

import os

from PySide6.QtCore import Property, QObject, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QColor

from core.common.theme_manager import is_dark
from core.qml_support.models import DictListModel
from plugins.annotation.common.annotation_profile import profile_for


def _hex_color(value, fallback="#22d3ee"):
    """把类别色（QColor / #rrggbb / (r,g,b)）统一成 QML 能用的 #rrggbb。"""
    if isinstance(value, QColor):
        return value.name() if value.isValid() else fallback
    if isinstance(value, str):
        color = QColor(value)
        return color.name() if color.isValid() else fallback
    try:
        if hasattr(value, "__len__") and len(value) >= 3:
            return QColor(int(value[0]), int(value[1]), int(value[2])).name()
    except Exception:  # noqa: BLE001
        pass
    return fallback


class _ImagesModel(DictListModel):
    _roles = {
        Qt.ItemDataRole.UserRole + 1: "row",
        Qt.ItemDataRole.UserRole + 2: "title",
        Qt.ItemDataRole.UserRole + 3: "sub",
        Qt.ItemDataRole.UserRole + 4: "selected",
        Qt.ItemDataRole.UserRole + 5: "marked",
        Qt.ItemDataRole.UserRole + 6: "thumb",
    }


class _ObjectsModel(DictListModel):
    _roles = {
        Qt.ItemDataRole.UserRole + 1: "row",
        Qt.ItemDataRole.UserRole + 2: "label",
        Qt.ItemDataRole.UserRole + 3: "hex",
        Qt.ItemDataRole.UserRole + 4: "indexText",
        Qt.ItemDataRole.UserRole + 5: "shown",
        Qt.ItemDataRole.UserRole + 6: "isActive",
    }


class _CategoriesModel(DictListModel):
    _roles = {
        Qt.ItemDataRole.UserRole + 1: "row",
        Qt.ItemDataRole.UserRole + 2: "name",
        Qt.ItemDataRole.UserRole + 3: "hex",
        Qt.ItemDataRole.UserRole + 4: "count",
        Qt.ItemDataRole.UserRole + 5: "isCurrent",
    }


class AnnotationBridge(QObject):
    """两侧栏的读写接口（context property 名 bridge）"""

    changed = Signal()

    def __init__(self, page):
        super().__init__(page)
        self._page = page
        self._images = _ImagesModel(self)
        self._objects = _ObjectsModel(self)
        self._categories = _CategoriesModel(self)
        self._sig = None
        self._chrome_sig = None

    # ── 内部工具 ──
    def _emit(self):
        self.changed.emit()

    def _file_list(self):
        return getattr(self._page, "file_list", None)

    def _selected_row(self):
        lst = self._file_list()
        try:
            return int(lst.currentRow()) if lst is not None else -1
        except Exception:  # noqa: BLE001
            return -1

    def _object_rows(self):
        page = self._page
        draw = getattr(page, "draw_area", None)
        annotations = list(getattr(draw, "annotations", []) or [])
        hidden = set(getattr(draw, "hidden_indices", []) or [])
        focused = getattr(draw, "focused_index", -1)
        rows = []
        for i, ann in enumerate(annotations):
            label = str((ann or {}).get("label", "unknown"))
            shape = str((ann or {}).get("shape_type", "") or (ann or {}).get("type", "") or "")
            rows.append({
                "row": i,
                "label": label,
                "hex": _hex_color((page.categories or {}).get(label)),
                "indexText": shape or ("标注 %d" % (i + 1)),
                "shown": i not in hidden,
                "isActive": i == focused,
            })
        return rows

    def _category_rows(self):
        page = self._page
        annotations = list(getattr(getattr(page, "draw_area", None), "annotations", []) or [])
        counts = {}
        for ann in annotations:
            label = str((ann or {}).get("label", ""))
            counts[label] = counts.get(label, 0) + 1
        current = str(getattr(page, "current_category", "") or "")
        # 类别搜索框的过滤结果体现在 category_list 的 isHidden 上：以可见行为准，
        # 这样 QML 里的搜索框和原版列表看到的是同一批行。
        names = None
        lst = getattr(page, "category_list", None)
        if lst is not None and lst.count() > 0:
            names = []
            for i in range(lst.count()):
                item = lst.item(i)
                if item is None or item.isHidden():
                    continue
                widget = lst.itemWidget(item)
                name = str(getattr(widget, "_name", None) or item.text() or "")
                if name:
                    names.append(name)
        if names is None:
            names = [str(n) for n in list((page.categories or {}).keys())]
        rows = []
        for i, name in enumerate(names):
            rows.append({
                "row": i,
                "name": str(name),
                "hex": _hex_color((page.categories or {}).get(name)),
                "count": counts.get(str(name), 0),
                "isCurrent": str(name) == current,
            })
        return rows

    # ── 整图标注（分类 / 描述）──
    def _task_id(self):
        try:
            return str(self._page._current_task_id() or "").strip().lower()
        except Exception:  # noqa: BLE001
            return ""

    def _can_draw(self):
        try:
            return bool(profile_for(self._task_id()).get("drawEnabled", True))
        except Exception:  # noqa: BLE001
            return True

    def _image_meta(self):
        meta = getattr(self._page, "manual", None)
        meta = getattr(meta, "current_image_meta", None)
        return meta if isinstance(meta, dict) else {}

    def _image_class_name(self):
        flags = self._image_meta().get("flags")
        if isinstance(flags, dict):
            return str(flags.get("class") or "")
        return ""

    def _image_class_names(self):
        names = [str(n) for n in list((getattr(self._page, "categories", None) or {}).keys())]
        current = self._image_class_name()
        if current and current not in names:
            names.append(current)
        return names

    # ── 模型与计数 ──
    images = Property(QObject, lambda self: self._images, constant=True)
    objects = Property(QObject, lambda self: self._objects, constant=True)
    categories = Property(QObject, lambda self: self._categories, constant=True)

    imageCount = Property(int, lambda self: len(self._images.rows()), notify=changed)
    objectCount = Property(int, lambda self: len(self._objects.rows()), notify=changed)
    categoryCount = Property(int, lambda self: len(self._categories.rows()), notify=changed)

    indexText = Property(str, lambda self: self._index_text(), notify=changed)
    dirText = Property(str, lambda self: self._dir_text(), notify=changed)
    currentCategory = Property(str, lambda self: str(getattr(self._page, "current_category", "") or ""),
                               notify=changed)
    searchText = Property(str, lambda self: self._search_text(), notify=changed)
    showBoxes = Property(bool, lambda self: self._checked("cb_show_bbox", True), notify=changed)
    showLabels = Property(bool, lambda self: self._checked("cb_show_label", True), notify=changed)
    hardSample = Property(bool, lambda self: self._checked("cb_hard_sample", False), notify=changed)
    hardCountText = Property(str, lambda self: self._label_text("hard_sample_count_label", "0"), notify=changed)
    # 原版难样本卡有一个描述输入框（hard_sample_desc_edit），QML 侧要能读写
    hardSampleDesc = Property(str, lambda self: self._label_text("hard_sample_desc_edit", ""), notify=changed)
    splitIndex = Property(int, lambda self: self._split_index(), notify=changed)
    splitNames = Property("QVariantList", lambda self: self._split_names(), notify=changed)
    categorySearchText = Property(str, lambda self: self._category_search_text(), notify=changed)
    saveHint = Property(str, lambda self: ("自动保存已开启" if getattr(self._page, "auto_save_enabled", True)
                                           else "手动保存（Ctrl+S）"), notify=changed)

    # 整图标注面板：cls 选类别（存 flags["class"]），caption 填描述（存 imageAnnotations）
    canDraw = Property(bool, lambda self: self._can_draw(), notify=changed)
    imageMetaMode = Property(str, lambda self: self._task_id() if self._task_id() in ("cls", "caption") else "",
                             notify=changed)
    imageMetaEditable = Property(bool, lambda self: bool(getattr(self._page, "current_image_path", "")),
                                 notify=changed)
    imageClassOptions = Property("QVariantList", lambda self: ["未标注"] + self._image_class_names(),
                                 notify=changed)
    imageClassIndex = Property(int, lambda self: self._image_class_index(), notify=changed)
    imageClassText = Property(str, lambda self: self._image_class_name(), notify=changed)
    imageDescriptionText = Property(str, lambda self: str(self._image_meta().get("description") or ""),
                                    notify=changed)
    imagePath = Property(str, lambda self: str(getattr(self._page, "current_image_path", "") or ""),
                         notify=changed)

    def _image_class_index(self):
        if self._task_id() != "cls":
            return 0
        current = self._image_class_name()
        if not current:
            return 0
        try:
            return self._image_class_names().index(current) + 1
        except ValueError:
            return 0

    def _index_text(self):
        total = len(self._images.rows())
        row = self._selected_row()
        if total <= 0:
            return "0 / 0"
        return "%d / %d" % (row + 1 if row >= 0 else 0, total)

    def _dir_text(self):
        paths = list(getattr(self._page, "image_files", []) or [])
        if not paths:
            return "未选择目录"
        try:
            # 显示完整目录（QML 侧按宽度中间省略），只要目录名容易搞不清是哪个数据集
            return os.path.dirname(str(paths[0])) or "当前目录"
        except Exception:  # noqa: BLE001
            return "当前目录"

    def _search_text(self):
        box = getattr(self._page, "search_box", None)
        try:
            return str(box.text()) if box is not None else ""
        except Exception:  # noqa: BLE001
            return ""

    def _checked(self, attr, fallback):
        widget = getattr(self._page, attr, None)
        try:
            return bool(widget.isChecked()) if widget is not None else bool(fallback)
        except Exception:  # noqa: BLE001
            return bool(fallback)

    def _label_text(self, attr, fallback):
        widget = getattr(self._page, attr, None)
        try:
            return str(widget.text()) if widget is not None else str(fallback)
        except Exception:  # noqa: BLE001
            return str(fallback)

    def _category_search_text(self):
        box = getattr(self._page, "category_search", None)
        try:
            return str(box.text()) if box is not None else ""
        except Exception:  # noqa: BLE001
            return ""

    def _split_names(self):
        combo = getattr(self._page, "split_combo", None)
        try:
            if combo is not None and combo.count() > 0:
                return [str(combo.itemText(i)) for i in range(combo.count())]
        except Exception:  # noqa: BLE001
            pass
        return ["训练集", "验证集", "测试集"]

    def _split_index(self):
        combo = getattr(self._page, "split_combo", None)
        try:
            return int(combo.currentIndex()) if combo is not None else 0
        except Exception:  # noqa: BLE001
            return 0

    # ── 刷新 ──
    def _visible_signature(self):
        """可见行下标的指纹。

        搜索/筛选只改行的 setHidden 状态、不改行数与文本，光看 count 会漏掉，
        于是 refresh_all 早退、QML 列表继续显示被筛掉的图。
        """
        lst = self._file_list()
        if lst is None:
            return ()
        try:
            return tuple(i for i in range(lst.count()) if not lst.item(i).isHidden())
        except Exception:  # noqa: BLE001
            return ()

    def _signature(self):
        """状态指纹：页面没变就不重建列表（定时兜底刷新靠它去重）。"""

        page = self._page
        lst = self._file_list()
        return (
            lst.count() if lst is not None else 0,
            self._visible_signature(),
            self._selected_row(),
            self._index_text(),
            self._dir_text(),
            repr(self._object_rows()),
            repr(self._category_rows()),
            str(getattr(page, "current_category", "") or ""),
            self._search_text(),
            self._checked("cb_show_bbox", True),
            self._checked("cb_show_label", True),
            self._checked("cb_hard_sample", False),
            self._split_index(),
            bool(getattr(page, "auto_save_enabled", True)),
            # 图标由 AppIcon 按主题取 SVG：主题变了必须重建 model，否则 QML 的
            # Repeater 停在旧路径（暗色底上留着深色图标，看着就是「看不清」）
            bool(is_dark()),
            # 整图标注（分类类别 / 图像描述）：会话里的 meta 变化不改变标注列表，
            # 必须进指纹，否则 refresh_all 会早退、QML 面板不回显保存后的值。
            self._task_id(),
            self._can_draw(),
            self._image_class_index(),
            self._image_class_name(),
            tuple(self._image_class_names()),
            str(self._image_meta().get("description") or ""),
            str(getattr(page, "current_image_path", "") or ""),
            bool(getattr(self._page, "current_image_path", "")),
        )

    def _chrome_signature(self):
        """列表之外、同样以 ``changed`` 通知的界面状态指纹。

        模式栏选中态/可见性只改 ``_tool_rows[*]["button"]``，底栏文本只改
        ``*_label``；它们都不影响图片/标注/类别列表。若不让它们进入
        refresh_all 的去重比较，点击工具后列表指纹不变，changed 不会发射，
        QML 模式栏就一直停在旧选中态，直到切换图片等操作顺带刷新。
        """
        return (
            repr(self._mode_rows()),
            self._label_text("status_label", "就绪"),
            self._label_text("resolution_label", "分辨率: -"),
            self._label_text("mouse_pos_label", "坐标: -, -"),
        )

    @Slot()
    def refresh_all(self):
        sig = self._signature()
        chrome_sig = self._chrome_signature()
        lists_changed = sig != self._sig
        chrome_changed = chrome_sig != self._chrome_sig
        if not lists_changed and not chrome_changed:
            return
        self._sig = sig
        self._chrome_sig = chrome_sig
        # 只有模式栏/底栏变化时不重建三个列表模型，避免侧栏滚动位置被重置
        if lists_changed:
            self.refresh_images()
            self.refresh_objects()
            self.refresh_categories()
        self._emit()

    @Slot()
    def refresh_images(self):
        try:
            from core.common import breadcrumb
            breadcrumb.mark("image.refresh", selected=self._selected_row())
        except Exception:  # noqa: BLE001
            pass
        lst = self._file_list()
        selected = self._selected_row()
        rows = []
        if lst is not None:
            for i in range(lst.count()):
                item = lst.item(i)
                if item is None:
                    continue
                # 被搜索/筛选隐藏的行不送到 QML；row 仍用原始下标，因为
                # selectImage(row) 会一路传到 on_file_item_clicked(image_index=row)
                if item.isHidden():
                    continue
                path = str(item.data(Qt.ItemDataRole.UserRole) or "")
                rows.append({
                    "row": i,
                    "title": item.text(),
                    "sub": os.path.dirname(path) or "",
                    "selected": i == selected,
                    "marked": False,
                    "thumb": QUrl.fromLocalFile(path).toString() if path else "",
                })
        self._images.set_rows(rows)

    @Slot()
    def refresh_objects(self):
        self._objects.set_rows(self._object_rows())

    @Slot()
    def refresh_categories(self):
        self._categories.set_rows(self._category_rows())

    # ── 图片列表 ──
    @Slot(int)
    def selectImage(self, row):
        row = int(row)
        if row < 0 or row >= len(self._images.rows()):
            return
        self._page.on_file_item_clicked(image_index=row)
        self.refresh_all()

    @Slot(int)
    def stepImage(self, delta):
        row = self._selected_row() + int(delta)
        if 0 <= row < len(self._images.rows()):
            self.selectImage(row)

    @Slot(str)
    def setSearch(self, text):
        box = getattr(self._page, "search_box", None)
        if box is None:
            return
        box.setText(str(text))

    @Slot()
    def clearSearch(self):
        box = getattr(self._page, "search_box", None)
        if box is not None:
            box.clear()

    @Slot()
    def refreshFiles(self):
        result = self._page.on_manual_refresh()
        self.refresh_all()
        return result

    @Slot()
    def openDirectory(self):
        return self._page._open_directory_ui()

    # ── 对象列表 ──
    @Slot(int)
    def selectObject(self, row):
        lst = getattr(self._page, "label_list", None)
        item = lst.item(int(row)) if lst is not None else None
        if item is not None:
            self._page.on_label_item_clicked(item)
        self.refresh_objects()

    @Slot(int)
    def changeObjectCategory(self, row):
        """双击对象行改类别（对齐原版 label_list.itemDoubleClicked）。"""
        self._page._on_change_annotation_category_with_dialog(int(row))
        self.refresh_all()

    @Slot(int)
    def deleteObject(self, row):
        self._page.delete_annotation_by_index(int(row))
        self.refresh_all()

    @Slot(int, bool)
    def setObjectVisible(self, row, visible):
        self._page.on_annotation_visibility_changed(index=int(row), visible=bool(visible))
        self.refresh_objects()

    @Slot(int)
    def refineObject(self, row):
        self._page.refine_single_annotation(int(row))

    # ── 类别 ──
    @Slot(int)
    def selectCategory(self, row):
        rows = self._categories.rows()
        if 0 <= int(row) < len(rows):
            self._page.on_category_clicked(category_name=rows[int(row)]["name"])
        self.refresh_categories()
        self._emit()

    @Slot()
    def addCategory(self):
        self._page.add_category()
        self.refresh_categories()

    @Slot(int)
    def renameCategory(self, row):
        rows = self._categories.rows()
        if 0 <= int(row) < len(rows):
            self._page._rename_category_ui(old_name=rows[int(row)]["name"])
        self.refresh_all()

    @Slot(int)
    def deleteCategory(self, row):
        rows = self._categories.rows()
        if 0 <= int(row) < len(rows):
            # 与原版行内垃圾桶按钮一致：带 category_name 时父类不弹确认框，
            # 直接把该类别从图片标注里摘掉（Confirm 只在无参调用时出现）。
            self._page.remove_category(category_name=rows[int(row)]["name"], skip_confirm=True)
        self.refresh_all()

    @Slot(str)
    def setCategorySearch(self, text):
        box = getattr(self._page, "category_search", None)
        if box is not None:
            box.setText(str(text))
        self.refresh_all()

    # ── 右键菜单动作 ──
    # 原版三处 customContextMenuRequested（file_list/category_list/label_list）在换成 QML 列表后
    # 一并丢失：QML 没有 QWidget 的上下文菜单信号，菜单在 QML 侧用 CtxMenu 自绘，
    # 这里只做「菜单项 -> 父类既有方法」的分发，语义与 show_*_context_menu 逐项对齐。
    def _image_path(self, row):
        lst = self._file_list()
        item = lst.item(int(row)) if lst is not None else None
        if item is None:
            return ""
        return str(item.data(Qt.ItemDataRole.UserRole) or "")

    def _current_image_name(self):
        path = str(getattr(self._page, "current_image_path", "") or "")
        return os.path.basename(path) if path else ""

    @Slot(str, int)
    def fileMenuAction(self, action, row):
        page = self._page
        path = self._image_path(row)
        if not path:
            return "错误: 该行没有图片路径"
        filename = os.path.basename(path)
        if action == "open_folder":
            return page.open_in_explorer("file", path)
        if action == "copy_path":
            return page.copy_file_path(path)
        if action == "copy_image":
            return page.copy_image_to_clipboard(path)
        if action == "ref_direct":
            return page._send_reference(f"@原图:{filename}")
        if action == "ref_render":
            return page._send_reference(f"@渲染图:{filename}")
        if action == "delete":
            # 原版右键删除走 delete_image_file 的确认框（skip_confirm 不传）
            result = page.delete_image_file(path)
            self._sig = None
            self.refresh_all()
            return result
        return f"错误: 未知的图片菜单项 {action}"

    @Slot(str, int)
    def objectMenuAction(self, action, row):
        page = self._page
        index = int(row)
        if action == "set_example":
            page._on_set_as_example_with_dialog(index)
        elif action == "change_category":
            page.on_update_annotation_category(index)
        elif action == "delete":
            page.delete_annotation(index)
        elif action in ("ref_local", "ref_render"):
            name = self._current_image_name()
            if not name:
                return "错误: 当前没有图片"
            prefix = "@局部" if action == "ref_local" else "@渲染局部"
            page._send_reference(f"{prefix}:{name}标注{index}")
        elif action == "clear_all":
            page.clear_all_annotations()
        else:
            return f"错误: 未知的对象菜单项 {action}"
        self._sig = None
        self.refresh_all()

    @Slot(str, int)
    def categoryMenuAction(self, action, row):
        page = self._page
        rows = self._categories.rows()
        name = rows[int(row)]["name"] if 0 <= int(row) < len(rows) else ""
        if action == "rename":
            page._rename_category_ui(old_name=name)
        elif action == "delete":
            # 原版右键「删除」带名字调用 remove_category(name)，会走确认框
            page.remove_category(name)
        elif action == "ref_category":
            if not name:
                return "错误: 类别名为空"
            page._send_reference(f"@类别:{name}")
        else:
            return f"错误: 未知的类别菜单项 {action}"
        self._sig = None
        self.refresh_all()

    # ── 显示控制 / 难样本 / 划分 ──
    @Slot(bool)
    def setShowBoxes(self, value):
        widget = getattr(self._page, "cb_show_bbox", None)
        if widget is not None:
            widget.setChecked(bool(value))
        self._emit()

    @Slot(bool)
    def setShowLabels(self, value):
        widget = getattr(self._page, "cb_show_label", None)
        if widget is not None:
            widget.setChecked(bool(value))
        self._emit()

    @Slot(bool)
    def setHardSample(self, value):
        widget = getattr(self._page, "cb_hard_sample", None)
        if widget is not None:
            widget.setChecked(bool(value))
        self.refresh_all()

    @Slot(str)
    def setHardSampleDesc(self, text):
        """写难样本描述。原版描述是勾选时随 toggle_hard_sample 一起落盘的，这里保持一致。"""
        edit = getattr(self._page, "hard_sample_desc_edit", None)
        if edit is None:
            return
        edit.setText(str(text))
        if self._checked("cb_hard_sample", False):
            self._page._on_hard_sample_toggled(True)
        self.refresh_all()

    @Slot(str)
    def togglePanel(self, side):
        """隐藏左/右面板（原版标题行 × 按钮，Ctrl+B / Ctrl+\\）。

        隐藏的是 QSplitter 里整列容器，画布会顺带占满释放出来的空间。
        """
        self._page._toggle_panel(str(side), False)

    @Slot(int)
    def setSplit(self, index):
        combo = getattr(self._page, "split_combo", None)
        if combo is not None:
            combo.setCurrentIndex(int(index))
        self._emit()

    # ── 模式栏 / 底栏（原 QWidget 工具栏与状态栏）──
    # 工具按钮集合来自 annotation.tools 扩展点（页面上的 _tool_rows），
    # 不再维护第二张 _MODE_ATTRS 表。

    @Property("QVariantList", notify=changed)
    def modeButtons(self):
        return self._mode_rows()

    @Property(str, notify=changed)
    def resetIcon(self):
        return self._icon_url(getattr(self._page, "btn_reset_view_toolbar", None))

    @Slot(int)
    def setMode(self, index):
        rows = self._mode_rows()
        if 0 <= int(index) < len(rows):
            self._page.on_mode_btn_clicked(rows[int(index)]["tool"])

    @Slot()
    def resetCanvas(self):
        self._page.reset_canvas_view()

    @Property(str, notify=changed)
    def statusText(self):
        return self._label_text("status_label", "就绪")

    @Property(str, notify=changed)
    def resolutionText(self):
        return self._label_text("resolution_label", "分辨率: -")

    @Property(str, notify=changed)
    def mousePosText(self):
        return self._label_text("mouse_pos_label", "坐标: -, -")

    @staticmethod
    def _icon_url(btn):
        """AppIcon 的 SVG 路径转 QML 能吃的 file:// URL（Windows 反斜杠要换）。"""
        try:
            path = btn.iconPath() if btn is not None else ""
        except Exception:  # noqa: BLE001
            path = ""
        return QUrl.fromLocalFile(path).toString() if path else ""

    def _mode_rows(self):
        rows = []
        source = getattr(self._page, "_tool_rows", None) or ()
        for row in sorted(source, key=lambda r: r.get("order", 100)):
            btn = row.get("button")
            if btn is None:
                continue
            rows.append({
                "tool": row["id"],
                "icon": self._icon_url(btn),
                "tip": btn.toolTip() if hasattr(btn, "toolTip") else row.get("tooltip", ""),
                "checked": bool(btn.isChecked()) if hasattr(btn, "isChecked") else False,
                "enabled": bool(btn.isEnabled()) if hasattr(btn, "isEnabled") else True,
                "visible": bool(btn.isVisible()) if hasattr(btn, "isVisible") else True,
            })
        return rows

    @Slot()
    def save(self):
        result = self._page.save_current()
        self.refresh_all()
        return result

    @Slot()
    def toggleAnnotations(self):
        return self._page.toggle_annotations_visibility()

    @Slot(int)
    def setImageClassIndex(self, index):
        """整图分类：index 0 = 未标注，其余对应 imageClassOptions。"""
        names = ["未标注"] + self._image_class_names()
        i = int(index)
        label = names[i] if 0 <= i < len(names) else ""
        if i <= 0:
            label = ""
        ok = self._page.set_image_class(label)
        self.refresh_all()
        return ok

    @Slot(str)
    def setImageDescription(self, text):
        """图像描述：写入当前图的整图描述并触发保存/回显。"""
        ok = self._page.set_image_description(str(text))
        self.refresh_all()
        return ok

    @Slot(str, str)
    def commitImageDescription(self, text, image_path):
        """图像描述自动保存：只有仍停留在原图片时才写入，避免串写到新图片。"""
        ok = self._page.set_image_description(str(text), image_path=str(image_path or ""))
        self.refresh_all()
        return ok

    @Slot()
    def flushPendingDescription(self):
        """提交 QML 描述框里尚未等到防抖的文本（返回是否真的调用了 QML 刷新）。"""
        if getattr(self, "_flushing_description", False):
            return False
        page = self._page
        host = getattr(page, "_qml_right_panel", None)
        root = host.root_object() if host is not None and hasattr(host, "root_object") else None
        if root is None:
            return False
        from PySide6.QtCore import QMetaObject
        target = root.findChild(QObject, "imageDescEdit")
        if target is None:
            return False
        self._flushing_description = True
        try:
            QMetaObject.invokeMethod(target, "flushDescriptionEdit", Qt.ConnectionType.DirectConnection)
        except Exception:
            return False
        finally:
            self._flushing_description = False
        return True


__all__ = ["AnnotationBridge"]
