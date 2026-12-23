// SPDX-License-Identifier: MIT
// 工具调用行 + IO 卡（dsh.css .fold-row / .io-card）。
// payload 是 SidebarCore 打包的 JSON：{input, output, steps:[{label,status}], duration, status}
import QtQuick
import QtQuick.Layouts

Column {
    id: root

    property var block: ({})
    property int rowIndex: -1
    property int blockIndex: -1

    property var payload: {
        try { return JSON.parse(root.block.payload || '{}') } catch (e) { return {} }
    }
    property var steps: payload.steps || []
    property string status: root.block.status || payload.status || 'running'
    property bool open: root.block.open === true
    property string suffix: {
        if (status === 'success' || status === 'done') return '✓'
        if (status === 'error' || status === 'failed') return '✕'
        if (status === 'running') return '⟳'
        return ''
    }
    property string state: {
        if (status === 'success' || status === 'done') return 'done'
        if (status === 'error' || status === 'failed') return 'error'
        if (status === 'running') return 'running'
        return 'unknown'
    }
    // 未知态（轮次结束时没等到回执）与 Web 一致：suffix 回落成破折号
    property string headSuffix: root.state === 'unknown'
                                  ? (root.payload.duration || '—')
                                  : (root.payload.duration || '')

    width: parent ? parent.width : 0
    spacing: 0

    FoldHead {
        width: root.width
        icon: '⧉'
        title: root.block.name || '工具'
        summary: root.block.summary || ''
        // Web toolAdded：suffix 就是 payload.duration，状态用颜色/扫光表达，不再画 ✓⟳
        suffix: root.headSuffix
        state: root.state
        open: root.open
        onToggled: bridge.toggleBlock(root.rowIndex, root.blockIndex)
    }

    // 步骤子行：在折叠头下、IO 卡之上（DSH .tool-sub）
    // 结构与 CSS 一致：margin 4px 0 4px 24px + padding-left 10px + 左侧 1px 竖线 + gap 3
    Item {
        width: root.width
        implicitHeight: stepBox.implicitHeight + 8
        visible: root.open && root.steps.length > 0

        Rectangle {
            x: Tokens.indent
            y: 4
            width: 1
            height: parent.implicitHeight - 8
            color: Tokens.borderL2
        }

        Column {
            id: stepBox
            x: Tokens.indent
            y: 4
            width: root.width - Tokens.indent
            leftPadding: 10
            spacing: 3

            Repeater {
                model: root.steps

                delegate: Row {
                    spacing: 8
                    Text {
                        width: 14
                        text: modelData.status === 'success' || modelData.status === 'done'
                              ? '✓' : (modelData.status === 'error' ? '✕' : '○')
                        color: modelData.status === 'success' || modelData.status === 'done'
                               ? Tokens.success
                               : (modelData.status === 'error' ? Tokens.error : Tokens.info)
                        font.family: Tokens.fontFamily
                        font.pixelSize: 12
                    }
                    Text {
                        width: stepBox.width - 32
                        text: modelData.label || ''
                        color: Tokens.text3
                        font.family: Tokens.fontFamily
                        font.pixelSize: 12
                        wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                    }
                }
            }
        }
    }

    // IO 卡上方留 6px（CSS .io-card margin: 6px 0 6px 4px 的上下边）
    Item {
        width: root.width
        height: root.open ? 6 : 0
    }

    // IO 卡
    Rectangle {
        width: root.width - 4
        x: 4
        visible: root.open
        implicitHeight: ioColumn.implicitHeight
        radius: Tokens.radiusIo
        color: Tokens.codeBlock
        border.width: 1
        border.color: Tokens.borderL1
        clip: true

        Column {
            id: ioColumn
            width: parent.width

            // IN
            Item {
                width: parent.width
                implicitHeight: inRow.implicitHeight + 24

                RowLayout {
                    id: inRow
                    anchors.fill: parent
                    anchors.leftMargin: 16
                    anchors.rightMargin: 16
                    anchors.topMargin: 12
                    anchors.bottomMargin: 12
                    spacing: 16

                    Text {
                        Layout.preferredWidth: 28
                        text: 'IN'
                        color: Tokens.text4
                        font.family: Tokens.fontMono
                        font.pixelSize: 11
                        font.letterSpacing: 1
                        verticalAlignment: Text.AlignTop
                    }
                    Text {
                        Layout.fillWidth: true
                        text: root.payload.input || ''
                        color: Tokens.text2
                        font.family: Tokens.fontMono
                        font.pixelSize: 12
                        lineHeight: 20 / 12
                        wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                        textFormat: Text.PlainText
                    }
                }
            }

            Rectangle {
                width: parent.width
                height: 1
                color: Tokens.borderL2
            }

            // OUT
            Item {
                width: parent.width
                implicitHeight: Math.min(outRow.implicitHeight + 24, 288)

                RowLayout {
                    id: outRow
                    anchors.fill: parent
                    anchors.leftMargin: 16
                    anchors.rightMargin: 16
                    anchors.topMargin: 12
                    anchors.bottomMargin: 12
                    spacing: 16

                    Text {
                        Layout.preferredWidth: 28
                        text: 'OUT'
                        color: Tokens.text4
                        font.family: Tokens.fontMono
                        font.pixelSize: 11
                        font.letterSpacing: 1
                        verticalAlignment: Text.AlignTop
                    }
                    Text {
                        Layout.fillWidth: true
                        text: root.block.output && root.block.output.length > 0
                              ? root.block.output : (root.payload.output || '')
                        color: root.state === 'error' ? Tokens.error : Tokens.text2
                        font.family: Tokens.fontMono
                        font.pixelSize: 12
                        lineHeight: 20 / 12
                        wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                        textFormat: Text.PlainText
                    }
                }
            }
        }
    }
}
