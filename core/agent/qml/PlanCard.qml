// SPDX-License-Identifier: MIT
// 计划审批卡（dsh.css .plan-card）：执行计划 / 继续修改。
import QtQuick
import QtQuick.Layouts

Rectangle {
    id: card

    property var block: ({})

    width: parent ? parent.width : 0
    implicitHeight: col.implicitHeight + 24
    radius: 12
    color: Qt.rgba(103, 158, 254, 0.08)
    border.width: 1
    border.color: Qt.rgba(103, 158, 254, 0.35)

    ColumnLayout {
        id: col
        anchors.fill: parent
        // .approval-card / .ask-card / .plan-card 的内边距是 12px 14px
        anchors.leftMargin: 14
        anchors.rightMargin: 14
        anchors.topMargin: 12
        anchors.bottomMargin: 12
        spacing: 8

        Text {
            text: '📋 执行计划已生成'
            color: Tokens.info
            font.family: Tokens.fontFamily
            font.pixelSize: 13
            font.weight: Font.DemiBold
        }
        Text {
            Layout.fillWidth: true
            text: '计划模式调研完成。执行将恢复全部工具并开始实施；继续修改则保持计划模式。'
            color: Tokens.text2
            font.family: Tokens.fontFamily
            font.pixelSize: 13
            lineHeight: 19 / 13
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
        }
        RowLayout {
            spacing: 8
            visible: card.block.answered !== true

            Rectangle {
                width: runText.implicitWidth + 28
                height: 26
                radius: 7
                color: Tokens.info
                Text {
                    id: runText
                    anchors.centerIn: parent
                    text: '▶ 执行计划'
                    color: '#ffffff'
                    font.family: Tokens.fontFamily
                    font.pixelSize: 12
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: bridge.planApprove(true)
                }
            }
            Rectangle {
                width: editText.implicitWidth + 28
                height: 26
                radius: 7
                color: 'transparent'
                border.width: 1
                border.color: Tokens.borderL2
                Text {
                    id: editText
                    anchors.centerIn: parent
                    text: '✎ 继续修改'
                    color: Tokens.text2
                    font.family: Tokens.fontFamily
                    font.pixelSize: 12
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: bridge.planApprove(false)
                }
            }
        }
        Text {
            visible: card.block.answered === true
            text: card.block.result || ''
            color: Tokens.text3
            font.family: Tokens.fontFamily
            font.pixelSize: 12
        }
    }
}
