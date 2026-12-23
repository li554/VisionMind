# SPDX-License-Identifier: MIT
"""
全局异常处理模块 - 捕获所有未处理的异常，包括 Qt 信号槽中的异常
"""
import sys
import os
import time
import traceback
import logging
import threading
from logging.handlers import RotatingFileHandler
from datetime import datetime
from PySide6.QtCore import Qt, QObject, Signal, Slot, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QMessageBox, QApplication, QToolTip

from core.common.widgets.themed import install_theme_style
from core.common import diagnostics

# 配置日志
log_file = None

# faulthandler 的输出文件句柄：必须常驻，否则句柄被 GC 后崩溃时的栈会写丢。
_fault_log_handle = None


def _install_faulthandler(log_path):
    """把 faulthandler 接到崩溃日志 —— 原生崩溃时唯一能留下的证据。

    本项目实测的闪退签名是 Qt6Core.dll 里的 abort()（异常码 0xC0000409，
    fail-fast）：进程被直接杀掉，Python 的 excepthook、threading.excepthook、
    qInstallMessageHandler 都不会执行，所以 crash_log 里常常只有一行
    "Application exiting normally"。faulthandler 挂在信号层面，能在这个时刻
    把所有线程的 Python 栈 flush 到文件，下一次闪退就能看出是哪个线程/哪一行
    （正常退出不会写任何东西）。
    """
    global _fault_log_handle
    if _fault_log_handle is not None:
        return
    try:
        import faulthandler
        handle = open(log_path, "a", encoding="utf-8", errors="replace")
        handle.write(
            "===== faulthandler armed at "
            f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} =====\n"
        )
        handle.flush()
        faulthandler.enable(file=handle, all_threads=True)
        _fault_log_handle = handle
    except Exception as e:  # 诊断设施失败绝不能影响启动
        print(f"[ExceptionHandler] faulthandler 安装失败: {e}")

def setup_exception_logging(log_path=None):
    """设置异常日志记录（日志分流版）。

    背景：旧实现把 root logger 的 DEBUG 级 FileHandler 直接指向
    ``crash_log_*.txt``，于是 httpx 每条请求体（含完整 prompt 与接口参数）
    都写进「崩溃日志」——实测 109 份 4.3MB 里只有 2 份含真崩溃栈，最大一份
    1.62MB 全是 ``Request options: {...}``。

    现在分两路：
    - 普通运行日志 -> ``<logs>/app.log``（8MB x 5 轮转，INFO）
    - 崩溃栈 -> ``<logs>/crash/crash_*.txt``（只由 faulthandler 写，
      正常退出不产生任何内容）
    """
    global log_file
    from .app_paths import logs_dir
    base_dir = logs_dir()
    crash_dir = os.path.join(base_dir, "crash")
    os.makedirs(crash_dir, exist_ok=True)
    if log_path is None:
        crash_path = os.path.join(
            crash_dir, f"crash_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt")
        app_log_path = os.path.join(base_dir, "app.log")
    else:
        # 显式传入路径时（测试/脚本）：崩溃栈写到该路径，普通日志放同目录
        crash_path = log_path
        app_log_path = os.path.join(os.path.dirname(log_path) or ".", "app.log")
    
    # 确保日志目录存在
    os.makedirs(os.path.dirname(crash_path) or '.', exist_ok=True)
    
    # 使用更详细的格式
    formatter = logging.Formatter(
        '%(asctime)s - %(levelname)s - [%(threadName)s:%(thread)d] - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    
    # 文件处理器 - 使用延迟写入
    file_handler = RotatingFileHandler(
        app_log_path, maxBytes=8 * 1024 * 1024, backupCount=5,
        encoding='utf-8', delay=True)
    # 诊断日志统一脱敏：密钥/令牌/Bearer/URL 凭据与路径中的用户名不落盘。
    file_handler.addFilter(diagnostics.RedactFilter())
    file_handler.setFormatter(formatter)
    file_handler.setLevel(logging.INFO)
    
    # 控制台处理器
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.addFilter(diagnostics.RedactFilter())
    console_handler.setFormatter(formatter)
    console_handler.setLevel(logging.INFO)
    
    # 根日志记录器
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    root_logger.handlers.clear()
    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)

    # 第三方库降噪：它们的 DEBUG 级日志正是「崩溃日志被淹没」的主因
    # （httpx 每条请求体都带完整 prompt，实测把 109 份 crash_log 里 107 份填满）
    for _noisy in ("httpx", "httpcore", "urllib3", "openai", "requests", "PIL"):
        logging.getLogger(_noisy).setLevel(logging.WARNING)
    
    log_file = crash_dir
    _install_faulthandler(crash_path)
    return app_log_path

