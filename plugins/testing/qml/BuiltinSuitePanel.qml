import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn

// 内置测试套件面板：只通过 testBridge.suite 的模型/属性驱动，不在 QML 里启动进程。
// 可在流程编辑与内置测试之间切换，运行状态与日志在当前页通过属性信号刷新。
Rectangle {
    id: suitePanel
    color: 'transparent'

    function statusColor(status) {
        if (status === 'passed') return Tokens.ok
        if (status === 'failed' || status === 'error') return Tokens.err
        if (status === 'timeout' || status === 'cancelled') return Tokens.warn
        if (status === 'running') return Tokens.brand
        if (status === 'queued') return Tokens.sub
        return Tokens.faint
    }

    // 发行包未携带测试资产时的明确说明（不影响流程编辑）
    Rectangle {
        anchors.centerIn: parent
        visible: !testBridge.suite.available
        width: Math.min(parent.width - 64, 520)
        height: unavailableCol.implicitHeight + 48
        radius: 10
        color: Tokens.card
        border.width: 1
        border.color: Tokens.border
        Column {
            id: unavailableCol
            anchors.centerIn: parent
            width: parent.width - 40
            spacing: 10
            Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                text: '内置测试套件不可用'
                color: Tokens.text
                font.family: 'Microsoft YaHei UI'
                font.pixelSize: 14
                font.bold: true
            }
            Text {
                objectName: 'suiteUnavailableReason'
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                text: testBridge.suite.unavailableReason
                color: Tokens.sub
                font.family: 'Microsoft YaHei UI'
                font.pixelSize: 11
                wrapMode: Text.Wrap
            }
            Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                text: '测试只在源码工作区运行；「流程编辑」仍可照常使用。'
                color: Tokens.faint
                font.family: 'Microsoft YaHei UI'
                font.pixelSize: 10
                wrapMode: Text.Wrap
            }
        }
    }

    RowLayout {
        anchors.fill: parent
        anchors.margins: 12
        spacing: 12
        visible: testBridge.suite.available

        // 左栏：执行方式与选择
        Rectangle {
            Layout.preferredWidth: 252
            Layout.fillHeight: true
            radius: 10
            color: Tokens.card
            border.width: 1
            border.color: Tokens.border
            clip: true

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 14
                spacing: 8
                Text {
                    text: '执行方式'
                    color: Tokens.text
                    font.family: 'Microsoft YaHei UI'
                    font.pixelSize: 12
                    font.bold: true
                }
                Text {
                    Layout.fillWidth: true
                    text: '按能力匹配清单，未受支持的项会灰显；每种方式都在独立子进程中运行。'
                    color: Tokens.faint
                    font.family: 'Microsoft YaHei UI'
                    font.pixelSize: 10
                    wrapMode: Text.Wrap
                }
                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    Repeater {
                        model: testBridge.suite.modes
                        delegate: Rectangle {
                            id: modeOption
                            objectName: 'suiteModeOption'
                            property string modeId: modelData.id
                            property string offerTitle: modelData.title
                            property string offerDesc: modelData.desc
                            property bool selected: testBridge.suite.mode === modeOption.modeId
                            Layout.fillWidth: true
                            implicitHeight: modeTitle.implicitHeight + modeDesc.implicitHeight + 20
                            radius: 8
                            color: selected ? Tokens.brandSoft
                                 : (modeHover.hovered ? Tokens.cardHover : 'transparent')
                            border.width: selected ? 1 : 0
                            border.color: Tokens.brandLine
                            opacity: testBridge.suite.running ? 0.62 : 1
                            Text {
                                id: modeTitle
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.leftMargin: 10
                                anchors.rightMargin: 10
                                anchors.topMargin: 8
                                text: modeOption.offerTitle
                                color: modeOption.selected ? Tokens.brand : Tokens.text
                                font.family: 'Microsoft YaHei UI'
                                font.pixelSize: 11
                                font.bold: true
                            }
                            Text {
                                id: modeDesc
                                anchors.left: modeTitle.left
                                anchors.right: modeTitle.right
                                anchors.top: modeTitle.bottom
                                anchors.topMargin: 3
                                text: modeOption.offerDesc
                                color: modeOption.selected ? Tokens.sub : Tokens.faint
                                font.family: 'Microsoft YaHei UI'
                                font.pixelSize: 9
                                wrapMode: Text.Wrap
                            }
                            MouseArea {
                                id: modeHover
                                anchors.fill: parent
                                hoverEnabled: true
                                enabled: !testBridge.suite.running
                                cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                                onClicked: testBridge.suite.setMode(modeOption.modeId)
                            }
                        }
                    }
                }

                Item { Layout.fillHeight: true }

                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: selectionHint.implicitHeight + 16
                    radius: 7
                    color: Tokens.code
                    border.width: 1
                    border.color: Tokens.border
                    Text {
                        id: selectionHint
                        anchors.fill: parent
                        anchors.margins: 8
                        text: '离屏集成不弹窗口；实际回放会打开独立应用窗口并按动作重放配置，不会重放原始鼠标轨迹。'
                        color: Tokens.sub
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 10
                        wrapMode: Text.Wrap
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    Button {
                        objectName: 'suiteSelectAvailableButton'
                        Layout.fillWidth: true
                        variant: Button.Outline
                        size: Button.Xs
                        text: '全选可用'
                        enabled: !testBridge.suite.running
                        onClicked: testBridge.suite.setAllChecked(true)
                    }
                    Button {
                        objectName: 'suiteSelectNoneButton'
                        Layout.fillWidth: true
                        variant: Button.Ghost
                        size: Button.Xs
                        text: '清空'
                        enabled: !testBridge.suite.running
                        onClicked: testBridge.suite.setAllChecked(false)
                    }
                }
            }
        }

        // 中栏：当前方式的测试清单
        Rectangle {
            Layout.fillWidth: true
            Layout.minimumWidth: 360
            Layout.fillHeight: true
            radius: 10
            color: Tokens.card
            border.width: 1
            border.color: Tokens.border
            clip: true

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 12
                spacing: 8

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Text {
                            text: '程序测试'
                            color: Tokens.text
                            font.family: 'Microsoft YaHei UI'
                            font.pixelSize: 12
                            font.bold: true
                        }
                        Text {
                            objectName: 'suiteSummary'
                            Layout.fillWidth: true
                            text: testBridge.suite.summaryText
                            color: testBridge.suite.summaryText.indexOf('存在失败') >= 0 ? Tokens.err
                                 : (testBridge.suite.summaryText.indexOf('全部通过') >= 0 ? Tokens.ok : Tokens.sub)
                            font.family: 'Microsoft YaHei UI'
                            font.pixelSize: 10
                            elide: Text.ElideRight
                        }
                    }
                    Button {
                        objectName: 'suiteRunButton'
                        size: Button.Sm
                        text: '运行选中'
                        iconName: 'play'
                        enabled: !testBridge.suite.running
                        onClicked: testBridge.suite.startSelected()
                    }
                    Button {
                        objectName: 'suiteStopButton'
                        variant: Button.Outline
                        size: Button.Sm
                        text: testBridge.suite.stopping ? '停止中…' : '停止'
                        enabled: testBridge.suite.running && !testBridge.suite.stopping
                        onClicked: testBridge.suite.stop()
                    }
                }

                Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Tokens.border }

                ListView {
                    id: suiteList
                    objectName: 'suiteCaseList'
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    boundsBehavior: Flickable.StopAtBounds
                    spacing: 4
                    model: testBridge.suite.model
                    onCountChanged: if (count > 0 && testBridge.suite.selectedIndex < 0)
                        testBridge.suite.selectCase(0)

                    delegate: Rectangle {
                        id: caseRow
                        objectName: 'suiteCaseRow'
                        property string caseId: model.caseId
                        property string rowTitle: model.title
                        property bool rowChecked: model.checked
                        property bool rowCompatible: model.compatible
                        property string rowStatus: model.status
                        property string rowStatusLabel: model.statusLabel
                        property int rowElapsed: model.elapsed
                        property string rowError: model.error
                        width: suiteList.width
                        implicitHeight: rowBody.implicitHeight + 16
                        radius: 7
                        color: testBridge.suite.selectedIndex === index ? Tokens.brandSoft
                             : (rowHover.hovered && model.compatible ? Tokens.cardHover : 'transparent')
                        border.width: testBridge.suite.selectedIndex === index ? 1 : 0
                        border.color: Tokens.brandLine
                        opacity: model.compatible ? 1 : 0.48

                        MouseArea {
                            id: rowHover
                            anchors.fill: parent
                            hoverEnabled: true
                            onClicked: testBridge.suite.selectCase(index)
                        }

                        RowLayout {
                            id: rowBody
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.leftMargin: 8
                            anchors.rightMargin: 8
                            spacing: 8

                            Rectangle {
                                objectName: 'suiteCaseCheck'
                                property bool checked: model.checked
                                property bool compatible: model.compatible
                                Layout.preferredWidth: 18
                                Layout.preferredHeight: 18
                                radius: 4
                                color: checked ? Tokens.brand : 'transparent'
                                border.width: 1
                                border.color: checked ? Tokens.brand : Tokens.border
                                opacity: compatible ? 1 : 0.55
                                Text {
                                    anchors.centerIn: parent
                                    visible: parent.checked
                                    text: '✓'
                                    color: '#ffffff'
                                    font.pixelSize: 11
                                    font.bold: true
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    enabled: parent.compatible && !testBridge.suite.running
                                    cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                                    onClicked: {
                                        testBridge.suite.selectCase(index)
                                        testBridge.suite.setChecked(index, !model.checked)
                                    }
                                }
                            }

                            Column {
                                Layout.fillWidth: true
                                spacing: 2
                                Text {
                                    width: parent.width
                                    text: model.title
                                    color: model.compatible ? Tokens.text : Tokens.sub
                                    font.family: 'Microsoft YaHei UI'
                                    font.pixelSize: 11
                                    font.bold: true
                                    elide: Text.ElideRight
                                }
                                Text {
                                    width: parent.width
                                    text: model.kindLabel + ' · ' + model.modeLabel
                                        + (model.requires ? ' · 需要 ' + model.requires : '')
                                        + ((!model.compatible && model.reason) ? ' · ' + model.reason : '')
                                    color: Tokens.faint
                                    font.family: 'Microsoft YaHei UI'
                                    font.pixelSize: 9
                                    elide: Text.ElideRight
                                }
                            }

                            Text {
                                visible: model.elapsed > 0
                                text: (model.elapsed / 1000.0).toFixed(1) + 's'
                                color: Tokens.faint
                                font.family: 'Consolas'
                                font.pixelSize: 9
                            }
                            Rectangle {
                                implicitWidth: statusRowLabel.implicitWidth + 14
                                implicitHeight: 20
                                radius: 10
                                color: suitePanel.statusColor(model.status) + (model.status === 'running' ? '22' : '18')
                                Text {
                                    id: statusRowLabel
                                    anchors.centerIn: parent
                                    text: model.statusLabel
                                    color: suitePanel.statusColor(model.status)
                                    font.family: 'Microsoft YaHei UI'
                                    font.pixelSize: 9
                                }
                            }
                        }
                    }
                }
            }
        }

        // 右栏：选中项详情和输出尾部
        Rectangle {
            Layout.preferredWidth: 344
            Layout.fillHeight: true
            radius: 10
            color: Tokens.card
            border.width: 1
            border.color: Tokens.border
            clip: true

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 14
                spacing: 8
                RowLayout {
                    Layout.fillWidth: true
                    Text {
                        text: '测试详情'
                        color: Tokens.text
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 12
                        font.bold: true
                    }
                    Item { Layout.fillWidth: true }
                    Text {
                        objectName: 'suiteSelectedStatus'
                        text: testBridge.suite.selectedStatusLabel
                        color: Tokens.sub
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 10
                    }
                }
                Text {
                    objectName: 'suiteSelectedTitle'
                    Layout.fillWidth: true
                    text: testBridge.suite.selectedTitle
                    color: Tokens.text
                    font.family: 'Microsoft YaHei UI'
                    font.pixelSize: 12
                    font.bold: true
                    wrapMode: Text.Wrap
                }
                Text {
                    Layout.fillWidth: true
                    text: testBridge.suite.selectedDescription
                    color: Tokens.sub
                    font.family: 'Microsoft YaHei UI'
                    font.pixelSize: 10
                    wrapMode: Text.Wrap
                }
                Text {
                    Layout.fillWidth: true
                    text: testBridge.suite.selectedDetail
                    color: Tokens.faint
                    font.family: 'Consolas'
                    font.pixelSize: 9
                    wrapMode: Text.WrapAnywhere
                }
                Text {
                    objectName: 'suiteSelectedMessage'
                    Layout.fillWidth: true
                    visible: text.length > 0
                    text: testBridge.suite.selectedMessage
                    color: Tokens.err
                    font.family: 'Microsoft YaHei UI'
                    font.pixelSize: 10
                    wrapMode: Text.Wrap
                    maximumLineCount: 4
                    elide: Text.ElideRight
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    Text {
                        text: '输出日志'
                        color: Tokens.sub
                        font.family: 'Microsoft YaHei UI'
                        font.pixelSize: 10
                    }
                    Item { Layout.fillWidth: true }
                    Button {
                        objectName: 'suiteRefreshLogButton'
                        variant: Button.Ghost
                        size: Button.Xs
                        text: '刷新'
                        onClicked: testBridge.suite.refreshSelectedLog()
                    }
                }
                Rectangle {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    radius: 7
                    color: Tokens.code
                    border.width: 1
                    border.color: Tokens.border
                    clip: true
                    Flickable {
                        id: logFlick
                        anchors.fill: parent
                        anchors.margins: 8
                        clip: true
                        contentWidth: width
                        contentHeight: logText.paintHeight + 4
                        boundsBehavior: Flickable.StopAtBounds
                        TextEdit {
                            id: logText
                            objectName: 'suiteSelectedLog'
                            width: logFlick.width
                            readOnly: true
                            selectByMouse: true
                            textFormat: TextEdit.PlainText
                            wrapMode: TextEdit.WrapAnywhere
                            color: Tokens.text
                            font.family: 'Consolas'
                            font.pixelSize: 10
                            text: testBridge.suite.selectedLog
                        }
                        ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                    }
                }
                Text {
                    Layout.fillWidth: true
                    text: testBridge.suite.selectedLogPath
                    visible: text.length > 0
                    color: Tokens.faint
                    font.family: 'Consolas'
                    font.pixelSize: 9
                    elide: Text.ElideMiddle
                }
            }
        }
    }
}
