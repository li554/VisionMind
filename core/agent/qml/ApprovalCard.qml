// SPDX-License-Identifier: MIT
// bash / 高危工具审批卡（dsh.css .approval-card）。
import QtQuick
import QtQuick.Layouts

Rectangle {
    id: card

    property var block: ({})

    width: parent ? parent.width : 0
    implicitHeight: col.implicitHeight + 24
    radius: 12
    color: Tokens.layer2
    border.width: 1
    border.color: Qt.rgba(245, 158, 11, 0.35)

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
            text: '🔒 需要授权：' + (card.block.tool || '工具')
            color: Tokens.warn
            font.family: Tokens.fontFamily
            font.pixelSize: 13
            font.weight: Font.DemiBold
        }
        Text {
            Layout.fillWidth: true
            text: card.block.reason || ''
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
                width: allowText.implicitWidth + 28
                height: 26
                radius: 7
                color: Tokens.info
                Text {
                    id: allowText
                    anchors.centerIn: parent
                    text: '允许'
                    color: '#ffffff'
                    font.family: Tokens.fontFamily
                    font.pixelSize: 12
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: bridge.respondApproval(card.block.reqId, true)
                }
            }
            Rectangle {
                width: denyText.implicitWidth + 28
                height: 26
                radius: 7
                color: 'transparent'
                border.width: 1
                border.color: Qt.rgba(242, 90, 90, 0.35)
                Text {
                    id: denyText
                    anchors.centerIn: parent
                    text: '拒绝'
                    color: Tokens.error
                    font.family: Tokens.fontFamily
                    font.pixelSize: 12
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: bridge.respondApproval(card.block.reqId, false)
                }
            }
        }
        Text {
            visible: card.block.answered === true
            text: card.block.result || '已处理'
            color: Tokens.text3
            font.family: Tokens.fontFamily
            font.pixelSize: 12
        }
    }
}
