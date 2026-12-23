import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn
import AppTheme 1.0

Rectangle {
    id: page
    color: Tokens.bg
    focus: true

    property bool logOpen: false
    property bool dark: Tokens.dark
    property int pad: 12          // 卡片之间的间隙（对齐 Web 原型的 body padding）
    property int cardRadius: 10

    // shadcn 组件的颜色统一由 AppTheme/ThemeSync 注入（与项目大厅、版本管理等页同一套
    // 中性色板），这里不要再写自己的 overrides，否则同一软件里会出现两种深色。
    ThemeSync { syncDark: Tokens.dark }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        TopBar {
            Layout.fillWidth: true
            Layout.preferredHeight: 58
        }
        Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Tokens.border }

        RowLayout {
            visible: !testBridge.suite.active
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.leftMargin: page.pad
            Layout.rightMargin: page.pad
            Layout.topMargin: page.pad
            Layout.bottomMargin: page.pad
            spacing: page.pad

            // 左栏卡片
            Rectangle {
                Layout.preferredWidth: 272
                Layout.fillHeight: true
                radius: page.cardRadius
                color: Tokens.card
                border.width: 1
                border.color: Tokens.border
                clip: true
                ActionLibrary { anchors.fill: parent }
            }

            // 中栏卡片
            Rectangle {
                Layout.fillWidth: true
                Layout.minimumWidth: 320
                Layout.fillHeight: true
                radius: page.cardRadius
                color: Tokens.card
                border.width: 1
                border.color: Tokens.border
                clip: true
                StepList { anchors.fill: parent }
            }

            // 右栏卡片
            Rectangle {
                Layout.preferredWidth: 372
                Layout.fillHeight: true
                radius: page.cardRadius
                color: Tokens.card
                border.width: 1
                border.color: Tokens.border
                clip: true
                Inspector { anchors.fill: parent }
            }
        }

        // 内置测试页：与流程编辑共用二级页签，独立刷新状态，不重建/切换才能看到结果。
        BuiltinSuitePanel {
            visible: testBridge.suite.active
            Layout.fillWidth: true
            Layout.fillHeight: true
        }

        // 日志抽屉也做成卡片，左右与其它卡片对齐
        Item {
            Layout.fillWidth: true
            Layout.preferredHeight: page.logOpen ? 206 + page.pad : 0
            Layout.leftMargin: page.pad
            Layout.rightMargin: page.pad
            Layout.bottomMargin: page.logOpen ? page.pad : 0
            visible: page.logOpen && !testBridge.suite.active
            clip: true
            Rectangle {
                anchors.fill: parent
                anchors.leftMargin: 0
                anchors.rightMargin: 0
                radius: page.cardRadius
                color: Tokens.card
                border.width: 1
                border.color: Tokens.border
                clip: true
                LogDrawer { anchors.fill: parent }
            }
        }

        BottomBar {
            visible: !testBridge.suite.active
            Layout.fillWidth: true
            Layout.preferredHeight: 42
        }
    }

    // ── 轻提示 ──
    Rectangle {
        id: toast
        property string message: ''
        property string level: 'info'
        opacity: 0
        visible: opacity > 0
        width: Math.min(page.width - 64, toastText.implicitWidth + 34)
        height: 38
        radius: 9
        z: 80
        color: level === 'error' ? Tokens.err
             : level === 'success' ? Tokens.ok
             : level === 'warning' ? Tokens.warn : Tokens.brand
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 56

        Text {
            id: toastText
            anchors.centerIn: parent
            text: toast.message
            color: "#ffffff"
            font.family: 'Microsoft YaHei UI'
            font.pixelSize: 12
        }
        Behavior on opacity { NumberAnimation { duration: 150 } }

        function show(msg, lvl) {
            toast.message = msg
            toast.level = lvl || 'info'
            toast.opacity = 1
            toastTimer.restart()
        }
    }
    Timer {
        id: toastTimer
        interval: 2400
        onTriggered: toast.opacity = 0
    }

    Connections {
        target: testBridge
        function onToastRequested(message, level) { toast.show(message, level) }
    }

    // ── 配方管理对话框（TopBar 的「配方管理…」打开） ──
    Connections {
        target: testBridge
        function onRecipeOpenChanged() {
            if (testBridge.recipeOpen)
                recipeDialog.open()
            else
                recipeDialog.close()
        }
    }
    RecipeDialog { id: recipeDialog }

    Shortcut {
        sequence: 'F5'
        onActivated: testBridge.suite.active ? testBridge.suite.startSelected() : testBridge.runAll()
    }
    Shortcut { sequence: 'Ctrl+Return'; onActivated: if (!testBridge.suite.active) testBridge.runStep() }
    Shortcut {
        sequence: 'Delete'
        onActivated: if (!testBridge.suite.active) testBridge.removeStep(testBridge.selectedIndex)
    }
    Shortcut {
        sequence: 'Ctrl+S'
        onActivated: if (!testBridge.suite.active) testBridge.save()
    }
}
