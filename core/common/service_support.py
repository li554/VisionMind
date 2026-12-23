# SPDX-License-Identifier: MIT
"""本地服务启动器共享的安全辅助。

只依赖标准库：子进程 PYTHONPATH / token 环境、日志脱敏、仅当前用户可读的
令牌文件。服务端自身不在这里导入 FastAPI 等可选依赖。
"""
from __future__ import annotations

import ipaddress
import os
import re
import stat
import subprocess
from typing import Dict, Iterable, Optional, Sequence

DEPS_ENV = "VISIONMIND_DEPS_DIR"
TOKEN_ENV = "VISIONMIND_REMOTE_TOKEN"
MCP_TOKEN_ENV = "VISIONMIND_MCP_TOKEN"

_REDACTED = "[REDACTED]"
_FLAG_RE = re.compile(
    r"(?i)(--token(?:=|\s+))(\"[^\"]*\"|'[^']*'|\S+)")
_BEARER_RE = re.compile(
    r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]+")
_ASSIGN_RE = re.compile(
    r"(?i)\b([A-Za-z0-9_]*(?:token|api[_-]?key|password|secret))"
    r"(\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|[^\s,;\"']+)")
_JSON_RE = re.compile(
    r"(?i)(\"[^\"]*(?:token|secret|password|api[_-]?key)[^\"]*\"\s*:\s*)"
    r"(\"[^\"]*\"|[^\s,}]+)")


def dependency_dirs(root: str) -> Sequence[str]:
    """子进程需要额外注入的依赖目录（存在的才返回，按优先级去重）。

    打包/独立环境下 bootstrap.py 只把 <install>/deps 加进 GUI 进程的
    sys.path，并不会设置 VISIONMIND_DEPS_DIR；基础 sys.executable 拉起的
    子进程看不到它，所以这里按显式环境变量与 app 根目录的兄弟目录推断。
    """
    candidates = []
    explicit = (os.environ.get(DEPS_ENV) or "").strip()
    if explicit:
        candidates.append(explicit)
    if root:
        candidates.append(os.path.join(os.path.dirname(os.path.abspath(root)), "deps"))
    out = []
    for item in candidates:
        try:
            path = os.path.abspath(item)
        except (OSError, ValueError):
            continue
        if os.path.isdir(path) and path not in out:
            out.append(path)
    return out


def build_service_env(root: str, *, base: Optional[Dict[str, str]] = None,
                      extra: Optional[Dict[str, str]] = None,
                      token_env: Optional[str] = None,
                      token: Optional[str] = None) -> Dict[str, str]:
    """构造子服务环境：依赖目录与服务根进 PYTHONPATH，token 只走环境变量。"""
    env = dict(os.environ if base is None else base)
    entries = []
    for item in list(dependency_dirs(root)) + [os.path.abspath(root)]:
        if item and item not in entries:
            entries.append(item)
    for item in (env.get("PYTHONPATH") or "").split(os.pathsep):
        if item and item not in entries:
            entries.append(item)
    env["PYTHONPATH"] = os.pathsep.join(entries)
    if extra:
        for key, value in extra.items():
            if value is not None:
                env[str(key)] = str(value)
    if token_env and token:
        env[token_env] = token
    return env


def is_loopback_host(host: str) -> bool:
    """是否为回环监听地址；0.0.0.0、::、主机名与空值都不算回环。"""
    text = str(host or "").strip()
    if not text:
        return False
    name = text.strip("[]").lower()
    if name == "localhost":
        return True
    try:
        addr = ipaddress.ip_address(name.split("%", 1)[0])
    except ValueError:
        return False
    mapped = getattr(addr, "ipv4_mapped", None)
    if mapped is not None:
        return mapped.is_loopback
    return addr.is_loopback


def redact_secrets(text: object, secrets_: Iterable[str] = ()) -> str:
    """对日志/错误文本做统一脱敏（具体令牌、--token、Bearer、键值赋值）。"""
    if text is None:
        return ""
    out = str(text)
    for secret in secrets_:
        secret = str(secret or "").strip()
        if len(secret) >= 4:
            out = out.replace(secret, _REDACTED)
    out = _FLAG_RE.sub(r"\1" + _REDACTED, out)
    out = _BEARER_RE.sub(r"\1" + _REDACTED, out)
    out = _JSON_RE.sub(lambda m: m.group(1) + '"' + _REDACTED + '"', out)
    out = _ASSIGN_RE.sub(r"\1\2" + _REDACTED, out)
    return out


def _current_user_name() -> str:
    if os.name != "nt":
        return os.environ.get("USER") or ""
    domain = (os.environ.get("USERDOMAIN") or "").strip()
    user = (os.environ.get("USERNAME") or os.environ.get("USER") or "").strip()
    return f"{domain}\\{user}" if domain and user else user


def restrict_private_file(path: str) -> None:
    """把文件权限收紧到仅当前用户可读写。

    POSIX 使用 0600；Windows 用 icacls 移除继承并只授予当前用户完全控制。
    收紧失败时抛错，调用方不得继续把令牌写入宽权限文件。
    """
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    if os.name != "nt":
        return
    user = _current_user_name()
    if not user:
        raise RuntimeError("无法确定当前用户，拒绝写入私有令牌文件")
    try:
        proc = subprocess.run(
            ["icacls", path, "/inheritance:r", "/grant:r", f"{user}:F"],
            capture_output=True, text=True, timeout=10,
        )
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("无法收紧私有令牌文件权限: %s" % exc) from exc
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()[:200]
        raise RuntimeError("无法收紧私有令牌文件权限: %s" % detail)


def write_private_token(path: str, token: str) -> None:
    """原子写入仅当前用户可读的纯文本令牌文件（不是 JSON）。"""
    value = str(token or "").strip()
    if not value:
        raise ValueError("拒绝写入空 token")
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    try:
        try:
            os.remove(tmp)
        except OSError:
            pass
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        os.close(fd)
        restrict_private_file(tmp)
        with open(tmp, "w", encoding="utf-8", newline="") as handle:
            handle.write(value)
        os.replace(tmp, path)
        restrict_private_file(path)
    except Exception:
        for leftover in (tmp, path):
            try:
                os.remove(leftover)
            except OSError:
                pass
        raise


def read_private_token(path: str) -> str:
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read().strip()


def remove_private_token(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass
