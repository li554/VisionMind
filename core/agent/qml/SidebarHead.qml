// SPDX-License-Identifier: MIT
// 顶部会话标题栏：46px 固定高，底部 1px 分隔线（dsh.css #sidebar-head）。
import QtQuick
import QtQuick.Layouts

Rectangle {
    id: head

    property string title: '新会话'

    signal newChat()

    color: Tokens.base

    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 1
        color: Tokens.borderL1
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 18
        anchors.rightMargin: 14
        spacing: 10

        Text {
            Layout.fillWidth: true
            text: head.title
            color: Tokens.text1
            font.family: Tokens.fontFamily
            font.pixelSize: 14
            font.weight: Font.DemiBold
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
            clip: true
        }

        // ＋ 新建对话（26x26 圆环按钮；Web 版历史入口在输入区左侧，故头部只有这一个按钮）
        Rectangle {
            Layout.preferredWidth: 26
            Layout.preferredHeight: 26
            radius: 13
            color: newArea.containsMouse ? Tokens.hover : 'transparent'
            border.width: 1
            border.color: newArea.containsMouse ? Qt.rgba(103, 158, 254, 0.55) : Tokens.borderL2

            Text {
                anchors.centerIn: parent
                text: '＋'
                color: newArea.containsMouse ? Tokens.text1 : Tokens.text2
                font.family: Tokens.fontFamily
                font.pixelSize: 15
                anchors.verticalCenterOffset: -1
            }

            MouseArea {
                id: newArea
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: head.newChat()
            }
        }
    }
}