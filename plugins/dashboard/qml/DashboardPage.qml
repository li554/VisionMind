import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn
import AppTheme 1.0
import LucideIcons 1.0

/*!
    项目大厅：项目卡片网格。

    设计取舍：不显示侧栏/工具栏抽屉，只在顶栏放「搜索 + 刷新 + 创建项目」三件事；
    卡片本身承担全部单项目操作（进入 / 导入 / 重命名 / 删除），鼠标悬停才浮出。
    数据与动作全部经 bridge 转发给 DashboardQmlPage，业务在 dashboard_actions
    的 DashboardController 里，本页不碰服务层。
*/
Rectangle {
    id: page
    color: Tokens.bg

    // shadcn 组件的颜色跟着软件主题走（否则深色页面配浅色按钮）
    ThemeSync { syncDark: Tokens.dark }

    property int cardMin: 268
    property int cardGap: 14
    property int cols: Math.max(1, Math.floor((grid.width + cardGap) / (cardMin + cardGap)))

    Item {
        id: head
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: 68

        Rectangle { anchors.fill: parent; color: Tokens.card }
        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            height: 1
            color: Tokens.border
        }

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 22
            anchors.rightMargin: 18
            spacing: 12

            Rectangle {
                width: 34; height: 34; radius: 9
                color: Tokens.brandSoft
                LucideIcon {
                    anchors.centerIn: parent
                    name: "layout-grid"
                    size: 18
                    color: Tokens.brand
                }
            }

            ColumnLayout {
                spacing: 1
                Layout.alignment: Qt.AlignVCenter
                Text {
                    text: "项目大厅"
                    color: Tokens.text
                    font.family: "Microsoft YaHei UI"
                    font.pixelSize: 15
                    font.bold: true
                }
                Text {
                    text: bridge.summaryText
                    color: Tokens.faint
                    font.family: "Microsoft YaHei UI"
                    font.pixelSize: 11
                }
            }

            Item { Layout.fillWidth: true }

            Input {
                id: search
                Layout.preferredWidth: 240
                placeholderText: "搜索项目名 / 任务类型…"
                onTextChanged: bridge.setFilter(text)
            }

            Button {
                variant: Button.Outline
                size: Button.Sm
                iconName: "refresh-cw"
                text: "刷新"
                onClicked: bridge.refresh()
            }

            Button {
                size: Button.Sm
                iconName: "plus"
                text: "创建项目"
                onClicked: bridge.createProject()
            }
        }
    }

    GridView {
        id: grid
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: head.bottom
        anchors.bottom: foot.top
        anchors.leftMargin: 20
        anchors.rightMargin: 20
        anchors.topMargin: 16
        anchors.bottomMargin: 8
        clip: true
        cellWidth: width / page.cols
        cellHeight: 168
        model: bridge.projects
        boundsBehavior: Flickable.StopAtBounds

        delegate: Item {
            required property string name
            required property string displayName
            required property string dirName
            required property string taskText
            required property string taskKind
            required property string imageText
            required property string dateText

            width: grid.cellWidth
            height: grid.cellHeight

            Rectangle {
                id: card
                anchors.fill: parent
                anchors.rightMargin: page.cardGap
                anchors.bottomMargin: page.cardGap
                radius: 12
                color: hover.hovered ? Tokens.cardHover : Tokens.card
                border.width: 1
                border.color: hover.hovered ? Tokens.brandLine : Tokens.border
                Behavior on color { ColorAnimation { duration: 110 } }

                HoverHandler { id: hover }

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 8

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10

                        Rectangle {
                            width: 30; height: 30; radius: 9
                            color: taskKind === "seg" ? Tokens.brandSoft : (taskKind === "obb" ? Tokens.warnSoft : Tokens.okSoft)
                            LucideIcon {
                                anchors.centerIn: parent
                                name: taskKind === "seg" ? "layers" : (taskKind === "obb" ? "box-select" : "box")
                                size: 16
                                color: taskKind === "seg" ? Tokens.brand : (taskKind === "obb" ? Tokens.warn : Tokens.ok)
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 1
                            Text {
                                Layout.fillWidth: true
                                text: displayName
                                elide: Text.ElideRight
                                color: Tokens.text
                                font.family: "Microsoft YaHei UI"
                                font.pixelSize: 14
                                font.bold: true
                            }
                            Text {
                                objectName: "projectDirName"
                                Layout.fillWidth: true
                                // 显示名与目录名相同时 dirName 为空串：直接隐藏这一行，
                                // 而不是画一个 "-" 占位（看起来像信息没加载出来）。
                                text: dirName
                                visible: text.length > 0
                                elide: Text.ElideRight
                                color: Tokens.faint
                                font.family: "Consolas"
                                font.pixelSize: 10
                            }

                        }

                        Row {
                            spacing: 0
                            opacity: hover.hovered ? 1 : 0
                            Behavior on opacity { NumberAnimation { duration: 110 } }
                            Button {
                                size: Button.IconXs
                                variant: Button.Ghost
                                iconName: "pencil"
                                onClicked: bridge.renameProject(name)
                            }
                            Button {
                                size: Button.IconXs
                                variant: Button.Ghost
                                iconName: "trash-2"
                                onClicked: bridge.deleteProject(name)
                            }
                        }
                    }

                    Rectangle { Layout.fillWidth: true; height: 1; color: Tokens.lineSoft }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Badge { text: taskText; variant: Badge.Secondary }
                        Item { Layout.fillWidth: true }
                        Text {
                            text: imageText
                            color: Tokens.sub
                            font.family: "Microsoft YaHei UI"
                            font.pixelSize: 11
                        }
                    }

                    Item { Layout.fillHeight: true }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        Text {
                            text: "创建于 " + dateText
                            color: Tokens.faint
                            font.family: "Microsoft YaHei UI"
                            font.pixelSize: 10
                        }

                        Item { Layout.fillWidth: true }

                        Button {
                            size: Button.Xs
                            variant: Button.Outline
                            iconName: "image-plus"
                            text: "导入"
                            onClicked: bridge.importImages(name)
                        }

                        Button {
                            size: Button.Xs
                            iconName: "arrow-right"
                            text: "进入"
                            onClicked: bridge.openProject(name)
                        }
                    }
                }

                TapHandler { onTapped: bridge.openProject(name) }
            }
        }
    }

    Column {
        anchors.centerIn: grid
        spacing: 10
        visible: bridge.isEmpty

        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter
            width: 56; height: 56; radius: 16
            color: Tokens.card
            border.width: 1
            border.color: Tokens.border
            LucideIcon {
                anchors.centerIn: parent
                name: "folder-open"
                size: 24
                color: Tokens.faint
            }
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: search.text.length ? "没有匹配的项目" : "还没有项目"
            color: Tokens.text
            font.family: "Microsoft YaHei UI"
            font.pixelSize: 14
            font.bold: true
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: search.text.length ? "换个关键词试试" : "创建第一个项目，导入图片后就能开始标注"
            color: Tokens.faint
            font.family: "Microsoft YaHei UI"
            font.pixelSize: 11
        }
        Button {
            anchors.horizontalCenter: parent.horizontalCenter
            size: Button.Sm
            iconName: "plus"
            text: "创建项目"
            visible: search.text.length === 0
            onClicked: bridge.createProject()
        }
    }

    Item {
        id: foot
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 34

        Rectangle { anchors.fill: parent; color: Tokens.card }
        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            height: 1
            color: Tokens.border
        }

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 20
            anchors.rightMargin: 20
            spacing: 8
            Text {
                text: bridge.statusText
                color: Tokens.sub
                font.family: "Microsoft YaHei UI"
                font.pixelSize: 11
            }
            Item { Layout.fillWidth: true }
            Text {
                text: bridge.projectCount + " 个项目"
                color: Tokens.faint
                font.family: "Microsoft YaHei UI"
                font.pixelSize: 11
            }
        }
    }
}
