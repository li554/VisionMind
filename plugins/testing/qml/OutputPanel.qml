import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn

Rectangle {
    id: panel
    implicitHeight: inner.implicitHeight + 20
    radius: 7
    color: Tokens.code
    border.width: 1
    border.color: Tokens.border

    property bool expanded: false

    ColumnLayout {
        id: inner
        anchors.fill: parent
        anchors.margins: 10
        spacing: 6

        RowLayout {
            Layout.fillWidth: true
            spacing: 6

            Text {
                text: testBridge.outputRunning ? '●' : (testBridge.hasOutput ? (testBridge.outputOk ? '✓' : '✗') : '·')
                color: testBridge.outputRunning ? Tokens.brand
                     : (testBridge.hasOutput ? (testBridge.outputOk ? Tokens.ok : Tokens.err) : Tokens.faint)
                font.pixelSize: 10
            }
            Text {
                text: testBridge.outputRunning ? '运行中'
                     : (testBridge.hasOutput ? (testBridge.outputOk ? '成功' : '失败') : '尚未运行')
                color: testBridge.hasOutput || testBridge.outputRunning ? Tokens.text : Tokens.faint
                font.family: 'Microsoft YaHei UI'
                font.pixelSize: 10
                font.bold: true
            }
            Text {
                visible: testBridge.hasOutput && testBridge.outputElapsed >= 0
                text: testBridge.outputElapsed + ' ms · ' + testBridge.outputKind
                color: Tokens.faint
                font.family: 'Consolas'
                font.pixelSize: 9
            }
            Item { Layout.fillWidth: true }
            Button {
                visible: testBridge.hasOutput
                variant: Button.Ghost
                size: Button.Xs
                text: '复制'
                onClicked: testBridge.copyOutput()
            }
        }

        Text {
            Layout.fillWidth: true
            visible: !testBridge.hasOutput && !testBridge.outputRunning
            text: '选一个步骤点「运行此步」，这里会显示它返回的数据'
            color: Tokens.faint
            font.family: 'Microsoft YaHei UI'
            font.pixelSize: 10
            wrapMode: Text.Wrap
        }

        Flickable {
            Layout.fillWidth: true
            visible: testBridge.hasOutput
            height: Math.min(panel.expanded ? 420 : 108, Math.max(40, outputText.implicitHeight + 4))
            clip: true
            contentHeight: outputText.implicitHeight
            boundsBehavior: Flickable.StopAtBounds
            TextEdit {
                id: outputText
                width: parent.width
                readOnly: true
                selectByMouse: true
                color: Tokens.text
                font.family: 'Consolas'
                font.pixelSize: 10
                text: testBridge.outputText
                wrapMode: Text.WrapAnywhere
            }
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
        }

        Button {
            Layout.alignment: Qt.AlignLeft
            visible: testBridge.hasOutput && (testBridge.outputText.length > 420 || testBridge.outputText.split('\n').length > 8)
            variant: Button.Link
            size: Button.Xs
            text: panel.expanded ? '收起' : '展开全部'
            onClicked: panel.expanded = !panel.expanded
        }
    }
}
