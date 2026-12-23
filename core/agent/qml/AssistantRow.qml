// SPDX-License-Identifier: MIT
// 助手消息：平铺正文流（.msg-assistant）。正文段与工具/思考块按时间顺序
// 交替渲染，工具调用之后才出现的最终结论必须排在工具块下方。
// 块类型：text（一段正文 markdown）、tool（工具调用行 + IO 卡）、reasoning（思考行）。
import QtQuick
import QtQuick.Layouts

Item {
    id: root

    property var row: ({})
    property int rowIndex: -1
    property bool running: false

    signal retry(string text)

    // 新数据走 timeline；旧行/历史桩数据没有 timeline 时退回「正文 + blocks」。
    property var timeline: {
        if (!root.row) return []
        if (root.row.timeline && root.row.timeline.length > 0)
            return root.row.timeline
        var out = []
        if (root.row.md && root.row.md.length > 0)
            out.push({ type: 'text', text: root.row.text || '', md: root.row.md })
        var bs = root.row.blocks || []
        for (var i = 0; i < bs.length; i++)
            out.push(bs[i])
        return out
    }

    implicitHeight: col.height

    Column {
        id: col
        width: parent.width
        spacing: 10

        Repeater {
            model: root.timeline

            delegate: Item {
                id: blockHost
                width: col.width

                property var block: modelData
                property int blockIndex: index
                property bool isText: !!block && block.type === 'text'
                property bool isTool: !!block && block.type === 'tool'
                property bool isReasoning: !!block && block.type === 'reasoning'
                // CSS: .msg-assistant > .fold-row + .fold-row { margin-top: -5px }
                // 用「减高度」实现：块内容仍从 y=0 起排，命中区不重叠，视觉等价。
                property bool followsFold: {
                    if (index <= 0) return false
                    var bs = root.timeline
                    var fold = function (b) {
                        return !!b && (b.type === 'tool' || b.type === 'reasoning')
                    }
                    return fold(bs[index - 1]) && fold(block)
                }
                height: blockHost.isText
                    ? Math.max(0, textItem.implicitHeight)
                    : Math.max(0, (blockHost.isTool
                            ? toolItem.implicitHeight
                            : (blockHost.isReasoning
                               ? reasoningItem.implicitHeight : 0))
                        - (followsFold ? 5 : 0))

                // 正文段：markdown 块（段落/标题/列表/代码/表格/引用），块结构由
                // core/agent/markdown_blocks.py 给出，这里只负责排版。
                MdBlocks {
                    id: textItem
                    width: parent.width
                    visible: blockHost.isText
                    blocks: blockHost.block && blockHost.block.md
                            ? blockHost.block.md : []
                }

                ToolBlock {
                    id: toolItem
                    width: parent.width
                    visible: blockHost.isTool
                    block: blockHost.block
                    rowIndex: root.rowIndex
                    blockIndex: blockHost.block && blockHost.block._blockIndex !== undefined
                        ? blockHost.block._blockIndex : blockHost.blockIndex
                }

                ReasoningBlock {
                    id: reasoningItem
                    width: parent.width
                    visible: blockHost.isReasoning
                    block: blockHost.block
                    rowIndex: root.rowIndex
                    blockIndex: blockHost.block && blockHost.block._blockIndex !== undefined
                        ? blockHost.block._blockIndex : blockHost.blockIndex
                }
            }
        }

        // 流式光标
        Rectangle {
            width: 7
            height: 16
            radius: 1
            color: Tokens.info
            visible: root.running && root.row && !root.row.done
            SequentialAnimation on opacity {
                running: parent.visible
                loops: Animation.Infinite
                NumberAnimation { from: 1; to: 0.15; duration: 520 }
                NumberAnimation { from: 0.15; to: 1; duration: 520 }
            }
        }

        // 动作行：对齐原 Web 版的 .msg-actions（气泡末尾一个「⧉ 复制」）。
        // 只在本轮结束、且正文非空时出现；颜色全部走 token。
        Row {
            objectName: 'assistantActions'
            spacing: 8
            visible: !root.running && root.row && (root.row.text || '').length > 0
            height: visible ? 22 : 0

            Rectangle {
                width: copyLabel.implicitWidth + 18
                height: 22
                radius: 6
                color: copyArea.containsMouse ? Tokens.hover : 'transparent'

                Text {
                    id: copyLabel
                    anchors.centerIn: parent
                    text: '⧉ 复制'
                    color: Tokens.text4
                    font.family: Tokens.fontFamily
                    font.pixelSize: 12
                }

                MouseArea {
                    id: copyArea
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: bridge.copyText(root.row.text)
                }
            }
        }
    }
}
