// SPDX-License-Identifier: MIT
// agent 提问卡（dsh.css .ask-card）：选项可单选/多选，也可输入自定义回答。
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Rectangle {
    id: card

    property var block: ({})
    property var questions: block.questions || []
    property bool answered: card.block.answered === true

    width: parent ? parent.width : 0
    implicitHeight: col.implicitHeight + 24
    radius: 12
    color: Tokens.layer2
    border.width: 1
    border.color: Tokens.borderL3

    function submit() {
        var answers = []
        for (var i = 0; i < qRep.count; i++) {
            var item = qRep.itemAt(i)
            if (!item)
                continue
            var entry = { id: item.qid, selected: item.sel.slice() }
            var custom = item.customText.trim()
            if (custom.length > 0)
                entry.custom = custom
            answers.push(entry)
        }
        bridge.answerQuestion(card.block.reqId, JSON.stringify({ answers: answers }))
    }

    ColumnLayout {
        id: col
        anchors.fill: parent
        // .approval-card / .ask-card / .plan-card 的内边距是 12px 14px
        anchors.leftMargin: 14
        anchors.rightMargin: 14
        anchors.topMargin: 12
        anchors.bottomMargin: 12
        spacing: 10

        Text {
            text: '❓ Agent 提问'
            color: Tokens.info
            font.family: Tokens.fontFamily
            font.pixelSize: 13
            font.weight: Font.DemiBold
        }

        Repeater {
            id: qRep
            model: card.questions

            delegate: ColumnLayout {
                id: qItem
                Layout.fillWidth: true
                spacing: 6

                property string qid: modelData.id || String(index)
                property var optList: modelData.options || []
                property bool multi: modelData.multi_select === true
                property var sel: []
                property alias customText: customInput.text

                Text {
                    Layout.fillWidth: true
                    visible: !!modelData.header
                    text: modelData.header || ''
                    color: Tokens.text4
                    font.family: Tokens.fontFamily
                    font.pixelSize: 11
                }
                Text {
                    Layout.fillWidth: true
                    text: modelData.question || ''
                    color: Tokens.text1
                    font.family: Tokens.fontFamily
                    font.pixelSize: 13
                    lineHeight: 20 / 13
                    wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                }

                Repeater {
                    model: qItem.optList

                    delegate: Rectangle {
                        Layout.fillWidth: true
                        height: 30
                        radius: 8
                        color: qItem.sel.indexOf(modelData) >= 0
                               ? Qt.rgba(103, 158, 254, 0.12) : 'transparent'
                        border.width: 1
                        border.color: qItem.sel.indexOf(modelData) >= 0
                                      ? Tokens.info : Tokens.borderL2

                        Text {
                            anchors.fill: parent
                            anchors.leftMargin: 12
                            anchors.rightMargin: 12
                            text: modelData
                            color: Tokens.text2
                            font.family: Tokens.fontFamily
                            font.pixelSize: 12
                            verticalAlignment: Text.AlignVCenter
                            elide: Text.ElideRight
                        }
                        MouseArea {
                            anchors.fill: parent
                            enabled: !card.answered
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                if (card.answered)
                                    return
                                var list = qItem.sel.slice()
                                var at = list.indexOf(modelData)
                                if (at >= 0)
                                    list.splice(at, 1)
                                else {
                                    if (!qItem.multi)
                                        list = []
                                    list.push(modelData)
                                }
                                qItem.sel = list
                                customInput.text = ''
                            }
                        }
                    }
                }

                TextField {
                    id: customInput
                    Layout.fillWidth: true
                    placeholderText: '或输入自定义回答…'
                    color: Tokens.text1
                    placeholderTextColor: Tokens.text4
                    font.family: Tokens.fontFamily
                    font.pixelSize: 12
                    leftPadding: 12
                    rightPadding: 12
                    enabled: !card.answered
                    background: Rectangle {
                        radius: 8
                        color: 'transparent'
                        border.width: 1
                        border.color: customInput.activeFocus ? Tokens.info : Tokens.borderL2
                    }
                }
            }
        }

        RowLayout {
            spacing: 8
            visible: !card.answered

            Rectangle {
                width: submitText.implicitWidth + 28
                height: 26
                radius: 7
                color: Tokens.info
                Text {
                    id: submitText
                    anchors.centerIn: parent
                    text: '提交回答'
                    color: '#ffffff'
                    font.family: Tokens.fontFamily
                    font.pixelSize: 12
                }
                MouseArea {
                    anchors.fill: parent
                    cursorShape: Qt.PointingHandCursor
                    onClicked: card.submit()
                }
            }
        }

        Text {
            visible: card.answered
            Layout.fillWidth: true
            text: '已回答：' + (card.block.digest || '')
            color: Tokens.text3
            font.family: Tokens.fontFamily
            font.pixelSize: 12
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
        }
    }
}
