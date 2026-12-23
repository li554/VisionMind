import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn

Rectangle {
    id: bar
    color: Tokens.card

    function pill(text, active, ok) {
        var color = Tokens.chip
        var fg = Tokens.sub
        if (active) { color = ok ? Tokens.ok : Tokens.err; fg = '#ffffff' }
        return { c: color, f: fg }
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 16
        anchors.rightMargin: 14
        spacing: 10

        Rectangle {
            implicitWidth: 28
            implicitHeight: 28
            radius: 8
            color: Tokens.brandSoft
            Text {
                anchors.centerIn: parent
                text: '▶'
                color: Tokens.brand
                font.pixelSize: 13
            }
        }

        Column {
            Layout.alignment: Qt.AlignVCenter
            spacing: 1
            Text {
                text: '自动化测试'
                color: Tokens.text
                font.family: 'Microsoft YaHei UI'
                font.pixelSize: 14
                font.bold: true
            }
            Row {
                spacing: 6
                Text {
                    text: testBridge.suite.active ? '程序单元与集成测试'
                        : (testBridge.sceneName.length ? testBridge.sceneName : '未命名流程')
                    color: Tokens.sub
                    font.family: 'Consolas'
                    font.pixelSize: 11
                }
                Rectangle {
                    width: 6; height: 6; radius: 3
                    color: Tokens.warn
                    visible: !testBridge.suite.active && testBridge.dirty
                    anchors.verticalCenter: parent.verticalCenter
                    ToolTip.visible: hoverHandler.hovered
                    // 悬停半秒才弹，避免鼠标划过时提示先盖住按钮
                    ToolTip.delay: 500
                    ToolTip.timeout: 4000
                    ToolTip.text: '有未保存的改动'
                }
                HoverHandler { id: hoverHandler }
            }
        }

        // 二级页签：流程编辑与内置测试共用同一个自动化测试页面。
        RowLayout {
            Layout.alignment: Qt.AlignVCenter
            spacing: 4
            Button {
                objectName: 'flowTabButton'
                size: Button.Sm
                variant: !testBridge.suite.active ? Button.Secondary : Button.Ghost
                text: '流程编辑'
                onClicked: testBridge.suite.setActive(false)
            }
            Button {
                objectName: 'suiteTabButton'
                size: Button.Sm
                variant: testBridge.suite.active ? Button.Secondary : Button.Ghost
                text: '内置测试'
                onClicked: testBridge.suite.setActive(true)
            }
        }

        Item { Layout.fillWidth: true }

        // 运行状态 pill
        Rectangle {
            visible: testBridge.suite.active
            implicitWidth: suiteStatusText.implicitWidth + 22
            implicitHeight: 24
            radius: 12
            color: testBridge.suite.running ? Tokens.brandSoft
                 : (!testBridge.suite.available ? Tokens.warn + '22' : Tokens.chip)
            Text {
                id: suiteStatusText
                objectName: 'suiteHeaderStatus'
                anchors.centerIn: parent
                text: !testBridge.suite.available ? '不可用'
                    : testBridge.suite.running ? '● 测试运行中' : '内置套件'
                color: !testBridge.suite.available ? Tokens.warn
                     : testBridge.suite.running ? Tokens.brand : Tokens.sub
                font.family: 'Microsoft YaHei UI'
                font.pixelSize: 11
            }
        }

        // 运行状态 pill（流程编辑）
        Rectangle {
            visible: !testBridge.suite.active
            implicitWidth: statusText.implicitWidth + 22
            implicitHeight: 24
            radius: 12
            color: {
                if (testBridge.runState === 'running') return Tokens.brandSoft
                if (testBridge.runState === 'passed') return Tokens.ok + '22'
                if (testBridge.runState === 'failed') return Tokens.err + '22'
                return Tokens.chip
            }
            Text {
                id: statusText
                anchors.centerIn: parent
                font.family: 'Microsoft YaHei UI'
                font.pixelSize: 11
                color: {
                    if (testBridge.runState === 'running') return Tokens.brand
                    if (testBridge.runState === 'passed') return Tokens.ok
                    if (testBridge.runState === 'failed') return Tokens.err
                    return Tokens.sub
                }
                text: {
                    if (testBridge.runState === 'running') return '● 运行中'
                    if (testBridge.runState === 'passed') return '✓ 已通过'
                    if (testBridge.runState === 'failed') return '✗ 有失败'
                    return '● 就绪'
                }
            }
        }

        // 录制
        Button {
            id: recordBtn
            visible: !testBridge.suite.active
            variant: Button.Outline
            size: Button.Sm
            text: '录制'
            iconName: 'circle'
            onClicked: testBridge.toggleRecord()
        }

        // 更多
        Button {
            id: moreBtn
            visible: !testBridge.suite.active
            variant: Button.Ghost
            size: Button.Sm
            text: '更多'
            trailingIconName: 'chevron-down'
            onClicked: moreMenu.popup()

            Menu {
                id: moreMenu
                parent: moreBtn
                width: 172
                Action { text: '新建流程'; onTriggered: testBridge.newScene() }
                Action { text: '打开…'; onTriggered: testBridge.openFile() }
                Action { text: '保存    Ctrl+S'; onTriggered: testBridge.save() }
                Action { text: '另存为…'; onTriggered: testBridge.saveAs() }
                MenuSeparator {}
                Action { text: '配方管理…'; onTriggered: testBridge.openRecipe() }
                Action { text: '导入并回放…'; onTriggered: testBridge.replayFile() }
                MenuSeparator {}
                Action { text: '刷新动作库'; onTriggered: testBridge.refreshActions() }
            }
        }

        // 停止
        Button {
            id: stopBtn
            visible: !testBridge.suite.active
            variant: Button.Outline
            size: Button.Sm
            text: '停止'
            enabled: testBridge.running
            onClicked: testBridge.stop()
        }

        // 运行
        Button {
            id: runBtn
            visible: !testBridge.suite.active
            size: Button.Sm
            text: '运行'
            iconName: 'play'
            loading: testBridge.running
            enabled: !testBridge.running
            onClicked: testBridge.runAll()
        }
    }
}
