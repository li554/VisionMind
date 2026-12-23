// 通用右键菜单（QML 自绘）：数据驱动的短菜单，避免每处重复声明 Menu/MenuItem。
// 用法：
//   CtxMenu { id: menu; onPicked: (id) => bridge.fileMenuAction(id, row) }
//   menu.items = [{kind:'item', id:'copy_path', text:'复制路径', icon:'copy'}];
//   menu.openAt(item, mouse.x, mouse.y);
// items 支持三种行：'item'（可点，可选 icon / danger）、'sep'（分隔线）、'label'（分组小标题）。
// 不用 Shadcn 的 Menu：那个是 Controls.Menu，子项必须在声明期固定，
// 而这里每一项都要随「当前行有什么」（有无渲染图、有无当前图片）变化。
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AppTheme 1.0
import LucideIcons 1.0

Popup {
    id: menu

    property var items: []
    signal picked(string id)

    // 宽度固定，行高 28 与原版 RoundMenu 一致
    readonly property int itemWidth: 200

    width: itemWidth
    // 显式给出固有尺寸：items 刚赋值时布局还没算完，若只靠 Popup 默认值，
    // open 时高度可能停在 0（菜单弹出来但整块看不见，表现为“右键没反应”）。
    implicitWidth: itemWidth
    implicitHeight: contentItem ? contentItem.implicitHeight : 0
    padding: 0
    modal: false
    focus: true
    closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside

    // 在 item 的 (px, py) 处弹出；坐标换算到 Overlay（整窗）坐标系并夹在窗口内，
    // 避免菜单贴着面板右/下边缘时被推到窗口外，看起来像“没弹出来”。
    // 注意：Popup 未打开时 contentItem 里的 Repeater 不创建 delegate，implicitHeight
    // 恒为 0，所以高度必须在 open() 之后再取，不能先算高度再 open。
    function openAt(item, px, py) {
        var ov = Overlay.overlay;
        var p = item.mapToItem(ov, px, py);
        menu.parent = ov;
        menu.open();
        var limitW = ov ? ov.width : (menu.window ? menu.window.width : 1000);
        var limitH = ov ? ov.height : (menu.window ? menu.window.height : 1000);
        menu.x = Math.max(0, Math.min(p.x, limitW - menu.width));
        menu.y = Math.max(0, Math.min(p.y, limitH - menu.height));
    }

    background: Rectangle {
        color: Tokens.card
        radius: 8
        border.width: 1
        border.color: Tokens.border
    }

    contentItem: ColumnLayout {
        spacing: 0

        Repeater {
            model: menu.items

            delegate: Item {
                id: rowItem
                required property var modelData

                readonly property string kind: (modelData && modelData.kind) ? modelData.kind : "item"

                Layout.fillWidth: true
                Layout.preferredHeight: kind === "sep" ? 9 : (kind === "label" ? 24 : 28)

                Rectangle {
                    visible: rowItem.kind === "sep"
                    width: parent.width - 16
                    height: 1
                    x: 8
                    anchors.verticalCenter: parent.verticalCenter
                    color: Tokens.border
                }

                Text {
                    visible: rowItem.kind === "label"
                    anchors.left: parent.left
                    anchors.leftMargin: 10
                    anchors.verticalCenter: parent.verticalCenter
                    text: rowItem.kind === "label" ? (modelData.text || "") : ""
                    color: Tokens.faint
                    font.family: "Microsoft YaHei UI"
                    font.pixelSize: 10
                }

                Rectangle {
                    id: rowBg
                    visible: rowItem.kind === "item"
                    anchors.fill: parent
                    anchors.margins: 3
                    radius: 5
                    color: rowHover.hovered ? Tokens.chip : "transparent"

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 6
                        anchors.rightMargin: 8
                        spacing: 8

                        LucideIcon {
                            Layout.preferredWidth: 14
                            Layout.preferredHeight: 14
                            visible: rowItem.kind === "item" && !!modelData.icon
                            name: (rowItem.kind === "item" && modelData.icon) ? modelData.icon : ""
                            size: 14
                            color: modelData.danger ? Tokens.err : Tokens.sub
                        }
                        Text {
                            Layout.fillWidth: true
                            text: rowItem.kind === "item" ? (modelData.text || "") : ""
                            color: modelData.danger ? Tokens.err : Tokens.text
                            font.family: "Microsoft YaHei UI"
                            font.pixelSize: 12
                            elide: Text.ElideRight
                        }
                    }

                    HoverHandler { id: rowHover; cursorShape: Qt.PointingHandCursor }

                    TapHandler {
                        acceptedButtons: Qt.LeftButton
                        onTapped: {
                            menu.close();
                            menu.picked(rowItem.modelData.id);
                        }
                    }
                }
            }
        }
    }
}
