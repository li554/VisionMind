// SPDX-License-Identifier: MIT
// 紧凑下拉（工具栏/卡片头用）。桥提供 items / currentIndex / placeholder，
// 选中后调 bridge.activate(index)，由 Python 侧发 currentIndexChanged。
import QtQuick
import Shadcn
import AppTheme 1.0

Item {
    id: root

    ThemeSync { syncDark: Tokens.dark }

    Select {
        anchors.fill: parent
        model: bridge.items
        placeholder: bridge.placeholder
        currentIndex: bridge.currentIndex
        onActivated: function (index) { bridge.activate(index) }
    }
}
