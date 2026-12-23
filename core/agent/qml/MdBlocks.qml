// SPDX-License-Identifier: MIT
// markdown 块渲染（助手正文）。块结构由 core/agent/markdown_blocks.py 给出：
// p / h / code / list / table / quote / hr。间距与字号对齐 Web 版 dsh.css 的 .md
// 规则：p 下 10、h 上 20 下 8、list 上 8 下 12、pre/table 上下 12、quote 上下 10、
// hr 上下 14；首个块去掉上间距、末个块去掉下间距。
// 文字统一走 StyledText（QML 的 lineHeight 只对 PlainText/StyledText 生效），
// 行内标签已在 Python 侧收敛到 StyledText 认得的 b/i/s/a/span。
import QtQuick
import QtQuick.Layouts

Column {
    id: root

    property var blocks: []
    property int indent: 0
    property color textColor: Tokens.text1

    width: parent ? parent.width : 0
    spacing: 0

    function _lineHeight() {
        return Number(Tokens.lhBody) / Number(Tokens.fsBody)
    }

    Repeater {
        model: root.blocks

        delegate: Item {
            id: blockHost
            width: root.width

            property var block: modelData
            property string kind: modelData ? modelData.type : ''
            property bool isFirst: index === 0
            property bool isLast: index === root.blocks.length - 1

            // dsh.css .md 的块间距：用上下 padding 表达，Column spacing 保持 0
            property int topPad: blockHost.isFirst ? 0
                : blockHost.kind === 'h' ? 20
                : blockHost.kind === 'list' ? 8
                : blockHost.kind === 'code' ? 12
                : blockHost.kind === 'table' ? 12
                : blockHost.kind === 'quote' ? 10
                : blockHost.kind === 'hr' ? 14 : 0

            property int bottomPad: blockHost.isLast ? 0
                : blockHost.kind === 'h' ? 8
                : blockHost.kind === 'p' ? 10
                : blockHost.kind === 'list' ? 12
                : blockHost.kind === 'code' ? 12
                : blockHost.kind === 'table' ? 12
                : blockHost.kind === 'quote' ? 10
                : blockHost.kind === 'hr' ? 14 : 0

            property real contentHeight: blockHost.kind === 'code' ? codeCard.implicitHeight
                : blockHost.kind === 'table' ? tableCol.implicitHeight
                : blockHost.kind === 'list' ? listCol.implicitHeight
                : blockHost.kind === 'quote' ? quoteText.implicitHeight + 4
                : blockHost.kind === 'hr' ? 1
                : textItem.implicitHeight

            height: contentHeight + topPad + bottomPad

            // 段落 / 标题
            Text {
                id: textItem
                y: blockHost.topPad
                width: parent.width
                visible: blockHost.kind === 'p' || blockHost.kind === 'h'
                text: blockHost.block ? (blockHost.block.html || '') : ''
                textFormat: Text.StyledText
                color: root.textColor
                font.family: Tokens.fontFamily
                font.pixelSize: !blockHost.block || blockHost.kind !== 'h' ? Tokens.fsBody
                    : blockHost.block.level <= 1 ? 17
                    : blockHost.block.level === 2 ? 16
                    : blockHost.block.level === 3 ? 14.5 : 14
                font.weight: blockHost.kind === 'h' ? Font.DemiBold : Font.Normal
                // 行高必须是绝对像素：ProportionalHeight 是字体行高的倍数，会把 26px 放大到 36px
                lineHeight: blockHost.kind === 'h' ? 28 : Tokens.lhBody
                lineHeightMode: Text.FixedHeight
                wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                linkColor: Tokens.info
            }

            // 代码块：pre 背景 code-block + 1px border-l1 + radius 10 + padding 14/16
            Rectangle {
                id: codeCard
                y: blockHost.topPad
                width: parent.width
                visible: blockHost.kind === 'code'
                implicitHeight: codeText.implicitHeight + 28
                radius: 10
                color: Tokens.codeBlock
                border.width: 1
                border.color: Tokens.borderL1

                Text {
                    id: codeText
                    anchors.fill: parent
                    anchors.leftMargin: 16
                    anchors.rightMargin: 16
                    anchors.topMargin: 14
                    anchors.bottomMargin: 14
                    text: blockHost.block ? (blockHost.block.text || '') : ''
                    color: Tokens.text2
                    font.family: Tokens.fontMono
                    font.pixelSize: 13
                    lineHeight: 21
                    lineHeightMode: Text.FixedHeight
                    wrapMode: Text.WrapAnywhere
                    textFormat: Text.PlainText
                }
            }

            // 列表：padding-left 24、li 上下各 4
            Column {
                id: listCol
                y: blockHost.topPad
                width: parent.width
                visible: blockHost.kind === 'list'
                spacing: 8

                Repeater {
                    model: blockHost.block ? (blockHost.block.items || []) : []

                    delegate: RowLayout {
                        width: listCol.width
                        spacing: 10

                        Text {
                            text: blockHost.block && blockHost.block.ordered
                                  ? (index + 1) + '.' : '•'
                            color: Tokens.text4
                            font.family: Tokens.fontFamily
                            font.pixelSize: Tokens.fsBody
                            Layout.alignment: Qt.AlignTop
                            Layout.topMargin: 3
                            Layout.minimumWidth: 14
                        }

                        Text {
                            Layout.fillWidth: true
                            text: modelData
                            textFormat: Text.StyledText
                            color: root.textColor
                            font.family: Tokens.fontFamily
                            font.pixelSize: Tokens.fsBody
                            lineHeight: Tokens.lhBody
                            lineHeightMode: Text.FixedHeight
                            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                            linkColor: Tokens.info
                        }
                    }
                }
            }

            // 表格：仅横向分隔线，th 底 border-l3、td 底 border-l2，单元格 8/14
            Column {
                id: tableCol
                y: blockHost.topPad
                width: parent.width
                visible: blockHost.kind === 'table'
                spacing: 0

                readonly property var head: blockHost.block ? (blockHost.block.head || []) : []
                readonly property var body: blockHost.block ? (blockHost.block.rows || []) : []

                RowLayout {
                    id: headRow
                    width: tableCol.width
                    spacing: 28

                    Repeater {
                        model: tableCol.head
                        Text {
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            text: modelData
                            textFormat: Text.StyledText
                            color: Tokens.text1
                            font.family: Tokens.fontFamily
                            font.pixelSize: Tokens.fsBody
                            font.weight: Font.DemiBold
                            lineHeight: Tokens.lhBody
                            lineHeightMode: Text.FixedHeight
                            wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                            topPadding: 8
                            bottomPadding: 8
                        }
                    }
                }

                Rectangle {
                    width: tableCol.width
                    height: 1
                    color: Tokens.borderL3
                }

                Repeater {
                    model: tableCol.body

                    delegate: Column {
                        width: tableCol.width

                        RowLayout {
                            width: tableCol.width
                            spacing: 28

                            Repeater {
                                model: modelData

                                Text {
                                    Layout.fillWidth: true
                                    Layout.preferredWidth: 1
                                    text: modelData
                                    textFormat: Text.StyledText
                                    color: Tokens.text2
                                    font.family: Tokens.fontFamily
                                    font.pixelSize: Tokens.fsBody
                                    lineHeight: Tokens.lhBody
                                    lineHeightMode: Text.FixedHeight
                                    wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                                    topPadding: 8
                                    bottomPadding: 8
                                }
                            }
                        }

                        Rectangle {
                            width: tableCol.width
                            height: 1
                            color: Tokens.borderL2
                        }
                    }
                }
            }

            // 引用：3px border-l3 竖条 + 14px 缩进 + text-3（dsh.css .md blockquote）。
            // 用 Item 绝对定位而不是 RowLayout，fillHeight 的竖条会把行高算错。
            Item {
                id: quoteHost
                y: blockHost.topPad
                width: parent.width
                visible: blockHost.kind === 'quote'

                Rectangle {
                    x: 0
                    y: 2
                    width: 3
                    height: Math.max(12, quoteHost.height - 4)
                    color: Tokens.borderL3
                }

                Text {
                    id: quoteText
                    x: 14
                    y: 2
                    width: quoteHost.width - 14
                    text: blockHost.block ? (blockHost.block.html || '') : ''
                    textFormat: Text.StyledText
                    color: Tokens.text3
                    font.family: Tokens.fontFamily
                    font.pixelSize: Tokens.fsBody
                    lineHeight: Tokens.lhBody
                    lineHeightMode: Text.FixedHeight
                    wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                }
            }

            // 分隔线
            Rectangle {
                y: blockHost.topPad
                width: parent.width
                height: 1
                visible: blockHost.kind === 'hr'
                color: Tokens.borderL2
            }
        }
    }
}
