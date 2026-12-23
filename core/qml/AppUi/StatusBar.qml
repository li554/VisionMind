import QtQuick
import AppTheme 1.0

// 底部状态栏：替代原生 QStatusBar（原版只有 showMessage 一个调用点）。
Rectangle {
    id: bar
    objectName: "CustomStatusBar"
    height: 24
    // 只有底部两角让出圆角（理由同 TitleBar：矩形子控件会盖住窗口圆角）。
    // 顶部两角必须直角，否则底栏上方左右会各缺一块。
    topLeftRadius: 0
    topRightRadius: 0
    bottomLeftRadius: bridge.windowRadius
    bottomRightRadius: bridge.windowRadius
    color: Tokens.bg

    ThemeSync { syncDark: Tokens.dark }

    Rectangle {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: 1
        color: Tokens.border
    }

    Text {
        id: msg
        anchors.left: parent.left
        anchors.leftMargin: 12
        anchors.verticalCenter: parent.verticalCenter
        anchors.right: parent.right
        anchors.rightMargin: 12
        text: bridge.message
        color: Tokens.sub
        font.pixelSize: 12
        elide: Text.ElideRight
    }
}
