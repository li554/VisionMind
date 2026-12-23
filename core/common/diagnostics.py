# SPDX-License-Identifier: MIT
"""用户可读诊断：日志路径、反馈链接、脱敏与诊断包文本。

本模块只依赖标准库（及延迟导入的 core.version / app_paths），不依赖 Qt；
Qt 弹框与按钮在 core.common.widgets.about_dialog 中。
"""

from __future__ import annotations

import logging
import os
import platform
import re
import sys
from datetime import datetime

from core import version as _version

ENV_RELEASE_URL = "VISIONMIND_RELEASE_URL"
ENV_ISSUES_URL = "VISIONMIND_ISSUES_URL"
ENV_REPOSITORY_URL = "VISIONMIND_REPOSITORY_URL"

# 发布页 / 反馈页只是浏览器打开的普通网页，不下载、不执行任何远程内容。
_DEFAULT_REPO = getattr(_version, "REPOSITORY_URL", "https://github.com/li554/VisionMind")


def _clean_url(value: str) -> str:
    return str(value or "").strip()


def repository_url() -> str:
    """仓库主页：环境变量可覆盖（离线/fork 场景）。"""
    return _clean_url(os.environ.get(ENV_REPOSITORY_URL, "")) or _DEFAULT_REPO


def issues_url() -> str:
    """反馈/问题跟踪页。"""
    return _clean_url(os.environ.get(ENV_ISSUES_URL, "")) or (
        repository_url().rstrip("/") + "/issues"
    )


def release_url() -> str:
    """检查更新：打开官方发布页，由用户在浏览器中决定是否下载。"""
    return _clean_url(os.environ.get(ENV_RELEASE_URL, "")) or (
        repository_url().rstrip("/") + "/releases/latest"
    )


def app_version() -> str:
    return str(getattr(_version, "VERSION", "") or "")


def app_name() -> str:
    return str(getattr(_version, "APP_NAME", "VisionMind") or "VisionMind")


# ---------------------------------------------------------------------------
# 脱敏
# ---------------------------------------------------------------------------
_SECRET_PATTERNS = [
    # OpenAI / DeepSeek / 其他常见 sk- 前缀密钥
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{6,}\b"), "sk-***"),
    # Bearer 头
    (re.compile(r"(?i)\b(Bearer)\s+[A-Za-z0-9._\-~+/=]{6,}"), r"\1 ***"),
    # key=value / key: value 形式的密钥字段（含中文引号/JSON 引号）
    (
        re.compile(
            r"(?i)([\"']?(?:api[_-]?key|apikey|access[_-]?token|auth[_-]?token|token|"
            r"secret|password|passwd|pwd|authorization)[\"']?\s*[:=]\s*[\"']?)"
            r"([^\s\"',;}]{3,})"
        ),
        r"\1***",
    ),
    # URL 内嵌凭据 http://user:pass@host
    (re.compile(r"(https?://)([^/\s:@]+):([^/\s@]+)@"), r"\1***:***@"),
    # Windows 用户目录 / Linux 家目录中的用户名
    (re.compile(r"([A-Za-z]:\\Users\\)[^\\/\s\"']+"), r"\1<user>"),
    (re.compile(r"(/home/)[^/\s\"']+"), r"\1<user>"),
]


def redact(text) -> str:
    """对任意文本做保守脱敏：密钥、Bearer、URL 凭据、路径中的用户名。"""
    if text is None:
        return ""
    out = str(text)
    for pattern, repl in _SECRET_PATTERNS:
        out = pattern.sub(repl, out)
    return out


class RedactFilter(logging.Filter):
    """附加到日志处理器：所有日志消息统一经过 :func:`redact`。"""

    def filter(self, record):  # noqa: D401 - logging.Filter 接口
        try:
            record.msg = redact(record.getMessage())
            record.args = ()
        except Exception:  # noqa: BLE001 - 日志脱敏失败不能影响业务
            pass
        return True

# ---------------------------------------------------------------------------
# 路径 / 环境摘要
# ---------------------------------------------------------------------------
def _safe_paths():
    try:
        from core.common import app_paths
        return {
            "logs": app_paths.logs_dir(),
            "state": app_paths.state_dir(),
            "config": app_paths.config_dir(),
            "outputs": app_paths.outputs_dir(),
        }
    except Exception as exc:  # noqa: BLE001
        return {"error": f"无法解析运行目录：{exc}"}


def logs_dir() -> str:
    return _safe_paths().get("logs", "")


def first_run_state_text() -> str:
    try:
        from core.common import first_run
        if not first_run.is_first_run():
            choices = first_run.read_choices() or {}
            inference = choices.get("inference") or "未记录"
            return f"已完成（inference={inference}）"
        return "尚未完成首启动向导"
    except Exception as exc:  # noqa: BLE001
        return f"未知（{exc}）"


def _pyside_version() -> str:
    try:
        import PySide6
        return str(getattr(PySide6, "__version__", "未知"))
    except Exception:  # noqa: BLE001
        return "未安装"


