// SPDX-License-Identifier: MIT
// 模型切换浮层（#model-panel）：右对齐到模型徽标上方，宽 240、按提供方分组。
import QtQuick
import QtQuick.Layouts

Rectangle {
    id: root

    property var providers: []

    signal closeRequested()
    signal modelPicked(string pid, string model)

    width: parent ? parent.width : 240
    height: parent ? parent.height : 320
    radius: 12
    color: Tokens.selector
    border.width: 1
    border.color: Tokens.borderL2
    clip: true

    function reload() {
        try {
            root.providers = JSON.parse(bridge.modelsJson())
        } catch (err) {
            root.providers = []
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // .model-panel-head：padding 12px 16px + 底部 1px
        Item {
            Layout.fillWidth: true
            Layout.preferredHeight: 42

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 16
                anchors.rightMargin: 16
                spacing: 10

                Text {
                    text: '←'
                    color: backArea.containsMouse ? Tokens.text1 : Tokens.text3
                    font.family: Tokens.fontFamily
                    font.pixelSize: 15

                    MouseArea {
                        id: backArea
                        anchors.fill: parent
                        anchors.margins: -4
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.closeRequested()
                    }
                }

                Text {
                    text: '选择模型'
                    color: Tokens.text3
                    font.family: Tokens.fontFamily
                    font.pixelSize: 13
                }

                Item { Layout.fillWidth: true }
            }

            Rectangle {
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.bottom: parent.bottom
                height: 1
                color: Tokens.borderL1
            }
        }

        // .model-panel-list：padding 6px 8px 10px
        ListView {
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.topMargin: 6
            Layout.bottomMargin: 10
            Layout.leftMargin: 8
            Layout.rightMargin: 8
            clip: true
            spacing: 0
            model: root.providers

            delegate: Column {
                id: groupCol
                width: ListView.view.width
                spacing: 0

                property var provider: modelData
                property var items: (modelData && modelData.models) ? modelData.models : []

                // .model-group：10.5px text-4，padding 6px 10px 2px
                Text {
                    width: parent.width
                    topPadding: 6
                    bottomPadding: 2
                    leftPadding: 10
                    rightPadding: 10
                    text: (groupCol.provider.name || groupCol.provider.pid || '').toUpperCase()
                    color: Tokens.text4
                    font.family: Tokens.fontFamily
                    font.pixelSize: 11
                    elide: Text.ElideRight
                }

                Repeater {
                    model: groupCol.items

                    delegate: Rectangle {
                        readonly property bool activeRow: !!groupCol.provider.active &&
                                                         modelData === groupCol.provider.active_model
                        width: groupCol.width
                        height: 40
                        radius: 8
                        color: rowArea.containsMouse ? Tokens.hover : 'transparent'

                        Text {
                            anchors.left: parent.left
                            anchors.leftMargin: 12
                            anchors.verticalCenter: parent.verticalCenter
                            width: parent.width - 40
                            text: modelData
                            color: (rowArea.containsMouse || activeRow) ? Tokens.text1 : Tokens.text2
                            font.family: Tokens.fontFamily
                            font.pixelSize: 13
                            elide: Text.ElideRight
                        }

                        Text {
                            anchors.right: parent.right
                            anchors.rightMargin: 12
                            anchors.verticalCenter: parent.verticalCenter
                            visible: activeRow
                            text: '✓'
                            color: Tokens.info
                            font.family: Tokens.fontFamily
                            font.pixelSize: 12
                        }

                        MouseArea {
                            id: rowArea
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: {
                                root.modelPicked(groupCol.provider.pid || '', modelData)
                                root.closeRequested()
                            }
                        }
                    }
                }
            }
        }
    }
}
