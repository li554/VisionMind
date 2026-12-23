import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn
import AppTheme 1.0

// 测试流程配方管理（替代原 QWidget 版 TestRecipeManageDialog）
// 配方文件在 flow_configs/scenario_*.json；列表、选中项与描述来自 testBridge，
// 加载/保存/删除/导出/导入都由 TestQmlBridge 的槽完成，本页不碰文件系统。
Dialog {
    id: dialog
    title: '测试流程配方管理'
    description: '配方保存在 flow_configs/scenario_*.json，可加载到当前流程或导出分享。'
    implicitWidth: 520
    modal: true

    onClosed: testBridge.closeRecipe()

    contentItem: ColumnLayout {
        spacing: 10

        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Input {
                id: nameInput
                Layout.fillWidth: true
                placeholderText: '配方名称（保存时自动加 test_ 前缀）'
            }

            Button {
                text: '保存当前'
                variant: Button.Secondary
                size: Button.Sm
                enabled: nameInput.text.trim().length > 0
                onClicked: testBridge.saveRecipe(nameInput.text)
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 210
            radius: 8
            color: Tokens.bg
            border.width: 1
            border.color: Tokens.border
            clip: true

            ListView {
                id: recipeList
                anchors.fill: parent
                anchors.margins: 4
                spacing: 2
                clip: true
                model: testBridge.recipes

                delegate: Rectangle {
                    id: row
                    required property var modelData
                    required property int index
                    width: ListView.view.width
                    height: 30
                    radius: 6
                    color: testBridge.recipeName === modelData
                           ? Tokens.brandSoft
                           : (hoverArea.containsMouse ? Tokens.cardHover : 'transparent')

                    Text {
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.left: parent.left
                        anchors.leftMargin: 8
                        text: row.modelData
                        color: Tokens.text
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 12
                    }

                    MouseArea {
                        id: hoverArea
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            testBridge.selectRecipe(row.modelData)
                            nameInput.text = row.modelData
                        }
                    }
                }
            }

            Text {
                anchors.centerIn: parent
                visible: recipeList.count === 0
                text: '还没有配方：填好名称后点「保存当前」'
                color: Tokens.faint
                font.family: 'Microsoft YaHei UI'
                font.pixelSize: 12
            }
        }

        Text {
            Layout.fillWidth: true
            text: testBridge.recipeDesc
            visible: text.length > 0
            color: Tokens.sub
            wrapMode: Text.WordWrap
            font.family: 'Microsoft YaHei UI'
            font.pixelSize: 11
        }
    }

    footerContent: RowLayout {
        spacing: 8

        Button {
            text: '加载到当前流程'
            size: Button.Sm
            enabled: testBridge.recipeName.length > 0
            onClicked: testBridge.loadRecipe()
        }

        Button {
            text: '删除'
            variant: Button.Destructive
            size: Button.Sm
            enabled: testBridge.recipeName.length > 0
            onClicked: testBridge.deleteRecipe()
        }

        Button {
            text: '导出…'
            variant: Button.Outline
            size: Button.Sm
            enabled: testBridge.recipeName.length > 0
            onClicked: testBridge.exportRecipe()
        }

        Button {
            text: '导入…'
            variant: Button.Outline
            size: Button.Sm
            onClicked: testBridge.importRecipe()
        }

        Item { Layout.fillWidth: true }

        Button {
            text: '关闭'
            variant: Button.Ghost
            size: Button.Sm
            onClicked: dialog.close()
        }
    }
}
