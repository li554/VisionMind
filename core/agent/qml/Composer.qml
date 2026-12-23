// SPDX-License-Identifier: MIT
// 输入区：composer 大圆角卡片（#composer .composer-card）。
// Enter 发送、Shift+Enter 换行；运行中发送键变成红色停止键。
// / 唤起命令菜单、@ 唤起引用候选，附件缩略图显示在输入框上方。
import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

Item {
    id: root

    property bool running: false
    property string modelName: ''
    property string activeCmd: ''
    property bool modelHover: false
    property var attachments: bridge.pendingImages
    property var atCandidates: []
    property int cmdIndex: 0
    property int atIndex: 0

    // 会话抽屉 / 模型面板（Web 里都在 <footer id="composer"> 内绝对定位）
    property bool drawerOpen: false
    property bool modelOpen: false
    // 模型徽标在 Composer 坐标系里的位置（模型面板以它为锚点）
    property real badgeRight: 0
    property real badgeTop: 0
    // 侧栏可视高度（Composer 自身只有输入区高度，浮层 max-height 要按视口算）
    property real viewportHeight: 760
    // 程序化写入输入框时短暂置真：此时不按内容重算候选菜单。
    // 否则「添加到对话」注入的 "@ROI"/"@局部:…" 会被当成用户正在敲 @，
    // 空输入框时 prefix 为空 → 直接弹出全部引用候选，还会抢走回车键。
    property bool suppressSuggest: false

    signal send(string text)
    signal stop()
    signal attachRequested()
    signal historyRequested()
    signal modelRequested()
    signal dismissRequested()   // 关闭抽屉/模型面板（状态由外层 AgentSidebar 持有）

    implicitHeight: card.implicitHeight + 12

    readonly property var commands: [
        { cmd: '/plan', desc: '计划模式：只读调研并产出执行计划，审批后执行' },
        { cmd: '/compact', desc: '手动压缩上下文：旧消息摘要，保留最近 10 条' }
    ]
    readonly property var atTemplates: [
        '@原图:当前图', '@图:当前图索引', '@局部:当前图标注', '@渲染图:当前图',
        '@渲染局部:当前图标注', '@ROI', '@类别:', '@难样本', '@搜索:', '@报告:'
    ]

    Rectangle {
        id: card
        objectName: 'composerCard'
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.leftMargin: 14
        anchors.rightMargin: 14
        anchors.bottomMargin: 12
        // 卡片内边距按 Web .composer-card（12px 10px 8px）分给各子项，这里只留 border
        implicitHeight: content.implicitHeight + 2
        radius: Tokens.radiusCard
        color: Tokens.inputMajor
        border.width: 1
        border.color: Tokens.borderL2

        ColumnLayout {
            id: content
            anchors.fill: parent
            anchors.margins: 0
            spacing: 0

            // 附件缩略图
            RowLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 10
                Layout.rightMargin: 10
                Layout.topMargin: 12
                spacing: 8
                visible: root.attachments.length > 0

                Repeater {
                    model: root.attachments

                    delegate: Rectangle {
                        Layout.preferredWidth: 56
                        Layout.preferredHeight: 56
                        radius: 8
                        color: Tokens.selector
                        border.width: 1
                        border.color: Tokens.borderL2
                        clip: true

                        Image {
                            anchors.fill: parent
                            anchors.margins: 2
                            source: modelData.url
                            fillMode: Image.PreserveAspectCrop
                            asynchronous: true
                            cache: false
                        }
                        Rectangle {
                            anchors.top: parent.top
                            anchors.right: parent.right
                            width: 16
                            height: 16
                            radius: 8
                            color: Qt.rgba(0, 0, 0, 0.55)
                            Text {
                                anchors.centerIn: parent
                                text: '✕'
                                color: '#ffffff'
                                font.family: Tokens.fontFamily
                                font.pixelSize: 9
                            }
                            MouseArea {
                                anchors.fill: parent
                                cursorShape: Qt.PointingHandCursor
                                onClicked: bridge.removeImage(index)
                            }
                        }
                    }
                }
                Item { Layout.fillWidth: true }
            }

            // 命令 chip（/plan、/compact 作为整体显示；对齐 Web .cmd-chip 的 × 后缀）
            RowLayout {
                Layout.fillWidth: true
                Layout.leftMargin: 10
                Layout.rightMargin: 10
                Layout.topMargin: 8
                spacing: 6
                visible: root.activeCmd.length > 0

                Rectangle {
                    width: cmdRow.implicitWidth + 18
                    height: 20
                    radius: 6
                    color: Qt.rgba(103, 158, 254, 0.14)
                    border.width: 1
                    border.color: Qt.rgba(103, 158, 254, 0.45)

                    Row {
                        id: cmdRow
                        anchors.centerIn: parent
                        spacing: 5
                        Text {
                            id: cmdLabel
                            text: root.activeCmd
                            color: Tokens.info
                            font.family: Tokens.fontMono
                            font.pixelSize: 12
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Text {
                            text: '×'
                            color: Tokens.text4
                            font.family: Tokens.fontFamily
                            font.pixelSize: 12
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.activeCmd = ''
                    }
                }
                Item { Layout.fillWidth: true }
            }

            ScrollView {
                Layout.fillWidth: true
                // 附件/命令 chip 自带 12/8 的上边距；空态时这里补 8，加上 TextArea 的
                // topPadding 6 共 14，与 Web .composer-card padding-top 12 + #input 2 对齐
                Layout.topMargin: (root.attachments.length > 0
                                   || root.activeCmd.length > 0) ? 0 : 8
                Layout.preferredHeight: Math.min(input.implicitHeight + 8, 220)
                clip: true

                TextArea {
                    id: input
                    objectName: 'input'
                    placeholderText: root.activeCmd === '/plan'
                                     ? '输入计划目标，回车发送'
                                     : (root.activeCmd.length > 0 ? '输入内容或直接发送指令'
                                                                  : '给智能体发消息')
                    color: Tokens.text1
                    placeholderTextColor: Tokens.text4
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fsBody
                    // TextArea（Qt Quick Controls）本身没有 lineHeight：#input 的
                    // 22px 行高必须落到它内部的 contentItem（TextEdit）上。
                    Component.onCompleted: root.applyInputLineHeight()
                    wrapMode: TextArea.WrapAtWordBoundaryOrAnywhere
                    selectByMouse: true
                    background: Item {}
                    // 卡片没有 CSS 那层 padding：左右 22 = .composer-card 10 + #input 12，
                    // 上 6 再由 ScrollView 的 8 补齐到 14
                    leftPadding: 22
                    rightPadding: 22
                    topPadding: 6
                    bottomPadding: 6

                    // contentItem 由控件内部创建，可能晚于 onCompleted 就绪；
                    // 高度变化时再兜一次，保证多行时有 22px 行距。
                    onHeightChanged: root.applyInputLineHeight()

                    onTextChanged: root.onInputChanged()

                    Keys.onPressed: function (event) {
                        if (cmdMenu.visible) {
                            if (event.key === Qt.Key_Down) {
                                root.cmdIndex = (root.cmdIndex + 1) % root.commands.length
                                event.accepted = true
                                return
                            }
                            if (event.key === Qt.Key_Up) {
                                root.cmdIndex = (root.cmdIndex + root.commands.length - 1)
                                                % root.commands.length
                                event.accepted = true
                                return
                            }
                            if (event.key === Qt.Key_Escape) {
                                cmdMenu.visible = false
                                event.accepted = true
                                return
                            }
                            if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter
                                    || event.key === Qt.Key_Tab) {
                                root.pickCommand(root.commands[root.cmdIndex])
                                event.accepted = true
                                return
                            }
                        }
                        if (atMenu.visible) {
                            if (event.key === Qt.Key_Down) {
                                root.atIndex = (root.atIndex + 1) % root.atCandidates.length
                                event.accepted = true
                                return
                            }
                            if (event.key === Qt.Key_Up) {
                                root.atIndex = (root.atIndex + root.atCandidates.length - 1)
                                               % root.atCandidates.length
                                event.accepted = true
                                return
                            }
                            if (event.key === Qt.Key_Escape) {
                                atMenu.visible = false
                                event.accepted = true
                                return
                            }
                            if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter
                                    || event.key === Qt.Key_Tab) {
                                root.pickAt(root.atCandidates[root.atIndex])
                                event.accepted = true
                                return
                            }
                        }
                        if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
                            if (event.modifiers & Qt.ShiftModifier)
                                return
                            event.accepted = true
                            root.submit()
                        }
                    }
                }
            }

            RowLayout {
                objectName: 'composerBar'
                Layout.fillWidth: true
                Layout.leftMargin: 6
                Layout.rightMargin: 6
                Layout.topMargin: 2
                Layout.bottomMargin: 8
                spacing: 0

                // 左侧工具组（Web .composer-tools：gap 10）
                RowLayout {
                    spacing: 10

                    Rectangle {
                        Layout.preferredWidth: 30
                        Layout.preferredHeight: 30
                        radius: 15
                        color: attachArea.containsMouse ? Tokens.hover : Tokens.selector

                        Text {
                            anchors.centerIn: parent
                            text: '+'
                            color: Tokens.text2
                            font.family: Tokens.fontFamily
                            font.pixelSize: 19
                        }
                        MouseArea {
                            id: attachArea
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: root.attachRequested()
                        }
                    }

                    Rectangle {
                        Layout.preferredWidth: 30
                        Layout.preferredHeight: 30
                        radius: 15
                        color: historyArea.containsMouse ? Tokens.hover : Tokens.selector

                        Text {
                            anchors.centerIn: parent
                            text: '≡'
                            color: Tokens.text2
                            font.family: Tokens.fontFamily
                            font.pixelSize: 19
                        }
                        MouseArea {
                            id: historyArea
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: root.historyRequested()
                        }
                    }
                }

                Item { Layout.fillWidth: true }

                // 右侧：上下文环 → 模型 → 发送（Web .composer-trailing：gap 14）
                RowLayout {
                    objectName: 'composerTrailing'
                    spacing: 14

                    Item {
                        Layout.preferredWidth: 16
                        Layout.preferredHeight: 16
                        Layout.alignment: Qt.AlignVCenter
                        visible: bridge.ctxPercent > 0

                        Canvas {
                            id: ctxRing
                            anchors.fill: parent
                            onPaint: {
                                var ctx = getContext('2d')
                                ctx.reset()
                                var pct = Math.max(0, Math.min(100, bridge.ctxPercent))
                                var center = width / 2
                                var radius = center - 1.25
                                ctx.lineWidth = 2.5
                                ctx.strokeStyle = String(Tokens.textDim)
                                ctx.beginPath()
                                ctx.arc(center, center, radius, 0, Math.PI * 2)
                                ctx.stroke()
                                if (pct > 0) {
                                    ctx.strokeStyle = String(pct >= 80 ? Tokens.error : Tokens.info)
                                    ctx.beginPath()
                                    ctx.arc(center, center, radius, -Math.PI / 2,
                                            -Math.PI / 2 + Math.PI * 2 * pct / 100)
                                    ctx.stroke()
                                }
                            }
                            Connections {
                                target: bridge
                                function onCtxChanged() { ctxRing.requestPaint() }
                            }
                            Connections {
                                target: Tokens
                                function onChanged() { ctxRing.requestPaint() }
                            }
                        }
                        MouseArea {
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onEntered: ctxPopup.visible = true
                            onExited: ctxPopup.visible = false
                        }
                    }

                    // 模型徽标：名字 + 7x7 直角箭头（Web .model-badge / .model-chevron）。
                    // 名字直接作为 RowLayout 子项：包一层 Row 时布局器把它算成 0 宽。
                    Text {
                        id: modelBadge
                        objectName: 'modelBadge'
                        text: root.modelName.length > 0 ? root.modelName : '选择模型'
                        color: root.modelHover ? Tokens.text1 : Tokens.text2
                        font.family: Tokens.fontFamily
                        font.pixelSize: 13
                        elide: Text.ElideRight
                        Layout.maximumWidth: 190
                        Layout.alignment: Qt.AlignVCenter
                        verticalAlignment: Text.AlignVCenter

                        MouseArea {
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onEntered: root.modelHover = true
                            onExited: root.modelHover = false
                            onClicked: root.modelRequested()
                        }
                    }

                    Item {
                        Layout.preferredWidth: 7
                        Layout.preferredHeight: 7
                        Layout.alignment: Qt.AlignVCenter
                        rotation: 45

                        Rectangle {
                            width: 1.5
                            height: 7
                            color: Tokens.text4
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Rectangle {
                            width: 7
                            height: 1.5
                            color: Tokens.text4
                            anchors.bottom: parent.bottom
                            anchors.horizontalCenter: parent.horizontalCenter
                        }
                    }

                    Rectangle {
                        objectName: 'sendBtn'
                        Layout.preferredWidth: 32
                        Layout.preferredHeight: 32
                        Layout.alignment: Qt.AlignVCenter
                        radius: 16
                        // Web .send-btn：底色始终 info，禁用只降 opacity；运行中换 error
                        opacity: (root.running || input.text.trim().length > 0
                                  || root.attachments.length > 0) ? 1.0 : 0.4
                        color: root.running ? Tokens.error : Tokens.info

                        Text {
                            anchors.centerIn: parent
                            text: root.running ? '■' : '↑'
                            color: (root.running || input.text.trim().length > 0
                                    || root.attachments.length > 0) ? '#ffffff' : Tokens.text2
                            font.family: Tokens.fontFamily
                            font.pixelSize: root.running ? 12 : 16
                        }

                        MouseArea {
                            anchors.fill: parent
                            cursorShape: Qt.PointingHandCursor
                            onClicked: root.running ? root.stop() : root.submit()
                        }
                    }
                }
            }
        }
    }

    // 命令菜单：贴在输入卡上方
    Popup {
        id: cmdMenu
        objectName: 'cmdMenu'
        x: card.x
        width: card.width
        y: card.y - implicitHeight - 6
        padding: 6
        closePolicy: Popup.NoAutoClose
        background: Rectangle {
            radius: 12
            color: Tokens.layer2
            border.width: 1
            border.color: Tokens.borderL3
        }

        contentItem: Column {
            spacing: 2

            Repeater {
                model: root.commands

                delegate: Rectangle {
                    width: cmdMenu.availableWidth
                    height: 34
                    radius: 8
                    color: root.cmdIndex === index ? Tokens.hover : 'transparent'

                    Row {
                        anchors.fill: parent
                        anchors.leftMargin: 8
                        anchors.rightMargin: 8
                        spacing: 10

                        Text {
                            text: modelData.cmd
                            color: Tokens.info
                            font.family: Tokens.fontFamily
                            font.pixelSize: 12
                            anchors.verticalCenter: parent.verticalCenter
                        }
                        Text {
                            text: modelData.desc
                            color: Tokens.text3
                            font.family: Tokens.fontFamily
                            font.pixelSize: 12
                            elide: Text.ElideRight
                            width: parent.width - 60
                            anchors.verticalCenter: parent.verticalCenter
                        }
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.pickCommand(modelData)
                    }
                }
            }
        }
    }

    // @ 引用候选菜单
    Popup {
        id: atMenu
        objectName: 'atMenu'
        x: card.x
        width: card.width
        y: card.y - implicitHeight - 6
        padding: 6
        closePolicy: Popup.NoAutoClose
        background: Rectangle {
            radius: 12
            color: Tokens.layer2
            border.width: 1
            border.color: Tokens.borderL3
        }

        contentItem: Column {
            spacing: 2

            Repeater {
                model: root.atCandidates

                delegate: Rectangle {
                    width: atMenu.availableWidth
                    height: 30
                    radius: 8
                    color: root.atIndex === index ? Tokens.hover : 'transparent'

                    Text {
                        anchors.fill: parent
                        anchors.leftMargin: 8
                        anchors.rightMargin: 8
                        text: modelData
                        color: Tokens.text2
                        font.family: Tokens.fontFamily
                        font.pixelSize: 12
                        elide: Text.ElideRight
                        verticalAlignment: Text.AlignVCenter
                    }
                    MouseArea {
                        anchors.fill: parent
                        cursorShape: Qt.PointingHandCursor
                        onClicked: root.pickAt(modelData)
                    }
                }
            }
        }
    }

    // 上下文用量悬浮卡
    Popup {
        id: ctxPopup
        x: card.x
        y: card.y - implicitHeight - 6
        padding: 10
        closePolicy: Popup.NoAutoClose
        background: Rectangle {
            radius: 12
            color: Tokens.layer2
            border.width: 1
            border.color: Tokens.borderL3
        }
        contentItem: Text {
            text: bridge.ctxText
            color: Tokens.text2
            font.family: Tokens.fontFamily
            font.pixelSize: 12
        }
    }

    // 「添加到对话」的引用注入：与 Web 版 app.js:referenceAdded 一致——把引用
    // 追加到输入框末尾并聚焦，而不是往聊天记录里插一条 system 行。
    function appendReference(text) {
        var t = (text || '').trim()
        if (!t)
            return
        var cur = input.text
        // 末尾留一个空格：既分隔连续注入的多段引用，也保证用户接着打字时
        //「@ 到光标」之间已经有空格，不会二次误弹候选。
        // suppressSuggest：这是程序写入而非键盘输入，关掉候选重算，
        // 否则注入的 "@ROI"/"@局部:…" 会被当成刚敲了 @ 而弹出候选卡。
        suppressSuggest = true
        input.text = cur && cur.trim().length > 0
            ? cur.replace(/\s+$/, '') + ' ' + t + ' '
            : t + ' '
        atMenu.visible = false
        cmdMenu.visible = false
        suppressSuggest = false
        input.forceActiveFocus()
        input.cursorPosition = input.text.length
    }

    function syncBadgeAnchor() {
        if (!modelBadge)
            return
        root.badgeRight = modelBadge.mapToItem(root, modelBadge.width, 0).x
        root.badgeTop = modelBadge.mapToItem(root, 0, 0).y
    }

    // 布局完成后徽标位置才有效：onCompleted 时 RowLayout 尚未排布，mapToItem 返回 0，
    // 所以再补一次事件循环延迟 + 跟随徽标自身几何变化。
    Component.onCompleted: syncBadgeAnchor()
    onHeightChanged: syncBadgeAnchor()
    onWidthChanged: syncBadgeAnchor()

    Timer {
        interval: 0
        repeat: false
        running: true
        onTriggered: root.syncBadgeAnchor()
    }

    Connections {
        target: modelBadge
        function onWidthChanged() { root.syncBadgeAnchor() }
        function onXChanged() { root.syncBadgeAnchor() }
        function onYChanged() { root.syncBadgeAnchor() }
    }

    function onInputChanged() {
        // 程序化写入（appendReference 注入引用）不重算候选：
        // 注入文本自带 "@"，照常计算会在空输入框上直接弹出全部引用候选。
        if (suppressSuggest) {
            atMenu.visible = false
            cmdMenu.visible = false
            return
        }
        var text = input.text
        // "/" 仅行首触发命令菜单
        if (text.length > 0 && text.charAt(0) === '/' && text.indexOf(' ') < 0) {
            atMenu.visible = false
            root.cmdIndex = 0
            cmdMenu.visible = true
            return
        }
        cmdMenu.visible = false

        // "@" 触发引用候选（取光标前最近的 @）
        var pos = input.cursorPosition
        var atIdx = text.lastIndexOf('@', pos - 1)
        if (atIdx >= 0) {
            var prefix = text.slice(atIdx + 1, pos)
            if (prefix.length <= 64 && prefix.indexOf(' ') < 0) {
                root.atCandidates = candidatesFor(prefix)
                if (root.atCandidates.length > 0) {
                    root.atIndex = 0
                    atMenu.visible = true
                    return
                }
            }
        }
        atMenu.visible = false
    }

    function candidatesFor(prefix) {
        if (prefix.length === 0)
            return root.atTemplates.slice()
        var matched = []
        for (var i = 0; i < root.atTemplates.length; i++) {
            if (root.atTemplates[i].indexOf(prefix) >= 0)
                matched.push(root.atTemplates[i])
        }
        if (matched.length > 0)
            return matched
        var files = []
        try {
            files = JSON.parse(bridge.searchFiles(prefix.indexOf('文件:') === 0
                                                  ? prefix.slice(3) : prefix))
        } catch (err) {
            files = []
        }
        var out = []
        for (var j = 0; j < files.length && j < 8; j++)
            out.push('@文件:' + files[j])
        return out
    }

    function pickCommand(command) {
        cmdMenu.visible = false
        root.activeCmd = (root.activeCmd === command.cmd) ? '' : command.cmd
        input.text = ''
        input.forceActiveFocus()
    }

    function pickAt(candidate) {
        var pos = input.cursorPosition
        var text = input.text
        var idx = text.lastIndexOf('@', pos - 1)
        if (idx >= 0) {
            input.text = text.slice(0, idx) + candidate + text.slice(pos)
            input.cursorPosition = idx + candidate.length
        }
        atMenu.visible = false
        input.forceActiveFocus()
    }

    // #input 的 line-height:22px：TextArea 没有该属性，只能设到 contentItem 上。
    // 不设时行距按字体默认行高走，多行输入会挤在一起。
    function applyInputLineHeight() {
        var edit = input.contentItem
        // 幂等：onHeightChanged 会再次进来，值相同时直接返回，避免自激循环。
        if (!edit || edit.lineHeight === 22)
            return
        edit.lineHeightMode = TextEdit.FixedHeight
        edit.lineHeight = 22
    }

    function submit() {
        if (root.running)
            return
        var text = input.text.trim()
        if (text.length === 0 && root.attachments.length === 0)
            return
        if (root.activeCmd.length > 0)
            text = root.activeCmd + (text.length > 0 ? ' ' + text : '')
        input.text = ''
        var command = root.activeCmd
        root.activeCmd = ''
        root.send(text)
    }
    // 点击浮层以外区域关闭（Web：document click）
    MouseArea {
        anchors.fill: parent
        visible: root.drawerOpen || root.modelOpen
        enabled: visible
        onClicked: {
            root.dismissRequested()
        }
    }

    // 会话抽屉：.session-drawer{left:14; width:280; bottom: calc(100% + 10px)} —— 锚到卡片顶
    Loader {
        objectName: 'sessionDrawer'
        active: root.drawerOpen
        source: 'SessionDrawer.qml'
        x: 14
        y: card.y - height - 10
        width: Math.min(280, root.width - 28)
        height: Math.min(430, root.viewportHeight * 0.62)
        z: 30
        onLoaded: {
            item.closeRequested.connect(function () { root.dismissRequested() })
            item.openSession.connect(function (sessionId) {
                bridge.openSession(sessionId)
                root.dismissRequested()
            })
            item.newSession.connect(function () {
                bridge.newChat()
                root.dismissRequested()
            })
            item.deleteSession.connect(function (sessionId) {
                bridge.deleteSession(sessionId)
                item.reload()
            })
            item.reload()
        }
    }

    // 模型面板：#model-panel{width:240; max-height:320}，右对齐徽标、底边在徽标顶 +10
    Loader {
        objectName: 'modelPanel'
        active: root.modelOpen
        source: 'ModelPanel.qml'
        width: 240
        height: Math.min(320, root.viewportHeight * 0.62)
        x: Math.max(8, Math.min(root.width - width - 8, root.badgeRight - width))
        y: root.badgeTop - height - 10
        z: 30
        onLoaded: {
            item.closeRequested.connect(function () { root.dismissRequested() })
            item.modelPicked.connect(function (pid, model) {
                bridge.selectModel(pid, model)
                root.dismissRequested()
            })
            item.reload()
        }
    }

}
