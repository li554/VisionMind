import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn
import AppTheme 1.0
import LucideIcons 1.0

/*!
    版本管理：左栏项目概览 + 版本历史，右栏「导出新版本」表单。

    布局沿用原 QWidget 版的分栏：
    左列 = 统计三联 + 版本历史（撑满），右列 = 1 数据划分 / 1.5 导出设置 /
    2 预处理策略 / 3 数据增强策略 + 底部「立即生成新版本」。
    所有数据与动作经 bridge 转发给 VersionQmlPage，业务在 version_actions
    的 VersionController 里，本页不碰服务层。
*/
Rectangle {
    id: page
    color: Tokens.bg

    // shadcn 组件的颜色跟着软件主题走
    ThemeSync { syncDark: Tokens.dark }

    property string fontFamily: "Microsoft YaHei UI"

    // ── 可勾选卡片（预处理 / 增强各项）：整卡可点，勾选态用品牌色描边 ──
    // ── 增强参数的一行（对齐原版 AugmentationCard 里的 SpinBox / ComboBox）──
    // kind=enum 用下拉（resize 的预设尺寸），其余用数字输入；失焦即提交，
    // 取值范围与夹取都在 bridge.setAugParam 里做，QML 不重复判断。
    component AugParamRow: RowLayout {
        id: prow
        property var rowData: null

        Layout.fillWidth: true
        spacing: 8
        Layout.leftMargin: 26

        Text {
            text: prow.rowData ? prow.rowData.label : ""
            color: Tokens.sub
            font.family: page.fontFamily
            font.pixelSize: 11
            Layout.preferredWidth: 72
            elide: Text.ElideRight
        }
        Select {
            visible: prow.rowData && prow.rowData.kind === "enum"
            Layout.fillWidth: true
            Layout.preferredHeight: 26
            model: page.enumOptions(prow.rowData)
            currentIndex: page.enumIndex(prow.rowData)
            onActivated: (index) => {
                if (!prow.rowData)
                    return
                bridge.setAugParam(prow.rowData.aug, prow.rowData.key, prow.rowData.options[index])
            }
        }
        Input {
            visible: prow.rowData && prow.rowData.kind !== "enum"
            Layout.fillWidth: true
            Layout.preferredHeight: 26
            text: prow.rowData ? String(prow.rowData.value) : ""
            onEditingFinished: {
                if (prow.rowData)
                    bridge.setAugParam(prow.rowData.aug, prow.rowData.key, text)
            }
        }
    }

    // ── 可勾选卡片（预处理 / 增强各项）──
    // 参数行放在卡片内部：卡片高度由内容自己决定，网格里同一行两张卡
    // 各占各的高度，不会出现参数行挂在外层被邻卡压住的情况。
    // 点击区域只覆盖首行，点参数输入框不会误切开关。
    component OptCard: Rectangle {
        id: card
        property string augKey: ""
        property string label: ""
        property string note: ""
        property bool checked: false
        property var paramRows: []
        property bool showExamples: false
        signal clicked()

        Layout.fillWidth: true
        Layout.alignment: Qt.AlignTop
        implicitHeight: cardCol.implicitHeight + 16
        radius: 8
        color: checked ? Tokens.brandSoft : Tokens.card
        border.width: 1
        border.color: checked ? Tokens.brandLine : Tokens.border

        ColumnLayout {
            id: cardCol
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.leftMargin: 2
            anchors.rightMargin: 12
            anchors.topMargin: 8
            spacing: 6

            Item {
                Layout.fillWidth: true
                implicitHeight: 30

                MouseArea {
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: card.clicked()
                }

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 10
                    spacing: 10

                    Rectangle {
                        Layout.alignment: Qt.AlignVCenter
                        width: 16; height: 16; radius: 4
                        color: card.checked ? Tokens.brand : "transparent"
                        border.width: 1
                        border.color: card.checked ? Tokens.brand : Tokens.borderStrong
                        LucideIcon {
                            anchors.centerIn: parent
                            name: "check"
                            size: 11
                            color: Tokens.card
                            visible: card.checked
                        }
                    }
                    Text {
                        text: card.label
                        color: card.checked ? Tokens.text : Tokens.sub
                        font.family: page.fontFamily
                        font.pixelSize: 12
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                    }
                    Text {
                        text: card.note
                        color: Tokens.faint
                        font.family: page.fontFamily
                        font.pixelSize: 10
                        elide: Text.ElideRight
                        Layout.maximumWidth: 110
                    }
                }
            }

            Repeater {
                model: card.paramRows
                delegate: AugParamRow { rowData: modelData }
            }

            // 示例库 Copy-Paste：勾选后显示已选数量与选择入口（原版 has_select 卡片同样如此）
            RowLayout {
                visible: card.showExamples
                Layout.fillWidth: true
                Layout.leftMargin: 26
                spacing: 8
                Text {
                    text: bridge.exampleText
                    color: Tokens.faint
                    font.family: page.fontFamily
                    font.pixelSize: 10
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }
                Button {
                    variant: Button.Outline
                    size: Button.Xs
                    text: "选择示例"
                    onClicked: bridge.selectExamples()
                }
            }
        }
    }


    // ── 独立复选框（16px 方框 + 勾）：Shadcn 的 Checkbox 在离屏渲染下
    //    未选中态会画出不属于色板的黄色底，这里与 OptCard 用同一套绘制。──
    component MiniCheck: Item {
        id: mini
        property string text: ""
        property bool checked: false
        signal toggled()

        implicitWidth: miniRow.implicitWidth
        implicitHeight: miniRow.implicitHeight

        RowLayout {
            id: miniRow
            anchors.fill: parent
            spacing: 8

            Rectangle {
                Layout.alignment: Qt.AlignVCenter
                width: 16; height: 16; radius: 4
                color: mini.checked ? Tokens.brand : "transparent"
                border.width: 1
                border.color: mini.checked ? Tokens.brand : Tokens.borderStrong
                LucideIcon {
                    anchors.centerIn: parent
                    name: "check"
                    size: 11
                    color: Tokens.card
                    visible: mini.checked
                }
            }
            Text {
                text: mini.text
                color: Tokens.text
                font.family: page.fontFamily
                font.pixelSize: 11
            }
        }

        MouseArea {
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: mini.toggled()
        }
    }

    // ── 统计项：图标 + 数字 + 标题（对齐原版 stats_card）──
    component StatItem: Rectangle {
        id: stat
        property string icon: ""
        property alias valueText: statValue.text
        property alias labelText: statLabel.text
        property bool highlight: false

        Layout.fillWidth: true
        Layout.preferredHeight: 76
        radius: 10
        color: Tokens.card
        border.width: 1
        border.color: Tokens.border

        ColumnLayout {
            anchors.centerIn: parent
            spacing: 2
            LucideIcon {
                Layout.alignment: Qt.AlignHCenter
                name: stat.icon
                size: 16
                color: stat.highlight ? Tokens.brand : Tokens.faint
            }
            Text {
                id: statValue
                Layout.alignment: Qt.AlignHCenter
                color: stat.highlight ? Tokens.brand : Tokens.text
                font.family: page.fontFamily
                font.pixelSize: 19
                font.bold: true
            }
            Text {
                id: statLabel
                Layout.alignment: Qt.AlignHCenter
                color: Tokens.faint
                font.family: page.fontFamily
                font.pixelSize: 10
            }
        }
    }

    // bridge 的信号在 QML 加载前就发过一次，所以用命令式同步而不是绑定，
    // 避免用户点一下下拉就把绑定打断、之后再也不刷新。
    function syncAll() {
        projSelect.currentIndex = bridge.projectIndex;
        syncForm();
    }
    // 只有 Select 需要命令式同步（交互会打断 currentIndex 绑定）；
    // 勾选框与比例输入都直接绑定 bridge 属性，notify 会推回界面。
    function syncForm() {
        taskSelect.currentIndex = bridge.taskIndex;
        fmtSelect.currentIndex = Math.max(0, bridge.formats.indexOf(bridge.formatName));
    }

    // 增强开关由 Repeater 生成，没有 id 可以逐个同步，这里按 key 读值。
    function augValue(key) {
        if (key === "resize") return bridge.augResize;
        if (key === "auto_orient") return bridge.augAutoOrient;
        if (key === "hsv") return bridge.augHsv;
        if (key === "rotate") return bridge.augRotate;
        if (key === "flip") return bridge.augFlip;
        if (key === "blur") return bridge.augBlur;
        if (key === "copypaste") return bridge.augCopyPaste;
        if (key === "examples") return bridge.augExamples;
        return false;
    }

    // 参数行的候选值（只有 kind=enum 的行有）与当前选中项。
    // 单独写成函数是为了不依赖 Array.isArray 之类的判断：从 Python 传来的
    // QVariantList 在 QML 侧是类数组对象，用 length 判断最稳。
    function enumOptions(row) {
        var opts = row ? row.options : null;
        if (!opts || opts.length === undefined)
            return [];
        var out = [];
        for (var i = 0; i < opts.length; i++)
            out.push(String(opts[i]));
        return out;
    }

    function enumIndex(row) {
        var opts = row ? row.options : null;
        if (!opts || opts.length === undefined)
            return 0;
        for (var i = 0; i < opts.length; i++) {
            if (String(opts[i]) === String(row.value))
                return i;
        }
        return 0;
    }

    Component.onCompleted: syncAll()

    Connections {
        target: bridge
        function onChanged() { page.syncAll() }
        function onFormChanged() { page.syncForm() }
    }

    // ── 顶栏 ─────────────────────────────────────────────
    Item {
        id: head
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: 62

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
                width: 32; height: 32; radius: 9
                color: Tokens.brandSoft
                LucideIcon {
                    anchors.centerIn: parent
                    name: "git-branch"
                    size: 17
                    color: Tokens.brand
                }
            }

            ColumnLayout {
                spacing: 1
                Layout.alignment: Qt.AlignVCenter
                Text {
                    text: "版本管理"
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

            Text {
                text: "切换项目"
                color: Tokens.faint
                font.family: page.fontFamily
                font.pixelSize: 11
            }
            Select {
                id: projSelect
                Layout.preferredWidth: 200
                model: bridge.projects
                enabled: bridge.projects.length > 0
                onActivated: (index) => bridge.selectProject(index)
            }

            Button {
                variant: Button.Outline
                size: Button.Sm
                iconName: "refresh-cw"
                text: "刷新"
                onClicked: bridge.reload()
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
                text: bridge.busy ? "正在导出，请稍候…" : ""
                color: Tokens.faint
                font.family: page.fontFamily
                font.pixelSize: 11
            }
        }
    }

    // ── 主体：左（概览+历史） / 右（导出表单） ───────────
    RowLayout {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: head.bottom
        anchors.bottom: foot.top
        spacing: 0

        // ── 左列 ────────────────────────────────────────
        ColumnLayout {
            Layout.preferredWidth: 520
            Layout.maximumWidth: 520
            Layout.minimumWidth: 380
            Layout.fillHeight: true
            Layout.leftMargin: 18
            Layout.rightMargin: 0
            Layout.topMargin: 16
            Layout.bottomMargin: 16
            spacing: 10

            RowLayout {
                Layout.fillWidth: true
                spacing: 10

                StatItem {
                    icon: "image"
                    valueText: bridge.statImages
                    labelText: "总图片数"
                }
                StatItem {
                    icon: "layers"
                    valueText: bridge.statVersions
                    labelText: "版本总数"
                    highlight: true
                }
                StatItem {
                    icon: "tags"
                    valueText: bridge.statClasses
                    labelText: "类别数量"
                }
            }

            // 版本历史卡
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: 260
                radius: 10
                color: Tokens.card
                border.width: 1
                border.color: Tokens.border
                clip: true

                ColumnLayout {
                    anchors.fill: parent
                    spacing: 0

                    RowLayout {
                        Layout.fillWidth: true
                        Layout.leftMargin: 18
                        Layout.rightMargin: 10
                        Layout.topMargin: 12
                        Layout.bottomMargin: 10
                        spacing: 8

                        Text {
                            text: "版本历史"
                            color: Tokens.text
                            font.family: page.fontFamily
                            font.pixelSize: 13
                            font.bold: true
                        }
                        Rectangle {
                            height: 18
                            width: countText.implicitWidth + 14
                            radius: 9
                            color: Tokens.chip
                            Text {
                                id: countText
                                anchors.centerIn: parent
                                text: bridge.versionCount
                                color: Tokens.sub
                                font.family: page.fontFamily
                                font.pixelSize: 10
                            }
                        }
                        Item { Layout.fillWidth: true }
                        Button {
                            variant: Button.Ghost
                            size: Button.IconXs
                            iconName: "refresh-cw"
                            ToolTip.visible: hovered
                            // 悬停半秒才弹，避免鼠标划过时提示先盖住按钮
                            ToolTip.delay: 500
                            ToolTip.timeout: 4000
                            ToolTip.text: "刷新版本历史"
                            onClicked: bridge.reload()
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 1
                        color: Tokens.border
                    }

                    Item {
                        Layout.fillWidth: true
                        Layout.fillHeight: true

                        Text {
                            anchors.centerIn: parent
                            visible: bridge.isEmpty
                            width: parent.width - 60
                            horizontalAlignment: Text.AlignHCenter
                            wrapMode: Text.WordWrap
                            text: bridge.hasProject
                                  ? "这个项目还没有导出过版本。\n在右侧配置好后点「立即生成新版本」。"
                                  : "还没有选择项目。\n先在顶部下拉里选一个项目。"
                            color: Tokens.faint
                            font.family: page.fontFamily
                            font.pixelSize: 12
                            lineHeight: 1.5
                        }

                        ListView {
                            id: versionList
                            anchors.fill: parent
                            anchors.margins: 8
                            clip: true
                            spacing: 2
                            model: bridge.versions
                            boundsBehavior: Flickable.StopAtBounds

                            delegate: Rectangle {
                                required property string name
                                required property string dateText
                                required property int index

                                width: versionList.width
                                height: 50

                                radius: 8
                                color: rowHover.hovered ? Tokens.cardHover : "transparent"

                                HoverHandler { id: rowHover }

                                RowLayout {
                                    anchors.fill: parent
                                    anchors.leftMargin: 10
                                    anchors.rightMargin: 8
                                    spacing: 10

                                    Rectangle {
                                        width: 28; height: 28; radius: 8
                                        color: Tokens.brandSoft
                                        LucideIcon {
                                            anchors.centerIn: parent
                                            name: "archive"
                                            size: 15
                                            color: Tokens.brand
                                        }
                                    }

                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: 0
                                        Text {
                                            text: name
                                            color: Tokens.text
                                            font.family: "Cascadia Mono, Consolas, monospace"
                                            font.pixelSize: 12
                                            elide: Text.ElideRight
                                            Layout.fillWidth: true
                                        }
                                        Text {
                                            text: dateText
                                            color: Tokens.faint
                                            font.family: page.fontFamily
                                            font.pixelSize: 11
                                        }
                                    }

                                    Button {
                                        variant: Button.Ghost
                                        size: Button.IconXs
                                        iconName: "folder-open"
                                        ToolTip.visible: hovered
                                        // 悬停半秒才弹，避免鼠标划过时提示先盖住按钮
                                        ToolTip.delay: 500
                                        ToolTip.timeout: 4000
                                        ToolTip.text: "打开版本目录"
                                        onClicked: bridge.openVersion(name)
                                    }
                                    Button {
                                        variant: Button.Ghost
                                        size: Button.IconXs
                                        iconName: "trash-2"
                                        ToolTip.visible: hovered
                                        // 悬停半秒才弹，避免鼠标划过时提示先盖住按钮
                                        ToolTip.delay: 500
                                        ToolTip.timeout: 4000
                                        ToolTip.text: "删除版本"
                                        onClicked: bridge.deleteVersion(name)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }

        // ── 右列：导出新版本（滚动） ────────────────────
        Flickable {
            Layout.fillWidth: true
            Layout.minimumWidth: 460
            Layout.preferredWidth: 760
            Layout.fillHeight: true
            Layout.leftMargin: 14
            Layout.topMargin: 16
            // 24 而不是 18：内容右侧要留出滚动/圆角余量，否则卡片右缘会被裁出白边
            Layout.rightMargin: 24
            Layout.bottomMargin: 16
            clip: true
            contentWidth: width
            contentHeight: formCol.implicitHeight + 8
            flickableDirection: Flickable.VerticalFlick
            boundsBehavior: Flickable.StopAtBounds

            ColumnLayout {
                id: formCol
                // 留 12px 给控件圆角，否则卡片/输入框右缘会被 Flickable 的 clip 切出白边
                width: parent.width - 12
                spacing: 12

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 1
                    Text {
                        text: "导出新版本"
                        color: Tokens.text
                        font.family: page.fontFamily
                        font.pixelSize: 14
                        font.bold: true
                    }
                    Text {
                        text: "按当前项目的标注生成可直接训练的数据集"
                        color: Tokens.faint
                        font.family: page.fontFamily
                        font.pixelSize: 11
                    }
                }

                // 1. 数据划分
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: splitCol.implicitHeight + 28
                    radius: 10
                    color: Tokens.card
                    border.width: 1
                    border.color: Tokens.border

                    ColumnLayout {
                        id: splitCol
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 14
                        spacing: 10

                        Text {
                            text: "1. 数据划分"
                            color: Tokens.text
                            font.family: page.fontFamily
                            font.pixelSize: 12
                            font.bold: true
                        }

                        OptCard {
                            label: "优先使用手动标注界面的划分结果"
                            note: "关闭后按下面比例随机划分"
                            checked: bridge.manualSplit
                            onClicked: bridge.setManualSplit(!bridge.manualSplit)
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 10
                            Layout.leftMargin: 2

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                Text {
                                    text: "Train"
                                    color: Tokens.sub
                                    font.family: page.fontFamily
                                    font.pixelSize: 11
                                    Layout.preferredWidth: 34
                                }
                                Input {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 30
                                    enabled: bridge.manualSplit
                                    text: bridge.ratioTrain
                                    onEditingFinished: bridge.setRatio("train", text)
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                Text {
                                    text: "Val"
                                    color: Tokens.sub
                                    font.family: page.fontFamily
                                    font.pixelSize: 11
                                    Layout.preferredWidth: 26
                                }
                                Input {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 30
                                    enabled: bridge.manualSplit
                                    text: bridge.ratioVal
                                    onEditingFinished: bridge.setRatio("val", text)
                                }
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 6
                                Text {
                                    text: "Test"
                                    color: Tokens.sub
                                    font.family: page.fontFamily
                                    font.pixelSize: 11
                                    Layout.preferredWidth: 30
                                }
                                Input {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 30
                                    enabled: bridge.manualSplit
                                    text: bridge.ratioTest
                                    onEditingFinished: bridge.setRatio("test", text)
                                }
                            }
                            Text {
                                text: bridge.ratioHint
                                color: bridge.ratioHint === "合计 1.00" ? Tokens.ok : Tokens.warn
                                font.family: page.fontFamily
                                font.pixelSize: 11
                            }
                        }
                    }
                }

                // 1.5 导出设置
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: exportCol.implicitHeight + 28
                    radius: 10
                    color: Tokens.card
                    border.width: 1
                    border.color: Tokens.border

                    ColumnLayout {
                        id: exportCol
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 14
                        spacing: 10

                        Text {
                            text: "1.5 导出设置"
                            color: Tokens.text
                            font.family: page.fontFamily
                            font.pixelSize: 12
                            font.bold: true
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 12

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 4
                                Text {
                                    text: "导出格式"
                                    color: Tokens.sub
                                    font.family: page.fontFamily
                                    font.pixelSize: 11
                                }
                                Select {
                                    id: fmtSelect
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 32
                                    model: bridge.formats
                                    onActivated: (index) => bridge.setFormat(textAt(index))
                                }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 4
                                Text {
                                    text: "导出任务类型"
                                    color: Tokens.sub
                                    font.family: page.fontFamily
                                    font.pixelSize: 11
                                }
                                Select {
                                    id: taskSelect
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 32
                                    model: bridge.taskNames
                                    onActivated: (index) => bridge.setTask(index)
                                }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            MiniCheck {
                                id: unannotatedSwitch
                                text: "导出未标注图片"
                                checked: bridge.exportUnannotated
                                onToggled: bridge.setExportUnannotated(!checked)
                            }
                            Text {
                                text: "导出的版本也包含未标注的图片"
                                color: Tokens.faint
                                font.family: page.fontFamily
                                font.pixelSize: 10
                                Layout.fillWidth: true
                                elide: Text.ElideRight
                            }
                        }

                        // 任务类型提示（原版 task_type_hint）：说明会写成什么标注形状
                        Text {
                            Layout.fillWidth: true
                            text: bridge.taskHint
                            color: Tokens.faint
                            font.family: page.fontFamily
                            font.pixelSize: 10
                            elide: Text.ElideRight
                        }
                    }
                }

                // 2. 预处理策略
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: preCol.implicitHeight + 28
                    radius: 10
                    color: Tokens.card
                    border.width: 1
                    border.color: Tokens.border

                    ColumnLayout {
                        id: preCol
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 14
                        spacing: 8

                        Text {
                            text: "2. 预处理策略"
                            color: Tokens.text
                            font.family: page.fontFamily
                            font.pixelSize: 12
                            font.bold: true
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 10

                            OptCard {
                                augKey: "resize"
                                label: "Resize（调整尺寸）"
                                note: "统一缩放图片尺寸"
                                checked: page.augValue("resize")
                                paramRows: bridge.augParams.filter(
                                    function (row) { return row.aug === "resize" && row.enabled })
                                onClicked: bridge.setAug("resize", !checked)
                            }
                            OptCard {
                                augKey: "auto_orient"
                                label: "Auto-Orient"
                                note: "按 EXIF 校正方向"
                                checked: page.augValue("auto_orient")
                                paramRows: bridge.augParams.filter(
                                    function (row) { return row.aug === "auto_orient" && row.enabled })
                                onClicked: bridge.setAug("auto_orient", !checked)
                            }
                        }
                    }
                }

                // 3. 数据增强策略
                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: augCol.implicitHeight + 28
                    radius: 10
                    color: Tokens.card
                    border.width: 1
                    border.color: Tokens.border

                    ColumnLayout {
                        id: augCol
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 14
                        spacing: 8

                        RowLayout {
                            Layout.fillWidth: true
                            Text {
                                text: "3. 数据增强策略"
                                color: Tokens.text
                                font.family: page.fontFamily
                                font.pixelSize: 12
                                font.bold: true
                            }
                            Item { Layout.fillWidth: true }
                            Text {
                                text: bridge.augCount > 0 ? bridge.augCount + " 项已启用" : "未启用增强"
                                color: bridge.augCount > 0 ? Tokens.brand : Tokens.faint
                                font.family: page.fontFamily
                                font.pixelSize: 10
                            }
                        }

                        GridLayout {
                            Layout.fillWidth: true
                            columns: 2
                            columnSpacing: 10
                            rowSpacing: 8

                            Repeater {
                                model: [
                                    { key: "hsv", label: "HSV 增强", note: "随机调色调、饱和度" },
                                    { key: "rotate", label: "随机旋转", note: "随机旋转图片角度" },
                                    { key: "flip", label: "水平翻转", note: "随机进行左右水平翻转" },
                                    { key: "blur", label: "模糊噪声", note: "添加高斯模糊强度" },
                                    { key: "copypaste", label: "Copy-Paste", note: "跨图复制粘贴目标" },
                                    { key: "examples", label: "示例 Copy-Paste", note: "从示例库随机粘贴" }
                                ]
                                OptCard {
                                    required property var modelData
                                    augKey: modelData.key
                                    label: modelData.label
                                    note: modelData.note
                                    checked: page.augValue(modelData.key)
                                    paramRows: bridge.augParams.filter(
                                        function (row) { return row.aug === modelData.key && row.enabled })
                                    showExamples: modelData.key === "examples" && checked
                                    onClicked: bridge.setAug(modelData.key, !checked)
                                }
                            }
                        }
                    }
                }

                // 导出进度：原版是模态进度框，QML 版在按钮上方显示进度条
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    visible: bridge.busy
                    Progress {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 6
                        from: 0
                        to: 100
                        value: bridge.percent
                    }
                    Text {
                        text: bridge.percent + "%"
                        color: Tokens.sub
                        font.family: page.fontFamily
                        font.pixelSize: 11
                    }
                }

                Button {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 44
                    iconName: "package-plus"
                    text: bridge.busy ? "正在生成…" : "立即生成新版本"
                    enabled: !bridge.busy && bridge.hasProject
                    onClicked: bridge.generate()
                }

                Item { Layout.fillHeight: true }
            }
        }
    }
}