def log_exception(exc_type, exc_value, exc_traceback, context=""):
    """记录异常到日志文件
    
    Args:
        exc_type: 异常类型
        exc_value: 异常值
        exc_traceback: 异常追溯
        context: 额外的上下文信息
    """
    error_msg = ''.join(traceback.format_exception(exc_type, exc_value, exc_traceback))
    
    thread_info = f"[Thread: {threading.current_thread().name} (ID: {threading.get_ident()})]"
    context_info = f" [Context: {context}]" if context else ""
    
    # 记录到日志文件
    logging.error("=" * 80)
    logging.error(f"Uncaught Exception {thread_info}{context_info}")
    logging.error(f"Exception Type: {exc_type.__name__}")
    logging.error(f"Exception Value: {exc_value}")
    logging.error("Traceback:")
    logging.error(error_msg)
    logging.error("=" * 80)
    
    # 同时打印到控制台
    print("\n" + "=" * 80, file=sys.stderr)
    print(f"[CRITICAL ERROR] {thread_info}{context_info}", file=sys.stderr)
    print(f"Exception Type: {exc_type.__name__}", file=sys.stderr)
    print(f"Exception Value: {exc_value}", file=sys.stderr)
    print("Traceback:", file=sys.stderr)
    print(error_msg, file=sys.stderr)
    print("=" * 80 + "\n", file=sys.stderr)
    
    return error_msg

# 弹窗节流状态：同一异常反复触发时不能无限弹框。
# 现场症状是「关掉提示马上又弹一个，永远关不完」—— 起因是每次异常都无条件
# singleShot 一个模态框，而异常往往来自绘制/信号这类每帧都会重跑的地方。
_dialog_state = {
    "showing": False,      # 当前是否已有弹窗在显示
    "pending": 0,          # 显示期间又发生的错误条数
    "shown_total": 0,      # 本次运行已弹次数
    "recent": {},          # 签名 -> 上次弹窗时间戳
    "cooldown": 60.0,      # 同一签名多少秒内不再弹
    "max_total": 20,       # 单次运行最多弹多少次，超出只记日志
}

_ERROR_BOX_TEMPLATE = """
    QMessageBox {
        background-color: $card;
    }
    QMessageBox QLabel {
        color: $text;
    }
    QPushButton {
        background-color: $brand;
        color: $selectionText;
        border: none;
        padding: 6px 20px;
        border-radius: 4px;
        min-width: 80px;
    }
    QPushButton:hover {
        background-color: $brandHover;
    }
"""


def _error_signature(exc_type, exc_value, exc_traceback):
    """异常去重签名：类型 + 消息前缀 + traceback 最后一帧位置。"""
    location = ""
    try:
        frames = traceback.extract_tb(exc_traceback)
        if frames:
            last = frames[-1]
            location = f"{os.path.basename(last.filename)}:{last.lineno}"
    except Exception:  # noqa: BLE001
        pass
    return (
        getattr(exc_type, "__name__", str(exc_type)),
        str(exc_value)[:160],
        location,
    )


