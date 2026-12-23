// SPDX-License-Identifier: MIT
// 折叠行头（dsh.css .fold-head）：图标 + 展开箭头 + 标题 + 分隔点 + 摘要 + 后缀。
// 思考行与工具行同构，DSH 原样如此，所以抽成一个组件。
import QtQuick
import QtQuick.Layouts

Item {
    id: head

    property string icon: '✳'
    property string iconOpen: ''   // 展开态图标位换成箭头（Web 思考行：open ? '⌄'）
    property string title: ''
    property string summary: ''
    property string suffix: ''
    property string state: 'running'   // running | done | error | unknown
    property bool open: false
    property bool terminal: false      // 终端图标用方框（term-box）

    signal toggled()

    implicitHeight: 32
    clip: true

    Rectangle {
        anchors.fill: parent
        anchors.leftMargin: -6
        anchors.rightMargin: -6
        radius: 6
        color: headArea.containsMouse ? Tokens.hover : 'transparent'
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        Item {
            Layout.preferredWidth: 24
            Layout.fillHeight: true

            Text {
                anchors.verticalCenter: parent.verticalCenter
                anchors.left: parent.left
                visible: !head.terminal
                text: (head.open && head.iconOpen.length > 0) ? head.iconOpen : head.icon
                color: Tokens.text4
                font.family: Tokens.fontFamily
                font.pixelSize: 13
            }
            Rectangle {
                anchors.verticalCenter: parent.verticalCenter
                anchors.left: parent.left
                visible: head.terminal
                width: 16
                height: 15
                radius: 4
                color: 'transparent'
                border.width: 1
                border.color: Tokens.text4
                Text {
                    anchors.centerIn: parent
                    text: '>_'
                    color: Tokens.text4
                    font.family: Tokens.fontMono
                    font.pixelSize: 8
                }
            }
        }


        Text {
            text: head.title
            color: head.state === 'error' ? Tokens.error : Tokens.text2
            font.family: Tokens.fontFamily
            font.pixelSize: 14
            verticalAlignment: Text.AlignVCenter
        }

        Rectangle {
            Layout.preferredWidth: 2
            Layout.preferredHeight: 2
            Layout.leftMargin: 9
            Layout.rightMargin: 9
            radius: 1
            color: Tokens.text4
        }

        Text {
            Layout.fillWidth: true
            text: head.summary
            color: head.state === 'error' ? Tokens.error : Tokens.text3
            font.family: Tokens.fontFamily
            font.pixelSize: 14
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
            maximumLineCount: 1
        }

        Text {
            Layout.leftMargin: 8
            text: head.suffix
            color: head.state === 'done' ? Tokens.success
                 : (head.state === 'error' ? Tokens.error : Tokens.text3)
            font.family: Tokens.fontFamily
            font.pixelSize: 13
            verticalAlignment: Text.AlignVCenter
        }
    }

    // running 扫光（dsh.css .fold-head:after）：一条淡光带从左扫到右
    Rectangle {
        // 与 CSS 一致：光带宽 300px，从 -300px 扫到行尾（2.6s ease-out）。
        width: Math.min(300, head.width)
        height: parent.height
        visible: head.state === 'running'
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0.0; color: 'transparent' }
            GradientStop { position: 0.5; color: Qt.rgba(1, 1, 1, 0.05) }
            GradientStop { position: 1.0; color: 'transparent' }
        }
        SequentialAnimation on x {
            running: head.state === 'running'
            loops: Animation.Infinite
            NumberAnimation { from: -300; to: head.width; duration: 2600; easing.type: Easing.OutQuad }
        }
    }

    MouseArea {
        id: headArea
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: head.toggled()
    }
}
