import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn

Rectangle {
    id: lib
    color: 'transparent'

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 8

        RowLayout {
            Layout.fillWidth: true
            Text {
                text: '动作库'
                color: Tokens.text
                font.family: 'Microsoft YaHei UI'
                font.pixelSize: 12
                font.bold: true
            }
            Item { Layout.fillWidth: true }
            Text {
                text: testBridge.actionSummary
                color: Tokens.faint
                font.family: 'Microsoft YaHei UI'
                font.pixelSize: 10
            }
        }

        // 搜索框（shadcn Input：聚焦光环、占位符与圆角都由库管）
        Input {
            id: searchInput
            Layout.fillWidth: true
            placeholderText: '搜索动作名 / 插件 / 子域…'
            onTextChanged: testBridge.setActionQuery(text)
            Keys.onEscapePressed: {
                text = ''
                testBridge.setActionQuery('')
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 4
            Button {
                variant: Button.Ghost
                size: Button.Xs
                text: '展开全部'
                onClicked: testBridge.expandAllCategories()
            }
            Button {
                variant: Button.Ghost
                size: Button.Xs
                text: '收起全部'
                onClicked: testBridge.collapseAllCategories()
            }
            Item { Layout.fillWidth: true }
        }

        ListView {
            id: actionList
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: testBridge.action_model
            boundsBehavior: Flickable.StopAtBounds
            spacing: 1

            delegate: Item {
                id: rowItem
                width: actionList.width
                height: model.kind === 'group' ? 32 : (model.kind === 'section' ? 26 : 44)

                // 一级：插件组（一个插件一个分类）
                Rectangle {
                    anchors.fill: parent
                    visible: model.kind === 'group'
                    color: groupHover.hovered ? Tokens.chip : 'transparent'
                    radius: 5
                    Row {
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.left: parent.left
                        anchors.leftMargin: 4
                        spacing: 6
                        Text {
                            text: model.expanded ? '▾' : '▸'
                            color: Tokens.sub
                            font.pixelSize: 10
                        }
                        Text {
                            text: model.name
                            color: Tokens.text
                            font.family: 'Microsoft YaHei UI'
                            font.pixelSize: 12
                            font.bold: true
                        }
                        Text {
                            text: model.count
                            color: Tokens.faint
                            font.family: 'Microsoft YaHei UI'
                            font.pixelSize: 10
                        }
                    }
                    HoverHandler { id: groupHover; cursorShape: Qt.PointingHandCursor }
                    TapHandler { onTapped: testBridge.toggleGroup(model.category) }
                }

                // 二级：插件内的子域小节（默认收起，展开插件组才出现）
                Rectangle {
                    anchors.fill: parent
                    anchors.leftMargin: 12
                    visible: model.kind === 'section'
                    color: sectionHover.hovered ? Tokens.chip : 'transparent'
                    radius: 5
                    Row {
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.left: parent.left
                        anchors.leftMargin: 4
                        spacing: 6
                        Text {
                            text: model.expanded ? '▾' : '▸'
                            color: Tokens.faint
                            font.pixelSize: 9
                        }
                        Text {
                            text: model.name
                            color: Tokens.sub
                            font.family: 'Microsoft YaHei UI'
                            font.pixelSize: 11
                        }
                        Text {
                            text: model.count
                            color: Tokens.faint
                            font.family: 'Microsoft YaHei UI'
                            font.pixelSize: 10
                        }
                    }
                    HoverHandler { id: sectionHover; cursorShape: Qt.PointingHandCursor }
                    TapHandler { onTapped: testBridge.toggleSection(model.category) }
                }

                // 三级：动作行
                Rectangle {
                    anchors.fill: parent
                    anchors.leftMargin: 24
                    visible: model.kind === 'action'
                    color: (actHover.hovered || testBridge.libraryPick === model.name)
                           ? Tokens.brandSoft : 'transparent'
                    radius: 5
                    Column {
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.left: parent.left
                        anchors.leftMargin: 4
                        anchors.right: parent.right
                        anchors.rightMargin: 6
                        spacing: 1
                        Text {
                            width: parent.width
                            text: model.name
                            color: actHover.hovered ? Tokens.brand : Tokens.text
                            font.family: 'Consolas'
                            font.pixelSize: 11
                            elide: Text.ElideRight
                        }
                        Text {
                            width: parent.width
                            text: model.desc
                            color: Tokens.faint
                            font.family: 'Microsoft YaHei UI'
                            font.pixelSize: 10
                            elide: Text.ElideRight
                        }
                    }
                    HoverHandler { id: actHover; cursorShape: Qt.PointingHandCursor }
                    TapHandler {
                        acceptedButtons: Qt.LeftButton
                        // 对齐原版 QWidget：单击只选中（高亮），双击才把动作加到步骤里。
                        onSingleTapped: testBridge.pickAction(model.name)
                        onDoubleTapped: testBridge.addAction(model.name)
                    }
                }
            }
        }
    }
}