def _add_diagnostic_buttons(box):
    """给原生错误框追加「复制诊断信息」「打开日志目录」按钮。

    只调用 addButton，不新增 QMessageBox 实例：异常可能就出在 QML 引擎，
    原生框是最后一条可靠的提示通道；复制的诊断文本由 diagnostics 脱敏。
    """
    buttons = {}
    try:
        buttons["copy"] = box.addButton(
            "复制诊断信息", QMessageBox.ButtonRole.ActionRole
        )
        buttons["logs"] = box.addButton(
            "打开日志目录", QMessageBox.ButtonRole.ActionRole
        )
    except Exception as e:  # noqa: BLE001
        print(f"[ExceptionHandler] Failed to add diagnostic buttons: {e}", file=sys.stderr)
    return buttons


def _show_diagnostic_tooltip(text):
    try:
        QToolTip.showText(QCursor.pos(), text)
    except Exception:  # noqa: BLE001 - 提示失败不影响主流程
        pass


def _handle_diagnostic_buttons(box, buttons, extra=""):
    """exec() 返回后处理诊断按钮（ActionRole 按钮同样会关闭消息框）。"""
    clicked = box.clickedButton()
    for action, button in buttons.items():
        if clicked is not button:
            continue
        if action == "copy":
            diag = diagnostics.copy_diagnostics(extra=extra)
            try:
                clipboard = QApplication.clipboard()
                copied = clipboard is not None and clipboard.text() == diag
            except Exception:  # noqa: BLE001
                copied = False
            _show_diagnostic_tooltip(
                "诊断信息已复制到剪贴板（密钥、凭据等已隐藏）"
                if copied
                else "复制失败，请手动打开日志目录"
            )
        elif action == "logs":
            if not diagnostics.open_logs_directory():
                _show_diagnostic_tooltip(
                    "无法打开日志目录：" + (diagnostics.logs_dir() or "未知路径")
                )
        return action
    return ""


def _show_pending_summary(count):
    """弹窗关闭后，把期间积压的错误一次性告知（只弹这一个）。"""
    state = _dialog_state
    state["showing"] = True
    try:
        box = QMessageBox()
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("程序错误")
        box.setText(f"本次运行期间另有 {count} 个错误")
        box.setInformativeText(
            "为免反复弹窗打断操作，这些错误只写入日志：\n"
            + (log_file or "logs 目录")
            + "\n可点击「复制诊断信息」（密钥、凭据等已隐藏）反馈问题，"
            "或「打开日志目录」查看日志。"
        )
        box.setStandardButtons(QMessageBox.Ok)
        diag_buttons = _add_diagnostic_buttons(box)
        install_theme_style(box, _ERROR_BOX_TEMPLATE)
        box.exec()
        _handle_diagnostic_buttons(
            box, diag_buttons,
            extra=f"本次运行期间另有 {count} 个错误未逐条弹出，"
                  "详情见上述日志文件。",
        )
    except Exception as e:  # noqa: BLE001
        print(f"[ExceptionHandler] Failed to show summary: {e}", file=sys.stderr)
    finally:
        state["showing"] = False


def _present_error_box(exc_type, exc_value, exc_traceback):
    """真正弹一个原生错误框；关闭后处理排队中的错误。"""
    state = _dialog_state
    state["showing"] = True
    try:
        error_msg = ''.join(traceback.format_exception(exc_type, exc_value, exc_traceback))

        # 用原生 QMessageBox 而不是 QML 确认框：异常可能就出在 QML 引擎
        # 或 QML 依赖的资源上，那时候弹 QML 对话框只会再崩一次。
        msg_box = QMessageBox()
        msg_box.setIcon(QMessageBox.Critical)
        msg_box.setWindowTitle("程序错误")
        msg_box.setText(f"发生未处理的异常: {exc_type.__name__}")
        msg_box.setInformativeText(
            str(exc_value)
            + "\n\n错误详情已写入日志："
            + (diagnostics.logs_dir() or (log_file or "logs 目录"))
            + "\n可点击「复制诊断信息」（密钥、凭据等已隐藏）反馈问题，"
            "或「打开日志目录」查看日志。"
        )
        msg_box.setDetailedText(error_msg)
        msg_box.setStandardButtons(QMessageBox.Ok)
        diag_buttons = _add_diagnostic_buttons(msg_box)
        install_theme_style(msg_box, _ERROR_BOX_TEMPLATE)
        msg_box.exec()
        _handle_diagnostic_buttons(msg_box, diag_buttons, extra=error_msg)
    except Exception as e:  # noqa: BLE001
        print(f"[ExceptionHandler] Failed to show error dialog: {e}", file=sys.stderr)
    finally:
        state["showing"] = False
        pending = state["pending"]
        state["pending"] = 0
        if pending > 0 and state["shown_total"] < state["max_total"]:
            state["shown_total"] += 1
            _show_pending_summary(pending)


