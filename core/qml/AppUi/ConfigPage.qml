import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn
import Shadcn as Shadcn
import AppTheme 1.0
import LucideIcons 1.0

// 设置页：左侧分类侧栏（220px）+ 右侧分组卡片表单。
// 结构沿用原经典设置页（已删除的 QWidget 版）：
//   左栏 220px 浅底 + 右侧 1px 分隔，顶部 52px 搜索栏，分组标题 11px 可折叠，
//   分类按钮选中时左侧 2px 蓝条 + 8% 蓝底；
//   右栏页头（20px 标题 + 13px 描述）+ 每个分组一张 12 圆角白卡，
//   卡头 40px 可折叠，行内左标题右控件（控件高 32、宽 400），行间 1px 分隔线。
Rectangle {
    id: page
    color: Tokens.bg

    ThemeSync { syncDark: Tokens.dark }


    // ───────────────── 专用面板：项目设置 ─────────────────
    // 原版把这页做成独立 QWidget 并从导航里弹「经典界面」窗口；这里改成同一套 QML 卡片，
    // 直接渲染在设置页内容区，读写全部走 ConfigBridge.reloadPanels() 提供的数据。
    component PanelCard: Rectangle {
        id: panelCard
        property string title: ''
        property string hint: ''
        property bool showHeader: true
        // 可折叠：头部右侧出现收起/展开按钮，收起后只留标题行（AI 提供商等长卡片用）
        property bool collapsible: false
        property bool collapsed: false
        default property alias bodyItems: contentColumn.data
        implicitHeight: bodyColumn.implicitHeight
        height: implicitHeight
        radius: 12
        color: Tokens.card
        border.width: 1
        border.color: Tokens.border

        Column {
            id: bodyColumn
            width: parent.width

            Item {
                width: bodyColumn.width
                height: panelCard.showHeader ? 40 : 0
                visible: panelCard.showHeader

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 16
                    anchors.rightMargin: 16
                    spacing: 8
                    Text {
                        text: panelCard.title
                        color: Tokens.text
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 15
                        font.bold: true
                        elide: Text.ElideRight
                    }
                    Item { Layout.fillWidth: true }
                    Text {
                        visible: panelCard.hint.length > 0
                        text: panelCard.hint
                        color: Tokens.faint
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 11
                    }
                    Button {
                        visible: panelCard.collapsible
                        text: panelCard.collapsed ? '展开' : '收起'
                        variant: Button.Ghost
                        size: Button.Xs
                        iconName: panelCard.collapsed ? 'chevron-down' : 'chevron-up'
                        onClicked: panelCard.collapsed = !panelCard.collapsed
                    }
                }

                Rectangle {
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.bottom: parent.bottom
                    height: 1
                    color: Tokens.lineSoft
                }
            }

            Column {
                id: contentColumn
                width: bodyColumn.width
                // 隐藏而不是销毁，折叠后再展开保留已填写的值
                visible: !panelCard.collapsed
            }
        }
    }

    // 面板内的一行：左标题 + 右侧控件（与原版 SettingItem 的两栏布局一致）
    component PanelRow: Item {
        id: panelRow
        property string label: ''
        property string note: ''
        default property alias contentItems: rowLayout.data
        width: parent ? parent.width : 0
        // 行高要按左列「标题 + 说明」实际高度撑开，只算标题会把换行的说明裁掉半行；
        // Column 的 implicitHeight 在换行文本上会少算一两行，这里给 8px 余量兜住
        height: Math.max(48, labelColumn.implicitHeight + 32)

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 16
            anchors.rightMargin: 16
            spacing: 16

            Column {
                id: labelColumn
                Layout.preferredWidth: 260
                Layout.maximumWidth: 320
                Layout.alignment: Qt.AlignVCenter
                spacing: 2
                Text {
                    id: labelText
                    width: parent.width
                    text: panelRow.label
                    color: Tokens.text
                    font.family: 'Microsoft YaHei UI'
                    font.pixelSize: 13
                    wrapMode: Text.WordWrap
                }
                Text {
                    width: parent.width
                    visible: panelRow.note.length > 0
                    text: panelRow.note
                    color: Tokens.faint
                    font.family: 'Microsoft YaHei UI'
                    font.pixelSize: 11
                    wrapMode: Text.WordWrap
                }
            }

            RowLayout {
                id: rowLayout
                Layout.fillWidth: true
                spacing: 8
            }
        }

        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            height: 1
            color: Tokens.lineSoft
        }
    }

    component ProjectPanel: Flickable {
        id: projPanel
        clip: true
        contentWidth: width
        contentHeight: projCol.height
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

        Column {
            id: projCol
            width: projPanel.width - 2
            spacing: 16

            // 1. 项目 + 任务类型 + 导出格式
            PanelCard {
                width: projCol.width
                title: '项目基本信息'

                PanelRow {
                    label: '项目'
                    note: '当前项目决定标注、导出与示例集所在目录'
                    Select {
                        id: projectSelect
                        Layout.preferredWidth: 400
                        model: bridge.projectNames
                        placeholder: '选择项目'
                        Binding { target: projectSelect; property: 'currentIndex'; value: bridge.projectIndex }
                        onActivated: bridge.selectProject(textAt(index))
                    }
                }

                PanelRow {
                    label: '任务类型'
                    note: '决定可用的标注工具与模型清单'
                    Select {
                        id: taskSelect
                        Layout.preferredWidth: 400
                        model: bridge.taskTypeNames
                        placeholder: '选择任务类型'
                        Binding { target: taskSelect; property: 'currentIndex'; value: bridge.taskTypeIndex }
                        onActivated: {
                            var list = bridge.taskTypes;
                            if (index >= 0 && index < list.length) bridge.setProjectTask(list[index].id);
                        }
                    }
                }

                PanelRow {
                    label: '导出格式'
                    note: '导出数据集时的默认格式'
                    Select {
                        id: formatSelect
                        Layout.preferredWidth: 400
                        model: bridge.exportFormats
                        placeholder: '选择导出格式'
                        Binding { target: formatSelect; property: 'currentIndex'; value: bridge.formatIndex }
                        onActivated: bridge.setProjectFormat(textAt(index))
                    }
                }
            }

            // 2. ROI 区域
            PanelCard {
                width: projCol.width
                title: 'ROI 区域'
                hint: '留空表示全图'

                PanelRow {
                    label: 'ROI 坐标与尺寸'
                    note: '仅在该矩形内标注与推理，留空表示全图'

                    Input {
                        id: roiX
                        Layout.preferredWidth: 92
                        placeholderText: 'X'
                        text: bridge.roiValues.length > 0 ? bridge.roiValues[0] : ''
                        horizontalAlignment: TextInput.AlignRight
                        font.family: 'Consolas'
                    }
                    Input {
                        id: roiY
                        Layout.preferredWidth: 92
                        placeholderText: 'Y'
                        text: bridge.roiValues.length > 1 ? bridge.roiValues[1] : ''
                        horizontalAlignment: TextInput.AlignRight
                        font.family: 'Consolas'
                    }
                    Input {
                        id: roiW
                        Layout.preferredWidth: 92
                        placeholderText: '宽'
                        text: bridge.roiValues.length > 2 ? bridge.roiValues[2] : ''
                        horizontalAlignment: TextInput.AlignRight
                        font.family: 'Consolas'
                    }
                    Input {
                        id: roiH
                        Layout.preferredWidth: 92
                        placeholderText: '高'
                        text: bridge.roiValues.length > 3 ? bridge.roiValues[3] : ''
                        horizontalAlignment: TextInput.AlignRight
                        font.family: 'Consolas'
                    }
                    Button {
                        variant: Button.Outline
                        size: Button.Sm
                        text: '保存'
                        onClicked: bridge.setProjectRoi(roiX.text, roiY.text, roiW.text, roiH.text)
                    }
                }
            }

            // 3. 缺陷类别
            PanelCard {
                width: projCol.width
                title: '缺陷类别'
                hint: bridge.projectCategories.length + ' 项'

                Column {
                    width: parent.width
                    spacing: 0

                    Repeater {
                        model: bridge.projectCategories

                        Item {
                            width: projCol.width
                            height: 44

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 16
                                anchors.rightMargin: 16
                                spacing: 10
                                Switch {
                                    checked: modelData.checked === true
                                    onToggled: bridge.toggleCategory(modelData.name, checked)
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: modelData.name
                                    color: Tokens.text
                                    font.family: 'Microsoft YaHei UI'
                                    font.pixelSize: 13
                                    elide: Text.ElideRight
                                }
                            }

                            Rectangle {
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.bottom: parent.bottom
                                height: 1
                                color: Tokens.lineSoft
                            }
                        }
                    }

                    Text {
                        width: parent.width
                        leftPadding: 16
                        topPadding: 10
                        bottomPadding: 12
                        visible: bridge.projectCategories.length === 0
                        text: '该项目还没有类别，可先在标注界面新建'
                        color: Tokens.faint
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 12
                    }
                }
            }

            // 4. 提示词库
            PanelCard {
                width: projCol.width
                title: '提示词库'
                hint: bridge.projectPrompts.length + ' 条'

                PanelRow {
                    label: '添加提示词'
                    note: '勾选的提示词会作为文本提示喂给模型'
                    Input {
                        id: promptInput
                        Layout.fillWidth: true
                        placeholderText: '输入提示词后回车添加'
                        onEditingFinished: {
                            bridge.addPrompt(text);
                            text = '';
                        }
                    }
                    Button {
                        variant: Button.Outline
                        size: Button.Sm
                        text: '添加'
                        onClicked: {
                            bridge.addPrompt(promptInput.text);
                            promptInput.text = '';
                        }
                    }
                }

                Column {
                    width: parent.width
                    spacing: 0

                    Repeater {
                        model: bridge.projectPrompts

                        Item {
                            width: projCol.width
                            height: 44

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 16
                                anchors.rightMargin: 16
                                spacing: 10
                                Switch {
                                    checked: modelData.checked === true
                                    onToggled: bridge.togglePrompt(modelData.text, checked)
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: modelData.text
                                    color: Tokens.text
                                    font.family: 'Microsoft YaHei UI'
                                    font.pixelSize: 13
                                    elide: Text.ElideRight
                                }
                                Button {
                                    variant: Button.Link
                                    size: Button.Xs
                                    text: '删除'
                                    onClicked: bridge.removePrompt(modelData.text)
                                }
                            }

                            Rectangle {
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.bottom: parent.bottom
                                height: 1
                                color: Tokens.lineSoft
                            }
                        }
                    }

                    Text {
                        width: parent.width
                        leftPadding: 16
                        topPadding: 10
                        bottomPadding: 12
                        visible: bridge.projectPrompts.length === 0
                        text: '提示词为空'
                        color: Tokens.faint
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 12
                    }
                }
            }

            // 5. 示例集
            PanelCard {
                width: projCol.width
                title: '示例集'
                hint: bridge.projectExamples.length + ' 个'

                Column {
                    width: parent.width
                    spacing: 0

                    Repeater {
                        model: bridge.projectExamples

                        Item {
                            width: projCol.width
                            height: 52

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 16
                                anchors.rightMargin: 16
                                spacing: 10
                                Switch {
                                    checked: modelData.checked === true
                                    onToggled: bridge.toggleExample(modelData.name, checked)
                                }
                                Column {
                                    Layout.fillWidth: true
                                    spacing: 2
                                    Text {
                                        width: parent.width
                                        text: modelData.label || modelData.name
                                        color: Tokens.text
                                        font.family: 'Microsoft YaHei UI'
                                        font.pixelSize: 13
                                        elide: Text.ElideRight
                                    }
                                    Text {
                                        width: parent.width
                                        visible: modelData.label && modelData.name
                                        text: modelData.name
                                        color: Tokens.faint
                                        font.family: 'Consolas'
                                        font.pixelSize: 10
                                        elide: Text.ElideMiddle
                                    }
                                }
                            }

                            Rectangle {
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.bottom: parent.bottom
                                height: 1
                                color: Tokens.lineSoft
                            }
                        }
                    }

                    Text {
                        width: parent.width
                        leftPadding: 16
                        topPadding: 10
                        bottomPadding: 12
                        visible: bridge.projectExamples.length === 0
                        text: '该任务没有可用示例集'
                        color: Tokens.faint
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 12
                    }
                }
            }
        }
    }


    // ───────────────── 专用面板：快捷键 ─────────────────
    component ShortcutsPanel: Flickable {
        id: scPanel
        clip: true
        contentWidth: width
        contentHeight: scCol.height
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

        Column {
            id: scCol
            width: scPanel.width - 2
            spacing: 16

            // 顶部操作卡
            PanelCard {
                width: scCol.width
                title: '快捷键'
                hint: '改键后立刻生效'

                PanelRow {
                    label: '恢复默认键位'
                    note: '把所有快捷键恢复成默认值（自定义改键会丢失）'
                    Item { Layout.fillWidth: true }
                    Button {
                        variant: Button.Outline
                        size: Button.Sm
                        text: '全部重置'
                        onClicked: bridge.resetAllShortcuts()
                    }
                }
            }

            // 每个分类一张卡
            Repeater {
                model: bridge.shortcutGroups

                PanelCard {
                    width: scCol.width
                    title: modelData.category
                    hint: modelData.items.length + ' 项'

                    Column {
                        width: parent.width
                        spacing: 0

                        Repeater {
                            model: modelData.items

                            Item {
                                width: scCol.width
                                height: 48

                                RowLayout {
                                    anchors.fill: parent
                                    anchors.leftMargin: 16
                                    anchors.rightMargin: 16
                                    spacing: 10

                                    Text {
                                        Layout.fillWidth: true
                                        text: modelData.description || modelData.action_id
                                        color: Tokens.text
                                        font.family: 'Microsoft YaHei UI'
                                        font.pixelSize: 13
                                        elide: Text.ElideRight
                                    }
                                    Text {
                                        visible: !!modelData.key
                                        text: modelData.key
                                        color: Tokens.faint
                                        font.family: 'Consolas'
                                        font.pixelSize: 11
                                    }
                                    Input {
                                        id: keyInput
                                        Layout.preferredWidth: 160
                                        text: modelData.key
                                        placeholderText: '未设置'
                                        horizontalAlignment: TextInput.AlignHCenter
                                        font.family: 'Consolas'
                                        onEditingFinished: bridge.setShortcut(modelData.action_id, text)
                                    }
                                    Button {
                                        variant: Button.Outline
                                        size: Button.Sm
                                        text: '保存'
                                        onClicked: bridge.setShortcut(modelData.action_id, keyInput.text)
                                    }
                                    Button {
                                        variant: Button.Ghost
                                        size: Button.Sm
                                        text: '重置'
                                        onClicked: bridge.resetShortcut(modelData.action_id)
                                    }
                                }

                                Rectangle {
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.bottom: parent.bottom
                                    height: 1
                                    color: Tokens.lineSoft
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // ───────────────── 专用面板：AI 提供商 ─────────────────
    // ───────────────── 专用面板：远程服务器 ─────────────────
    // 原版是插件注册的 QWidget 配置卡片（该机制与实现均已删除）；
    // 这里复用同一份数据层 core.backend.remote_servers，界面改成 QML 卡片。
    component RemoteServersPanel: Flickable {
        id: rsPanel
        clip: true
        contentWidth: width
        contentHeight: rsCol.height
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

        Column {
            id: rsCol
            width: rsPanel.width - 2
            spacing: 16

            PanelCard {
                width: rsCol.width
                title: '远程服务器'
                hint: bridge.serverSummary

                Text {
                    width: parent.width - 32
                    x: 16
                    topPadding: 10
                    bottomPadding: 6
                    visible: bridge.remoteServers.length === 0
                    text: '还没有服务器。添加后即可实时使用对方服务端上的模型。'
                    color: Tokens.faint
                    font.family: 'Microsoft YaHei UI'
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                }

                Repeater {
                    model: bridge.remoteServers
                    delegate: Item {
                        required property var modelData
                        width: parent.width
                        height: 54
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 16
                            anchors.rightMargin: 16
                            spacing: 10
                            Text {
                                text: modelData.name
                                color: Tokens.text
                                font.family: 'Microsoft YaHei UI'
                                font.pixelSize: 13
                                font.bold: true
                            }
                            Rectangle {
                                Layout.preferredWidth: serverState.implicitWidth + 14
                                Layout.preferredHeight: 20
                                radius: 10
                                color: modelData.kind === 'on' ? Tokens.okSoft
                                     : modelData.kind === 'off' ? Tokens.errSoft : Tokens.chip
                                Text {
                                    id: serverState
                                    anchors.centerIn: parent
                                    text: modelData.statusText
                                    color: modelData.kind === 'on' ? Tokens.ok
                                         : modelData.kind === 'off' ? Tokens.err : Tokens.faint
                                    font.family: 'Microsoft YaHei UI'
                                    font.pixelSize: 11
                                }
                            }
                            Text {
                                Layout.fillWidth: true
                                text: modelData.url
                                color: Tokens.faint
                                font.family: 'Consolas'
                                font.pixelSize: 11
                                elide: Text.ElideRight
                            }
                            Button {
                                variant: Button.Outline
                                size: Button.Xs
                                text: '刷新'
                                onClicked: bridge.refreshServer(modelData.sid)
                            }
                            Button {
                                variant: Button.Ghost
                                size: Button.Xs
                                text: '移除'
                                onClicked: bridge.removeServer(modelData.sid)
                            }
                        }
                        Rectangle {
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.bottom: parent.bottom
                            height: 1
                            color: Tokens.lineSoft
                        }
                    }
                }

                Item {
                    width: parent.width
                    height: 58
                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 16
                        anchors.rightMargin: 16
                        spacing: 8
                        Button {
                            variant: Button.Default
                            size: Button.Sm
                            text: '添加服务器'
                            onClicked: bridge.addServer()
                        }
                        Button {
                            variant: Button.Outline
                            size: Button.Sm
                            text: '全部刷新'
                            onClicked: bridge.refreshServers()
                        }
                        Item { Layout.fillWidth: true }
                    }
                }
            }

            PanelCard {
                width: rsCol.width
                title: '本机服务端'
                hint: bridge.localServerRunning ? '运行中' : '未启动'

                Column {
                    width: parent.width
                    spacing: 8

                    Text {
                        width: parent.width - 32
                        x: 16
                        topPadding: 10
                        text: '在本机拉起推理服务端（core/server）并自动把地址登记到上面的列表。'
                        color: Tokens.faint
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 12
                        wrapMode: Text.WordWrap
                    }
                    Text {
                        width: parent.width - 32
                        x: 16
                        text: bridge.localServerText
                        color: bridge.localServerRunning ? Tokens.ok : Tokens.sub
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 12
                        wrapMode: Text.WordWrap
                    }
                    Item {
                        width: parent.width
                        height: 34
                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 16
                            anchors.rightMargin: 16
                            spacing: 8
                            Button {
                                variant: Button.Default
                                size: Button.Sm
                                text: '启动本机服务器'
                                // 已在运行时不必再启动：端口探活结果是唯一的真相
                                enabled: !bridge.localServerBusy && !bridge.localServerRunning
                                onClicked: bridge.startLocalServer()
                            }
                            Button {
                                variant: Button.Outline
                                size: Button.Sm
                                text: '停止本机服务器'
                                enabled: bridge.localServerRunning
                                onClicked: bridge.stopLocalServer()
                            }
                            Item { Layout.fillWidth: true }
                        }
                    }
                    Text {
                        width: parent.width - 32
                        x: 16
                        bottomPadding: 14
                        visible: bridge.serverHint.length > 0
                        text: bridge.serverHint
                        color: Tokens.sub
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 12
                        wrapMode: Text.WordWrap
                    }
                }
            }
        }
    }

    component ProvidersPanel: Flickable {
        id: provPanel
        clip: true
        contentWidth: width
        contentHeight: provCol.height
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

        Column {
            id: provCol
            width: provPanel.width - 2
            spacing: 16

            // 已登记的提供商
            Repeater {
                model: bridge.providers

                PanelCard {
                    width: provCol.width
                    collapsible: true
                    title: modelData.name || '未命名提供商'
                    hint: modelData.active ? '当前激活' : ''

                    PanelRow {
                        label: '名称'
                        Input {
                            id: nameEdit
                            Layout.preferredWidth: 400
                            text: modelData.name
                            placeholderText: '例如 DeepSeek'
                        }
                    }

                    PanelRow {
                        label: '接口地址'
                        note: 'OpenAI 兼容的 /v1 端点'
                        Input {
                            id: baseEdit
                            Layout.preferredWidth: 400
                            text: modelData.base_url
                            placeholderText: 'https://api.example.com/v1'
                            font.family: 'Consolas'
                        }
                    }

                    PanelRow {
                        label: 'API Key'
                        note: modelData.has_key ? '已配置，留空表示不修改' : '尚未配置'
                        Input {
                            id: keyEdit
                            Layout.preferredWidth: 400
                            echoMode: TextInput.Password
                            placeholderText: modelData.has_key ? '留空表示保持原值' : '输入密钥'
                            font.family: 'Consolas'
                        }
                    }

                    PanelRow {
                        label: '模型列表'
                        note: '多个模型用逗号分隔'
                        Input {
                            id: modelsEdit
                            Layout.preferredWidth: 400
                            text: modelData.models
                            placeholderText: 'deepseek-chat, deepseek-reasoner'
                            font.family: 'Consolas'
                        }
                    }

                    PanelRow {
                        label: '默认模型'
                        Input {
                            id: defaultEdit
                            Layout.preferredWidth: 400
                            text: modelData.default_model
                            placeholderText: '留空用第一个'
                            font.family: 'Consolas'
                        }
                    }

                    PanelRow {
                        label: '操作'
                        Item { Layout.fillWidth: true }
                        Button {
                            variant: Button.Default
                            size: Button.Sm
                            text: '保存'
                            onClicked: bridge.saveProvider(modelData.pid, nameEdit.text, baseEdit.text,
                                                           keyEdit.text, modelsEdit.text, defaultEdit.text)
                        }
                        Button {
                            variant: Button.Outline
                            size: Button.Sm
                            text: '设为当前'
                            enabled: !modelData.active
                            onClicked: bridge.activateProvider(modelData.pid)
                        }
                        Button {
                            variant: Button.Ghost
                            size: Button.Sm
                            text: '删除'
                            onClicked: bridge.deleteProvider(modelData.pid)
                        }
                    }
                }
            }

            // 新增提供商
            PanelCard {
                width: provCol.width
                collapsible: true
                collapsed: true
                title: '新增提供商'
                hint: '保存后可在「AI 助手」里选择'

                PanelRow {
                    label: '名称'
                    Input {
                        id: newName
                        Layout.preferredWidth: 400
                        placeholderText: '例如 DeepSeek'
                    }
                }

                PanelRow {
                    label: '接口地址'
                    Input {
                        id: newBase
                        Layout.preferredWidth: 400
                        placeholderText: 'https://api.deepseek.com/v1'
                        font.family: 'Consolas'
                    }
                }

                PanelRow {
                    label: 'API Key'
                    Input {
                        id: newKey
                        Layout.preferredWidth: 400
                        echoMode: TextInput.Password
                        placeholderText: '输入密钥（写入 .env 环境变量）'
                        font.family: 'Consolas'
                    }
                }

                PanelRow {
                    label: '模型列表'
                    Input {
                        id: newModels
                        Layout.preferredWidth: 400
                        placeholderText: 'deepseek-chat, deepseek-reasoner'
                        font.family: 'Consolas'
                    }
                }

                PanelRow {
                    label: '默认模型'
                    Input {
                        id: newDefault
                        Layout.preferredWidth: 400
                        placeholderText: '留空用第一个'
                        font.family: 'Consolas'
                    }
                }

                PanelRow {
                    label: '操作'
                    Item { Layout.fillWidth: true }
                    Button {
                        variant: Button.Default
                        size: Button.Sm
                        text: '添加'
                        onClicked: {
                            bridge.saveProvider('', newName.text, newBase.text, newKey.text,
                                                newModels.text, newDefault.text);
                            newName.text = '';
                            newBase.text = '';
                            newKey.text = '';
                            newModels.text = '';
                            newDefault.text = '';
                        }
                    }
                }
            }
        }
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        // ───────────────── 左侧分类侧栏 ─────────────────
        Rectangle {
            Layout.preferredWidth: 220
            Layout.fillHeight: true
            color: Tokens.bg

            ColumnLayout {
                anchors.fill: parent
                spacing: 0

                // 搜索栏（52px，下划线输入，与原版 SearchBar 一致）
                Item {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 52

                    LucideIcon {
                        id: searchIcon
                        anchors.left: parent.left
                        anchors.leftMargin: 16
                        anchors.verticalCenter: parent.verticalCenter
                        name: 'search'
                        size: 14
                        color: Tokens.faint
                    }

                    TextInput {
                        id: searchBox
                        objectName: 'SettingsSearchBox'
                        anchors.left: searchIcon.right
                        anchors.leftMargin: 8
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        height: 24
                        verticalAlignment: TextInput.AlignVCenter
                        color: Tokens.text
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 12
                        selectByMouse: true
                        clip: true
                        text: bridge.searchText
                        onTextChanged: bridge.setSearch(text)
                        Keys.onEscapePressed: searchBox.text = ''

                        Text {
                            anchors.fill: parent
                            visible: searchBox.text.length === 0
                            verticalAlignment: Text.AlignVCenter
                            text: '搜索设置...'
                            color: Tokens.faint
                            font.family: 'Microsoft YaHei UI'
                            font.pixelSize: 12
                        }
                    }

                    Rectangle {
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.bottom: parent.bottom
                        height: 1
                        color: searchBox.activeFocus ? Tokens.brand : Tokens.border
                    }
                }

                Text {
                    // 搜索无结果时的导航占位（导航被过滤成空列表，需要一句原因）
                    visible: bridge.navEmpty
                    Layout.fillWidth: true
                    Layout.topMargin: 10
                    Layout.leftMargin: 18
                    Layout.rightMargin: 18
                    text: '没有匹配的设置'
                    color: Tokens.faint
                    font.family: 'Microsoft YaHei UI'
                    font.pixelSize: 12
                    wrapMode: Text.WordWrap
                }

                ListView {
                    id: navList
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.topMargin: 6
                    model: bridge.nav
                    clip: true
                    spacing: 0
                    boundsBehavior: Flickable.StopAtBounds
                    // 主滚动条用 Shadcn 覆盖层样式：不占布局宽度，静止时隐藏，避免压住分类文字与来源徽标
                    ScrollBar.vertical: Shadcn.ScrollBar { }

                    delegate: Item {
                        id: navRow
                        required property string nid
                        required property string ntitle
                        required property string nkind
                        required property bool ncollapsed
                        // 页面来源：内置（core schema）/ 面板（代码内专用页）/ 插件（config.json）
                        required property string nsrc
                        // 分组行显示该组页数，页行为 0
                        required property int ncount
                        width: navList.width
                        height: navRow.nkind === 'group' ? 30 : 32

                        // 分组标题（11px 大写灰字 + 折叠箭头）
                        Item {
                            anchors.fill: parent
                            visible: navRow.nkind === 'group'

                            LucideIcon {
                                anchors.left: parent.left
                                anchors.leftMargin: 14
                                anchors.verticalCenter: parent.verticalCenter
                                name: navRow.ncollapsed ? 'chevron-right' : 'chevron-down'
                                size: 11
                                color: Tokens.faint
                            }
                            Text {
                                anchors.left: parent.left
                                anchors.leftMargin: 30
                                anchors.right: groupCount.left
                                anchors.rightMargin: 4
                                anchors.verticalCenter: parent.verticalCenter
                                text: navRow.ntitle
                                color: Tokens.faint
                                font.family: 'Microsoft YaHei UI'
                                font.pixelSize: 11
                                font.bold: true
                                elide: Text.ElideRight
                            }
                            Text {
                                id: groupCount
                                visible: navRow.ncount > 0
                                anchors.right: parent.right
                                anchors.rightMargin: 16
                                anchors.verticalCenter: parent.verticalCenter
                                text: navRow.ncount
                                color: Tokens.faint
                                font.family: 'Microsoft YaHei UI'
                                font.pixelSize: 10
                            }
                            Rectangle {
                                anchors.fill: parent
                                color: groupHover.containsMouse ? Tokens.cardHover : 'transparent'
                                z: -1
                            }
                            MouseArea {
                                id: groupHover
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: bridge.toggleGroup(navRow.ntitle)
                            }
                        }

                        // 分类按钮（选中：左 2px 蓝条 + 8% 蓝底 + 蓝字）
                        Item {
                            anchors.fill: parent
                            visible: navRow.nkind !== 'group'

                            Rectangle {
                                anchors.fill: parent
                                color: bridge.currentPage === navRow.nid ? Qt.rgba(0.145, 0.388, 0.922, 0.08)
                                     : (pageHover.containsMouse ? Qt.rgba(0.5, 0.5, 0.5, 0.06) : 'transparent')
                            }
                            Rectangle {
                                anchors.left: parent.left
                                anchors.top: parent.top
                                anchors.bottom: parent.bottom
                                width: 2
                                color: bridge.currentPage === navRow.nid ? Tokens.brand : 'transparent'
                            }
                            Text {
                                anchors.left: parent.left
                                anchors.leftMargin: 18
                                anchors.right: sourceBadge.visible ? sourceBadge.left : parent.right
                                anchors.rightMargin: 6
                                anchors.verticalCenter: parent.verticalCenter
                                text: navRow.ntitle
                                color: bridge.currentPage === navRow.nid ? Tokens.brand : Tokens.text
                                font.family: 'Microsoft YaHei UI'
                                font.pixelSize: 13
                                font.bold: bridge.currentPage === navRow.nid
                                elide: Text.ElideRight
                            }
                            // 来源徽标：一眼看出这页是核心 schema、专用面板，还是插件自带配置
                            Rectangle {
                                id: sourceBadge
                                visible: navRow.nkind !== 'group' && navRow.nsrc.length > 0
                                anchors.right: parent.right
                                anchors.rightMargin: 16
                                anchors.verticalCenter: parent.verticalCenter
                                width: sourceLabel.implicitWidth + 10
                                height: 16
                                radius: 4
                                color: navRow.nsrc.indexOf('插件') === 0
                                     ? Qt.rgba(0.145, 0.388, 0.922, 0.12)
                                     : Qt.rgba(0.5, 0.5, 0.5, 0.10)

                                Text {
                                    id: sourceLabel
                                    anchors.centerIn: parent
                                    text: navRow.nsrc
                                    color: navRow.nsrc.indexOf('插件') === 0 ? Tokens.brand : Tokens.faint
                                    font.family: 'Microsoft YaHei UI'
                                    font.pixelSize: 9
                                }
                            }
                            MouseArea {
                                id: pageHover
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                onClicked: bridge.selectPage(navRow.nid)
                            }
                        }
                    }
                }
            }
        }

        // 侧栏与内容之间的分隔线
        Rectangle {
            Layout.preferredWidth: 1
            Layout.fillHeight: true
            color: Tokens.border
        }

        // ───────────────── 右侧内容区 ─────────────────
        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true

            ColumnLayout {
                anchors.fill: parent
                spacing: 0

                // 页头（原版 margins 32/16/32/8）
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.leftMargin: 32
                    Layout.rightMargin: 32
                    Layout.topMargin: 16
                    Layout.bottomMargin: 8
                    spacing: 4

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Text {
                            text: bridge.pageTitle
                            color: Tokens.text
                            font.family: 'Microsoft YaHei UI'
                            font.pixelSize: 20
                            font.bold: true
                            elide: Text.ElideRight
                        }
                        Item { Layout.fillWidth: true }
                        Text {
                            visible: bridge.statusText.length > 0
                            text: bridge.statusText
                            color: Tokens.ok
                            font.family: 'Microsoft YaHei UI'
                            font.pixelSize: 11
                        }
                    }
                    Text {
                        Layout.fillWidth: true
                        visible: bridge.pageDesc.length > 0
                        text: bridge.pageDesc
                        color: Tokens.sub
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 13
                        wrapMode: Text.WordWrap
                    }
                }

                // MCP 服务页的状态卡
                Rectangle {
                    visible: bridge.isMcpPage
                    Layout.fillWidth: true
                    Layout.leftMargin: 32
                    Layout.rightMargin: 32
                    Layout.bottomMargin: 8
                    implicitHeight: 58
                    radius: 12
                    color: Tokens.card
                    border.width: 1
                    border.color: Tokens.border

                    RowLayout {
                        anchors.fill: parent
                        anchors.margins: 12
                        spacing: 10
                        Text {
                            Layout.fillWidth: true
                            text: bridge.mcpText
                            color: bridge.mcpRunning ? Tokens.ok : Tokens.sub
                            font.family: 'Microsoft YaHei UI'
                            font.pixelSize: 12
                            elide: Text.ElideRight
                        }
                        Button {
                            variant: Button.Default
                            size: Button.Sm
                            text: '启动'
                            enabled: !bridge.mcpRunning
                            onClicked: bridge.startMcp()
                        }
                        Button {
                            variant: Button.Outline
                            size: Button.Sm
                            text: '停止'
                            enabled: bridge.mcpRunning
                            onClicked: bridge.stopMcp()
                        }
                    }
                }

                // 专用面板：项目设置（原版是独立窗口，这里内联渲染）
                ProjectPanel {
                    visible: bridge.isProjectPage
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.leftMargin: 32
                    Layout.rightMargin: 32
                    Layout.bottomMargin: 24
                }

                // 专用面板：快捷键（原版是独立窗口，这里内联渲染）
                ShortcutsPanel {
                    visible: bridge.isShortcutsPage
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.leftMargin: 32
                    Layout.rightMargin: 32
                    Layout.bottomMargin: 24
                }

                // 专用面板：AI 提供商（原版是独立窗口，这里内联渲染）
                ProvidersPanel {
                    visible: bridge.isProvidersPage
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.leftMargin: 32
                    Layout.rightMargin: 32
                    Layout.bottomMargin: 24
                }

                // 专用面板：远程服务器（原版是插件注册的 QWidget 卡片）
                RemoteServersPanel {
                    visible: bridge.isRemoteServersPage
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.leftMargin: 32
                    Layout.rightMargin: 32
                    Layout.bottomMargin: 24
                }

                // 分组卡片列表
                ListView {
                    id: cardList
                    visible: !bridge.isPluginPage && !bridge.isCustomPanel
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.leftMargin: 32
                    Layout.rightMargin: 32
                    Layout.bottomMargin: 24
                    model: bridge.sections
                    clip: true
                    spacing: 16
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                    delegate: Rectangle {
                        id: sectionCard
                        required property string sid
                        required property string stitle
                        required property bool scollapsed
                        required property var sfields
                        width: cardList.view ? cardList.view.width - 2 : cardList.width - 2
                        implicitHeight: bodyColumn.implicitHeight
                        height: implicitHeight
                        radius: 12
                        color: Tokens.card
                        border.width: 1
                        border.color: Tokens.border

                        Column {
                            id: bodyColumn
                            width: parent.width

                            // 卡片头：▼ + 16px/600 标题，40px 高，可点击折叠
                            Item {
                                id: sectionHeader
                                width: bodyColumn.width
                                height: 40

                                RowLayout {
                                    anchors.fill: parent
                                    anchors.leftMargin: 16
                                    anchors.rightMargin: 16
                                    spacing: 8
                                    Text {
                                        text: sectionCard.scollapsed ? '▶' : '▼'
                                        color: Tokens.faint
                                        font.family: 'Microsoft YaHei UI'
                                        font.pixelSize: 10
                                    }
                                    Text {
                                        Layout.fillWidth: true
                                        text: sectionCard.stitle
                                        color: Tokens.text
                                        font.family: 'Microsoft YaHei UI'
                                        font.pixelSize: 16
                                        font.bold: true
                                        elide: Text.ElideRight
                                    }
                                    Text {
                                        visible: sectionCard.sfields.length > 0
                                        text: sectionCard.sfields.length + ' 项'
                                        color: Tokens.faint
                                        font.family: 'Microsoft YaHei UI'
                                        font.pixelSize: 11
                                    }
                                }

                                Rectangle {
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.bottom: parent.bottom
                                    height: 1
                                    visible: !sectionCard.scollapsed
                                    color: Tokens.lineSoft
                                }

                                Rectangle {
                                    anchors.fill: parent
                                    color: headerHover.containsMouse ? Qt.rgba(0.5, 0.5, 0.5, 0.04) : 'transparent'
                                    z: -1
                                }

                                MouseArea {
                                    id: headerHover
                                    anchors.fill: parent
                                    hoverEnabled: true
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: bridge.toggleSection(sectionCard.sid)
                                }
                            }

                            Column {
                                id: rowsColumn
                                width: bodyColumn.width
                                visible: !sectionCard.scollapsed
                                spacing: 0

                                Repeater {
                                    model: sectionCard.sfields

                                    delegate: Item {
                                        id: fieldRow
                                        width: rowsColumn.width
                                        // 行高由内容布局的 implicitHeight 单向决定：
                                        // 布局别再 anchors.fill（高度被外层行高反向约束时
                                        // 会触发 Qt 的 polish 循环警告）。
                                        height: Math.max(56, rowLayout.implicitHeight + 16)

                                        Rectangle {
                                            anchors.fill: parent
                                            color: fieldHover.containsMouse ? Qt.rgba(0.5, 0.5, 0.5, 0.04) : 'transparent'
                                        }

                                        MouseArea {
                                            id: fieldHover
                                            anchors.fill: parent
                                            hoverEnabled: true
                                            acceptedButtons: Qt.NoButton
                                        }

                                        RowLayout {
                                            id: rowLayout
                                            anchors.left: parent.left
                                            anchors.right: parent.right
                                            anchors.top: parent.top
                                            anchors.leftMargin: 16
                                            anchors.rightMargin: 16
                                            anchors.topMargin: 8
                                            spacing: 24

                                            ColumnLayout {
                                                id: titleColumn
                                                Layout.fillWidth: true
                                                Layout.alignment: Qt.AlignVCenter
                                                spacing: 2
                                                RowLayout {
                                                    Layout.fillWidth: true
                                                    spacing: 6
                                                    Text {
                                                        Layout.fillWidth: true
                                                        text: modelData.rtitle
                                                        color: Tokens.text
                                                        font.family: 'Microsoft YaHei UI'
                                                        font.pixelSize: 13
                                                        wrapMode: Text.WordWrap
                                                    }
                                                    // 模型下拉里存着一个已经不存在的模型：
                                                    // 标出来，别让它看起来和正常候选一样。
                                                    Rectangle {
                                                        objectName: 'unavailableBadge'
                                                        visible: modelData.runavailable === true
                                                        Layout.alignment: Qt.AlignVCenter
                                                        width: 44
                                                        height: 18
                                                        radius: 5
                                                        color: Qt.rgba(0.5, 0.5, 0.5, 0.10)
                                                        Text {
                                                            anchors.centerIn: parent
                                                            text: '不可用'
                                                            color: Tokens.faint
                                                            font.family: 'Microsoft YaHei UI'
                                                            font.pixelSize: 11
                                                        }
                                                    }
                                                    Item { Layout.fillWidth: true }
                                                }
                                                Text {
                                                    Layout.fillWidth: true
                                                    visible: (modelData.rdesc || '').length > 0
                                                    text: modelData.rdesc || ''
                                                    color: Tokens.faint
                                                    font.family: 'Microsoft YaHei UI'
                                                    font.pixelSize: 12
                                                    wrapMode: Text.WordWrap
                                                }
                                            }

                                            // 布尔：开关
                                            Item {
                                                Layout.preferredWidth: 400
                                                Layout.preferredHeight: 32
                                                visible: modelData.rkind === 'bool'
                                                Switch {
                                                    anchors.right: parent.right
                                                    anchors.verticalCenter: parent.verticalCenter
                                                    checked: modelData.rvalue === true
                                                    onToggled: bridge.setValue(modelData.rkey, checked)
                                                }
                                            }

                                            // 枚举：下拉
                                            Item {
                                                Layout.preferredWidth: 400
                                                Layout.preferredHeight: 32
                                                visible: modelData.rkind === 'combo'
                                                Select {
                                                    anchors.fill: parent
                                                    model: modelData.roptions || []
                                                    currentIndex: modelData.rindex || 0
                                                    onActivated: bridge.setValue(modelData.rkey, textAt(index))
                                                }
                                            }

                                            // 路径：输入 + 浏览
                                            Item {
                                                Layout.preferredWidth: 400
                                                Layout.preferredHeight: 32
                                                visible: modelData.rkind === 'path'
                                                RowLayout {
                                                    anchors.fill: parent
                                                    spacing: 8
                                                    Input {
                                                        Layout.fillWidth: true
                                                        Layout.preferredHeight: 32
                                                        text: modelData.rvalue === undefined || modelData.rvalue === null
                                                              ? '' : String(modelData.rvalue)
                                                        font.family: 'Consolas'
                                                        font.pixelSize: 12
                                                        placeholderText: '留空自动解析'
                                                        onEditingFinished: bridge.setValue(modelData.rkey, text)
                                                    }
                                                    Button {
                                                        variant: Button.Outline
                                                        size: Button.Sm
                                                        text: modelData.rkey && String(modelData.rkey).endsWith('_path')
                                                              ? '选择文件' : '选择目录'
                                                        onClicked: bridge.pickPath(modelData.rkey)
                                                    }
                                                }
                                            }

                                            // 数值 / 文本
                                            Item {
                                                Layout.preferredWidth: 400
                                                Layout.preferredHeight: 32
                                                visible: modelData.rkind !== 'bool' && modelData.rkind !== 'combo'
                                                         && modelData.rkind !== 'path'
                                                Input {
                                                    anchors.fill: parent
                                                    text: modelData.rvalue === undefined || modelData.rvalue === null
                                                          ? '' : String(modelData.rvalue)
                                                    font.family: modelData.rmono === true ? 'Consolas' : 'Microsoft YaHei UI'
                                                    font.pixelSize: 12
                                                    horizontalAlignment: modelData.rkind === 'int' || modelData.rkind === 'float'
                                                                         ? TextInput.AlignRight : TextInput.AlignLeft
                                                    onEditingFinished: bridge.setValue(modelData.rkey, text)
                                                }
                                            }
                                        }

                                        Rectangle {
                                            anchors.left: parent.left
                                            anchors.right: parent.right
                                            anchors.bottom: parent.bottom
                                            height: 1
                                            color: Tokens.lineSoft
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                // 插件列表（已安装插件页）
                ListView {
                    id: pluginList
                    visible: bridge.isPluginPage
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.leftMargin: 32
                    Layout.rightMargin: 32
                    Layout.bottomMargin: 24
                    model: bridge.plugins
                    clip: true
                    spacing: 10
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                    header: Text {
                        width: pluginList.width
                        visible: bridge.isPluginPage
                        text: '开发示例插件默认关闭并从本列表隐藏，已启用的会标注「开发示例」；自动化测试等内置插件即使关闭也会列出为未启用，可直接在此重新启用。需要查看全部开发示例时，请设置环境变量 VISIONMIND_DEV_PLUGINS=1 后重启。'
                        color: Tokens.faint
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                        bottomPadding: 8
                    }

                    delegate: Rectangle {
                        id: pluginRow
                        required property string pid
                        required property string pname
                        required property string pdesc
                        required property bool penabled
                        required property bool ploaded
                        required property string psource
                        width: pluginList.view ? pluginList.view.width - 2 : pluginList.width - 2
                        height: 62
                        radius: 12
                        color: Tokens.card
                        border.width: 1
                        border.color: Tokens.border

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 16
                            anchors.rightMargin: 16
                            spacing: 12

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                RowLayout {
                                    spacing: 8
                                    Text {
                                        text: pluginRow.pname
                                        color: Tokens.text
                                        font.family: 'Microsoft YaHei UI'
                                        font.pixelSize: 12
                                        font.bold: true
                                    }
                                    Rectangle {
                                        width: srcText.implicitWidth + 10
                                        height: 16
                                        radius: 4
                                        color: Tokens.chip
                                        Text {
                                            id: srcText
                                            anchors.centerIn: parent
                                            text: pluginRow.psource
                                            color: Tokens.faint
                                            font.family: 'Microsoft YaHei UI'
                                            font.pixelSize: 9
                                        }
                                    }
                                    Text {
                                        visible: !pluginRow.ploaded
                                        text: '未加载'
                                        color: Tokens.warn
                                        font.family: 'Microsoft YaHei UI'
                                        font.pixelSize: 10
                                    }
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: pluginRow.pdesc
                                    color: Tokens.faint
                                    font.family: 'Microsoft YaHei UI'
                                    font.pixelSize: 10
                                    elide: Text.ElideRight
                                }
                            }

                            Button {
                                variant: Button.Ghost
                                size: Button.Sm
                                text: '重新加载'
                                onClicked: bridge.reloadPlugin(pluginRow.pid)
                            }
                            Switch {
                                checked: pluginRow.penabled
                                onToggled: bridge.togglePlugin(pluginRow.pid, checked)
                            }
                        }
                    }
                }

                // 空态
                Text {
                    visible: !bridge.isPluginPage && !bridge.isCustomPanel && bridge.isEmpty
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.bottomMargin: 24
                    text: '没有匹配的设置项'
                    color: Tokens.faint
                    font.family: 'Microsoft YaHei UI'
                    font.pixelSize: 12
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
            }
        }
    }

    // ───────────────── 强制停用确认 ─────────────────
    // 关闭插件开关时若它仍被其它已加载插件依赖，不硬卸运行实例；
    // 这里询问是否连同依赖方一起停用（两者都会写 false，重启不再加载）。
    Connections {
        target: bridge

        function onPendingDisableChanged() {
            if (bridge.pendingDisableId !== '')
                forceDisableDialog.open()
        }
    }

    Shadcn.AlertDialog {
        id: forceDisableDialog
        title: '立即停用插件？'
        description: bridge.pendingDisableText
        actionText: '立即停用'
        actionVariant: Button.Destructive
        cancelText: '仅重启后停用'
        onAccepted: bridge.forceDisablePlugin()
        onClosed: {
            if (bridge.pendingDisableId !== '')
                bridge.dismissPendingDisable()
        }
    }
}
