// SPDX-License-Identifier: MIT
// 思考行（dsh.css ReasoningRow）：图标 ✳，摘要取思考正文最后一行。
import QtQuick
import QtQuick.Layouts

Column {
    id: root

    property var block: ({})
    property int rowIndex: -1
    property int blockIndex: -1

    property bool open: root.block.open === true
    property string text: root.block.text || ''

    // Web ensureReasoning：标题显示「思考 · 1.2s」，每 500ms 刷新一次
    property double startedAt: Date.now()
    property double frozenMs: 0
    property int tick: 0
    property bool doneNow: root.block.done === true
    onDoneNowChanged: if (doneNow && frozenMs === 0)
                          frozenMs = Date.now() - startedAt
    Timer {
        interval: 500
        repeat: true
        running: !root.doneNow
        onTriggered: root.tick++
    }
    property string headTitle: {
        var _ = root.tick
        var ms = root.doneNow ? root.frozenMs : (Date.now() - root.startedAt)
        return ms < 100 ? '思考' : '思考 · ' + (ms / 1000).toFixed(1) + 's'
    }
    property string summary: {
        var lines = text.split('\n')
        for (var i = lines.length - 1; i >= 0; i--) {
            var line = lines[i].trim()
            if (line.length > 0)
                return line.length > 46 ? line.slice(0, 46) + '…' : line
        }
        return '正在思考'
    }

    width: parent ? parent.width : 0
    spacing: 0

    FoldHead {
        width: root.width
        icon: '✳'
        iconOpen: '⌄'
        title: root.headTitle
        summary: root.summary
        state: root.block.done === true ? 'done' : 'running'
        open: root.open
        onToggled: bridge.toggleBlock(root.rowIndex, root.blockIndex)
    }

    // .fold-body{max-height:280px;overflow:auto}：超长思考限高可滚，别把侧栏无限撑高
    Flickable {
        id: bodyFlick
        width: root.width
        visible: root.open
        height: Math.min(bodyText.implicitHeight, 280)
        contentWidth: width
        contentHeight: bodyText.implicitHeight
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick
        interactive: contentHeight > height

        Text {
            id: bodyText
            width: bodyFlick.width
            leftPadding: Tokens.indent
            rightPadding: 4
            topPadding: 4
            bottomPadding: 6
            text: root.text
            color: Tokens.text3
            font.family: Tokens.fontFamily
            font.pixelSize: 13
            lineHeight: 24
            lineHeightMode: Text.FixedHeight
            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
            textFormat: Text.PlainText
        }

        WheelHandler {
            onWheel: function (event) {
                var maxY = Math.max(0, bodyFlick.contentHeight - bodyFlick.height)
                bodyFlick.contentY = Math.max(0, Math.min(maxY,
                        bodyFlick.contentY - event.angleDelta.y * 0.6))
                event.accepted = true
            }
        }
    }
}
