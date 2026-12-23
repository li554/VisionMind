// SPDX-License-Identifier: MIT
// 搜索框 @ 引用候选弹层（取代旧 QListWidget 版）
//
// 只是一个无焦点浮层：键盘事件仍留在搜索框，外部用 setCurrentRow/currentRow
// 驱动高亮，鼠标点击走 bridge.activate(row)。
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn
import AppTheme 1.0

Rectangle {
    id: root
    color: Tokens.card
    radius: 8
    border.color: Tokens.border

    ThemeSync { syncDark: Tokens.dark }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 6
        spacing: 6

        ListView {
            id: list
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: bridge.items
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar {}

            delegate: Item {
                id: row
                required property int index
                required property string modelData
                width: list.width
                height: 30

                Rectangle {
                    anchors.fill: parent
                    anchors.leftMargin: 2
                    anchors.rightMargin: 2
                    radius: 5
                    color: row.index === bridge.currentRow ? Tokens.brandSoft
                           : (hover.containsMouse ? Tokens.cardHover : 'transparent')
                }

                Text {
                    anchors.left: parent.left
                    anchors.leftMargin: 10
                    anchors.right: parent.right
                    anchors.rightMargin: 8
                    anchors.verticalCenter: parent.verticalCenter
                    text: row.modelData
                    elide: Text.ElideRight
                    color: row.index === bridge.currentRow ? Tokens.brand : Tokens.text
                    font.pixelSize: 13
                }

                MouseArea {
                    id: hover
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: bridge.activate(row.index)
                }
            }
        }

        Button {
            Layout.fillWidth: true
            Layout.preferredHeight: 30
            text: '完成筛选'
            size: Button.Sm
            onClicked: bridge.apply()
        }
    }
}
