import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import AppTheme 1.0

// 左侧 64px 导航栏：图标 + 文字标签，选中态是品牌色胶囊 + 左侧指示条。
// 图标仍由 Python 侧转成 PNG data URI（原版用 QToolButton + QIcon），
// 色值统一取 Tokens，深浅主题自动跟随。
Item {
    id: rail
    objectName: "NavRailQml"

    ThemeSync { syncDark: Tokens.dark }

    Rectangle {
        anchors.fill: parent
        color: Tokens.card
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.topMargin: 10
        anchors.bottomMargin: 10
        anchors.leftMargin: 5
        anchors.rightMargin: 5
        spacing: 2

        Repeater {
            model: bridge.topItems
            delegate: navDelegate
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
        }

        Repeater {
            model: bridge.bottomItems
            delegate: navDelegate
        }
    }

    Component {
        id: navDelegate

        Item {
            id: btn
            required property string key
            required property string text
            required property string icon
            required property bool current

            Layout.preferredWidth: 54
            Layout.preferredHeight: 56
            Layout.alignment: Qt.AlignHCenter

            Rectangle {
                anchors.fill: parent
                radius: 9
                color: btn.current ? Tokens.brandSoft
                                   : (hover.containsMouse ? Tokens.cardHover : "transparent")
                Behavior on color { ColorAnimation { duration: 90 } }
            }

            // 左侧 3px 指示条：贴住导航栏左边缘，比纯底色更容易看出当前页
            Rectangle {
                width: 3
                height: 20
                radius: 2
                visible: btn.current
                color: Tokens.brand
                anchors.left: parent.left
                anchors.leftMargin: -5
                anchors.verticalCenter: parent.verticalCenter
            }

            Column {
                anchors.centerIn: parent
                spacing: 4

                Image {
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: 20
                    height: 20
                    source: btn.icon
                    sourceSize.width: 40
                    sourceSize.height: 40
                    fillMode: Image.PreserveAspectFit
                    opacity: btn.current ? 1.0 : 0.82
                }

                Text {
                    anchors.horizontalCenter: parent.horizontalCenter
                    width: 52
                    horizontalAlignment: Text.AlignHCenter
                    text: btn.text
                    elide: Text.ElideRight
                    font.pixelSize: 10
                    font.weight: btn.current ? Font.DemiBold : Font.Normal
                    color: btn.current ? Tokens.brand : Tokens.sub
                }
            }

            MouseArea {
                id: hover
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: Qt.PointingHandCursor
                onClicked: bridge.select(btn.key)
            }

            // 名称被省略时用自绘气泡补全（原生 tooltip 是系统样式，跟色板不搭）
            Timer {
                id: tipTimer
                interval: 500
                running: hover.containsMouse
                onTriggered: tip.visible = true
                onRunningChanged: if (!running) tip.visible = false
            }

            Popup {
                id: tip
                parent: btn
                x: btn.width + 6
                y: (btn.height - height) / 2
                width: tipLabel.implicitWidth + 16
                height: 26
                padding: 0
                modal: false
                focus: false
                dim: false
                closePolicy: Popup.NoAutoClose
                visible: false
                background: Rectangle {
                    color: Tokens.card
                    radius: 6
                    border.width: 1
                    border.color: Tokens.border
                }
                contentItem: Text {
                    id: tipLabel
                    text: btn.text
                    color: Tokens.text
                    font.pixelSize: 12
                    anchors.centerIn: parent
                }
            }
        }
    }
}