def show_error_dialog(exc_type, exc_value, exc_traceback):
    """显示错误对话框（带去重与单实例约束）。

    规则：
    1. 本次运行弹窗已达上限 -> 只记日志；
    2. 同一签名在冷却期内 -> 只记日志（这是「关掉又弹」的根因）；
    3. 已有弹窗在显示 -> 计入 pending，等当前弹窗关闭后合并成一条汇总；
    4. 否则同步弹出，弹窗自身会跑局部事件循环，主循环已退出时也能显示。
    """
    state = _dialog_state
    try:
        if QApplication.instance() is None:
            return
        if state["shown_total"] >= state["max_total"]:
            return
        sig = _error_signature(exc_type, exc_value, exc_traceback)
        now = time.time()
        last = state["recent"].get(sig)
        if last is not None and (now - last) < state["cooldown"]:
            return
        state["recent"][sig] = now
        if state["showing"]:
            state["pending"] += 1
            return
        state["shown_total"] += 1
        _present_error_box(exc_type, exc_value, exc_traceback)
    except Exception as e:  # noqa: BLE001
        print(f"[ExceptionHandler] Error in show_error_dialog: {e}", file=sys.stderr)

class ExceptionHandler(QObject):
    """Qt 异常处理器 - 捕获信号槽中的异常"""
    exception_occurred = Signal(str, str, str)  # context, exc_type, error_msg
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.exception_occurred.connect(self._handle_exception)
        self._original_excepthook = sys.excepthook
        self._qt_message_handler = None
        self._main_thread_id = threading.get_ident()
        
    def install(self):
        """安装全局异常处理器"""
        # 保存原始的异常钩子
        self._original_excepthook = sys.excepthook
        
        # 设置自定义异常钩子
        sys.excepthook = self._custom_excepthook
        
        # 安装 Qt 消息处理器
        from PySide6.QtCore import qInstallMessageHandler
        self._qt_message_handler = self._qt_message_handler_func
        qInstallMessageHandler(self._qt_message_handler)
        
        # 安装线程异常处理
        self._original_thread_excepthook = getattr(threading, 'excepthook', None)
        threading.excepthook = self._thread_excepthook
        
        # 安装 atexit 处理器确保退出时记录
        import atexit
        atexit.register(self._atexit_handler)
        
        print("[ExceptionHandler] Global exception handler installed")
        logging.info(f"[ExceptionHandler] Main thread ID: {self._main_thread_id}")
        
    def uninstall(self):
        """卸载全局异常处理器"""
        sys.excepthook = self._original_excepthook
        if self._original_thread_excepthook:
            threading.excepthook = self._original_thread_excepthook
        print("[ExceptionHandler] Global exception handler uninstalled")
        
    def _atexit_handler(self):
        """ateexit 处理器 - 确保异常信息被记录"""
        logging.info("[ExceptionHandler] Application exiting normally")
        
    def _thread_excepthook(self, args):
        """处理线程中的未捕获异常"""
        exc_type, exc_value, exc_traceback = args
        # 使用原始的 excepthook
        if self._original_thread_excepthook:
            self._original_thread_excepthook(args)
        else:
            log_exception(exc_type, exc_value, exc_traceback, 
                         context=f"Thread: {threading.current_thread().name}")
            
    def _custom_excepthook(self, exc_type, exc_value, exc_traceback):
        """自定义异常钩子"""
        # 获取上下文信息
        context = f"MainThread:{threading.current_thread().name}"
        
        # 记录异常
        error_msg = log_exception(exc_type, exc_value, exc_traceback, context=context)
        
        # 显示错误对话框（只在主线程）
        if threading.get_ident() == self._main_thread_id:
            show_error_dialog(exc_type, exc_value, exc_traceback)
        
        # 调用原始的异常钩子
        if self._original_excepthook:
            self._original_excepthook(exc_type, exc_value, exc_traceback)
    
    def _qt_message_handler_func(self, mode, context, message):
        """Qt 消息处理器 - 捕获 Qt 内部错误"""
        # 过滤掉常见的非错误消息
        suppressed_keywords = [
            'does not have a property named',
            'normalColor',
            'hoverColor',
            'pressedColor',
            'normalBackgroundColor',
            'hoverBackgroundColor',
            'pressedBackgroundColor',
            'QFont::setPointSize: Point size',
            'QWindowsWindow:',  # Windows-specific window messages
            'QWidget::repaint:',  # Repaint warnings during shutdown
        ]
        
        for keyword in suppressed_keywords:
            if keyword in message:
                return
        
        # 错误关键词 - 这些需要被记录
        error_keywords = ['error', 'fail', 'crash', 'fatal', 'abort', 'assert']
        is_error = any(kw in message.lower() for kw in error_keywords)
        
        if mode == 0:  # QtDebugMsg
            if is_error:
                logging.debug(f"[Qt Debug] {message}")
        elif mode == 1:  # QtWarningMsg
            # 只放行含错误关键词的告警：QML 绑定告警每帧都可能刷屏，
            # 全量 print 会把真正的错误冲掉。
            if is_error:
                logging.warning(f"[Qt Warning] {message}")
                print(f"[Qt Warning] {message}")
        elif mode == 2:  # QtCriticalMsg
            print(f"[Qt Critical] {message}", file=sys.stderr)
            logging.error(f"[Qt Critical] {message}")
        elif mode == 3:  # QtFatalMsg
            print(f"[Qt Fatal] {message}", file=sys.stderr)
            logging.critical(f"[Qt Fatal] {message}")
            # Qt Fatal 是严重错误，尝试记录更多信息
            import platform
            logging.critical(f"Platform: {platform.platform()}")
            logging.critical(f"Python: {platform.python_version()}")
            try:
                import PySide6
                logging.critical(f"PySide6: {PySide6.__version__}")
            except:
                pass
        elif mode == 4:  # QtInfoMsg
            print(f"[Qt Info] {message}")
    
    def _handle_exception(self, exc_type, exc_value, exc_traceback):
        """处理异常信号"""
        log_exception(exc_type, exc_value, exc_traceback)
        show_error_dialog(exc_type, exc_value, exc_traceback)

