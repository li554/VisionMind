# SPDX-License-Identifier: MIT
"""MCP Core 服务的手动启停控制器（由软件内按钮调用）。

MCP 服务是软件自带的对外接口（与 core/server 同级），不是插件：实现位于
core/mcp/，由本控制器以子进程 `python -m core.mcp.core_server` 拉起。

- 软件启动时**不会**自动启动 MCP；
- 用户在「系统配置 → AI 助手 → MCP 服务」点击启动/停止；
- `mcp_core_stop_on_app_exit=true`（默认）时，关闭软件会停止由本次软件启动的 MCP；
- `false` 时 MCP 独立常驻，软件退出后继续运行；
- 每次启动生成新的随机高熵 token，只通过子进程环境变量 VISIONMIND_MCP_TOKEN 传递；
  令牌另存为仅当前用户可读的 `state_dir()/mcp_core.token` 供外部 MCP 客户端读取；
  运行状态 JSON 只保存元数据，不含 token，日志统一脱敏。
"""
from __future__ import annotations

import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import urllib.request

from core.common.app_paths import logs_dir, resource_root, state_dir
from core.common.config import Config
from core.common.service_support import (MCP_TOKEN_ENV, build_service_env,
                                         redact_secrets, remove_private_token,
                                         write_private_token)


def _setting(key, default=None):
    try:
        from core.common.settings import settings
        value = settings.get(key, default)
        return default if value is None or value == "" else value
    except Exception:
        return default


def _as_bool(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "1", "yes", "打开", "开启", "on")


def _state_path() -> str:
    return os.path.join(state_dir(), "mcp_core.json")


def _log_path() -> str:
    return os.path.join(logs_dir(), "mcp_core.log")


def _token_path() -> str:
    """仅当前用户可读的纯文本令牌文件（不是 JSON 状态文件）。"""
    return os.path.join(state_dir(), "mcp_core.token")


def _log_tail(path: str, limit: int = 400, secrets_=()) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = [line.strip() for line in f.readlines() if line.strip()]
    except Exception:
        return ""
    return redact_secrets(" / ".join(lines[-3:]), secrets_)[-limit:]


def _terminate_pid(pid) -> bool:
    if not pid:
        return False
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, timeout=10)
        else:
            os.kill(int(pid), 15)
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[MCP-Core] 停止失败: {redact_secrets(e)}")
        return False


def _read_state() -> dict:
    try:
        with open(_state_path(), "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def _write_state(state: dict) -> None:
    os.makedirs(os.path.dirname(_state_path()), exist_ok=True)
    tmp = _state_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, _state_path())


