import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn
import AppTheme 1.0
import LucideIcons 1.0

/*!
    示例库选择对话框（Copy-Paste 示例、自动标注示例共用）。

    原 QWidget 版 ExampleLibraryDialog 的等价界面：勾选列表 + 全选 + 清空
    + 逐项删除（有 delete_callback 时才出现）+ 取消/确定。数据与业务由
    ExampleLibraryBridge 处理，本页只负责渲染与转发。
*/
Rectangle {
    id: root
    color: Tokens.card

    ThemeSync { syncDark: Tokens.dark }

    // 自绘复选：Shadcn 的 Checkbox 在离屏渲染下会画出不属于色板的黄底
    component Tick: Item {
        id: tick
        property bool checked: false
        signal clicked()

        implicitWidth: 16
        implicitHeight: 16

        Rectangle {
            anchors.fill: parent
            radius: 4
            color: tick.checked ? Tokens.brand : "transparent"
            border.width: 1
            border.color: tick.checked ? Tokens.brand : Tokens.borderStrong

            LucideIcon {
                anchors.centerIn: parent
                name: "check"
                size: 11
                color: Tokens.card
                visible: tick.checked
            }
        }

        MouseArea {
            anchors.fill: parent
            cursorShape: Qt.PointingHandCursor
            onClicked: tick.clicked()
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 20
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            Rectangle {
                Layout.preferredWidth: 36
                Layout.preferredHeight: 36
                Layout.alignment: Qt.AlignTop
                radius: 18
                color: Tokens.brandSoft

                LucideIcon {
                    anchors.centerIn: parent
                    name: "images"
                    size: 18
                    color: Tokens.brand
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 4

                Text {
                    Layout.fillWidth: true
                    text: bridge.title
                    color: Tokens.text
                    font.pixelSize: 15
                    font.bold: true
                    elide: Text.ElideRight
                }

                Text {
                    Layout.fillWidth: true
                    text: bridge.desc
                    color: Tokens.sub
                    font.pixelSize: 12
                    elide: Text.ElideRight
                }
            }

            Rectangle {
                implicitWidth: progressText.implicitWidth + 20
                implicitHeight: 24
                radius: 12
                color: Tokens.chip

                Text {
                    id: progressText
                    anchors.centerIn: parent
                    text: bridge.progressText
                    color: Tokens.sub
                    font.pixelSize: 11
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Item {
                implicitWidth: 66
                implicitHeight: 20

                RowLayout {
                    anchors.fill: parent
                    spacing: 8

                    Tick {
                        checked: bridge.allChecked
                        Layout.alignment: Qt.AlignVCenter
                        onClicked: bridge.toggleAll(!bridge.allChecked)
                    }

                    Text {
                        text: "全选"
                        color: Tokens.text
                        font.pixelSize: 12
                    }
                }

                MouseArea {
                    anchors.fill: parent
                    z: -1
                    cursorShape: Qt.PointingHandCursor
                    onClicked: bridge.toggleAll(!bridge.allChecked)
                }
            }

            Item { Layout.fillWidth: true }

            Button {
                text: "清空"
                variant: Button.Outline
                size: Button.Sm
                enabled: bridge.count > 0
                onClicked: bridge.clearAll()
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            radius: 8
            color: Tokens.code
            border.width: 1
            border.color: Tokens.border
            clip: true

            ListView {
                id: itemList
                anchors.fill: parent
                anchors.margins: 6
                model: bridge.items
                spacing: 2
                clip: true
                ScrollBar.vertical: ScrollBar {}

                delegate: Rectangle {
                    id: rowCard
                    required property int index
                    required property string name
                    required property string category
                    required property string imageText
                    required property string thumb
                    required property bool checked

                    width: Math.max(0, itemList.width - 2)
                    height: 58
                    radius: 6
                    color: rowHover.containsMouse ? Tokens.cardHover : "transparent"

                    MouseArea {
                        id: rowHover
                        anchors.fill: parent
                        hoverEnabled: true
                        acceptedButtons: Qt.NoButton
                    }

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 8
                        anchors.rightMargin: 8
                        spacing: 10

                        Rectangle {
                            Layout.preferredWidth: 64
                            Layout.preferredHeight: 46
                            radius: 4
                            color: Tokens.chip
                            clip: true

                            Image {
                                id: thumbImage
                                anchors.fill: parent
                                source: rowCard.thumb
                                asynchronous: true
                                cache: true
                                fillMode: Image.PreserveAspectCrop
                                sourceSize.width: 128
                                sourceSize.height: 92
                                visible: status === Image.Ready
                            }

                            LucideIcon {
                                anchors.centerIn: parent
                                name: "image"
                                size: 16
                                color: Tokens.faint
                                visible: !thumbImage.visible
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4

                            Text {
                                Layout.fillWidth: true
                                text: rowCard.name
                                color: Tokens.text
                                font.pixelSize: 12
                                elide: Text.ElideRight
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6

                                Rectangle {
                                    visible: rowCard.category.length > 0
                                    implicitWidth: categoryText.implicitWidth + 12
                                    implicitHeight: 18
                                    radius: 9
                                    color: Tokens.chip

                                    Text {
                                        id: categoryText
                                        anchors.centerIn: parent
                                        text: rowCard.category
                                        color: Tokens.sub
                                        font.pixelSize: 10
                                    }
                                }

                                Text {
                                    Layout.fillWidth: true
                                    text: rowCard.imageText
                                    color: Tokens.faint
                                    font.pixelSize: 10
                                    elide: Text.ElideMiddle
                                }
                            }
                        }

                        Item {
                            visible: bridge.deleteEnabled
                            implicitWidth: 26
                            implicitHeight: 26

                            LucideIcon {
                                anchors.centerIn: parent
                                name: "trash-2"
                                size: 15
                                color: deleteHover.containsMouse ? Tokens.err : Tokens.faint
                            }

                            MouseArea {
                                id: deleteHover
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: bridge.remove(rowCard.index)
                            }
                        }

                        Tick {
                            Layout.alignment: Qt.AlignVCenter
                            checked: rowCard.checked
                            onClicked: bridge.toggle(rowCard.index, !rowCard.checked)
                        }
                    }
                }
            }

            Text {
                anchors.centerIn: parent
                visible: bridge.count === 0
                text: bridge.emptyText
                color: Tokens.faint
                font.pixelSize: 12
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Text {
                Layout.fillWidth: true
                visible: bridge.errorText.length > 0
                text: bridge.errorText
                color: Tokens.err
                font.pixelSize: 11
                elide: Text.ElideRight
            }

            Item { Layout.fillWidth: true }

            Button {
                objectName: "cancelButton"
                text: "取消"
                variant: Button.Outline
                onClicked: bridge.cancel()
            }

            Button {
                objectName: "okButton"
                text: "确定"
                onClicked: bridge.accept()
            }
        }
    }
}
