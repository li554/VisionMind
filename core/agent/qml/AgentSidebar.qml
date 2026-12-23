// SPDX-License-Identifier: MIT
// DSH 对话侧栏的 QML 实现（唯一实现，原 Web 版 core/agent/webui 已删除）。
// 视觉 token 由 core/agent/sidebar_tokens.py 通过 context property: Tokens 注入。
import QtQuick
import QtQuick.Layouts

Rectangle {
    id: root

    property var dsh: Tokens
    property bool running: bridge.running
    property bool drawerOpen: false
    property bool modelOpen: false

    color: dsh.base

    // 前端就绪声明：与 web 版 app.js 里的 bridge.frontendReady() 对齐。缺这一句时
    // SidebarCore 的 _ready 恒为 False，emit_event() 会把所有事件永久排队——侧栏
    // 不显示消息、模型徽标永远停在「选择模型」（只有测试手动 emit_ready 时才正常）。
    Component.onCompleted: bridge.frontendReady()

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        SidebarHead {
            Layout.fillWidth: true
            Layout.preferredHeight: 46
            title: bridge.sessionTitle
            onNewChat: bridge.newChat()
        }

        ChatScroller {
            Layout.fillWidth: true
            Layout.fillHeight: true
            running: root.running
            onQuickPrompt: function (text) { bridge.sendMessage(text, '') }
            onRetryMessage: function (text) { bridge.sendMessage(text, '') }
        }

        Composer {
            id: composer
            Layout.fillWidth: true
            running: root.running
            modelName: bridge.modelName
            // 浮层挂在 Composer 内部（Web 里 #session-drawer / #model-panel 都在 #composer 里）
            drawerOpen: root.drawerOpen
            modelOpen: root.modelOpen
            viewportHeight: root.height
            onSend: function (text) { bridge.sendMessage(text, '') }
            onStop: bridge.stopClicked()
            onAttachRequested: bridge.pickImages()
            onHistoryRequested: root.drawerOpen = !root.drawerOpen
            onModelRequested: root.modelOpen = !root.modelOpen
            onDismissRequested: {
                root.drawerOpen = false
                root.modelOpen = false
            }
        }
    }

    // 「添加到对话」：把引用文本追加进输入框（与 Web 版 app.js 行为一致）。
    Connections {
        target: bridge
        function onReferenceAdded(text) { composer.appendReference(text) }
    }

    // 一轮结束：把没等到回执的工具行收成「未知」，并让下一轮新起气泡。
    // 对齐原 Web 版 app.js 的 bridge.turnFinished.connect(sweepStuckRows)。
    Connections {
        target: bridge
        function onTurnFinished() { bridge.finishTurn() }
    }
}
