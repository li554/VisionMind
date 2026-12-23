// 标注模式栏：7 个工具按钮 + 重置画布（对应原 QWidget 版 setup_mode_toolbar）。
// 图标是 AppIcon 的 SVG（bridge.modeButtons 给 file:// 路径），本文件不存状态。
//
// 悬停提示画在模式行右侧的空白里，**不用 ToolTip**：这条栏只有 38px 高、按钮 30px，
// Qt 的 ToolTip 是 Popup，没有地方可弹，实际会盖在按钮上并吃掉点击；实测它的位置
// 也无法用绑定控制（ToolTip.toolTip.y 读回恒为 0，setProperty 也被内部定位重置）。
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AppUi
import AppTheme 1.0

Rectangle {
    id: root
    color: Tokens.card
    implicitHeight: 38

    //: 当前悬停按钮的说明文字，空串表示不显示
    property string _tip: ""

    ThemeSync { syncDark: Tokens.dark }

    RowLayout {
        id: modeRow
        anchors.centerIn: parent
        spacing: 4

        Repeater {
            model: bridge.modeButtons
            delegate: Rectangle {
                id: modeBtn
                required property var modelData
                required property int index
                Layout.preferredWidth: 30
                Layout.preferredHeight: 30
                radius: 6
                visible: modelData.visible
                color: modelData.checked ? Tokens.brandSoft
                                         : (modeHover.containsMouse ? Tokens.cardHover : "transparent")
                // 选中态 brandSoft 与底色几乎同色，补一圈品牌色描边才看得出当前是哪个工具
                border.width: modelData.checked ? 1 : 0
                border.color: Tokens.brand
                opacity: modelData.enabled ? 1.0 : 0.4

                Image {
                    anchors.centerIn: parent
                    width: 18
                    height: 18
                    source: modeBtn.modelData.icon
                    fillMode: Image.PreserveAspectFit
                    smooth: true
                }

                MouseArea {
                    id: modeHover
                    anchors.fill: parent
                    hoverEnabled: true
                    enabled: modeBtn.modelData.enabled
                    cursorShape: Qt.PointingHandCursor
                    onEntered: root._tip = modeBtn.modelData.tip
                    // 只在提示仍属于自己时清空：相邻按钮快速切换时避免闪一下空白
                    onExited: {
                        if (root._tip === modeBtn.modelData.tip)
                            root._tip = ""
                    }
                    onClicked: bridge.setMode(modeBtn.index)
                }
            }
        }

        Rectangle {
            Layout.preferredWidth: 1
            Layout.preferredHeight: 18
            color: Tokens.border
        }

        Rectangle {
            id: resetBtn
            Layout.preferredWidth: 30
            Layout.preferredHeight: 30
            radius: 6
            color: resetHover.containsMouse ? Tokens.cardHover : "transparent"

            Image {
                anchors.centerIn: parent
                width: 18
                height: 18
                source: bridge.resetIcon
                fillMode: Image.PreserveAspectFit
                smooth: true
            }

            MouseArea {
                id: resetHover
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onEntered: root._tip = "重置画布 (Ctrl+0)"
                onExited: {
                    if (root._tip === "重置画布 (Ctrl+0)")
                        root._tip = ""
                }
                onClicked: bridge.resetCanvas()
            }
        }
    }

    // 提示文本：贴在模式行右侧，不接收鼠标（enabled: false），绝不遮挡按钮。
    // 窗口太窄、右侧放不下时自动隐藏，而不是去挤按钮。
    Text {
        id: modeBarTip
        objectName: "ModeBarTip"
        text: root._tip
        visible: text.length > 0 && (root.width - x) > 48
        x: modeRow.x + modeRow.width + 14
        anchors.verticalCenter: parent.verticalCenter
        width: Math.max(0, root.width - x - 12)
        elide: Text.ElideRight
        color: Tokens.sub
        font.pixelSize: 11
        font.family: "Microsoft YaHei UI"
        enabled: false
    }

    // 与画布（#1a1a1a / #eef1f5）分界：两边都深时靠这条线才看得出栏的边界
    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 1
        color: Tokens.border
    }
}
