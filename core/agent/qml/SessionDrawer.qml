// SPDX-License-Identifier: MIT
// 历史会话浮层（.session-drawer）：在输入区上方弹出，宽 280、卡片式会话列表。
import QtQuick
import QtQuick.Layouts

Rectangle {
    id: root

    property var sessions: []

    signal closeRequested()
    signal openSession(string sessionId)
    signal newSession()
    signal deleteSession(string sessionId)

    width: parent ? parent.width : 280
    height: parent ? parent.height : 430
    radius: 12
    color: Tokens.selector
    border.width: 1
    border.color: Tokens.borderL2
    clip: true

    function reload() {
        try {
            root.sessions = JSON.parse(bridge.sessionsJson())
        } catch (err) {
            root.sessions = []
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // head：padding 10px 12px + 底部 1px border-l1
        Item {
            Layout.fillWidth: true
            Layout.preferredHeight: 40

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 12
                anchors.rightMargin: 12
                spacing: 8

                Text {
                    text: '会话历史'
                    color: Tokens.text1
                    font.family: Tokens.fontFamily
                    font.pixelSize: 13
                    font.weight: Font.DemiBold
                }

                Item { Layout.fillWidth: true }

                // .session-new：info 40% 边 + 11.5px info 字
                Rectangle {
                    Layout.preferredWidth: newLabel.implicitWidth + 16
                    Layout.preferredHeight: 18
                    radius: 6
                    color: newArea.containsMouse ? Qt.rgba(103, 158, 254, 0.12) : 'transparent'
                    border.width: 1
                    border.color: Qt.rgba(103, 158, 254, 0.4)

                    Text {
                        id: newLabel
                        anchors.centerIn: parent
                        text: '＋ 新建会话'
                        color: Tokens.info
                        font.family: Tokens.fontFamily
                        font.pixelSize: 12
                    }

                    MouseArea {
                        id: newArea
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.newSession()
                    }
                }

                Text {
                    text: '✕'
                    color: closeArea.containsMouse ? Tokens.text1 : Tokens.text4
                    font.family: Tokens.fontFamily
                    font.pixelSize: 14

                    MouseArea {
                        id: closeArea
                        anchors.fill: parent
                        anchors.margins: -4
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.closeRequested()
                    }
                }
            }

            Rectangle {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                height: 1
                color: Tokens.borderL1
            }
        }

        // .session-list：padding 6px 8px 10px
        ListView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.topMargin: 6
            Layout.bottomMargin: 10
            Layout.leftMargin: 8
            Layout.rightMargin: 8
            clip: true
            spacing: 6
            model: root.sessions

            delegate: Rectangle {
                width: ListView.view.width
                height: cardCol.implicitHeight + 16
                radius: 8
                color: cardArea.containsMouse ? Tokens.hover : 'transparent'
                border.width: 1
                border.color: cardArea.containsMouse ? Tokens.info : Tokens.borderL1

                MouseArea {
                    id: cardArea
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: root.openSession(modelData.id)
                }

                Column {
                    id: cardCol
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.leftMargin: 10
                    anchors.rightMargin: 10
                    anchors.topMargin: 8
                    spacing: 2

                    // .session-card-head：等宽时间 + 删除
                    Item {
                        width: parent.width
                        height: 16

                        Text {
                            anchors.left: parent.left
                            anchors.verticalCenter: parent.verticalCenter
                            text: modelData.time || ''
                            color: Tokens.text4
                            font.family: Tokens.fontMono
                            font.pixelSize: 11
                        }

                        Text {
                            id: delText
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            text: '×'
                            color: delArea.containsMouse ? Tokens.error : Tokens.textDim
                            font.family: Tokens.fontFamily
                            font.pixelSize: 13

                            MouseArea {
                                id: delArea
                                anchors.fill: parent
                                anchors.margins: -5
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: root.deleteSession(modelData.id)
                            }
                        }
                    }

                    // .session-preview：12px text-3 单行省略
                    Text {
                        width: parent.width
                        text: modelData.preview || '(无预览)'
                        color: Tokens.text3
                        font.family: Tokens.fontFamily
                        font.pixelSize: 12
                        elide: Text.ElideRight
                    }
                }
            }
        }

        Text {
            Layout.fillWidth: true
            Layout.topMargin: 14
            Layout.bottomMargin: 14
            visible: root.sessions.length === 0
            text: '暂无历史会话'
            color: Tokens.text4
            font.family: Tokens.fontFamily
            font.pixelSize: 12
            horizontalAlignment: Text.AlignHCenter
        }
    }
}
