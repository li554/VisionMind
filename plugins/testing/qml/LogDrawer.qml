import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn

Rectangle {
    id: drawer
    color: Tokens.card

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 10
        spacing: 6

        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            Text {
                text: '执行日志'
                color: Tokens.text
                font.family: 'Microsoft YaHei UI'
                font.pixelSize: 11
                font.bold: true
            }
            Text {
                text: testBridge.log_model.row_count() + ' 行'
                color: Tokens.faint
                font.family: 'Microsoft YaHei UI'
                font.pixelSize: 10
            }
            Item { Layout.fillWidth: true }
            Button {
                variant: Button.Ghost
                size: Button.Xs
                text: '清空'
                onClicked: testBridge.log_model.clear()
            }
            Button {
                variant: Button.Ghost
                size: Button.Xs
                text: '收起'
                onClicked: page.logOpen = false
            }
        }

        ListView {
            id: logList
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: testBridge.log_model
            boundsBehavior: Flickable.StopAtBounds
            spacing: 2
            onCountChanged: positionViewAtEnd()

            delegate: Row {
                width: logList.width
                spacing: 10
                Text {
                    text: model.time
                    color: Tokens.faint
                    font.family: 'Consolas'
                    font.pixelSize: 10
                }
                Text {
                    text: model.level.toUpperCase()
                    width: 44
                    color: model.level === 'error' ? Tokens.err
                         : model.level === 'success' ? Tokens.ok
                         : model.level === 'warning' ? Tokens.warn : Tokens.brand
                    font.family: 'Consolas'
                    font.pixelSize: 10
                }
                Text {
                    width: logList.width - 130
                    text: model.text
                    color: Tokens.text
                    font.family: 'Consolas'
                    font.pixelSize: 10
                    wrapMode: Text.Wrap
                }
            }
        }
    }
}
