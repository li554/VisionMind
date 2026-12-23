// SPDX-License-Identifier: MIT
// 用户消息：右对齐气泡（.msg-user，radius-bubble 20，max-width 88%）。
// 宽度用 TextMetrics 量单行宽再夹到 88%，避免 Text 的 implicitWidth 与气泡宽互相
// 绑定形成 binding loop。
import QtQuick
import QtQuick.Layouts

Item {
    id: root

    property var row: ({})

    // Web .msg-user-row = 气泡 + 4px gap + 18px 悬浮操作条(.msg-actions)；
    // QML 暂无操作条，留同高占位以保持与 Web 一致的垂直节奏(68+22=90)
    implicitHeight: col.height + 22

    TextMetrics {
        id: metrics
        font: Qt.font({ family: Tokens.fontFamily, pixelSize: Tokens.fsBody })
        text: textItem.text
    }

    Column {
        id: col
        anchors.right: parent.right
        width: Math.min(root.width * 0.88, Math.max(bubble.width, imgs.width))
        spacing: 4

        Rectangle {
            id: bubble
            anchors.right: parent.right
            width: Math.min(root.width * 0.88, metrics.width + 40)
            height: textItem.implicitHeight + 20
            radius: Tokens.radiusBubble
            color: Tokens.bubble

            Text {
                id: textItem
                // 不能 anchors.fill：气泡高依赖文本高，fill 会形成高度自引用导致塌成一行
                x: 16
                y: 10
                width: bubble.width - 32
                text: root.row ? (root.row.text || '') : ''
                color: Tokens.text1
                font.family: Tokens.fontFamily
                font.pixelSize: Tokens.fsBody
                lineHeight: 24
                lineHeightMode: Text.FixedHeight
                wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                textFormat: Text.PlainText
            }
        }

        // 图片缩略图（.msg-imgs .msg-img：max 180x120，且与气泡间留 6px）
        Item {
            id: imgs
            anchors.right: parent.right
            width: imgsRow.width
            height: imgsRow.height + 6
            visible: !!(root.row && root.row.images && root.row.images.length > 0)

            Row {
                id: imgsRow
                y: 6
                spacing: 6

                Repeater {
                    model: (root.row && root.row.images) ? root.row.images : []

                    delegate: Image {
                        width: 180
                        height: 120
                        fillMode: Image.PreserveAspectFit
                        source: modelData
                        asynchronous: true
                        cache: false
                    }
                }
            }
        }
    }
}
