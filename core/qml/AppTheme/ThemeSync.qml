import QtQuick
import Shadcn

/*!
    把 VisionMind 的语义色同步到 shadcn 的 Theme singleton。

    用法：页面根对象里放一行 `ThemeSync { syncDark: Tokens.dark }`。
    shadcn 组件的颜色（Button/Badge/Input/Select 等）全部读 Theme 的 token，
    不同步就会出现「深色页面 + 浅色按钮」的穿帮。
*/
Item {
    id: sync
    width: 0
    height: 0

    //: 跟随 Tokens.dark（qconfig 主题变化时 Tokens 会发 changed）
    property bool syncDark: false

    Binding { target: Theme; property: 'dark'; value: sync.syncDark }

    Component.onCompleted: {
        Theme.lightOverrides = {
            background: '#f3f4f6', foreground: '#1c1c1c', card: '#ffffff',
            popover: '#ffffff', popoverForeground: '#1c1c1c',
            primary: '#2563eb', primaryForeground: '#ffffff',
            secondary: '#f1f1f1', secondaryForeground: '#1c1c1c',
            muted: '#f3f4f6', mutedForeground: '#7a7a7a',
            accent: '#eef2fb', accentForeground: '#2563eb',
            destructive: '#dc2626', border: '#e5e5e5', input: '#e5e5e5', ring: '#2563eb'
        }
        Theme.darkOverrides = {
            // 中性黑（对齐 qfluentwidgets 深色），只有 primary 带蓝
            background: '#1e1e1e', foreground: '#f0f0f0', card: '#272727',
            popover: '#272727', popoverForeground: '#f0f0f0',
            primary: '#4d84ff', primaryForeground: '#0b1220',
            secondary: '#2d2d2d', secondaryForeground: '#f0f0f0',
            muted: '#2a2a2a', mutedForeground: '#9a9a9a',
            accent: '#333333', accentForeground: '#dbe6fb',
            destructive: '#f0666b', border: '#3a3a3a', input: '#3a3a3a', ring: '#4d84ff'
        }
        Theme.radiusOverride = 8
    }
}