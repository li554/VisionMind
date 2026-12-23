// 标注底栏：状态 / 分辨率 / 坐标（对应原 QWidget 版 setup_bottom_bar）。
// 文本全部来自 AnnotationBridge，本文件不存状态。
import QtQuick
import QtQuick.Layouts
import AppUi
import AppTheme 1.0

Rectangle {
    id: root
    color: Tokens.card
    implicitHeight: 30

    ThemeSync { syncDark: Tokens.dark }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 10
        anchors.rightMargin: 10
        spacing: 20

        Text {
            text: bridge.statusText
            color: Tokens.sub
            font.family: "Microsoft YaHei UI"
            font.pixelSize: 11
            elide: Text.ElideRight
        }

        Text {
            text: bridge.resolutionText
            color: Tokens.sub
            font.family: "Microsoft YaHei UI"
            font.pixelSize: 11
        }

        Text {
            text: bridge.mousePosText
            color: Tokens.sub
            font.family: "Consolas"
            font.pixelSize: 11
            Layout.fillWidth: true
            elide: Text.ElideRight
        }
    }
}
