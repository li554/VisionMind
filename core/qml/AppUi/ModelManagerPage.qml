import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn
import AppTheme 1.0
import LucideIcons 1.0

Rectangle {
    id: page
    color: Tokens.bg

    ThemeSync { syncDark: Tokens.dark }

    function pillColor(kind) {
        if (kind === 'ready') return Tokens.ok
        if (kind === 'remote') return Tokens.brand
        if (kind === 'downloading') return Tokens.brand
        if (kind === 'not_applicable' || kind === 'na') return Tokens.faint
        if (kind === 'optional') return Tokens.sub
        return Tokens.warn
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 20
        spacing: 12

        // ── 顶栏 ──
        RowLayout {
            Layout.fillWidth: true
            spacing: 8

            Text {
                text: '模型管理'
                color: Tokens.text
                font.pixelSize: 20
                font.bold: true
            }
            Text {
                text: bridge.modelCount + ' 个模型'
                      + (bridge.remoteCount > 0 ? '（含 ' + bridge.remoteCount + ' 个远端）' : '')
                color: Tokens.faint
                font.pixelSize: 12
                Layout.alignment: Qt.AlignBottom
                Layout.bottomMargin: 3
            }
            Item { Layout.fillWidth: true }

            Input {
                Layout.preferredWidth: 240
                Layout.preferredHeight: 32
                placeholderText: '搜索模型 / 文件名'
                text: bridge.searchText
                onTextEdited: bridge.setSearch(text)
            }
            Button {
                text: '导出清单'
                variant: Button.Outline
                size: Button.Sm
                iconName: 'download'
                Layout.preferredHeight: 32
                onClicked: bridge.exportCsv()
            }
            Button {
                text: '导入文件夹'
                variant: Button.Outline
                size: Button.Sm
                iconName: 'folder'
                Layout.preferredHeight: 32
                onClicked: bridge.importFolder()
            }
            Button {
                text: '刷新状态'
                size: Button.Sm
                iconName: 'refresh-cw'
                Layout.preferredHeight: 32
                onClicked: bridge.refresh()
            }
        }

        Text {
            Layout.fillWidth: true
            text: '清单中的全部模型都会列出：已就绪可正常使用（内置项不可删）；缺失项为灰色但可直接下载；'
                  + '不适用项会给出原因；复用权重的模型不重复下载。下载失败可指定本地路径，或导入文件夹补齐。'
                  + '远端服务器提供的模型列在页面下方的「云端推理」里，推理在服务端执行，不需要下载权重。'
            color: Tokens.faint
            font.pixelSize: 11
            wrapMode: Text.Wrap
        }



        // ── 下载进度 ──
        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: visible ? 34 : 0
            visible: bridge.busy
            radius: 8
            color: Tokens.card
            border.color: Tokens.border

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 12
                anchors.rightMargin: 8
                spacing: 10

                Text {
                    text: bridge.progressText
                    color: Tokens.sub
                    font.pixelSize: 11
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }
                Progress {
                    Layout.preferredWidth: 220
                    Layout.preferredHeight: 6
                    value: bridge.percent
                }
                Button {
                    text: '暂停'
                    variant: Button.Ghost
                    size: Button.Xs
                    iconName: 'pause'
                    onClicked: bridge.pause()
                }
            }
        }

        // ── 模型卡列表 ──
        ListView {
            id: cardList
            Layout.fillWidth: true
            Layout.fillHeight: true
            Layout.minimumHeight: 120
            clip: true
            spacing: 10
            model: bridge.models
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
            delegate: Rectangle {
                id: card
                width: ListView.view ? ListView.view.width - 4 : cardList.width - 4
                height: cardCol.implicitHeight + 24
                radius: 10
                color: Tokens.card
                border.color: expanded ? Tokens.brandLine : Tokens.border
                border.width: 1

                ColumnLayout {
                    id: cardCol
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: 12
                    spacing: 6

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8

                        Text {
                            text: name
                            color: muted ? Tokens.faint : Tokens.text
                            font.pixelSize: 14
                            font.bold: true
                        }
                        Rectangle {
                            radius: 9
                            implicitWidth: pillLabel.implicitWidth + 14
                            implicitHeight: 18
                            color: Qt.rgba(0, 0, 0, 0)
                            border.color: page.pillColor(pillKind)
                            border.width: 1
                            Text {
                                id: pillLabel
                                anchors.centerIn: parent
                                text: pillText
                                color: page.pillColor(pillKind)
                                font.pixelSize: 10
                            }
                        }
                        Item { Layout.fillWidth: true }
                        Text {
                            text: fileCountText
                            color: Tokens.faint
                            font.pixelSize: 11
                        }
                        Button {
                            visible: canDownloadAll
                            text: '下载全部缺失'
                            size: Button.Xs
                            iconName: 'download'
                            onClicked: bridge.downloadAll(mid)
                        }
                        Button {
                            text: expanded ? '收起' : '文件明细'
                            variant: Button.Ghost
                            size: Button.Xs
                            iconName: expanded ? 'chevron-up' : 'chevron-down'
                            onClicked: bridge.expand(mid)
                        }
                    }

                    Text {
                        Layout.fillWidth: true
                        text: metaText
                        color: Tokens.faint
                        font.pixelSize: 11
                        wrapMode: Text.Wrap
                    }
                    Text {
                        Layout.fillWidth: true
                        text: desc
                        visible: text.length > 0
                        color: muted ? Tokens.faint : Tokens.sub
                        font.pixelSize: 11
                        wrapMode: Text.Wrap
                    }
                    Text {
                        Layout.fillWidth: true
                        text: noteText
                        visible: text.length > 0
                        color: Tokens.warn
                        font.pixelSize: 11
                        wrapMode: Text.Wrap
                    }

                    // 展开的文件明细：files 模型只有一份，只跟随当前展开的卡
                    ListView {
                        Layout.fillWidth: true
                        Layout.preferredHeight: visible ? contentHeight : 0
                        visible: expanded
                        interactive: false
                        spacing: 4
                        model: bridge.files

                        delegate: Rectangle {
                            width: ListView.view ? ListView.view.width : 0
                            height: fileCol.implicitHeight + 14
                            radius: 6
                            color: Tokens.cardHover
                            border.color: Tokens.border

                            ColumnLayout {
                                id: fileCol
                                anchors.left: parent.left
                                anchors.right: parent.right
                                anchors.top: parent.top
                                anchors.margins: 8
                                spacing: 3

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8
                                    Text {
                                        text: filename
                                        color: Tokens.text
                                        font.pixelSize: 12
                                        font.family: 'Consolas'
                                    }
                                    Text {
                                        text: sizeText
                                        color: Tokens.faint
                                        font.pixelSize: 11
                                    }
                                    Rectangle {
                                        radius: 8
                                        implicitWidth: fPill.implicitWidth + 12
                                        implicitHeight: 16
                                        color: Qt.rgba(0, 0, 0, 0)
                                        border.color: page.pillColor(pillKind)
                                        border.width: 1
                                        Text {
                                            id: fPill
                                            anchors.centerIn: parent
                                            text: pillText
                                            color: page.pillColor(pillKind)
                                            font.pixelSize: 10
                                        }
                                    }
                                    Item { Layout.fillWidth: true }
                                    Button {
                                        visible: canDownload
                                        text: '下载'
                                        size: Button.Xs
                                        onClicked: bridge.downloadFile(bridge.expandedId, filename)
                                    }
                                    Button {
                                        visible: canAccept
                                        text: '仍要使用'
                                        variant: Button.Outline
                                        size: Button.Xs
                                        onClicked: bridge.acceptSize(bridge.expandedId, filename)
                                    }
                                    Button {
                                        text: '指定本地路径'
                                        variant: Button.Ghost
                                        size: Button.Xs
                                        onClicked: bridge.pickLocal(bridge.expandedId, filename)
                                    }
                                    Button {
                                        visible: canDelete
                                        text: '删除'
                                        variant: Button.Ghost
                                        size: Button.Xs
                                        onClicked: bridge.deleteFile(bridge.expandedId, filename)
                                    }
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: sourceText + '　' + targetText
                                    color: Tokens.faint
                                    font.pixelSize: 10
                                    wrapMode: Text.Wrap
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: hintText
                                    visible: text.length > 0
                                    color: Tokens.faint
                                    font.pixelSize: 10
                                    wrapMode: Text.Wrap
                                }
                                Text {
                                    Layout.fillWidth: true
                                    text: mismatchText
                                    visible: text.length > 0
                                    color: Tokens.warn
                                    font.pixelSize: 10
                                    wrapMode: Text.Wrap
                                }
                            }
                        }
                    }
                }
            }
        }

        // ── 云端推理 ──
        ColumnLayout {
            id: cloudColumn
            Layout.fillWidth: true
            Layout.preferredHeight: visible ? Math.min(cloudColumn.implicitHeight, 320) : 0
            visible: bridge.cloudCount > 0
            spacing: 8

            RowLayout {
                Layout.fillWidth: true
                spacing: 6

                Text {
                    text: '云端推理'
                    color: Tokens.sub
                    font.pixelSize: 12
                    font.bold: true
                }
                Text {
                    Layout.fillWidth: true
                    text: bridge.remoteCount > 0
                          ? bridge.remoteCount + ' 个远端模型 · 推理在服务端执行，不占本地权重'
                          : '清单里的云端模型，接入后在这里切换'
                    color: Tokens.faint
                    font.pixelSize: 11
                    elide: Text.ElideRight
                }
            }

            ListView {
                id: cloudList
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: 60
                clip: true
                spacing: 8
                model: bridge.cloud
                ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                delegate: Rectangle {
                    width: cloudList.width - 4
                    height: cloudRow.implicitHeight + 22
                    radius: 10
                    color: Tokens.card
                    border.color: Tokens.border
                    border.width: 1

                    ColumnLayout {
                        id: cloudRow
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 12
                        spacing: 5

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8

                            Text {
                                text: name
                                color: Tokens.text
                                font.pixelSize: 14
                                font.bold: true
                            }
                            Rectangle {
                                radius: 9
                                implicitWidth: cloudPill.implicitWidth + 14
                                implicitHeight: 18
                                color: Qt.rgba(0, 0, 0, 0)
                                border.color: page.pillColor(pillKind)
                                border.width: 1

                                Text {
                                    id: cloudPill
                                    anchors.centerIn: parent
                                    text: statusText
                                    color: page.pillColor(pillKind)
                                    font.pixelSize: 10
                                }
                            }
                            Item { Layout.fillWidth: true }
                        }

                        Text {
                            Layout.fillWidth: true
                            visible: text.length > 0
                            text: note
                            color: Tokens.faint
                            font.pixelSize: 11
                            elide: Text.ElideRight
                        }
                    }
                }
            }
        }
    }
}