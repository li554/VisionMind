import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn
import AppTheme 1.0
import LucideIcons 1.0

/*!
    关于 / 帮助对话框：版本、离线快速上手、脱敏诊断文本与反馈入口。

    纯展示，文案与操作全部由 AboutDialogBridge 提供；「检查更新」只打开
    官方发布页，不在本地下载或执行任何远程内容。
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
        spacing: 10

        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            Rectangle {
                Layout.preferredWidth: 34
                Layout.preferredHeight: 34
                Layout.alignment: Qt.AlignTop
                radius: 17
                color: Tokens.brandSoft

                LucideIcon {
                    anchors.centerIn: parent
                    name: "circle-help"
                    size: 18
                    color: Tokens.brand
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 2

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
                    text: bridge.version
                    color: Tokens.faint
                    font.pixelSize: 11
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 1
            color: Tokens.border
        }

        Flickable {
            id: flick
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: width
            contentHeight: bodyCol.height
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            ColumnLayout {
                id: bodyCol
                width: flick.width - 8
                spacing: 10

                Text {
                    Layout.fillWidth: true
                    text: bridge.summary
                    color: Tokens.text
                    font.pixelSize: 12
                    lineHeight: 1.35
                    wrapMode: Text.WordWrap
                }

                Text {
                    Layout.fillWidth: true
                    text: bridge.helpText
                    color: Tokens.sub
                    font.pixelSize: 12
                    lineHeight: 1.35
                    wrapMode: Text.WordWrap
                }

                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: diagCol.implicitHeight + 20
                    color: Tokens.code
                    border.color: Tokens.border
                    border.width: 1
                    radius: 6

                    ColumnLayout {
                        id: diagCol
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.leftMargin: 10
                        anchors.rightMargin: 10
                        anchors.topMargin: 10
                        spacing: 6

                        Text {
                            Layout.fillWidth: true
                            text: '诊断信息（已自动隐藏密钥、凭据与路径用户名）'
                            color: Tokens.faint
                            font.pixelSize: 11
                        }

                        Text {
                            Layout.fillWidth: true
                            text: bridge.diagnosticText
                            color: Tokens.sub
                            font.family: 'Consolas'
                            font.pixelSize: 11
                            lineHeight: 1.25
                            wrapMode: Text.WrapAnywhere
                        }
                    }
                }
            }
        }

        Text {
            Layout.fillWidth: true
            visible: bridge.statusText.length > 0
            text: bridge.statusText
            color: bridge.statusError ? Tokens.err : Tokens.ok
            font.pixelSize: 11
            wrapMode: Text.WordWrap
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Button {
                objectName: "aboutOpenLogsButton"
                text: '打开日志目录'
                variant: Button.Outline
                onClicked: bridge.openLogs()
            }

            Button {
                objectName: "aboutIssuesButton"
                text: '反馈问题'
                variant: Button.Outline
                onClicked: bridge.openIssues()
            }

            Button {
                objectName: "aboutReleaseButton"
                text: '检查更新'
                variant: Button.Outline
                onClicked: bridge.openRelease()
            }

            Button {
                objectName: "aboutCopyButton"
                text: '复制诊断信息'
                onClicked: bridge.copyDiagnostics()
            }

            Item { Layout.fillWidth: true }

            Button {
                objectName: "aboutCloseButton"
                text: '关闭'
                variant: Button.Outline
                onClicked: bridge.close()
            }
        }
    }
}