def safe_slot(func):
    """装饰器 - 包装槽函数以捕获异常"""
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as e:
            exc_type, exc_value, exc_traceback = sys.exc_info()
            log_exception(exc_type, exc_value, exc_traceback)
            show_error_dialog(exc_type, exc_value, exc_traceback)
            raise  # 重新抛出以便调试模式可以捕获
    return wrapper

class SafeQObject(QObject):
    """安全的 QObject 基类 - 自动包装所有槽函数"""
    def __init__(self, parent=None):
        super().__init__(parent)
        
    def connect_safe(self, signal, slot):
        """安全地连接信号和槽"""
        @safe_slot
        def safe_wrapper(*args, **kwargs):
            return slot(*args, **kwargs)
        signal.connect(safe_wrapper)

# 全局异常处理器实例
_global_handler = None

def install_global_exception_handler():
    """安装全局异常处理器"""
    global _global_handler
    if _global_handler is None:
        _global_handler = ExceptionHandler()
        _global_handler.install()
        setup_exception_logging()
    return _global_handler

def uninstall_global_exception_handler():
    """卸载全局异常处理器"""
    global _global_handler
    if _global_handler is not None:
        _global_handler.uninstall()
        _global_handler = None


class PyTorchErrorCapture:
    """PyTorch/CUDA 错误捕获器 - 专门处理深度学习相关的错误"""
    
    _instance = None
    
    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        self._setup_handlers()
        
    def _setup_handlers(self):
        """设置 PyTorch/CUDA 相关的错误处理"""
        try:
            import torch
            # 检查 CUDA 是否可用
            self.cuda_available = torch.cuda.is_available()
            if self.cuda_available:
                logging.info(f"[PyTorch] CUDA available: {torch.cuda.get_device_name(0)}")
            else:
                logging.info("[PyTorch] CUDA not available, using CPU")
                
            # 设置警告处理
            torch.set_warn_always(True)
            
        except ImportError:
            logging.info("[PyTorch] PyTorch not installed")
        except Exception as e:
            logging.warning(f"[PyTorch] Error during setup: {e}")
    
    def wrap_function(self, func, context=""):
        """包装函数以捕获 PyTorch/CUDA 错误
        
        Args:
            func: 要包装的函数
            context: 上下文描述
        """
        def wrapper(*args, **kwargs):
            try:
                return func(*args, **kwargs)
            except Exception as e:
                # 检查是否是 PyTorch/CUDA 相关的错误
                error_str = str(e).lower()
                pytorch_keywords = ['cuda', 'gpu', 'torch', 'tensor', 'cudnn', 'out of memory', 'device']
                
                if any(kw in error_str for kw in pytorch_keywords):
                    logging.error(f"[PyTorch Error] {context}: {e}")
                    logging.error(traceback.format_exc())
                    
                    # 尝试清理 CUDA 缓存
                    try:
                        import torch
                        if torch.cuda.is_available():
                            torch.cuda.empty_cache()
                            logging.info("[PyTorch] CUDA cache cleared after error")
                    except:
                        pass
                
                # 重新抛出原始异常以便上层处理
                raise
        return wrapper
    
    def safe_segment(self, segment_func, *args, **kwargs):
        """安全地调用分割函数
        
        专门用于 SAM 模型调用，防止 CUDA 错误导致闪退
        """
        context = kwargs.pop('_context', 'segment')
        try:
            result = segment_func(*args, **kwargs)
            return result
        except Exception as e:
            error_str = str(e).lower()
            pytorch_keywords = ['cuda', 'gpu', 'torch', 'tensor', 'cudnn', 'out of memory', 
                               'runtimeerror', 'attributeerror', 'segmentation fault']
            
            is_pytorch_error = any(kw in error_str for kw in pytorch_keywords)
            
            logging.error(f"[PyTorch Error] In {context}: {e}")
            logging.error(traceback.format_exc())
            
            if is_pytorch_error:
                # 尝试恢复
                self._try_recovery()
                return {'status': 'error', 'message': f'PyTorch/CUDA error: {e}'}
            else:
                # 非 PyTorch 错误，重新抛出
                raise
    
    def _try_recovery(self):
        """尝试从 PyTorch/CUDA 错误中恢复"""
        try:
            import torch
            if torch.cuda.is_available():
                logging.info("[PyTorch] Attempting CUDA recovery...")
                
                # 同步 CUDA 流
                torch.cuda.synchronize()
                
                # 清空缓存
                torch.cuda.empty_cache()
                torch.cuda.ipc_collect()
                
                logging.info("[PyTorch] CUDA recovery completed")
        except Exception as e:
            logging.error(f"[PyTorch] Recovery failed: {e}")


def wrap_pytorch_call(context=""):
    """装饰器 - 包装 PyTorch 函数调用以捕获错误
    
    用法:
        @wrap_pytorch_call("bbox_to_polygon")
        def my_function(...):
            ...
    """
    def decorator(func):
        def wrapper(*args, **kwargs):
            capturer = PyTorchErrorCapture()
            return capturer.wrap_function(func, context)(*args, **kwargs)
        return wrapper
    return decorator


# 创建全局 PyTorch 错误捕获器
_pytorch_capturer = None

def get_pytorch_capturer():
    """获取 PyTorch 错误捕获器单例"""
    global _pytorch_capturer
    if _pytorch_capturer is None:
        _pytorch_capturer = PyTorchErrorCapture()
    return _pytorch_capturer
