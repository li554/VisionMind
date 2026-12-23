import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Shadcn

// 参数行：标签 + 控件都由 shadcn 组件承担（Input / Select / Switch），
// 只有 label 旁的小徽标还手绘，因为 Badge 的内边距在这个尺寸下偏大。
Column {
    id: field
    width: parent ? parent.width : 0
    spacing: 4

    property var currentValue: model.pvalue
    property var choices: model.choices || []
    property bool isOn: currentValue === true || currentValue === 'true'

    // ── 标签行 ──
    RowLayout {
        width: field.width
        spacing: 5

        Text {
            text: model.plabel
            color: Tokens.text
            font.family: 'Microsoft YaHei UI'
            font.pixelSize: 11
        }
        Rectangle {
            visible: model.plabel !== model.pkey
            width: keyText.implicitWidth + 8
            height: 14
            radius: 3
            color: Tokens.chip
            Text {
                id: keyText
                anchors.centerIn: parent
                text: model.pkey
                color: Tokens.faint
                font.family: 'Consolas'
                font.pixelSize: 8
            }
        }
        Text {
            visible: model.required
            text: '*'
            color: Tokens.err
            font.pixelSize: 11
        }
        Rectangle {
            width: typeText.implicitWidth + 8
            height: 14
            radius: 3
            color: 'transparent'
            border.width: 1
            border.color: Tokens.border
            Text {
                id: typeText
                anchors.centerIn: parent
                text: model.ptype
                color: Tokens.faint
                font.family: 'Consolas'
                font.pixelSize: 8
            }
        }
        Item { Layout.fillWidth: true }
        Text {
            visible: model.defaultText.length > 0
            text: '默认 ' + model.defaultText
            color: Tokens.faint
            font.family: 'Microsoft YaHei UI'
            font.pixelSize: 9
        }
    }

    // ── bool → Switch ──
    RowLayout {
        width: field.width
        visible: model.ptype === 'bool'
        spacing: 8
        Switch {
            checked: field.isOn
            onToggled: testBridge.setParam(model.pkey, checked)
        }
        Text {
            text: field.isOn ? '开启' : '关闭'
            color: Tokens.sub
            font.family: 'Microsoft YaHei UI'
            font.pixelSize: 10
        }
    }

    // ── enum → Select ──
    Select {
        width: field.width
        visible: model.ptype === 'enum' && model.choices.length > 0
        model: field.choices
        currentIndex: Math.max(0, field.choices.indexOf(String(field.currentValue)))
        onActivated: testBridge.setParam(model.pkey, textAt(index))
    }

    // ── path → Input + 浏览 ──
    RowLayout {
        width: field.width
        visible: model.ptype === 'path'
        spacing: 6
        Input {
            id: pathInput
            Layout.fillWidth: true
            text: field.currentValue === undefined || field.currentValue === null ? '' : String(field.currentValue)
            font.family: 'Consolas'
            font.pixelSize: 10
            onEditingFinished: testBridge.setParam(model.pkey, text)
        }
        Button {
            variant: Button.Secondary
            size: Button.Sm
            text: '浏览'
            onClicked: testBridge.pickPath(model.pkey)
        }
    }

    // ── expr → Input + 即时校验 ──
    Column {
        width: field.width
        visible: model.isExpr
        spacing: 3

        property bool exprBad: exprInput.text.length > 0 && !/^\s*lambda\s+\w+\s*:/.test(exprInput.text)

        Input {
            id: exprInput
            width: parent.width
            invalid: parent.exprBad
            text: field.currentValue === undefined || field.currentValue === null ? '' : String(field.currentValue)
            font.family: 'Consolas'
            font.pixelSize: 10
            onEditingFinished: testBridge.setParam(model.pkey, text)
        }
        Text {
            visible: parent.exprBad
            text: '表达式要写成 lambda 参数: 返回值，例如 lambda e: e.get("count") == 3'
            color: Tokens.err
            font.family: 'Microsoft YaHei UI'
            font.pixelSize: 9
            wrapMode: Text.Wrap
        }
    }

    // ── 普通输入（str / int / float / json）──
    RowLayout {
        width: field.width
        visible: model.ptype !== 'bool' && model.ptype !== 'enum' && model.ptype !== 'path' && !model.isExpr
        spacing: 6
        Input {
            id: textInput
            Layout.fillWidth: true
            text: field.currentValue === undefined || field.currentValue === null ? '' : String(field.currentValue)
            font.family: model.ptype === 'json' ? 'Consolas' : 'Microsoft YaHei UI'
            font.pixelSize: 10
            onEditingFinished: testBridge.setParam(model.pkey, text)
        }
        Text {
            visible: model.unit.length > 0
            text: model.unit
            color: Tokens.faint
            font.family: 'Microsoft YaHei UI'
            font.pixelSize: 9
        }
    }

    // 提示
    Text {
        width: field.width
        visible: model.phint.length > 0
        text: model.phint
        color: model.isExpr && /^\s*lambda\s+\w+\s*:/.test(String(field.currentValue || '')) ? Tokens.ok : Tokens.faint
        font.family: 'Microsoft YaHei UI'
        font.pixelSize: 9
        wrapMode: Text.Wrap
    }
}