import QtQuick
import QtQuick.Layouts
import AppTheme 1.0

// 标题栏：左侧应用图标 + 名称，中间拖拽区（QMenuBar 作为原生控件叠在菜单区），
// 右侧录制徽标 / AI 开关 / 最小化·最大化·关闭。原生菜单栏仍由 Python 侧持有，
// 这里只负责它的背景与左右两侧的视觉。
Item {
    id: bar
    objectName: "TitleBarQml"

    ThemeSync { syncDark: Tokens.dark }

    // 只有顶部两角让出圆角：QML 子控件是矩形，会把窗口的圆角重新盖成尖角。
    // 底部两角必须是直角——标题栏下面接的是内容区，底角再圆就会在标题栏
    // 下缘左右挖出两块空洞。
    Rectangle {
        anchors.fill: parent
        // 最大化 / 全屏时 windowRadius 为 0，四角自然贴边
        topLeftRadius: bridge.windowRadius
        topRightRadius: bridge.windowRadius
        bottomLeftRadius: 0
        bottomRightRadius: 0
        color: Tokens.bg
    }

    // ── 左：应用图标 + 应用名 ──
    Row {
        id: brand
        x: 12
        anchors.verticalCenter: parent.verticalCenter
        spacing: 8

        Image {
            width: 20
            height: 20
            anchors.verticalCenter: parent.verticalCenter
            source: bridge.appIcon
            visible: source !== ""
            sourceSize.width: 40
            sourceSize.height: 40
            fillMode: Image.PreserveAspectFit
        }

        Text {
            anchors.verticalCenter: parent.verticalCenter
            width: Math.max(0, bridge.menuLeft - 12 - 20 - 8 - 16)
            text: bridge.title
            color: Tokens.text
            font.pixelSize: 13
            font.weight: Font.Medium
            elide: Text.ElideRight
        }
    }

    // ── 中：拖拽区（避开原生菜单栏与右侧控件）──
    MouseArea {
        id: dragArea
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        anchors.left: parent.left
        anchors.leftMargin: bridge.menuLeft
        anchors.right: controls.left
        cursorShape: Qt.ArrowCursor
        onPressed: bridge.dragPress()
        onPositionChanged: bridge.dragMove()
        onReleased: bridge.dragRelease()
        onDoubleClicked: bridge.dragDoubleClick()
    }

    // ── 右：录制 / AI / 窗口按钮 ──
    Row {
        id: controls
        anchors.right: parent.right
        anchors.rightMargin: 0
        anchors.verticalCenter: parent.verticalCenter
        spacing: 4

        Rectangle {
            visible: bridge.recordingVisible
            width: recLabel.implicitWidth + 16
            height: 22
            radius: 4
            color: Qt.rgba(1.0, 0.267, 0.267, 0.15)
            Text {
                id: recLabel
                anchors.centerIn: parent
                text: bridge.recordingText
                color: "#ff4444"
                font.pixelSize: 11
                font.bold: true
            }
        }

        // 帮助 / 关于菜单（复制诊断、日志目录、反馈、检查更新）
        Rectangle {
            id: helpButton
            width: 32
            height: 32
            radius: 4
            color: helpHover.containsMouse ? Qt.rgba(0.5, 0.5, 0.5, 0.12) : "transparent"

            Text {
                anchors.centerIn: parent
                text: "?"
                color: Tokens.sub
                font.pixelSize: 14
                font.bold: true
            }

            MouseArea {
                id: helpHover
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: bridge.openAppMenu()
            }
        }

        Rectangle {
            id: aiButton
            width: 32
            height: 32
            radius: 4
            color: bridge.aiChecked
                   ? Qt.rgba(0.29, 0.62, 1.0, 0.20)
                   : (aiHover.containsMouse ? Qt.rgba(0.5, 0.5, 0.5, 0.12) : "transparent")
            border.width: bridge.aiChecked ? 1 : 0
            border.color: Qt.rgba(0.29, 0.62, 1.0, 0.4)

            Text {
                anchors.centerIn: parent
                text: "AI"
                color: bridge.aiChecked ? Tokens.brand : Tokens.sub
                font.pixelSize: 12
                font.bold: true
            }

            MouseArea {
                id: aiHover
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: bridge.toggleAi()
            }
        }

        // 最小化
        Item {
            width: 46
            height: 32
            Rectangle {
                anchors.fill: parent
                color: minHover.containsMouse ? Qt.rgba(0.5, 0.5, 0.5, 0.14) : "transparent"
            }
            Rectangle {
                width: 10
                height: 1
                color: Tokens.sub
                anchors.centerIn: parent
            }
            MouseArea {
                id: minHover
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: bridge.minimize()
            }
        }

        // 最大化 / 还原
        Item {
            width: 46
            height: 32
            Rectangle {
                anchors.fill: parent
                color: maxHover.containsMouse ? Qt.rgba(0.5, 0.5, 0.5, 0.14) : "transparent"
            }
            Rectangle {
                visible: !bridge.maximized
                width: 9
                height: 9
                anchors.centerIn: parent
                color: "transparent"
                border.width: 1
                border.color: Tokens.sub
            }
            Item {
                visible: bridge.maximized
                anchors.centerIn: parent
                width: 10
                height: 10
                Rectangle {
                    x: 0
                    y: 2
                    width: 8
                    height: 8
                    color: "transparent"
                    border.width: 1
                    border.color: Tokens.sub
                }
                Rectangle {
                    x: 2
                    y: 0
                    width: 8
                    height: 8
                    color: Tokens.bg
                    border.width: 1
                    border.color: Tokens.sub
                }
            }
            MouseArea {
                id: maxHover
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: bridge.maximize()
            }
        }

        // 关闭
        Item {
            width: 46
            height: 32
            Rectangle {
                anchors.fill: parent
                color: closeHover.containsMouse ? "#e81123" : "transparent"
            }
            Rectangle {
                width: 11
                height: 1
                color: closeHover.containsMouse ? "#ffffff" : Tokens.sub
                anchors.centerIn: parent
                rotation: 45
            }
            Rectangle {
                width: 11
                height: 1
                color: closeHover.containsMouse ? "#ffffff" : Tokens.sub
                anchors.centerIn: parent
                rotation: -45
            }
            MouseArea {
                id: closeHover
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: bridge.close()
            }
        }
    }
}