def environment_rows() -> list[tuple[str, str]]:
    """用于「关于/诊断」展示的行（已脱敏）。"""
    rows = [
        ("软件版本", f"{app_name()} v{app_version()}"),
        ("运行平台", f"{platform.system()} {platform.release()} ({platform.machine()})"),
        ("Python", sys.version.split()[0]),
        ("PySide6", _pyside_version()),
        ("日志目录", logs_dir()),
        ("首次启动", first_run_state_text()),
    ]
    return [(k, redact(v)) for k, v in rows]


def build_diagnostic_text(extra: str = "") -> str:
    """生成可复制给维护者的诊断文本（已脱敏）。"""
    lines = [
        f"{app_name()} 诊断信息",
        f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
    ]
    for key, value in environment_rows():
        lines.append(f"{key}: {value}")
    paths = _safe_paths()
    for label, key in (("状态目录", "state"), ("配置目录", "config"), ("输出目录", "outputs")):
        value = paths.get(key)
        if value:
            lines.append(f"{label}: {redact(value)}")
    if paths.get("error"):
        lines.append(str(paths["error"]))
    if extra:
        lines.append("")
        lines.append("附加信息:")
        lines.append(redact(extra))
    lines.append("")
    lines.append("（密钥、令牌、凭据与路径中的用户名已自动隐藏）")
    return "\n".join(lines)


def open_url(url: str) -> bool:
    """用系统默认浏览器打开网页；失败返回 False（绝不下载/执行内容）。"""
    url = _clean_url(url)
    if not url:
        return False
    try:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        return bool(QDesktopServices.openUrl(QUrl(url)))
    except Exception:  # noqa: BLE001
        try:
            import webbrowser
            return bool(webbrowser.open(url))
        except Exception:  # noqa: BLE001
            return False


def open_logs_directory() -> bool:
    """在文件管理器中打开日志目录（不存在则尝试创建）。"""
    path = logs_dir()
    if not path:
        return False
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass
    try:
        if os.name == "nt":
            os.startfile(path)  # noqa: S606 - 固定目录，非用户输入
            return True
    except Exception:  # noqa: BLE001
        pass
    try:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(path)))
    except Exception:  # noqa: BLE001
        return False


def copy_diagnostics(extra: str = "") -> str:
    """生成并复制诊断文本到剪贴板，返回被复制的文本。"""
    text = build_diagnostic_text(extra=extra)
    try:
        from PySide6.QtWidgets import QApplication
        app = QApplication.instance()
        if app is not None:
            app.clipboard().setText(text)
    except Exception:  # noqa: BLE001
        pass
    return text


# ---------------------------------------------------------------------------
# 离线帮助文案
# ---------------------------------------------------------------------------
QUICK_START_LINES = [
    "1. 项目大厅：新建项目并导入图片数据集。",
    "2. 标注：进入标注界面，可手动框选，或使用 AI 辅助标注。",
    "3. 模型与推理：在「模型管理」下载/导入权重并启用模型；",
    "   「设置 → 远程服务器」可登记并刷新远端推理服务。",
    "4. 推理来源：首启动向导中选定（默认本地；云端辅助仅作用于文本/示例模式）。",
    "   要更换请删除 outputs/states/first_run.json 后重启，重新进入向导。",
    "5. AI 助手：「设置 → AI 助手」配置 LLM 接口与 API Key；",
    "   点击标题栏「AI」按钮打开侧栏，用自然语言下指令。",
    "6. 排障：标题栏「?」菜单可打开日志目录、复制诊断信息、反馈问题。",
    "   发布版默认关闭调试打印；排查时可设置环境变量 VISIONMIND_DEBUG=1。",
]


def quick_start_text() -> str:
    return "快速上手（离线帮助）\n\n" + "\n".join(QUICK_START_LINES)


ABOUT_NOTE = (
    "测试插件（testing）默认关闭；开发示例/测试插件默认从「设置 → 插件管理」的插件列表隐藏，"
    "已启用的会标注「开发示例 / 开发测试」。开发者可设置 VISIONMIND_DEV_PLUGINS=1 后重启查看全部。"
)


def about_summary() -> str:
    return (
        f"{app_name()} v{app_version()}\n"
        "Agent 驱动的工业级图像标注软件（PySide6 + QML + LLM）。\n\n"
        "许可：MIT（详见安装目录 LICENSE、NOTICE 与 THIRD_PARTY_NOTICES.md；"
        "第三方依赖各自许可见后者）。\n"
        + ABOUT_NOTE
        + "\n\n"
        "快速上手、反馈与日志入口见下方按钮；诊断信息会自动隐藏密钥。"
    )


__all__ = [
    "RedactFilter", "about_summary", "app_name", "app_version", "build_diagnostic_text",
    "copy_diagnostics", "environment_rows", "first_run_state_text", "issues_url",
    "logs_dir", "open_logs_directory", "open_url", "quick_start_text", "redact",
    "release_url", "repository_url", "QUICK_START_LINES",
]
