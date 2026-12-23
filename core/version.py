# SPDX-License-Identifier: MIT
"""VisionMind 软件版本单一事实来源（无重依赖，可被 UI / 服务 / 安装器导入）。

只放「软件本体」的版本与名称；数据集/插件各有自己的版本（plugin.json、
数据集 manifest 等），不要写进这里，也不要让这里的版本号跟随它们变化。
"""

APP_NAME = "VisionMind"
VERSION = "1.0.2"
# 仓库/发布页地址：用于「关于 / 反馈 / 检查更新」入口，不依赖 Qt 或配置模块。
REPOSITORY_URL = "https://github.com/li554/VisionMind"

__version__ = VERSION


def get_version() -> str:
    """当前软件版本号（SemVer 字符串）。"""
    return VERSION


def version_label() -> str:
    """标题栏/关于框里展示的完整标签，例如 ``VisionMind v1.0.2``。"""
    return f"{APP_NAME} v{VERSION}"
