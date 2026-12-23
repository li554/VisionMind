import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Rectangle {
    id: listCard
    color: 'transparent'

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 8

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Text {
                text: '测试步骤'
                color: Tokens.text
                font.family: 'Microsoft YaHei UI'
                font.pixelSize: 12
                font.bold: true
            }
            Text {
                text: testBridge.stepCount + ' 步'
                color: Tokens.faint
                font.family: 'Microsoft YaHei UI'
                font.pixelSize: 10
            }
            Item { Layout.fillWidth: true }
            Rectangle {
                implicitWidth: 46
                implicitHeight: 20
                radius: 4
                color: clearHover.hovered ? Tokens.chip : 'transparent'
                Text {
                    anchors.centerIn: parent
                    text: '清空'
                    color: Tokens.sub
                    font.family: 'Microsoft YaHei UI'
                    font.pixelSize: 10
                }
                HoverHandler { id: clearHover; cursorShape: Qt.PointingHandCursor }
                TapHandler { onTapped: testBridge.clearSteps() }
            }
        }

        ListView {
            id: stepList
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: testBridge.step_model
            spacing: 7
            // 卡片与标题左缘对齐：左右各留 11px，底部留白让最后一张卡的浮出工具栏有空间
            leftMargin: 11
            rightMargin: 11
            topMargin: 2
            bottomMargin: 14
            boundsBehavior: Flickable.StopAtBounds
            onCountChanged: if (count > 0 && testBridge.selectedIndex < 0) testBridge.selectStep(0)

            delegate: StepRow {
                width: stepList.width - stepList.leftMargin - stepList.rightMargin
                selected: index === testBridge.selectedIndex
                listIndex: index
                onPressedStep: testBridge.selectStep(index)
            }

            // 空态
            Rectangle {
                anchors.centerIn: parent
                visible: stepList.count === 0
                width: Math.min(listCard.width - 60, 420)
                height: emptyCol.implicitHeight + 34
                radius: 8
                color: 'transparent'
                border.width: 1
                border.color: Tokens.border

                Column {
                    id: emptyCol
                    anchors.centerIn: parent
                    width: parent.width - 30
                    spacing: 6
                    Text {
                        width: parent.width
                        horizontalAlignment: Text.AlignHCenter
                        text: '还没有步骤'
                        color: Tokens.text
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 12
                    }
                    Text {
                        width: parent.width
                        horizontalAlignment: Text.AlignHCenter
                        text: '从左侧「动作库」单击或双击动作添加，也可用「录制」记录操作'
                        color: Tokens.faint
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 11
                        wrapMode: Text.Wrap
                    }
                }
            }
        }
    }
}
