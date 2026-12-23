// SPDX-License-Identifier: MIT
// 助手消息：平铺正文流（.msg-assistant）。块列表按顺序渲染，正文随后。
// 块类型：tool（工具调用行 + IO 卡）、reasoning（思考行）。
import QtQuick
import QtQuick.Layouts

Item {
    id: root

    property var row: ({})
    property int rowIndex: -1
    property bool running: false

    signal retry(string text)

    implicitHeight: col.height

    Column {
        id: col
        width: parent.width
        spacing: 10

        // 正文：markdown 块（段落/标题/列表/代码/表格/引用），块结构由
        // core/agent/markdown_blocks.py 给出，这里只负责排版。
        MdBlocks {
            width: col.width
            blocks: (root.row && root.row.md) ? root.row.md : []
            visible: blocks.length > 0
        }

        Repeater {
            model: (root.row && root.row.blocks) ? root.row.blocks : []

            delegate: Item {
                id: blockHost
                width: col.width

                property var block: modelData
                property int blockIndex: index
                // CSS: .msg-assistant > .fold-row + .fold-row { margin-top: -5px }
                // 用「减高度」实现：块内容仍从 y=0 起排，命中区不重叠，视觉等价。
                property bool followsFold: {
                    if (index <= 0) return false
                    var bs = (root.row && root.row.blocks) ? root.row.blocks : []
                    var fold = function (b) {
                        return !!b && (b.type === 'tool' || b.type === 'reasoning')
                    }
                    return fold(bs[index - 1]) && fold(block)
                }
                height: Math.max(0, (block && block.type === 'tool'
                        ? toolItem.implicitHeight
                        : (block && block.type === 'reasoning'
                           ? reasoningItem.implicitHeight : 0)) - (followsFold ? 5 : 0))

                ToolBlock {
                    id: toolItem
                    width: parent.width
                    visible: blockHost.block && blockHost.block.type === 'tool'
                    block: blockHost.block
                    rowIndex: root.rowIndex
                    blockIndex: blockHost.blockIndex
                }

                ReasoningBlock {
                    id: reasoningItem
                    width: parent.width
                    visible: blockHost.block && blockHost.block.type === 'reasoning'
                    block: blockHost.block
                    rowIndex: root.rowIndex
                    blockIndex: blockHost.blockIndex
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
