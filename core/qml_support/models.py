# SPDX-License-Identifier: MIT
"""QML 列表模型的公共基类。

每页都要一个「字典行列表 + 角色名」的模型；QML 侧只认 roleNames 里的键。
子类只需声明 _roles（{role: 'name'}）并在数据变化时调 reset/refresh。
"""

from PySide6.QtCore import QAbstractListModel, QModelIndex, Qt


class DictListModel(QAbstractListModel):
    """以 dict 行为数据的只读列表模型"""

    #: {Qt.UserRole + n: 'roleName'}，子类覆盖
    _roles = {}

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []

    # ── 数据 ──
    def rows(self):
        return list(self._rows)

    def set_rows(self, rows):
        self.beginResetModel()
        self._rows = [dict(row) for row in (rows or [])]
        self.endResetModel()
        self._after_reset()

    def clear(self):
        self.set_rows([])

    def row(self, index):
        try:
            if 0 <= index < len(self._rows):
                return self._rows[index]
        except Exception:  # noqa: BLE001
            pass
        return None

    def _after_reset(self):
        """子类在重置后做派生统计（可选）"""

    # ── QAbstractListModel ──
    def roleNames(self):
        return {role: name.encode('utf-8') for role, name in self._roles.items()}

    def rowCount(self, parent=QModelIndex()):
        if parent is not None and parent.isValid():
            return 0
        return len(self._rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        row = self._rows[index.row()]
        name = self._roles.get(role)
        if name is None:
            return None
        return row.get(name, '')

    # ── QML 侧便利函数（绑定里直接调）──
    def count(self):
        return len(self._rows)

    def row_count(self):
        return len(self._rows)

    def is_empty(self):
        return not self._rows
