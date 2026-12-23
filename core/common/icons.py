# SPDX-License-Identifier: MIT
"""
语义化自定义图标（AppIcon）

QFluentWidgets 内置的 FluentIcon 没有贴合"打点/矩形/多边形/旋转框"等标注语义的图形，
此前工具栏图标多为随意选择（剪刀表示矩形、指纹表示编辑等）。

本模块提供一套按主题取色的自定义矢量图标：
- 统一 24x24 视框、2px 圆角描边风格；
- 明暗主题自动切换（{name}_light.svg 为亮色主题用的深色图形，
  {name}_dark.svg 为暗色主题用的白色图形）；
- 输出标准 QIcon，可直接用于 QToolButton / QAction / QPushButton 等任何
  接受 QIcon 的位置。

用法::

    from core.common.icons import AppIcon

    btn.setIcon(AppIcon.RECT.icon())                    # 矩形标注
    act = QAction(AppIcon.MODEL.icon(), "模型管理")      # 模型管理
"""
import os

from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon, QPixmap

# core/common/icons.py -> 项目根目录
_SVG_DIR = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "resources", "icons", "svg"))
_ICON_DIR = os.path.normpath(os.path.join(_SVG_DIR, ".."))


def build_app_icon() -> QIcon:
    """构建多尺寸应用图标。

    Windows 任务栏/Alt-Tab 会按 16/32/48 等小尺寸请求窗口图标；直接使用
    app.png(794x794) 或仅含单个 256px PNG 条目的 app.ico 时，小尺寸请求
    偶尔会回落成默认的程序图标。这里从 app.png 逐尺寸缩放出多档 pixmap
    合成 QIcon，确保任何尺寸请求都能命中，且不受图标缓存/句柄时序影响。
    """
    icon = QIcon()
    png_path = os.path.join(_ICON_DIR, "app.png")
    base = QPixmap(png_path)
    if base.isNull():
        ico_path = os.path.join(_ICON_DIR, "app.ico")
        if os.path.exists(ico_path):
            return QIcon(ico_path)
        return QIcon()
    for size in (16, 20, 24, 32, 48, 64, 128, 256):
        pm = base.scaled(
            size, size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        if not pm.isNull():
            icon.addPixmap(pm)
    return icon


class AppIcon:
    """语义图标：按当前主题选择描边颜色的 SVG 文件。

    不再继承 qfluentwidgets 的 FluentIconBase —— 那套基类的 icon() 依赖
    全局 qconfig 主题，去掉 qfluentwidgets 后改用 ThemeManager。调用点
    形状保持不变：需要 QIcon 时调 icon() / themeIcon()，需要路径时调 path()。
    """

    def __init__(self, name: str):
        self._name = name

    def name(self) -> str:
        return self._name

    def path(self, theme=None) -> str:
        """取 SVG 路径。

        theme 可传 'dark'/'light'（也接受 Theme.DARK 这类带名字的枚举）；
        不传则跟随当前主题。
        """
        if theme is None:
            from .theme_manager import is_dark
            theme = "dark" if is_dark() else "light"
        suffix = "dark" if str(theme).lower().endswith("dark") else "light"
        return os.path.join(_SVG_DIR, f"{self._name}_{suffix}.svg")

    def icon(self, theme=None, colorIsReverse: bool = False) -> QIcon:
        return QIcon(self.path(theme))

    def themeIcon(self) -> QIcon:
        return self.icon()


# ---- 标注工具栏 ----
POINT = AppIcon("point")        # AI 点工具（SAM 交互打点）：十字准星 + 中心圆点
KEYPOINT = AppIcon("keypoint")  # 关键点标注：定位针 + 中心点
AI_RECT = AppIcon("ai_rect")    # AI 矩形框工具：矩形 + 星芒（AI 魔棒）
RECT = AppIcon("rect")          # 矩形标注：圆角矩形
POLYGON = AppIcon("polygon")    # 多边形标注：五边形轮廓
OBB = AppIcon("obb")            # 旋转检测：斜置矩形
CURSOR = AppIcon("cursor")      # 编辑模式：鼠标指针
ROI = AppIcon("roi")            # ROI 区域选择：虚线选框

# ---- 通用 ----
FIT_VIEW = AppIcon("fit_view")  # 重置/适配视图：四角括线 + 中心方块
MODEL = AppIcon("model")        # 模型管理：芯片

# 类级别名：两种用法均可（AppIcon.RECT / 直接导入 RECT）
AppIcon.POINT = POINT
AppIcon.KEYPOINT = KEYPOINT
AppIcon.AI_RECT = AI_RECT
AppIcon.RECT = RECT
AppIcon.POLYGON = POLYGON
AppIcon.OBB = OBB
AppIcon.CURSOR = CURSOR
AppIcon.ROI = ROI
AppIcon.FIT_VIEW = FIT_VIEW
AppIcon.MODEL = MODEL

# ---- 第二批（Agent 侧栏 / 导航 / 通用）----
ATTACH = AppIcon("attach")        # 附加文件：回形针
IMAGE = AppIcon("image")          # 图片：相框 + 山 + 太阳
SEARCH = AppIcon("search")        # 搜索：放大镜
HISTORY = AppIcon("history")      # 历史/会话：时钟 + 逆时针箭头
AGENT = AppIcon("agent")          # AI 助手：星芒
DEBUG = AppIcon("debug")          # 调试：终端方框
CLEAR = AppIcon("clear")          # 清空：橡皮擦
THEME = AppIcon("theme")          # 主题切换：日月
USER = AppIcon("user")            # 用户：人形
DASHBOARD = AppIcon("dashboard")  # 仪表盘：四宫格
TAG = AppIcon("tag")              # 标注：标签

AppIcon.ATTACH = ATTACH
AppIcon.IMAGE = IMAGE
AppIcon.SEARCH = SEARCH
AppIcon.HISTORY = HISTORY
AppIcon.AGENT = AGENT
AppIcon.DEBUG = DEBUG
AppIcon.CLEAR = CLEAR
AppIcon.THEME = THEME
AppIcon.USER = USER
AppIcon.DASHBOARD = DASHBOARD
AppIcon.TAG = TAG

# ---- 第三批（导航 / 通用操作）：替换原先借用系统 QStyle 标准图标的入口 ----
# 系统标准图标（SP_DirIcon / SP_TrashIcon ...）是 Windows 原生彩色图标，与自绘的
# 2px 描边风格混在一起就是「图标风格不统一」，而且完全不跟随明暗主题。
VIEW = AppIcon("view")            # 查看：眼睛
TEST = AppIcon("test")            # 测试/校验：圆环勾选
FLOW = AppIcon("flow")            # 流程：节点 + 连线
TRAINING = AppIcon("training")    # 训练：显示器
SETTING = AppIcon("setting")      # 设置：齿轮
FOLDER = AppIcon("folder")        # 文件夹
EDIT = AppIcon("edit")            # 编辑：铅笔
ADD = AppIcon("add")              # 新增：加号
DELETE = AppIcon("delete")        # 删除：垃圾桶
SAVE = AppIcon("save")            # 保存：软盘
CLOSE = AppIcon("close")          # 关闭：叉

AppIcon.VIEW = VIEW
AppIcon.TEST = TEST
AppIcon.FLOW = FLOW
AppIcon.TRAINING = TRAINING
AppIcon.SETTING = SETTING
AppIcon.FOLDER = FOLDER
AppIcon.EDIT = EDIT
AppIcon.ADD = ADD
AppIcon.DELETE = DELETE
AppIcon.SAVE = SAVE
AppIcon.CLOSE = CLOSE

# ---- 第四批（右键菜单）：补齐 FIF 里长期取不到图标的名字 ----
LABEL = AppIcon("label")          # 设为示例：星标
UNDO = AppIcon("undo")            # 撤销：左弯箭头
REDO = AppIcon("redo")            # 重做：右弯箭头
COPY = AppIcon("copy")            # 复制：双页
LIBRARY = AppIcon("library")      # 示例库：书架
DICTIONARY = AppIcon("dictionary")  # 词典：书本 + A
VIDEO = AppIcon("video")          # 视频：摄像机
PLAY = AppIcon("play")            # 运行/播放：三角

AppIcon.LABEL = LABEL
AppIcon.UNDO = UNDO
AppIcon.REDO = REDO
AppIcon.COPY = COPY
AppIcon.LIBRARY = LIBRARY
AppIcon.DICTIONARY = DICTIONARY
AppIcon.VIDEO = VIDEO
AppIcon.PLAY = PLAY