def _health(host: str, port: int, timeout: float = 1.2) -> bool:
    try:
        url = f"http://{host}:{port}/health"
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def _port_open(host: str, port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


class McpCoreController:
    def __init__(self):
        self._started_pid = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ 状态
    def settings(self) -> dict:
        return {
            "host": str(_setting("mcp_core_host", "127.0.0.1")).strip() or "127.0.0.1",
            "port": int(_setting("mcp_core_port", 8792) or 8792),
            "stop_on_app_exit": _as_bool(_setting("mcp_core_stop_on_app_exit", True), True),
        }

    def status(self) -> dict:
        cfg = self.settings()
        state = _read_state()
        running = _health(cfg["host"], cfg["port"], timeout=0.6)
        return {
            "running": running,
            "host": cfg["host"],
            "port": cfg["port"],
            "stop_on_app_exit": cfg["stop_on_app_exit"],
            "endpoint": f"http://{cfg['host']}:{cfg['port']}/mcp",
            "pid": state.get("pid") if state else None,
            "token_path": _token_path(),
            "log_path": _log_path(),
        }

    # ------------------------------------------------------------------ 启动/停止
    def start(self) -> dict:
        cfg = self.settings()
        host, port = cfg["host"], cfg["port"]
        if _health(host, port):
            return self.status()
        if _port_open(host, port):
            raise RuntimeError(f"端口 {port} 已被其他进程占用；请在设置中修改 mcp_core_port")
        # 每次启动使用新的高熵令牌，写入私有 token 文件（不写入状态 JSON）。
        token = secrets.token_urlsafe(32)
        os.makedirs(state_dir(), exist_ok=True)
        os.makedirs(logs_dir(), exist_ok=True)
        log_path = _log_path()
        token_file = _token_path()
        root = str(resource_root())
        cmd = [
            sys.executable, "-m", "core.mcp.core_server",
            "--host", host, "--port", str(port),
            "--projects-dir", str(Config.PROJECTS_DIR),
        ]
        env = build_service_env(root, token_env=MCP_TOKEN_ENV, token=token)
        write_private_token(token_file, token)
        flags = 0
        if os.name == "nt":
            flags |= 0x08000000  # CREATE_NO_WINDOW
            if not cfg["stop_on_app_exit"]:
                flags |= 0x00000008  # DETACHED_PROCESS
        log_file = open(log_path, "a", encoding="utf-8")
        try:
            log_file.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}] start: "
                           f"{redact_secrets(' '.join(cmd), (token,))}\n")
            log_file.flush()
            try:
                proc = subprocess.Popen(
                    cmd, cwd=root, stdout=log_file, stderr=subprocess.STDOUT,
                    creationflags=flags, close_fds=True, env=env,
                )
            except Exception:
                remove_private_token(token_file)
                raise
        finally:
            log_file.close()
        with self._lock:
            self._started_pid = proc.pid
        state = {
            "pid": proc.pid, "host": host, "port": port, "token_path": token_file,
            "stop_on_app_exit": bool(cfg["stop_on_app_exit"]),
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "started_by_app": True, "log": log_path,
        }
        try:
            _write_state(state)
        except Exception:
            _terminate_pid(proc.pid)
            with self._lock:
                self._started_pid = None
            remove_private_token(token_file)
            raise
        deadline = time.time() + 25
        while time.time() < deadline:
            if _health(host, port, timeout=1.0):
                return self.status()
            if proc.poll() is not None:
                break
            time.sleep(0.5)
        detail = self._discard_started(proc.pid, token)
        raise RuntimeError(f"MCP 启动失败或健康检查超时，详见 {log_path}"
                           + (f"：{detail}" if detail else ""))

    def _discard_started(self, pid, token: str = "") -> str:
        """启动失败清理：停止进程、删除状态与令牌文件，返回脱敏日志尾部。"""
        _terminate_pid(pid)
        try:
            os.remove(_state_path())
        except OSError:
            pass
        with self._lock:
            self._started_pid = None
        remove_private_token(_token_path())
        return _log_tail(_log_path(), secrets_=(token,))

    def stop(self) -> bool:
        state = _read_state()
        pid = state.get("pid")
        stopped = _terminate_pid(pid)
        try:
            os.remove(_state_path())
        except OSError:
            pass
        remove_private_token(_token_path())
        with self._lock:
            self._started_pid = None
        return stopped

    def on_app_quit(self) -> None:
        """软件退出时按设置停止本次软件启动的 MCP。"""
        if not self.settings()["stop_on_app_exit"]:
            return
        pid = None
        with self._lock:
            pid = self._started_pid
        if not pid:
            return
        try:
            if _terminate_pid(pid):
                print(f"[MCP-Core] 软件退出，已停止 MCP pid={pid}")
        finally:
            with self._lock:
                self._started_pid = None
            try:
                os.remove(_state_path())
            except OSError:
                pass
            remove_private_token(_token_path())


_controller = McpCoreController()


def status() -> dict:
    return _controller.status()


def start() -> dict:
    return _controller.start()


def stop() -> bool:
    return _controller.stop()


def on_app_quit() -> None:
    _controller.on_app_quit()
