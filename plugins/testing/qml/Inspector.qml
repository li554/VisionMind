import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn

Rectangle {
    id: insp
    color: 'transparent'

    ScrollView {
        id: scroll
        anchors.fill: parent
        anchors.margins: 12
        clip: true
        // Qt6 的 ScrollBar 叠加在内容右侧，留出内边距否则右缘文字被压住
        rightPadding: 20
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

        ColumnLayout {
            width: scroll.availableWidth
            spacing: 10

            // 标题
            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                Text {
                    text: '步骤属性'
                    color: Tokens.text
                    font.family: 'Microsoft YaHei UI'
                    font.pixelSize: 12
                    font.bold: true
                }
                Item { Layout.fillWidth: true }
                Text {
                    text: testBridge.selectedIndex >= 0 ? '第 ' + (testBridge.selectedIndex + 1) + ' 步' : ''
                    color: Tokens.faint
                    font.family: 'Microsoft YaHei UI'
                    font.pixelSize: 10
                }
            }

            // 空态
            Text {
                Layout.fillWidth: true
                Layout.topMargin: 20
                visible: testBridge.selectedIndex < 0
                horizontalAlignment: Text.AlignHCenter
                text: '在中间选一个步骤，这里编辑它的参数'
                color: Tokens.faint
                font.family: 'Microsoft YaHei UI'
                font.pixelSize: 11
                wrapMode: Text.Wrap
            }

            Rectangle {
                Layout.fillWidth: true
                visible: testBridge.selectedIndex >= 0
                implicitHeight: headCol.implicitHeight + 20
                radius: 7
                color: Tokens.code
                border.width: 1
                border.color: Tokens.border

                Column {
                    id: headCol
                    anchors.fill: parent
                    anchors.margins: 10
                    spacing: 5
                    Row {
                        spacing: 6
                        Text {
                            text: testBridge.selectedAction
                            color: Tokens.text
                            font.family: 'Consolas'
                            font.pixelSize: 12
                            font.bold: true
                        }
                        Badge {
                            text: testBridge.selectedCategory
                            variant: Badge.Secondary
                        }
                    }
                    Text {
                        width: parent.width
                        text: testBridge.selectedDescription
                        color: Tokens.sub
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 10
                        wrapMode: Text.Wrap
                    }
                    Row {
                        spacing: 10
                        Text {
                            text: testBridge.paramCount + ' 个参数'
                            color: Tokens.faint
                            font.family: 'Microsoft YaHei UI'
                            font.pixelSize: 9
                        }
                        Text {
                            text: '必填 ' + testBridge.paramRequired
                            color: Tokens.faint
                            font.family: 'Microsoft YaHei UI'
                            font.pixelSize: 9
                        }
                    }
                }
            }

            // 输入参数分区
            Rectangle {
                Layout.fillWidth: true
                visible: testBridge.selectedIndex >= 0
                implicitHeight: 26
                radius: 6
                color: Tokens.brandSoft
                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 8
                    anchors.rightMargin: 8
                    spacing: 6
                    Rectangle { width: 3; height: 11; radius: 1.5; color: Tokens.brand }
                    Text {
                        text: '输入参数'
                        color: Tokens.brand
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 11
                        font.bold: true
                    }
                    Text {
                        Layout.fillWidth: true
                        text: '运行时传给这个动作的值'
                        color: Tokens.sub
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 9
                        elide: Text.ElideRight
                    }
                    Text {
                        text: testBridge.paramCount > 0 ? testBridge.paramCount + ' 个 · 必填 ' + testBridge.paramRequired : '无'
                        color: Tokens.faint
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 9
                    }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                visible: testBridge.selectedIndex >= 0 && testBridge.paramCount > 0
                spacing: 9

                Repeater {
                    model: testBridge.param_model
                    ParamField {
                        Layout.fillWidth: true
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                visible: testBridge.selectedIndex >= 0 && testBridge.paramCount === 0
                implicitHeight: 54
                radius: 7
                color: 'transparent'
                border.width: 1
                border.color: Tokens.border
                Column {
                    anchors.centerIn: parent
                    spacing: 3
                    Text {
                        width: parent.width
                        horizontalAlignment: Text.AlignHCenter
                        text: '该动作没有输入参数'
                        color: Tokens.sub
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 10
                    }
                    Text {
                        width: parent.width
                        horizontalAlignment: Text.AlignHCenter
                        text: '直接点「运行此步」即可，结果看下方'
                        color: Tokens.faint
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 9
                    }
                }
            }

            // 运行结果分区
            Rectangle {
                Layout.fillWidth: true
                visible: testBridge.selectedIndex >= 0
                implicitHeight: 26
                radius: 6
                color: Tokens.brandSoft
                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 8
                    anchors.rightMargin: 8
                    spacing: 6
                    Rectangle { width: 3; height: 11; radius: 1.5; color: Tokens.brand }
                    Text {
                        text: '运行结果'
                        color: Tokens.brand
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 11
                        font.bold: true
                    }
                    Text {
                        Layout.fillWidth: true
                        text: '这一步返回的数据'
                        color: Tokens.sub
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 9
                    }
                }
            }

            OutputPanel {
                Layout.fillWidth: true
                visible: testBridge.selectedIndex >= 0
            }

            // 底部操作
            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: 4
                Layout.bottomMargin: 6
                visible: testBridge.selectedIndex >= 0
                spacing: 8

                Button {
                    variant: Button.Outline
                    size: Button.Sm
                    text: '恢复默认'
                    onClicked: testBridge.resetParams()
                }
                Item { Layout.fillWidth: true }
                Button {
                    size: Button.Sm
                    text: '运行此步'
                    iconName: 'play'
                    enabled: !testBridge.running
                    onClicked: testBridge.runStep()
                }
            }

            Item { Layout.fillHeight: true; Layout.preferredHeight: 20 }
        }
    }
}
