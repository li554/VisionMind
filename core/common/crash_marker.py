# SPDX-License-Identifier: MIT
"""「上次运行是否正常退出」标记。

原生崩溃（访问冲突 0xC0000005、fail-fast 0xC0000409 这类）发生在 C++ 层，
Python 的 sys.excepthook / threading.excepthook / qInstallMessageHandler 都不会
执行，用户只能看到窗口直接消失。这里用「启动写标记、正常退出删除」的办法，
让下一次启动至少能说一句「上次没正常退出」，并把崩溃日志目录指出来。

标记文件：<logs_dir>/.running
- 存在 = 上次没有走完 atexit（崩溃、被强杀、断电）
- 被 atexit 删除 = 正常退出
"""
import atexit
import os
from datetime import datetime

_MARKER_NAME = ".running"


def _marker_path() -> str:
    from .app_paths import logs_dir
    return os.path.join(logs_dir(), _MARKER_NAME)


def mark_running() -> str:
    """写入本次运行标记，返回上次未正常退出的时间文本（没有则空串）。"""
    path = _marker_path()
    previous = ""
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                previous = (fh.read(200) or "").strip()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} pid={os.getpid()}")
        atexit.register(clear_running)
    except Exception as exc:  # noqa: BLE001
        print(f"[CrashMarker] 写入运行标记失败（已忽略）: {exc}")
    return previous


def clear_running() -> None:
    """正常退出时删除标记（被强杀/崩溃时不会执行）。"""
    try:
        path = _marker_path()
        if os.path.exists(path):
            os.remove(path)
    except Exception:  # noqa: BLE001
        pass


def _collect_tail(n: int = 5) -> list:
    """崩溃前最后几步（读内存环，不碰磁盘）。"""
    try:
        from . import breadcrumb
        return [ln for ln in (breadcrumb.tail_text(n) or "").splitlines() if ln.strip()]
    except Exception:  # noqa: BLE001
        return []


def _write_summary(previous: str, tail: list) -> str:
    """把「上次崩溃 + 最后 40 步」写成一份可读摘要，返回路径（失败返回空串）。"""
    try:
        from . import breadcrumb
        from .app_paths import logs_dir
        path = os.path.join(logs_dir(), "last_crash_summary.txt")
        lines = [
            f"上次运行未正常退出：{previous}",
            f"发现时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            "崩溃前最后 40 步：",
        ]
        lines.extend(breadcrumb.snapshot_last(40) or ["（没有记录）"])
        lines.extend(["", f"完整堆栈见：{os.path.join(logs_dir(), 'crash')}"])
        with open(path, "w", encoding="utf-8", errors="replace") as fh:
            fh.write("\n".join(lines) + "\n")
        return path
    except Exception:  # noqa: BLE001
        return ""


def _graphics_hint() -> str:
    """上次崩溃若落在图形栈（SKIA / 显卡驱动），给出降级启动提示。"""
    try:
        from .app_paths import logs_dir
        crash_dir = os.path.join(logs_dir(), "crash")
        if not os.path.isdir(crash_dir):
            return ""
        names = sorted(n for n in os.listdir(crash_dir)
                       if n.startswith("crash_") and n.endswith(".txt"))
        if not names:
            return ""
        with open(os.path.join(crash_dir, names[-1]), "r",
                  encoding="utf-8", errors="replace") as fh:
            head = fh.read(4096)
        if "SKIA" in head or "Failed to begin write access" in head:
            return ("检测到上次崩溃发生在图形栈（SKIA/显卡驱动）。\n"
                    "如果再次崩溃，可设环境变量 VISIONMIND_RHI=software 用软件渲染启动。")
    except Exception:  # noqa: BLE001
        return ""
    return ""


def notify_previous_abnormal_exit(previous: str, parent=None) -> None:
    """提示上次未正常退出（只在有记录时调用）。

    用原生 QMessageBox：上一次很可能就是 QML 侧崩的，这里不能再依赖 QML。
    同时写出 last_crash_summary.txt 并在弹窗里带上最后几步，让用户能看出
    崩在哪个操作上（切页面 / 切模型 / 右键 / 退出）。
    """
    if not previous:
        return
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox
        if QApplication.instance() is None:
            return
        from .app_paths import logs_dir
        tail = _collect_tail(5)
        summary_path = _write_summary(previous, tail)
        box = QMessageBox(parent)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("上次运行未正常退出")
        box.setText(f"上次运行没有正常退出（{previous}）")
        detail = "如果这是崩溃，完整堆栈已记录在：\n%s\n" % os.path.join(logs_dir(), "crash")
        if tail:
            detail += "\n崩溃前最后几步：\n" + "\n".join(tail)
        if summary_path:
            detail += "\n\n详细摘要：%s" % summary_path
        hint = _graphics_hint()
        if hint:
            detail += "\n\n" + hint
        box.setInformativeText(detail)
        box.setStandardButtons(QMessageBox.Ok)
        box.exec()
    except Exception as exc:  # noqa: BLE001
        print(f"[CrashMarker] 显示上次退出提示失败（已忽略）: {exc}")
