# SPDX-License-Identifier: MIT
"""本机推理服务端的启停控制器（设置页「远程服务器」卡片里的按钮调用）。

服务端就是软件自带的 core/server（与 core/mcp 同级，不是插件）：点一下按钮会以
子进程 `python core/server.py --core-config <本机 core.json> --plugins-dir <仓库 plugins>`
拉起，就绪后把地址登记进远程服务器列表，客户端立刻能在模型菜单里看到它的模型。

- 软件启动时不会自动启动服务端；
- 每次启动生成随机高熵 token，只通过子进程环境变量 VISIONMIND_REMOTE_TOKEN
  与当前进程同名环境变量（客户端按该变量取 Bearer 令牌）传递；
  token 不写入 argv、状态 JSON 或日志；
- 日志 `logs_dir()/local_inference.log`；
- 软件退出时停止由本次软件启动的服务端（与 MCP 的默认行为一致）。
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
from typing import Any, Dict, Tuple

from core.common.service_support import build_service_env, redact_secrets

TOKEN_ENV = "VISIONMIND_REMOTE_TOKEN"
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8931
SERVER_NAME = "本机服务器"
STATE_FILE = "local_inference.json"
LOG_FILE = "local_inference.log"

HOST_ENV = "VISIONMIND_LOCAL_SERVER_HOST"
PORT_ENV = "VISIONMIND_LOCAL_SERVER_PORT"


def _state_path() -> str:
    from core.common.app_paths import state_dir
    return os.path.join(state_dir(), STATE_FILE)


def _log_path() -> str:
    from core.common.app_paths import logs_dir
    return os.path.join(logs_dir(), LOG_FILE)


def _core_config_path() -> str:
    """用户配置优先；没有用户设置文件时兼容旧的 userdata/core/core.json。"""
    from core.common.app_paths import user_config_path, user_settings_path
    settings_path = user_settings_path()
    if os.path.isfile(settings_path):
        return settings_path
    return user_config_path(os.path.join("core", "core.json"))


def _plugins_dirs_arg() -> str:
    """服务端要扫描的插件目录：用户目录优先，内置 plugins/ 随程序分发。

    目录用 ``os.pathsep`` 分隔，由服务端逐个装载。
    """
    from core.common.app_paths import resource_root, user_plugins_dir, userdata_root
    roots = []
    try:
        user_dir = user_plugins_dir()
        if user_dir and os.path.isdir(user_dir):
            roots.append(user_dir)
    except Exception:  # noqa: BLE001
        pass
    try:
        legacy_dir = os.path.join(userdata_root(), "plugins")
        if os.path.isdir(legacy_dir):
            roots.append(legacy_dir)
    except Exception:  # noqa: BLE001
        pass
    builtin = os.path.join(str(resource_root()), "plugins")
    seen = {os.path.normcase(os.path.abspath(p)) for p in roots}
    if os.path.normcase(os.path.abspath(builtin)) not in seen:
        roots.append(builtin)
    return os.pathsep.join(roots)


def _read_state() -> Dict[str, Any]:
    try:
        with open(_state_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _write_state(state: Dict[str, Any]) -> None:
    path = _state_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def _health(host: str, port: int, timeout: float = 1.0) -> bool:
    """服务端 /health 是否返回 ok。"""
    try:
        url = "http://%s:%d/health" % (host, port)
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            if getattr(resp, "status", 0) != 200:
                return False
            raw = resp.read().decode("utf-8") or "{}"
        return str((json.loads(raw) or {}).get("status") or "") == "ok"
    except Exception:
        return False


def _port_open(host: str, port: int, timeout: float = 0.4) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


def _log_tail(path: str, limit: int = 400, secrets_=()) -> str:
    """日志尾部若干行，用于把启动失败原因带回界面。"""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            lines = [line.strip() for line in f.readlines() if line.strip()]
    except Exception:
        return ""
    text = " / ".join(lines[-3:])
    return redact_secrets(text, secrets_)[-limit:]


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
    except Exception as exc:  # noqa: BLE001
        print("[LocalServer] 停止失败: %s" % redact_secrets(exc))
        return False


class LocalServerController:
    """本机服务端进程的启停账本（只记录本次软件启动的 pid）。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._started_pid = None
        self._published_token = None
        self._previous_token_env = None
        self._owns_token_env = False

    def _publish_token(self, token: str) -> None:
        """把本次令牌放进当前进程环境供客户端读取；退出/停止时恢复旧值。"""
        with self._lock:
            if not self._owns_token_env:
                self._previous_token_env = os.environ.get(TOKEN_ENV)
                self._owns_token_env = True
            os.environ[TOKEN_ENV] = token
            self._published_token = token

    def _clear_token(self) -> None:
        with self._lock:
            if not self._owns_token_env:
                return
            if self._previous_token_env is None:
                os.environ.pop(TOKEN_ENV, None)
            else:
                os.environ[TOKEN_ENV] = self._previous_token_env
            self._published_token = None
            self._previous_token_env = None
            self._owns_token_env = False

    # ------------------------------------------------------------------ 状态
    def settings(self) -> Dict[str, Any]:
        host = str(os.environ.get(HOST_ENV) or DEFAULT_HOST).strip() or DEFAULT_HOST
        try:
            port = int(os.environ.get(PORT_ENV) or DEFAULT_PORT)
        except (TypeError, ValueError):
            port = DEFAULT_PORT
        return {"host": host, "port": port}

    def status(self) -> Dict[str, Any]:
        cfg = self.settings()
        state = _read_state()
        return {
            "running": _health(cfg["host"], cfg["port"], timeout=0.5),
            "host": cfg["host"],
            "port": cfg["port"],
            "url": "http://%s:%d" % (cfg["host"], cfg["port"]),
            "pid": state.get("pid"),
            "log_path": _log_path(),
        }

    # -------------------------------------------------------------- 启动/停止
    def start(self) -> Dict[str, Any]:
        cfg = self.settings()
        host, port = cfg["host"], cfg["port"]
        url = "http://%s:%d" % (host, port)
        if _health(host, port):
            return self.status()
        if _port_open(host, port):
            raise RuntimeError(
                "端口 %d 已被其他进程占用；可设置环境变量 %s 换一个端口" % (port, PORT_ENV))
        # 每次启动使用新的高熵令牌；旧状态文件里的值不再可信，也不再写入状态。
        token = secrets.token_urlsafe(32)
        os.makedirs(os.path.dirname(_state_path()), exist_ok=True)
        log_path = _log_path()
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        from core.common.app_paths import resource_root
        root = str(resource_root())
        cmd = [
            sys.executable, os.path.join(root, "core", "server.py"),
            "--host", host, "--port", str(port),
            "--core-config", _core_config_path(),
            "--plugins-dir", _plugins_dirs_arg(),
        ]
        env = build_service_env(root, token_env=TOKEN_ENV, token=token)
        flags = 0x08000000 if os.name == "nt" else 0  # CREATE_NO_WINDOW
        log_file = open(log_path, "a", encoding="utf-8")
        try:
            log_file.write("\n[%s] start: %s\n" % (
                time.strftime("%Y-%m-%d %H:%M:%S"),
                redact_secrets(" ".join(cmd), (token,))))
            log_file.flush()
            proc = subprocess.Popen(
                cmd, cwd=root, stdout=log_file, stderr=subprocess.STDOUT,
                creationflags=flags, close_fds=True, env=env,
            )
        finally:
            log_file.close()
        with self._lock:
            self._started_pid = proc.pid
        try:
            _write_state({
                "pid": proc.pid, "host": host, "port": port, "url": url,
                "started_at": time.strftime("%Y-%m-%d %H:%M:%S"), "log": log_path,
            })
        except Exception:
            _terminate_pid(proc.pid)
            with self._lock:
                self._started_pid = None
            raise
        # 客户端按环境变量取 Bearer 令牌，本机服务端的 token 就放这里。
        self._publish_token(token)
        deadline = time.time() + 25
        while time.time() < deadline:
            if _health(host, port, timeout=1.0):
                return self.status()
            if proc.poll() is not None:
                break
            time.sleep(0.4)
        _terminate_pid(proc.pid)
        try:
            os.remove(_state_path())
        except OSError:
            pass
        with self._lock:
            self._started_pid = None
        self._clear_token()
        detail = _log_tail(log_path, secrets_=(token,))
        raise RuntimeError("本机服务器启动失败或健康检查超时（详见 %s）%s"
                           % (log_path, ("：" + detail) if detail else ""))

    def stop(self) -> bool:
        state = _read_state()
        pid = state.get("pid")
        stopped = _terminate_pid(pid)
        try:
            os.remove(_state_path())
        except OSError:
            pass
        with self._lock:
            self._started_pid = None
        self._clear_token()
        return stopped

    def on_app_quit(self) -> None:
        """软件退出时只停本次软件启动的服务端。"""
        with self._lock:
            pid = self._started_pid
        if not pid:
            self._clear_token()
            return
        try:
            if _terminate_pid(pid):
                print("[LocalServer] 软件退出，已停止本机服务端 pid=%s" % pid)
        finally:
            with self._lock:
                self._started_pid = None
            try:
                os.remove(_state_path())
            except OSError:
                pass
            self._clear_token()

    # ------------------------------------------------------------ 地址登记
    def ensure_registered(self) -> Tuple[str, bool]:
        """把本机地址登记进远程服务器列表，返回 (server_id, 是否新加)。"""
        from core.backend.remote_servers import normalize_base_url, remote_servers
        cfg = self.settings()
        # 本机/可信内网服务由上层控制是否监听非回环，地址登记允许 HTTP。
        url = normalize_base_url("http://%s:%d" % (cfg["host"], cfg["port"]),
                                 allow_insecure=True)
        for server in remote_servers.list():
            if server.get("base_url") == url:
                return str(server.get("id") or ""), False
        ok, message, sid = remote_servers.add(SERVER_NAME, url, "", allow_insecure=True)
        if not ok:
            ok, message, sid = remote_servers.add(
                "%s（%d）" % (SERVER_NAME, cfg["port"]), url, "", allow_insecure=True)
        if not ok:
            raise RuntimeError(message)
        return sid, True


_controller = LocalServerController()


def settings() -> Dict[str, Any]:
    return _controller.settings()


def status() -> Dict[str, Any]:
    return _controller.status()


def start() -> Dict[str, Any]:
    return _controller.start()


def stop() -> bool:
    return _controller.stop()


def ensure_registered() -> Tuple[str, bool]:
    return _controller.ensure_registered()


def on_app_quit() -> None:
    _controller.on_app_quit()
