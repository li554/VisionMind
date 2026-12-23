import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn
import AppTheme 1.0
import LucideIcons 1.0

/*!
    图像质检：结果本身就是一张流式列表，所以整页只留「顶栏 + 统计 + 一张结果卡」。

    设计取舍：不再把「扫描项目 / 检查单张」藏在参数区，它们跟项目一起放顶栏；
    筛选（全部/不合格/警告/合格）只过滤已扫描结果，不触发重新扫描。
*/
Rectangle {
    id: page
    color: Tokens.bg

    ThemeSync { syncDark: Tokens.dark }

    property string fontFamily: "Microsoft YaHei UI"

    function verdictColor(v) {
        if (v === "pass") return Tokens.ok;
        if (v === "fail") return Tokens.err;
        return Tokens.warn;
    }
    function verdictSoft(v) {
        if (v === "pass") return Tokens.okSoft;
        if (v === "fail") return Tokens.errSoft;
        return Tokens.warnSoft;
    }

    function syncAll() {
        projSelect.model = bridge.projects;
        var idx = bridge.projects.indexOf(bridge.currentProject);
        projSelect.currentIndex = idx >= 0 ? idx : -1;
        filterSelect.currentIndex = bridge.filterIndex;
    }

    Component.onCompleted: syncAll()

    Connections {
        target: bridge
        function onChanged() { page.syncAll() }
    }

    // ── 顶栏 ─────────────────────────────────────────────
    Item {
        id: head
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: 68

        Rectangle { anchors.fill: parent; color: Tokens.card }
        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            height: 1
            color: Tokens.border
        }

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 22
            anchors.rightMargin: 18
            spacing: 12

            Rectangle {
                width: 34; height: 34; radius: 9
                color: Tokens.brandSoft
                LucideIcon {
                    anchors.centerIn: parent
                    name: "scan-search"
                    size: 18
                    color: Tokens.brand
                }
            }

            ColumnLayout {
                spacing: 1
                Layout.alignment: Qt.AlignVCenter
                Text {
                    text: "图像质检"
                    color: Tokens.text
                    font.family: page.fontFamily
                    font.pixelSize: 15
                    font.bold: true
                }
                Text {
                    text: bridge.summaryText
                    color: Tokens.faint
                    font.family: page.fontFamily
                    font.pixelSize: 11
                }
            }

            Item { Layout.fillWidth: true }

            Select {
                id: projSelect
                Layout.preferredWidth: 220
                model: bridge.projects
                enabled: bridge.projects.length > 0
                onActivated: (index) => bridge.selectProject(index)
            }

            Button {
                variant: Button.Outline
                size: Button.Sm
                iconName: "image"
                text: "检查单张"
                enabled: !bridge.busy
                onClicked: bridge.checkImage()
            }

            Button {
                size: Button.Sm
                iconName: "scan-search"
                text: bridge.busy ? "扫描中…" : "扫描项目"
                enabled: !bridge.busy && bridge.hasProject
                onClicked: bridge.scan()
            }
        }
    }

    // ── 底部状态条 ───────────────────────────────────────
    Item {
        id: foot
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 34

        Rectangle { anchors.fill: parent; color: Tokens.card }
        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            height: 1
            color: Tokens.border
        }

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 22
            anchors.rightMargin: 18
            spacing: 8

            Rectangle {
                width: 6; height: 6; radius: 3
                color: bridge.busy ? Tokens.warn : Tokens.ok
            }
            Text {
                text: bridge.statusText
                color: Tokens.sub
                font.family: page.fontFamily
                font.pixelSize: 11
                elide: Text.ElideRight
                Layout.fillWidth: true
            }
            Text {
                text: "平均分 " + bridge.avgScore
                color: Tokens.faint
                font.family: page.fontFamily
                font.pixelSize: 11
            }
        }
    }

    // ── 主体 ─────────────────────────────────────────────
    ColumnLayout {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: head.bottom
        anchors.bottom: foot.top
        anchors.margins: 18
        spacing: 12

        // 统计
        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            Repeater {
                model: [
                    { label: "已扫描", value: bridge.statScanned, tone: "text" },
                    { label: "合格", value: bridge.statPass, tone: "ok" },
                    { label: "警告", value: bridge.statWarn, tone: "warn" },
                    { label: "不合格", value: bridge.statFail, tone: "err" }
                ]
                delegate: Rectangle {
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.preferredHeight: 74
                    radius: 10
                    color: Tokens.card
                    border.width: 1
                    border.color: Tokens.border

                    ColumnLayout {
                        anchors.centerIn: parent
                        spacing: 2
                        Text {
                            text: modelData.value
                            color: modelData.tone === "ok" ? Tokens.ok
                                 : modelData.tone === "warn" ? Tokens.warn
                                 : modelData.tone === "err" ? Tokens.err : Tokens.text
                            font.family: page.fontFamily
                            font.pixelSize: 22
                            font.bold: true
                            Layout.alignment: Qt.AlignHCenter
                        }
                        Text {
                            text: modelData.label
                            color: Tokens.faint
                            font.family: page.fontFamily
                            font.pixelSize: 11
                            Layout.alignment: Qt.AlignHCenter
                        }
                    }
                }
            }

            Rectangle {
                Layout.preferredHeight: 74
                Layout.preferredWidth: thresholdText.implicitWidth + 28
                radius: 10
                color: "transparent"
                border.width: 1
                border.color: Tokens.border
                Text {
                    id: thresholdText
                    anchors.centerIn: parent
                    text: bridge.thresholdText
                    color: Tokens.sub
                    font.family: page.fontFamily
                    font.pixelSize: 11
                }
            }
        }

        // 结果卡
        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            radius: 10
            color: Tokens.card
            border.width: 1
            border.color: Tokens.border

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 0
                spacing: 0

                Item {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 54

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 16
                        anchors.rightMargin: 12
                        spacing: 10

                        Text {
                            text: "质检结果"
                            color: Tokens.text
                            font.family: page.fontFamily
                            font.pixelSize: 13
                            font.bold: true
                        }
                        Rectangle {
                            Layout.preferredHeight: 20
                            Layout.preferredWidth: countText.implicitWidth + 16
                            radius: 10
                            color: Tokens.chip
                            Text {
                                id: countText
                                anchors.centerIn: parent
                                text: bridge.shownCount + (bridge.itemCount > bridge.shownCount
                                      ? " / " + bridge.itemCount : "")
                                color: Tokens.sub
                                font.family: page.fontFamily
                                font.pixelSize: 11
                            }
                        }

                        Item { Layout.fillWidth: true }

                        Select {
                            id: filterSelect
                            Layout.preferredWidth: 120
                            model: bridge.filterNames
                            onActivated: (index) => bridge.setFilter(index)
                        }
                    }

                    Rectangle {
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.bottom: parent.bottom
                        height: 1
                        color: Tokens.border
                    }
                }

                // 扫描进度
                Item {
                    Layout.fillWidth: true
                    Layout.preferredHeight: bridge.busy ? 22 : 0
                    visible: bridge.busy

                    Rectangle {
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.leftMargin: 16
                        anchors.rightMargin: 16
                        height: 4
                        radius: 2
                        color: Tokens.chip

                        Rectangle {
                            width: parent.width * Math.max(0, Math.min(100, bridge.progress)) / 100
                            height: parent.height
                            radius: 2
                            color: Tokens.brand
                        }
                    }
                }

                ListView {
                    id: list
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    model: bridge.items
                    visible: !bridge.isEmpty
                    boundsBehavior: Flickable.StopAtBounds

                    delegate: Item {
                        required property string name
                        required property string metrics
                        required property string issuesText
                        required property string scoreText
                        required property string verdict
                        required property string verdictText

                        width: list.width
                        height: 58

                        Rectangle {
                            anchors.fill: parent
                            color: hover.containsMouse ? Tokens.cardHover : "transparent"
                        }
                        Rectangle {
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.bottom: parent.bottom
                            height: 1
                            color: Tokens.lineSoft
                        }

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 16
                            anchors.rightMargin: 16
                            spacing: 12

                            Rectangle {
                                width: 8; height: 8; radius: 4
                                color: page.verdictColor(verdict)
                            }

                            ColumnLayout {
                                spacing: 2
                                Layout.fillWidth: true
                                Text {
                                    text: name
                                    color: Tokens.text
                                    font.family: page.fontFamily
                                    font.pixelSize: 13
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                                Text {
                                    text: metrics
                                    color: Tokens.faint
                                    font.family: page.fontFamily
                                    font.pixelSize: 11
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                }
                            }

                            Text {
                                text: issuesText
                                color: issuesText === "无问题" ? Tokens.faint : Tokens.warn
                                font.family: page.fontFamily
                                font.pixelSize: 11
                            }

                            Text {
                                text: scoreText
                                color: page.verdictColor(verdict)
                                font.family: page.fontFamily
                                font.pixelSize: 15
                                font.bold: true
                                horizontalAlignment: Text.AlignRight
                                Layout.preferredWidth: 40
                            }

                            Rectangle {
                                Layout.preferredHeight: 22
                                Layout.preferredWidth: badge.implicitWidth + 16
                                radius: 6
                                color: page.verdictSoft(verdict)
                                Text {
                                    id: badge
                                    anchors.centerIn: parent
                                    text: verdictText
                                    color: page.verdictColor(verdict)
                                    font.family: page.fontFamily
                                    font.pixelSize: 11
                                }
                            }
                        }

                        MouseArea {
                            id: hover
                            anchors.fill: parent
                            hoverEnabled: true
                            acceptedButtons: Qt.NoButton
                        }
                    }
                }

                // 空态
                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    visible: bridge.isEmpty
                    spacing: 8

                    Item { Layout.fillHeight: true }

                    LucideIcon {
                        name: "scan-search"
                        size: 30
                        color: Tokens.faint
                        Layout.alignment: Qt.AlignHCenter
                    }
                    Text {
                        text: bridge.hasProject ? "还没有扫描结果" : "还没有选择项目"
                        color: Tokens.text
                        font.family: page.fontFamily
                        font.pixelSize: 14
                        Layout.alignment: Qt.AlignHCenter
                    }
                    Text {
                        text: bridge.hasProject
                              ? "点右上角「扫描项目」检查全部图片的清晰度、亮度与分辨率"
                              : "先在项目大厅选择项目，或在右上角下拉里选一个"
                        color: Tokens.faint
                        font.family: page.fontFamily
                        font.pixelSize: 11
                        Layout.alignment: Qt.AlignHCenter
                    }
                    Button {
                        Layout.alignment: Qt.AlignHCenter
                        size: Button.Sm
                        iconName: "scan-search"
                        text: "扫描项目"
                        enabled: bridge.hasProject && !bridge.busy
                        onClicked: bridge.scan()
                    }

                    Item { Layout.fillHeight: true }
                }
            }
        }
    }
}
