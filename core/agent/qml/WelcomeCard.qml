// SPDX-License-Identifier: MIT
// 空会话欢迎区：对齐 web 的 #welcome（顶部对齐 + 56px 上内边距），四个快捷提示按 2x2 网格。
import QtQuick
import QtQuick.Layouts

Item {
    id: welcome
    objectName: 'welcomeCard'

    signal quickPrompt(string text)

    implicitHeight: inner.implicitHeight + 112

    ColumnLayout {
        id: inner
        // web 的 #welcome 只有左右 6px 内边距、没有宽度上限。顶部留白 =
        // #welcome 的 padding-top 56 + #chat-scroll 的 padding-top 18 = 74；
        // 本 Loader 铺满滚动区（不含那 18px），所以这里写 74。不垂直居中，
        // 否则四个初始操作会掉到侧栏中部/底部。
        width: parent.width - 12
        anchors.top: parent.top
        anchors.topMargin: 74
        anchors.horizontalCenter: parent.horizontalCenter
        spacing: 0

        Text {
            Layout.fillWidth: true
            text: 'VisionMind Agent'
            color: Tokens.text1
            font.family: Tokens.fontFamily
            font.pixelSize: 19
            font.weight: Font.DemiBold
            horizontalAlignment: Text.AlignHCenter
        }

        Text {
            Layout.fillWidth: true
            Layout.topMargin: 10
            text: '我可以帮你完成标注任务、管理项目、\n分析数据等各种操作。'
            color: Tokens.text3
            font.family: Tokens.fontFamily
            font.pixelSize: 13
            // 不写 lineHeightMode 时 QML 把 lineHeight 当倍数（21 倍行高），
            // 两行说明会被拉到整屏高，四个快捷入口直接被挤出可视区。
            lineHeightMode: Text.FixedHeight
            lineHeight: 21
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
            horizontalAlignment: Text.AlignHCenter
        }

        GridLayout {
            Layout.fillWidth: true
            Layout.topMargin: 26
            columns: 2
            columnSpacing: 8
            rowSpacing: 8

            Repeater {
                model: [
                    { icon: '🏷️', text: '自动标注当前图片', prompt: '帮我自动标注当前图片' },
                    { icon: '📊', text: '分析数据集质量', prompt: '分析数据集质量' },
                    { icon: '⚡', text: '批量标注前10张', prompt: '批量标注前10张图片' },
                    { icon: '📤', text: '导出标注数据', prompt: '导出标注数据' }
                ]

                delegate: Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 41
                    radius: 12
                    color: chipArea.containsMouse ? Tokens.hover : 'transparent'
                    border.width: 1
                    border.color: chipArea.containsMouse ? Tokens.info : Tokens.borderL2

                    Text {
                        anchors.fill: parent
                        anchors.leftMargin: 12
                        anchors.rightMargin: 12
                        text: modelData.icon + ' ' + modelData.text
                        color: chipArea.containsMouse ? Tokens.text2 : Tokens.text3
                        font.family: Tokens.fontFamily
                        font.pixelSize: 13
                        lineHeightMode: Text.FixedHeight
                        lineHeight: 19
                        verticalAlignment: Text.AlignVCenter
                        elide: Text.ElideRight
                    }

                    MouseArea {
                        id: chipArea
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: welcome.quickPrompt(modelData.prompt)
                    }
                }
            }
        }
    }
}