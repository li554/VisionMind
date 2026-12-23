import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn

Rectangle {
    id: bar
    color: Tokens.card
    border.width: 1
    border.color: Tokens.border

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 14
        anchors.rightMargin: 14
        spacing: 12

        // 日志开关
        Button {
            variant: page.logOpen ? Button.Secondary : Button.Ghost
            size: Button.Xs
            text: '日志'
            iconName: page.logOpen ? 'chevron-down' : 'chevron-right'
            onClicked: page.logOpen = !page.logOpen
        }

        // 进度条（shadcn Progress；运行中走 indeterminate 动画）
        Progress {
            Layout.preferredWidth: 220
            value: {
                var total = testBridge.passCount + testBridge.failCount
                if (total <= 0) return 0
                return testBridge.passCount / total
            }
            from: 0
            to: 1
            indeterminate: testBridge.running
        }

        Text {
            text: {
                if (testBridge.running) return '正在执行…'
                if (testBridge.runState === 'passed') return '全部通过'
                if (testBridge.runState === 'failed') return '存在失败步骤'
                return '就绪 · ' + testBridge.stepCount + ' 个步骤'
            }
            color: Tokens.sub
            font.family: 'Microsoft YaHei UI'
            font.pixelSize: 11
        }

        Item { Layout.fillWidth: true }

        Row {
            spacing: 16
            Text {
                text: '通过 ' + testBridge.passCount
                color: Tokens.ok
                font.family: 'Microsoft YaHei UI'
                font.pixelSize: 11
            }
            Text {
                text: '失败 ' + testBridge.failCount
                color: testBridge.failCount > 0 ? Tokens.err : Tokens.faint
                font.family: 'Microsoft YaHei UI'
                font.pixelSize: 11
            }
            Text {
                text: '耗时 ' + testBridge.elapsedMs + ' ms'
                color: Tokens.sub
                font.family: 'Consolas'
                font.pixelSize: 11
            }
        }
    }
}
