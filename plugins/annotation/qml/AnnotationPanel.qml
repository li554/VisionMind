// 标注界面右栏：显示控制 / 数据集划分 / 类别管理 / 对象列表 / 难样本（QML 外观版）
// 版式对齐原 QWidget 右栏：
//   · 固定标题栏（42px，「标注管理」+ 隐藏面板 ×，不随内容滚动）
//   · 卡片 = 标题行 38px + 1px 分隔线 + 正文 padding(12,8,12,12)，与左栏同底色、圆角 8 + 1px 描边分层
//   · 类别行 34px（色块 14 + 名称 + 铅笔/垃圾桶），对象行 30px（18px 方框复选 + 色块 12 + 序号名称 + 刷子/垃圾桶）
// 业务状态全部在 AnnotationInterface，本文件只读 bridge 的属性、调它的槽。
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn
import AppUi
import AppTheme 1.0
import LucideIcons 1.0

Rectangle {
    id: root
    // 与左栏图像列表、模式栏、底栏同一底色（原先是 Tokens.bg，亮主题下成了灰底白卡）
    color: Tokens.card

    ThemeSync { syncDark: Tokens.dark }

    // 右键菜单：类别行与对象行各一个复用 Popup（原版是 category_list / label_list 的
    // customContextMenuRequested，改成 QML 后这两处右键一度整体丢失）
    property int catMenuRow: -1
    property int objMenuRow: -1

    function categoryItems() {
        return [
            { kind: "item", id: "rename", text: "重命名", icon: "pencil" },
            { kind: "item", id: "delete", text: "删除", icon: "trash-2", danger: true },
            { kind: "sep" },
            { kind: "label", text: "添加到对话" },
            { kind: "item", id: "ref_category", text: "引用类别", icon: "tag" }
        ];
    }

    function objectItems() {
        return [
            { kind: "item", id: "set_example", text: "设为示例", icon: "wand-sparkles" },
            { kind: "item", id: "change_category", text: "切换类别", icon: "tag" },
            { kind: "item", id: "delete", text: "删除标注", icon: "trash-2", danger: true },
            { kind: "sep" },
            { kind: "label", text: "添加到对话" },
            { kind: "item", id: "ref_local", text: "标注区域", icon: "image" },
            { kind: "item", id: "ref_render", text: "渲染局部", icon: "layers" },
            { kind: "sep" },
            { kind: "item", id: "clear_all", text: "清除所有标注", icon: "eraser", danger: true }
        ];
    }

    CtxMenu {
        id: catMenu
        onPicked: function (actionId) { bridge.categoryMenuAction(actionId, root.catMenuRow); }
    }

    CtxMenu {
        id: objMenu
        onPicked: function (actionId) { bridge.objectMenuAction(actionId, root.objMenuRow); }
    }

    // 原版 HeaderCardWidget 的等价物：标题行 + 分隔线 + 正文。
    // default alias 让调用方的子项直接落进正文布局。
    component SidebarCard: Rectangle {
        id: card
        default property alias body: bodyCol.data
        property alias titleText: titleLabel.text
        property alias trailing: trailingRow.data

        Layout.fillWidth: true
        // 不能再用 inner.implicitHeight：inner 现在铺满卡片，高度由布局给；
        // 固有高度按「标题 38 + 分隔线 1 + 正文固有高 + 正文上下边距 8/12」算，
        // 这样被 Layout.fillHeight 拉伸时内层也能跟着长。
        implicitHeight: 38 + 1 + bodyCol.implicitHeight + 8 + 12
        Layout.minimumHeight: implicitHeight
        radius: 8
        color: Tokens.card
        // 底色与容器一致，靠 1px 描边分层（亮 #e5e5e5 / 暗 #3a3a3a）
        border.width: 1
        border.color: Tokens.border

        ColumnLayout {
            id: inner
            anchors.fill: parent
            spacing: 0

            // 标题行：原版 HeaderCardWidget 标题栏约 38px
            Item {
                Layout.fillWidth: true
                Layout.preferredHeight: 38

                RowLayout {
                    anchors.fill: parent
                    anchors.leftMargin: 12
                    anchors.rightMargin: 12
                    spacing: 6

                    Text {
                        id: titleLabel
                        color: Tokens.text
                        font.family: "Microsoft YaHei UI"
                        font.pixelSize: 12
                        font.bold: true
                    }
                    Item { Layout.fillWidth: true }
                    RowLayout {
                        id: trailingRow
                        spacing: 4
                    }
                }
            }

            // 分隔线
            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: 1
                color: Tokens.border
            }

            // 正文：原版 _create_sidebar_card 的 content_layout margins(12,8,12,12)、spacing 8
            ColumnLayout {
                id: bodyCol
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.leftMargin: 12
                Layout.rightMargin: 12
                Layout.topMargin: 8
                Layout.bottomMargin: 12
                spacing: 8
            }
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // ── 固定标题栏（原版 right_header：margins(12,10,12,4)、高 42） ──
        Item {
            Layout.fillWidth: true
            Layout.preferredHeight: 42

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 12
                anchors.rightMargin: 12
                anchors.topMargin: 10
                anchors.bottomMargin: 4
                spacing: 8

                Text {
                    text: "标注管理"
                    color: Tokens.text
                    font.family: "Microsoft YaHei UI"
                    font.pixelSize: 13
                    font.bold: true
                }
                Item { Layout.fillWidth: true }
                // 原版只有「隐藏右面板 ×」（Ctrl+\），保存走 Ctrl+S / 工具栏
                Button {
                    Layout.preferredWidth: 28
                    Layout.preferredHeight: 28
                    variant: Button.Ghost
                    size: Button.Xs
                    iconName: "x"
                    ToolTip.visible: hovered
                    // 悬停半秒才弹，避免鼠标划过时提示先盖住按钮
                    ToolTip.delay: 500
                    ToolTip.timeout: 4000
                    ToolTip.text: "隐藏右面板 (Ctrl+\\)"
                    onClicked: bridge.togglePanel("right")
                }
            }
        }

        // ── 卡片滚动区（原版 right_scroll：内容 margins(12,10,12,10)、卡间距 10） ──
        ScrollView {
            id: scroller
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: availableWidth
            ScrollBar.horizontal.policy: ScrollBar.AlwaysOff

            ColumnLayout {
                x: 12
                y: 10
                width: scroller.availableWidth - 24
                // 内容不高于视口时撑满，对象列表才能「吃掉剩余空间」、
                // 难样本卡被推到最底部（原版就是这个效果）
                height: Math.max(implicitHeight, scroller.availableHeight - 20)
                spacing: 6


                // ── 显示控制：两个复选框等分宽度 ──
                SidebarCard {
                    titleText: "显示控制"

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Checkbox {
                            id: cbBoxes
                            Layout.fillWidth: true
                            text: "显示标注"
                            checked: bridge.showBoxes
                            onClicked: bridge.setShowBoxes(checked)
                            Connections {
                                target: bridge
                                function onChanged() { cbBoxes.checked = bridge.showBoxes }
                            }
                        }
                        Checkbox {
                            id: cbLabels
                            Layout.fillWidth: true
                            text: "显示标签"
                            checked: bridge.showLabels
                            onClicked: bridge.setShowLabels(checked)
                            Connections {
                                target: bridge
                                function onChanged() { cbLabels.checked = bridge.showLabels }
                            }
                        }
                    }
                }

                // ── 数据集划分：原版 ComboBox 高 32 ──
                SidebarCard {
                    titleText: "数据集划分"

                    Select {
                        id: splitSelect
                        Layout.fillWidth: true
                        Layout.preferredHeight: 32
                        model: bridge.splitNames
                        currentIndex: bridge.splitIndex
                        onActivated: bridge.setSplit(index)
                        Connections {
                            target: bridge
                            function onChanged() { splitSelect.currentIndex = bridge.splitIndex }
                        }
                    }
                }

                // ── 类别管理：标题行「+」、搜索框 30px、行高 34px ──
                SidebarCard {
                    titleText: "类别管理"

                    trailing: Button {
                        Layout.preferredWidth: 26
                        Layout.preferredHeight: 26
                        variant: Button.Ghost
                        size: Button.IconXs
                        iconName: "plus"
                        ToolTip.visible: hovered
                        // 悬停半秒才弹，避免鼠标划过时提示先盖住按钮
                        ToolTip.delay: 500
                        ToolTip.timeout: 4000
                        ToolTip.text: "添加类别"
                        onClicked: bridge.addCategory()
                    }

                    Item {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 30

                        Input {
                            id: catSearch
                            anchors.fill: parent
                            rightPadding: 26
                            placeholderText: "搜索类别"
                            font.family: "Microsoft YaHei UI"
                            font.pixelSize: 11
                            text: bridge.categorySearchText
                            onTextEdited: bridge.setCategorySearch(text)
                            Connections {
                                target: bridge
                                function onChanged() {
                                    if (catSearch.text !== bridge.categorySearchText)
                                        catSearch.text = bridge.categorySearchText
                                }
                            }
                        }
                        LucideIcon {
                            anchors.right: parent.right
                            anchors.rightMargin: 8
                            anchors.verticalCenter: parent.verticalCenter
                            name: "search"
                            size: 14
                            color: Tokens.faint
                            enabled: false
                        }
                    }

                    ListView {
                        id: catList
                        objectName: "categoryList"
                        Layout.fillWidth: true
                        // 高度跟随内容：原来写的是 Math.min(104, Math.max(104, h))，
                        // 内层 Math.max 已把值抬到 >=104，外层再夹到 104，恒等于 104px；
                        // 行高 34px 于是永远只显示 3 个类别。现在给 104-260 的弹性区间。
                        Layout.preferredHeight: Math.max(104, Math.min(260, contentHeight))

                        clip: true
                        model: bridge.categories
                        spacing: 0
                        boundsBehavior: Flickable.StopAtBounds

                        delegate: Rectangle {
                            id: catRow
                            required property int row
                            required property string name
                            required property string hex
                            required property int count
                            required property bool isCurrent

                            width: catList.width
                            height: 34
                            color: isCurrent ? Tokens.brandSoft
                                             : (catHover.containsMouse ? Tokens.cardHover : "transparent")

                            MouseArea {
                                id: catHover
                                anchors.fill: parent
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                acceptedButtons: Qt.LeftButton | Qt.RightButton
                                onClicked: function (mouse) {
                                    if (mouse.button === Qt.RightButton) {
                                        root.catMenuRow = row;
                                        bridge.selectCategory(row);
                                        catMenu.items = root.categoryItems();
                                        catMenu.openAt(catHover, mouse.x, mouse.y);
                                    } else {
                                        bridge.selectCategory(row);
                                    }
                                }
                                // 原版 category_list.itemDoubleClicked → 重命名类别
                                onDoubleClicked: function (mouse) {
                                    if (mouse.button === Qt.LeftButton)
                                        bridge.renameCategory(row);
                                }
                            }
                            Rectangle {
                                width: 14
                                height: 14
                                radius: 3
                                color: catRow.hex
                                anchors.left: parent.left
                                anchors.leftMargin: 4
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            // 原版行内不显示标注数量，只有色块 + 名称
                            Text {
                                anchors.left: parent.left
                                anchors.leftMargin: 22
                                anchors.right: renameBtn.left
                                anchors.rightMargin: 4
                                anchors.verticalCenter: parent.verticalCenter
                                text: catRow.name
                                color: catRow.isCurrent ? Tokens.brand : Tokens.text
                                font.family: "Microsoft YaHei UI"
                                font.pixelSize: 11
                                elide: Text.ElideRight
                            }
                            Button {
                                id: renameBtn
                                anchors.right: dropBtn.left
                                anchors.verticalCenter: parent.verticalCenter
                                variant: Button.Ghost
                                size: Button.IconXs
                                iconName: "pencil"
                                ToolTip.visible: hovered
                                // 悬停半秒才弹，避免鼠标划过时提示先盖住按钮
                                ToolTip.delay: 500
                                ToolTip.timeout: 4000
                                ToolTip.text: "重命名"
                                onClicked: bridge.renameCategory(catRow.row)
                            }
                            Button {
                                id: dropBtn
                                anchors.right: parent.right
                                anchors.rightMargin: 10
                                anchors.verticalCenter: parent.verticalCenter
                                variant: Button.Ghost
                                size: Button.IconXs
                                iconName: "trash-2"
                                ToolTip.visible: hovered
                                // 悬停半秒才弹，避免鼠标划过时提示先盖住按钮
                                ToolTip.delay: 500
                                ToolTip.timeout: 4000
                                ToolTip.text: "删除"
                                onClicked: bridge.deleteCategory(catRow.row)
                            }
                        }

                        Text {
                            anchors.horizontalCenter: parent.horizontalCenter
                            y: 8
                            width: parent.width - 16
                            visible: catList.count === 0
                            text: bridge.categorySearchText.length > 0
                                  ? "没有匹配的类别" : "暂无类别，点击右上角 + 添加"
                            horizontalAlignment: Text.AlignHCenter
                            wrapMode: Text.WordWrap
                            color: Tokens.faint
                            font.family: "Microsoft YaHei UI"
                            font.pixelSize: 11
                        }
                    }
                }

                // ── 对象列表：标题行「N 个」、行高 30px、18px 方框复选 ──
                // 占满其余空间（原版对象列表是唯一 stretch 的卡片）
                SidebarCard {
                    Layout.fillHeight: true
                    visible: bridge.imageMetaMode === ""
                    titleText: "对象列表"

                    trailing: Text {
                        text: bridge.objectCount + " 个"
                        color: Tokens.sub
                        font.family: "Microsoft YaHei UI"
                        font.pixelSize: 11
                    }

                    ListView {
                        id: objList
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        Layout.minimumHeight: 120
                        clip: true
                        model: bridge.objects
                        spacing: 0
                        boundsBehavior: Flickable.StopAtBounds

                        delegate: Rectangle {
                            id: objRow
                            required property int row
                            required property string label
                            required property string hex
                            required property bool shown
                            required property bool isActive

                            width: objList.width
                            height: 30
                            color: isActive ? Tokens.brandSoft
                                            : (objHover.containsMouse ? Tokens.cardHover : "transparent")

                            MouseArea {
                                id: objHover
                                anchors.fill: parent
                                anchors.rightMargin: 56
                                hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor
                                acceptedButtons: Qt.LeftButton | Qt.RightButton
                                onClicked: function (mouse) {
                                    if (mouse.button === Qt.RightButton) {
                                        root.objMenuRow = row;
                                        bridge.selectObject(row);
                                        objMenu.items = root.objectItems();
                                        objMenu.openAt(objHover, mouse.x, mouse.y);
                                    } else {
                                        bridge.selectObject(row);
                                    }
                                }
                                // 原版 label_list.itemDoubleClicked → 改类别（QML 里补回来）
                                onDoubleClicked: function (mouse) {
                                    if (mouse.button === Qt.LeftButton)
                                        bridge.changeObjectCategory(row);
                                }
                            }

                            // 原版是 18×18 的方框复选（勾选为品牌色 + 白勾）
                            Item {
                                width: 18
                                height: 18
                                anchors.left: parent.left
                                anchors.leftMargin: 5
                                anchors.verticalCenter: parent.verticalCenter

                                Rectangle {
                                    anchors.fill: parent
                                    radius: 4
                                    color: objRow.shown ? Tokens.brand : "transparent"
                                    border.width: 1
                                    border.color: objRow.shown ? Tokens.brand : Tokens.borderStrong
                                }
                                LucideIcon {
                                    anchors.centerIn: parent
                                    visible: objRow.shown
                                    name: "check"
                                    size: 12
                                    color: "#ffffff"
                                }
                                MouseArea {
                                    anchors.fill: parent
                                    cursorShape: Qt.PointingHandCursor
                                    onClicked: bridge.setObjectVisible(objRow.row, !objRow.shown)
                                }
                            }

                            Rectangle {
                                width: 12
                                height: 12
                                radius: 3
                                color: objRow.hex
                                opacity: objRow.shown ? 1 : 0.35
                                anchors.left: parent.left
                                anchors.leftMargin: 27
                                anchors.verticalCenter: parent.verticalCenter
                            }
                            Text {
                                anchors.left: parent.left
                                anchors.leftMargin: 43
                                anchors.right: refineBtn.left
                                anchors.rightMargin: 4
                                anchors.verticalCenter: parent.verticalCenter
                                text: (objRow.row + 1) + ": " + objRow.label
                                color: objRow.shown ? Tokens.text : Tokens.faint
                                font.family: "Microsoft YaHei UI"
                                font.pixelSize: 11
                                elide: Text.ElideRight
                            }
                            Button {
                                id: refineBtn
                                anchors.right: delBtn.left
                                anchors.verticalCenter: parent.verticalCenter
                                variant: Button.Ghost
                                size: Button.IconXs
                                iconName: "brush"
                                ToolTip.visible: hovered
                                // 悬停半秒才弹，避免鼠标划过时提示先盖住按钮
                                ToolTip.delay: 500
                                ToolTip.timeout: 4000
                                ToolTip.text: "细化该标注 (C)"
                                onClicked: bridge.refineObject(objRow.row)
                            }
                            Button {
                                id: delBtn
                                anchors.right: parent.right
                                anchors.rightMargin: 10
                                anchors.verticalCenter: parent.verticalCenter
                                variant: Button.Ghost
                                size: Button.IconXs
                                iconName: "trash-2"
                                ToolTip.visible: hovered
                                // 悬停半秒才弹，避免鼠标划过时提示先盖住按钮
                                ToolTip.delay: 500
                                ToolTip.timeout: 4000
                                ToolTip.text: "删除该标注"
                                onClicked: bridge.deleteObject(objRow.row)
                            }
                        }

                        Text {
                            anchors.horizontalCenter: parent.horizontalCenter
                            y: 8
                            width: parent.width - 16
                            visible: objList.count === 0
                            text: "暂无对象，先在画布上框选"
                            horizontalAlignment: Text.AlignHCenter
                            wrapMode: Text.WordWrap
                            color: Tokens.faint
                            font.family: "Microsoft YaHei UI"
                            font.pixelSize: 11
                        }
                    }
                }

                // ── 整图标注：分类（整图类别）/ 描述（整图文字描述）──
                // cls 存 LabelMe flags["class"]，caption 存 imageAnnotations.description；
                // 这两个任务不画形状，卡片占据原对象列表的位置并吃满剩余空间。
                SidebarCard {
                    id: imageMetaCard
                    visible: bridge.imageMetaMode !== ""
                    Layout.fillHeight: true
                    titleText: bridge.imageMetaMode === "cls" ? "整图分类" : "图像描述"

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        visible: bridge.imageMetaMode === "cls"

                        Text {
                            text: "整图类别"
                            color: Tokens.sub
                            font.family: "Microsoft YaHei UI"
                            font.pixelSize: 11
                        }
                        Select {
                            id: imageClassSelect
                            Layout.fillWidth: true
                            Layout.preferredHeight: 32
                            enabled: bridge.imageMetaEditable
                            model: bridge.imageClassOptions
                            currentIndex: bridge.imageClassIndex
                            onActivated: bridge.setImageClassIndex(index)
                            Connections {
                                target: bridge
                                function onChanged() {
                                    imageClassSelect.currentIndex = bridge.imageClassIndex
                                }
                            }
                        }
                        Text {
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            text: bridge.imageMetaEditable
                                  ? "选择这张图的整体类别；一个类别只对应一张图"
                                  : "请先选择图片"
                            color: Tokens.faint
                            font.family: "Microsoft YaHei UI"
                            font.pixelSize: 10
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        spacing: 4
                        visible: bridge.imageMetaMode === "caption"

                        Text {
                            text: "整图描述"
                            color: Tokens.sub
                            font.family: "Microsoft YaHei UI"
                            font.pixelSize: 11
                        }
                        TextArea {
                            id: imageDescEdit
                            objectName: "imageDescEdit"
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.minimumHeight: 92
                            enabled: bridge.imageMetaEditable
                            placeholderText: "输入这张图的整体描述…"
                            wrapMode: TextEdit.Wrap
                            color: Tokens.text
                            placeholderTextColor: Tokens.faint
                            font.family: "Microsoft YaHei UI"
                            font.pixelSize: 11
                            topPadding: 6
                            bottomPadding: 6
                            leftPadding: 8
                            rightPadding: 8
                            property string editingPath: ""
                            background: Rectangle {
                                color: Tokens.bg
                                border.width: 1
                                border.color: Tokens.border
                                radius: 4
                            }
                            text: bridge.imageDescriptionText
                            function flushDescriptionEdit() {
                                if (editingPath.length === 0)
                                    return
                                var targetPath = editingPath
                                editingPath = ""
                                if (targetPath !== bridge.imagePath)
                                    return
                                if (imageDescEdit.text === bridge.imageDescriptionText)
                                    return
                                bridge.commitImageDescription(imageDescEdit.text, targetPath)
                            }
                            onTextChanged: {
                                if (activeFocus && bridge.imageMetaEditable
                                        && text !== bridge.imageDescriptionText) {
                                    if (editingPath.length === 0)
                                        editingPath = bridge.imagePath
                                    imageDescSaveTimer.restart()
                                }
                            }
                            onActiveFocusChanged: {
                                if (!activeFocus) {
                                    imageDescSaveTimer.stop()
                                    if (editingPath.length > 0)
                                        flushDescriptionEdit()
                                    if (text !== bridge.imageDescriptionText)
                                        text = bridge.imageDescriptionText
                                }
                            }
                            Connections {
                                target: bridge
                                function onChanged() {
                                    if (!imageDescEdit.activeFocus
                                            && imageDescEdit.text !== bridge.imageDescriptionText)
                                        imageDescEdit.text = bridge.imageDescriptionText
                                }
                            }
                        }
                        Timer {
                            id: imageDescSaveTimer
                            interval: 450
                            repeat: false
                            onTriggered: imageDescEdit.flushDescriptionEdit()
                        }
                        Text {
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            text: bridge.imageMetaEditable
                                  ? (bridge.saveHint === "自动保存已开启"
                                     ? "输入内容会自动保存" : "输入内容会自动写入，按 Ctrl+S 保存到磁盘")
                                  : "请先选择图片"
                            color: Tokens.faint
                            font.family: "Microsoft YaHei UI"
                            font.pixelSize: 10
                        }
                    }
                }

                // ── 难样本标记：复选 + 计数 + 描述输入框 + 提示（与原版一致） ──
                SidebarCard {
                    titleText: "难样本标记"

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        Checkbox {
                            id: cbHard
                            Layout.fillWidth: true
                            text: "标记为难样本"
                            checked: bridge.hardSample
                            onClicked: bridge.setHardSample(checked)
                            Connections {
                                target: bridge
                                function onChanged() {
                                    cbHard.checked = bridge.hardSample
                                    hardDesc.enabled = bridge.hardSample
                                }
                            }
                        }
                        Text {
                            text: bridge.hardCountText
                            color: Tokens.sub
                            font.family: "Microsoft YaHei UI"
                            font.pixelSize: 11
                        }
                    }

                    Input {
                        id: hardDesc
                        Layout.fillWidth: true
                        Layout.preferredHeight: 28
                        enabled: bridge.hardSample
                        placeholderText: "难样本描述（可选）"
                        font.family: "Microsoft YaHei UI"
                        font.pixelSize: 11
                        text: bridge.hardSampleDesc
                        onEditingFinished: bridge.setHardSampleDesc(text)
                    }

                    Text {
                        Layout.fillWidth: true
                        text: bridge.hardSample
                              ? "描述会随难样本标记一起保存"
                              : "勾选「标记为难样本」后可填写描述"
                        color: Tokens.faint
                        font.family: "Microsoft YaHei UI"
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }
                }
            }
        }
    }
}
