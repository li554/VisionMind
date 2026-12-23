// SPDX-License-Identifier: MIT
// 消息滚动区：#chat-scroll 的 QML 版。ListView 直接绑 bridge.chatModel，
// 行内 dataChanged 只重绘正在流式输出的那一行。
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Item {
    id: scroller

    property bool running: false

    signal quickPrompt(string text)
    signal retryMessage(string text)

    ListView {
        id: list
        objectName: 'chatList'
        anchors.fill: parent
        anchors.leftMargin: 18
        anchors.rightMargin: 18
        anchors.topMargin: 18
        anchors.bottomMargin: 8
        clip: true
        spacing: 16
        model: bridge.chatModel
        boundsBehavior: Flickable.StopAtBounds

        onCountChanged: {
            if (count > 0)
                Qt.callLater(list.positionViewAtEnd)
        }

        // 三种行同处一个 Column，用 visible 切换；Column 不占位 invisible 子项，
        // 这样不必为每行写 Loader + Component（Component 作用域取不到 delegate id）。
        delegate: Column {
            id: rowDelegate
            width: list.width
            spacing: 0

            property var chatRow: model.row
            property string kind: chatRow ? chatRow.kind : 'assistant'

            UserRow {
                width: rowDelegate.width
                visible: rowDelegate.kind === 'user'
                row: rowDelegate.chatRow
            }

            Text {
                width: rowDelegate.width
                visible: rowDelegate.kind === 'system'
                text: rowDelegate.chatRow ? (rowDelegate.chatRow.text || '') : ''
                color: Tokens.text4
                font.family: Tokens.fontFamily
                font.pixelSize: 12
                lineHeight: 19 / 12
                wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                horizontalAlignment: Text.AlignHCenter
                topPadding: 2
                leftPadding: 12
                rightPadding: 12
            }

            AssistantRow {
                width: rowDelegate.width
                visible: rowDelegate.kind === 'assistant'
                row: rowDelegate.chatRow
                rowIndex: index
                running: scroller.running
                onRetry: function (text) { scroller.retryMessage(text) }
            }

            ApprovalCard {
                width: rowDelegate.width
                visible: rowDelegate.kind === 'approval'
                block: rowDelegate.chatRow
            }

            AskUserCard {
                width: rowDelegate.width
                visible: rowDelegate.kind === 'ask'
                block: rowDelegate.chatRow
            }

            PlanCard {
                width: rowDelegate.width
                visible: rowDelegate.kind === 'plan'
                block: rowDelegate.chatRow
            }
        }
    }

    // 回到底部（#jump-bottom）：不在底部且有消息时浮在右下
    Rectangle {
        anchors.right: parent.right
        anchors.rightMargin: 18
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 14
        // #jump-bottom 是 34x34 圆形；位置仍贴在滚动区右下（CSS 的 bottom:118px
        // 是相对整窗计算的，QML 里本滚动区已在输入区之上，不能照搬）。
        width: 34
        height: 34
        radius: 17
        color: jumpArea.containsMouse ? Tokens.hover : Tokens.selector
        border.width: 1
        border.color: Tokens.borderL2
        visible: list.count > 0 && !list.atYEnd

        Text {
            anchors.centerIn: parent
            text: '⌄'
            color: Tokens.text2
            font.family: Tokens.fontFamily
            font.pixelSize: 13
        }
        MouseArea {
            id: jumpArea
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: list.positionViewAtEnd()
        }
    }

    // 空会话：欢迎卡铺满滚动区（#welcome margin auto）
    Loader {
        anchors.fill: parent
        active: list.count === 0
        sourceComponent: WelcomeCard {
            onQuickPrompt: function (text) { scroller.quickPrompt(text) }
        }
    }
}
