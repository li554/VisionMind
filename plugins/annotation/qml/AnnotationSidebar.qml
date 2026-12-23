// 标注界面左栏：图片列表（QML 外观版）
// 数据与动作都来自 AnnotationBridge，本文件不存状态。
// 结构对齐原版 QWidget 左栏：标题行（标题 + 纯文字序号 + 刷新 + 隐藏面板 ×）、
// 目录行（固定 16px 高）、搜索行（33px，带放大镜，实时过滤）、56px 行高的图片列表。
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn
import AppUi
import AppTheme 1.0
import LucideIcons 1.0

Rectangle {
    id: root
    color: Tokens.card

    ThemeSync { syncDark: Tokens.dark }

    // 右键目标行（菜单是复用的一个 Popup，不在每行各建一个，否则上千行就是上千个弹层）
    property int menuRow: -1

    // 图片行右键菜单项，与原版 show_file_context_menu 一致
    function fileItems() {
        return [
            { kind: "item", id: "open_folder", text: "打开文件夹", icon: "folder-open" },
            { kind: "item", id: "copy_path", text: "复制路径", icon: "copy" },
            { kind: "item", id: "copy_image", text: "复制图片", icon: "image" },
            { kind: "sep" },
            { kind: "label", text: "添加到对话" },
            { kind: "item", id: "ref_direct", text: "原图", icon: "image" },
            { kind: "item", id: "ref_render", text: "渲染图", icon: "layers" },
            { kind: "sep" },
            { kind: "item", id: "delete", text: "删除图片", icon: "trash-2", danger: true }
        ];
    }

    CtxMenu {
        id: fileMenu
        onPicked: function (actionId) { bridge.fileMenuAction(actionId, root.menuRow); }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 9
        spacing: 8

        // ── 标题行：标题 +「当前 / 总数」（原版是纯文字，不是胶囊）+ 刷新 + 隐藏面板 ──
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Text {
                text: "图片列表"
                color: Tokens.text
                font.family: "Microsoft YaHei UI"
                font.pixelSize: 13
                font.bold: true
            }
            Item { Layout.fillWidth: true }
            Text {
                text: bridge.indexText
                color: Tokens.sub
                font.family: "Consolas"
                font.pixelSize: 11
            }
            Button {
                Layout.preferredWidth: 28
                Layout.preferredHeight: 28
                variant: Button.Ghost
                size: Button.Xs
                iconName: "refresh-cw"
                ToolTip.visible: hovered
                // 悬停半秒才弹，避免鼠标划过时提示先盖住按钮
                ToolTip.delay: 500
                ToolTip.timeout: 4000
                ToolTip.text: "刷新图片列表 (检测新文件)"
                onClicked: bridge.refreshFiles()
            }
            Button {
                Layout.preferredWidth: 28
                Layout.preferredHeight: 28
                variant: Button.Ghost
                size: Button.Xs
                iconName: "x"
                ToolTip.visible: hovered
                // 悬停半秒才弹，避免鼠标划过时提示先盖住按钮
                ToolTip.delay: 500
                ToolTip.timeout: 4000
                ToolTip.text: "隐藏左面板 (Ctrl+B)"
                onClicked: bridge.togglePanel("left")
            }
        }

        // ── 目录行：原版固定 16px 高，没有目录时显示「未选择目录」 ──
        Text {
            Layout.fillWidth: true
            Layout.preferredHeight: 16
            text: bridge.dirText
            color: Tokens.faint
            font.family: "Microsoft YaHei UI"
            font.pixelSize: 10
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideMiddle
        }

        // ── 搜索：原版 SearchLineEdit（33px，放大镜图标，输入即过滤） ──
        Item {
            Layout.fillWidth: true
            Layout.preferredHeight: 33

            Input {
                id: search
                anchors.fill: parent
                rightPadding: 26
                placeholderText: "搜索图片(*模糊)/序号跳转… 输入 @ 按类别/大小/状态筛选"
                font.family: "Microsoft YaHei UI"
                font.pixelSize: 11
                text: bridge.searchText
                // 原版是 textChanged 即时过滤；这里防抖 150ms，避免每敲一个字就重建列表
                onTextEdited: searchDebounce.restart()
            }
            LucideIcon {
                anchors.right: parent.right
                anchors.rightMargin: 8
                anchors.verticalCenter: parent.verticalCenter
                name: "search"
                size: 14
                color: Tokens.faint
                // 图标不拦截点击，否则点不到输入框
                enabled: false
            }
        }

        Timer {
            id: searchDebounce
            interval: 150
            repeat: false
            onTriggered: bridge.setSearch(search.text)
        }

        // ── 图片行：56px 高（原版 sizeHintForRow），整行选中高亮 ──
        ListView {
            id: list
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 0
            model: bridge.images
            boundsBehavior: Flickable.StopAtBounds

            delegate: Rectangle {
                id: fileRow
                required property int row
                required property string title
                required property bool selected
                required property string thumb

                width: list.width
                height: 56
                radius: 4
                color: selected ? Tokens.brandSoft
                                : (hover.containsMouse ? Tokens.cardHover : "transparent")

                MouseArea {
                    id: hover
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    acceptedButtons: Qt.LeftButton | Qt.RightButton
                    onClicked: function (mouse) {
                        if (mouse.button === Qt.RightButton) {
                            root.menuRow = row;
                            // 右键先选中该图（原版 RoundMenu 作用在 itemAt(pos) 上，视觉上也选中）
                            bridge.selectImage(row);
                            fileMenu.items = root.fileItems();
                            fileMenu.openAt(hover, mouse.x, mouse.y);
                        } else {
                            bridge.selectImage(row);
                        }
                    }
                }

                // 缩略图：原版 iconSize 44×44，行高 56；异步加载 + sourceSize
                // 让大图按 88px 解码，列表滚动时不卡；加载完成前显示占位图标。
                Rectangle {
                    id: thumbBox
                    width: 44
                    height: 44
                    radius: 4
                    anchors.left: parent.left
                    anchors.leftMargin: 6
                    anchors.verticalCenter: parent.verticalCenter
                    color: Tokens.chip
                    border.width: 1
                    border.color: Tokens.border
                    clip: true

                    Image {
                        id: thumbImage
                        anchors.fill: parent
                        anchors.margins: 1
                        source: fileRow.thumb
                        asynchronous: true
                        cache: true
                        fillMode: Image.PreserveAspectCrop
                        sourceSize.width: 88
                        sourceSize.height: 88
                        visible: status === Image.Ready
                    }
                    LucideIcon {
                        anchors.centerIn: parent
                        visible: thumbImage.status !== Image.Ready
                        name: "image"
                        size: 16
                        color: Tokens.faint
                    }
                }

                Text {
                    anchors.left: thumbBox.right
                    anchors.leftMargin: 8
                    anchors.right: parent.right
                    anchors.rightMargin: 8
                    anchors.verticalCenter: parent.verticalCenter
                    text: fileRow.title
                    color: fileRow.selected ? Tokens.brand : Tokens.text
                    font.family: "Microsoft YaHei UI"
                    font.pixelSize: 11
                    elide: Text.ElideMiddle
                }
            }
        }
    }
}
