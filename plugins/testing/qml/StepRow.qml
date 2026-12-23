import QtQuick
import QtQuick.Controls
import Shadcn

// 一个测试步骤（Web 原型 .step 卡片：36px 竖排序号轨 + 标题/摘要 + 右侧耗时，选中态浅蓝底 + 品牌左条 + 浮出工具栏）
Rectangle {
    id: row
    property bool selected: false
    // 本行在步骤列表中的下标（由 StepList 的 delegate 注入）。
    // 注意不能直接用 index：工具栏在 Repeater 里，那里的 index 是按钮数组下标。
    property int listIndex: -1
    signal pressedStep()

    implicitHeight: 54 + (model.error ? 21 : 0) + (model.hasOutput ? 16 : 0)
    // 选中卡要盖住浮出的工具栏，避免被下一个卡片压住
    z: selected ? 5 : (hoverArea.hovered ? 4 : 0)
    radius: 9
    color: selected ? Tokens.brandSoft : (hoverArea.hovered ? Tokens.cardHover : Tokens.card)
    border.width: 1
    border.color: selected ? Tokens.brandLine
                : (hoverArea.hovered ? Tokens.brandLine : Tokens.border)
    Behavior on color { ColorAnimation { duration: 110 } }
    Behavior on border.color { ColorAnimation { duration: 110 } }

    // 左侧选中条：Web 原型是 inset box-shadow，3px 的条会被卡片 9px 圆角裁切，
    // 所以两端不是方形，而是顺着圆角向内弯曲收窄。这里用 Canvas 沿圆角内缘画同样的带状路径：
    // 条带 x=1..4（避开 1px 边框），上端弧圆心 (9,9) 半径 9，下端对称。
    Canvas {
        id: band
        anchors.fill: parent
        visible: row.selected
        onPaint: {
            var ctx = getContext('2d')
            ctx.reset()
            ctx.fillStyle = Tokens.brand
            var h = height
            ctx.beginPath()
            ctx.moveTo(4, 1.52)
            ctx.arc(9, 9, 9, -2.160, -2.665, true)
            ctx.lineTo(1, h - 4.88)
            ctx.arc(9, h - 9, 9, 2.665, 2.160, true)
            ctx.lineTo(4, 1.52)
            ctx.closePath()
            ctx.fill()
        }
        onHeightChanged: requestPaint()
        onVisibleChanged: if (visible) requestPaint()
        Connections {
            target: Tokens
            function onChanged() { band.requestPaint() }
        }
    }

    // 左侧轨：状态点 + 序号（竖排，宽 36）
    Item {
        id: rail
        width: 36
        anchors.left: parent.left
        anchors.leftMargin: 5
        anchors.top: parent.top
        anchors.topMargin: 12

        Rectangle {
            id: dot
            anchors.horizontalCenter: parent.horizontalCenter
            width: 8
            height: 8
            radius: 4
            color: model.state === '运行中' ? Tokens.brand
                 : model.state === '成功' ? Tokens.ok
                 : model.state === '失败' ? Tokens.err : Tokens.faint
            SequentialAnimation on opacity {
                running: model.state === '运行中'
                loops: Animation.Infinite
                NumberAnimation { from: 1; to: 0.3; duration: 480 }
                NumberAnimation { from: 0.3; to: 1; duration: 480 }
            }
        }
        Text {
            id: indexText
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.top: dot.bottom
            anchors.topMargin: 4
            text: ('0' + (index + 1)).slice(-2)
            color: Tokens.faint
            font.family: 'Consolas'
            font.pixelSize: 10
        }
    }

    // 耗时（右栏，等宽右对齐）
    Text {
        id: elapsedText
        anchors.right: parent.right
        anchors.rightMargin: 11
        anchors.top: parent.top
        anchors.topMargin: 13
        width: 46
        horizontalAlignment: Text.AlignRight
        text: model.elapsed > 0 ? model.elapsed + ' ms' : ''
        color: Tokens.faint
        font.family: 'Consolas'
        font.pixelSize: 10
    }

    // 动作名 + 分类 chip
    Row {
        id: titleRow
        anchors.left: rail.right
        anchors.leftMargin: 8
        anchors.right: elapsedText.left
        anchors.rightMargin: 8
        anchors.top: parent.top
        anchors.topMargin: 11
        spacing: 7

        Text {
            text: model.action
            color: Tokens.text
            font.family: 'Consolas'
            font.pixelSize: 12
            font.bold: true
            elide: Text.ElideRight
        }
        Badge {
            text: model.cat
            variant: Badge.Secondary
            anchors.verticalCenter: parent.verticalCenter
        }
    }

    // 参数摘要
    Text {
        id: summaryText
        anchors.left: titleRow.left
        anchors.top: titleRow.bottom
        anchors.topMargin: 3
        anchors.right: elapsedText.left
        anchors.rightMargin: 8
        // 描述里可能带换行（动作 docstring 的多行说明），压成一行避免卡片高度不一致
        text: (model.summary.length ? model.summary : model.desc).replace(/\n/g, ' ') || ''
        color: Tokens.faint
        font.family: 'Microsoft YaHei UI'
        font.pixelSize: 11
        elide: Text.ElideRight
    }

    // 输出提示
    Row {
        visible: model.hasOutput
        anchors.left: titleRow.left
        anchors.top: summaryText.bottom
        anchors.topMargin: 1
        spacing: 5
        Text {
            text: model.state === '失败' ? '✗' : '✓'
            color: model.state === '失败' ? Tokens.err : Tokens.ok
            font.pixelSize: 9
        }
        Text {
            text: '有返回值，选中查看'
            color: Tokens.sub
            font.family: 'Microsoft YaHei UI'
            font.pixelSize: 9
        }
    }

    // 失败/错误行（卡内，与原型 .step-err 一致）
    Rectangle {
        visible: model.error.length > 0
        anchors.left: titleRow.left
        anchors.right: parent.right
        anchors.rightMargin: 10
        anchors.top: summaryText.bottom
        anchors.topMargin: 4
        height: 17
        radius: 4
        color: Qt.rgba(0.82, 0.20, 0.22, 0.10)
        Text {
            anchors.fill: parent
            anchors.leftMargin: 6
            verticalAlignment: Text.AlignVCenter
            text: model.error
            color: Tokens.err
            font.family: 'Microsoft YaHei UI'
            font.pixelSize: 10
            elide: Text.ElideRight
        }
    }

    // 浮出工具栏：选中（或悬停）时出现在卡片下沿，样式同原型 .step-tools
    Rectangle {
        id: tools
        visible: row.selected || hoverArea.hovered
        anchors.right: parent.right
        anchors.rightMargin: 8
        anchors.bottom: parent.bottom
        anchors.bottomMargin: -11
        height: 22
        width: toolRow.implicitWidth + 6
        radius: 7
        color: Tokens.card
        border.width: 1
        border.color: Tokens.border

        Row {
            id: toolRow
            anchors.centerIn: parent
            spacing: 1

            Repeater {
                model: [
                    { g: '▶', tip: '只运行这一步', act: 'run' },
                    { g: '↑', tip: '上移', act: 'up' },
                    { g: '↓', tip: '下移', act: 'down' },
                    { g: '⧉', tip: '复制', act: 'copy' },
                    { g: '✕', tip: '删除', act: 'del' }
                ]
                Rectangle {
                    width: 24
                    height: 20
                    radius: 5
                    color: toolMouse.containsMouse
                           ? (modelData.act === 'del' ? Tokens.errSoft : Tokens.cardHover)
                           : 'transparent'
                    Text {
                        anchors.centerIn: parent
                        text: modelData.g
                        color: modelData.act === 'del'
                               ? (toolMouse.containsMouse ? Tokens.err : Tokens.sub)
                               : Tokens.sub
                        font.pixelSize: 11
                    }
                    MouseArea {
                        id: toolMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: {
                            var rowIndex = row.listIndex
                            if (rowIndex < 0)
                                return
                            if (modelData.act === 'run') { testBridge.selectStep(rowIndex); testBridge.runStep() }
                            else if (modelData.act === 'up') testBridge.moveStep(rowIndex, rowIndex - 1)
                            else if (modelData.act === 'down') testBridge.moveStep(rowIndex, rowIndex + 1)
                            else if (modelData.act === 'copy') testBridge.duplicateStep(rowIndex)
                            else if (modelData.act === 'del') testBridge.removeStep(rowIndex)
                        }
                    }
                }
            }
        }
    }

    HoverHandler { id: hoverArea; cursorShape: Qt.PointingHandCursor }
    TapHandler { onTapped: row.pressedStep() }
}
