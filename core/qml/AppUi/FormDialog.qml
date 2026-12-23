import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn
import AppTheme 1.0

// 通用表单对话框：字段来自 Python 侧的 FormDialogBridge.fields（数据驱动），
// 这里只按 kind 选控件，标题/描述/按钮文案都由桥提供。
Rectangle {
    id: root
    color: Tokens.card

    ThemeSync { syncDark: Tokens.dark }

    ColumnLayout {
        anchors.fill: parent
        anchors.leftMargin: 22
        anchors.rightMargin: 22
        anchors.topMargin: 20
        anchors.bottomMargin: 18
        spacing: 0

        Text {
            Layout.fillWidth: true
            text: bridge.title
            color: Tokens.text
            font.pixelSize: 16
            font.weight: Font.DemiBold
            elide: Text.ElideRight
        }

        Text {
            Layout.fillWidth: true
            Layout.topMargin: bridge.desc.length > 0 ? 6 : 0
            visible: bridge.desc.length > 0
            text: bridge.desc
            color: Tokens.faint
            font.pixelSize: 12
            wrapMode: Text.WordWrap
        }

        Repeater {
            model: bridge.fields

            delegate: ColumnLayout {
                id: row
                required property var modelData
                Layout.fillWidth: true
                Layout.topMargin: 14
                spacing: 6

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 4

                    Text {
                        text: row.modelData.label
                        color: Tokens.text
                        font.pixelSize: 12
                        font.weight: Font.Medium
                    }
                    Text {
                        text: '*'
                        color: Tokens.err
                        font.pixelSize: 12
                        visible: row.modelData.required
                    }
                    Item { Layout.fillWidth: true }
                    Text {
                        text: row.modelData.hint
                        color: Tokens.faint
                        font.pixelSize: 11
                        visible: text.length > 0
                    }
                }

                Input {
                    Layout.fillWidth: true
                    visible: row.modelData.kind === 'string' || row.modelData.kind === 'path'
                    placeholderText: row.modelData.placeholder
                    text: row.modelData.value
                    echoMode: row.modelData.secret ? TextInput.Password : TextInput.Normal
                    onTextEdited: bridge.setValue(row.modelData.key, text)
                }

                Select {
                    id: combo
                    Layout.fillWidth: true
                    visible: row.modelData.kind === 'combo'
                    model: row.modelData.options
                    currentIndex: row.modelData.index
                    onActivated: function(index) {
                        bridge.setValue(row.modelData.key, combo.model[index])
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    visible: row.modelData.kind === 'bool'

                    Switch {
                        checked: row.modelData.value === true
                        onToggled: bridge.setValue(row.modelData.key, checked)
                    }
                    Text {
                        text: row.modelData.value === true ? '已启用' : '未启用'
                        color: Tokens.sub
                        font.pixelSize: 12
                    }
                }
            }
        }

        Item { Layout.fillHeight: true; Layout.minimumHeight: 10 }

        Text {
            Layout.fillWidth: true
            Layout.bottomMargin: 8
            visible: bridge.errorText.length > 0
            text: bridge.errorText
            color: Tokens.err
            font.pixelSize: 12
            wrapMode: Text.WordWrap
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Item { Layout.fillWidth: true }

            Button {
                text: bridge.cancelText
                variant: Button.Outline
                onClicked: bridge.cancel()
            }

            Button {
                text: bridge.okText
                onClicked: bridge.accept()
            }
        }
    }
}
