import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn
import AppTheme 1.0
import LucideIcons 1.0

/*!
    确认对话框（删除、清除、覆盖这类不可撤销操作）。

    取代 qfluentwidgets 的 MessageBox：标题 + 正文 + 取消/确定。危险操作
    （danger=true）用红色图标与 Destructive 按钮，普通确认用品牌色。
    数据与结果由 ConfirmBridge 转发，本页不做业务判断。
*/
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
        spacing: 12

        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            Rectangle {
                Layout.preferredWidth: 34
                Layout.preferredHeight: 34
                Layout.alignment: Qt.AlignTop
                radius: 17
                color: bridge.danger ? Tokens.errSoft : Tokens.brandSoft

                LucideIcon {
                    anchors.centerIn: parent
                    name: bridge.danger ? "triangle-alert" : "circle-help"
                    size: 18
                    color: bridge.danger ? Tokens.err : Tokens.brand
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 6

                Text {
                    text: bridge.title
                    color: Tokens.text
                    font.pixelSize: 15
                    font.bold: true
                    Layout.fillWidth: true
                    elide: Text.ElideRight
                }

                Text {
                    visible: bridge.text.length > 0
                    text: bridge.text
                    color: Tokens.sub
                    font.pixelSize: 12
                    lineHeight: 1.25
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }
        }

        Item { Layout.fillHeight: true }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Item { Layout.fillWidth: true }

            Button {
                objectName: "cancelButton"
                text: bridge.cancelText
                variant: Button.Outline
                onClicked: bridge.cancel()
            }

            Button {
                objectName: "okButton"
                text: bridge.okText
                variant: bridge.danger ? Button.Destructive : Button.Default
                onClicked: bridge.accept()
            }
        }
    }
}
