# SPDX-License-Identifier: MIT
"""LLM Base URL 归一化与校验（配置界面、提供商存储、LLM 客户端共用）。

为什么需要：用户粘贴地址时常带多余字符——漏写 IPv6 起始方括号的
`http://::1]`、端口后多一个 `]`、带反引号/尖括号、误把完整的
`/chat/completions` 端点当 base_url。openai/httpx 在构造客户端时直接抛
`httpx.InvalidURL: Invalid port: ':1]'`，而侧栏初始化没有兜底，异常一路
冒到 Qt 槽函数，程序看起来「闪退」。

本模块的策略是「能修就修，修不好给一句人话错误」：
- `normalize_base_url(url)` 返回 `(可用地址, 错误信息)`；错误信息为空表示合法。
- 空字符串是合法输入（表示沿用默认地址），返回 `("", "")`。
"""
from __future__ import annotations

import ipaddress
import os
import re
from urllib.parse import urlsplit

_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]*://")
_VALID_SCHEMES = {"http", "https"}
_CLEAN_CHARS = " \t\r\n`'\"<>"


def _clean(text) -> str:
    """去空白、包裹用的引号/反引号/尖括号（这些字符不可能出现在合法 URL 里）。"""
    return str(text or "").strip().strip(_CLEAN_CHARS).strip()


def _repair_authority(authority: str) -> str:
    """尽力修复 userinfo 之外的主机/端口写法；修不动就原样返回交给校验。"""
    auth = authority.strip()
    if not auth:
        return auth

    # 1) [addr] / [addr]:port —— 结尾多一个 ]（如 [::1]:8000]）
    if auth.startswith("["):
        end = auth.find("]")
        if end < 0:
            return f"[{auth[1:]}]"
        host = auth[1:end]
        tail = auth[end + 1:]
        if not tail:
            return f"[{host}]"
        if not tail.startswith(":"):
            return auth
        port = tail[1:].strip().rstrip("]")
        if port.isdigit():
            return f"[{host}]:{port}"
        return auth

    # 2) 漏写起始方括号的 IPv6：::1] / ::1 / fe80::1
    if "]" in auth or auth.count(":") >= 2:
        candidate = auth.replace("[", "").replace("]", "").strip()
        try:
            ipaddress.IPv6Address(candidate)
            return f"[{candidate}]"
        except ValueError:
            pass
        # 3) 上面失败时按 host:port 拆一次，主机是 IPv6 就补方括号
        host, sep, port = candidate.rpartition(":")
        if sep and port.isdigit():
            try:
                ipaddress.IPv6Address(host)
                return f"[{host}]:{port}"
            except ValueError:
                return f"{host}:{port}"
    return auth


def normalize_base_url(url) -> tuple[str, str]:
    """归一化 LLM Base URL。

    Returns:
        (normalized, error)：error 为空表示可用；输入为空时返回 ("", "")。
    """
    raw = _clean(url)
    if not raw:
        return "", ""

    if not _SCHEME_RE.match(raw):
        # 用户常只填 host:port/v1，缺协议头；本地服务默认 http
        raw = "http://" + raw.lstrip("/")

    scheme, _, rest = raw.partition("://")
    scheme = scheme.lower()
    if scheme not in _VALID_SCHEMES:
        return "", f"Base URL 只支持 http/https，当前是「{scheme}」"

    # openai SDK 会自己拼 /chat/completions，误填完整端点时去掉后缀
    rest = rest.rstrip("/")
    rest = re.sub(r"/chat/completions$", "", rest, flags=re.IGNORECASE)
    rest = rest.rstrip("/")

    m = re.match(r"^([^/?#]*)(.*)$", rest, re.S)
    authority, tail = m.group(1), m.group(2)
    # 路径里孤零零的结尾方括号（http://host:8000/v1]）也是常见粘贴错误
    if tail.endswith("]") and "[" not in tail:
        tail = tail[:-1].rstrip("/")
    if not authority:
        return "", "Base URL 缺少主机名；示例：http://127.0.0.1:8000/v1"

    full = f"{scheme}://{_repair_authority(authority)}{tail}"
    try:
        parts = urlsplit(full)
        _ = parts.hostname
        _ = parts.port  # 端口非法时这里抛 ValueError
    except ValueError as exc:
        return "", (f"Base URL 无法解析（{exc}）；"
                    "示例：http://127.0.0.1:8000/v1 或 http://[::1]:8000/v1")
    if not parts.hostname:
        return "", "Base URL 缺少主机名；示例：http://127.0.0.1:8000/v1"
    if any(ch.isspace() for ch in full):
        return "", "Base URL 不能包含空格"
    return full, ""


def base_url_error(url) -> str:
    """校验 Base URL；合法返回空串，否则返回可直接展示的错误说明。"""
    return normalize_base_url(url)[1]


# ---------------------------------------------------------------------------
# 代理环境变量
# ---------------------------------------------------------------------------
# httpx 0.28 在构造 Client 时把 NO_PROXY 的每个条目改写成 `all://*<entry>`，
# 带方括号的 IPv6（Windows 上很常见的 `[::1]`）会变成 `all://*[::1]`，
# URLPattern 直接抛 `InvalidURL: Invalid port: ':1]'`。openai SDK 在构造客户端
# 时就踩到这条路径——即使用户的 base_url 完全正确，点开 AI 侧栏也会崩。
# 修复方式：把 `[::1]` 还原成 httpx 认识的裸 IPv6 `::1`，其余条目原样保留。


def _normalize_no_proxy_entry(entry: str) -> str | None:
    """返回可被 httpx 解析的等价条目；无法修复时返回 None（丢弃）。"""
    text = (entry or "").strip()
    if not text:
        return None
    if text == "*" or "://" in text:
        return text
    if text.startswith("["):
        end = text.find("]")
        if end < 0:
            return None
        try:
            ipaddress.IPv6Address(text[1:end])
        except ValueError:
            return None
        # httpx 无法表达 "[v6]:port" 形式（会拼成 all://*[::1]:8000 而崩），
        # 丢掉端口只保留主机：本地 IPv6 全部直连，比让客户端构造失败安全
        return text[1:end]
    return text


def sanitize_proxy_env() -> dict[str, str]:
    """就地修正 NO_PROXY / no_proxy 中 httpx 解析不了的条目。

    Returns:
        {变量名: 原始值}，仅包含确实被修改过的变量（便于启动日志说明）。
    """
    changed_vars: dict[str, str] = {}
    for name in ("NO_PROXY", "no_proxy"):
        raw = os.environ.get(name)
        if not raw:
            continue
        entries: list[str] = []
        seen: set[str] = set()
        changed = False
        for part in raw.split(","):
            norm = _normalize_no_proxy_entry(part)
            if norm is None or norm != part.strip():
                changed = True
            if norm is None:
                continue
            key = norm.lower()
            if key in seen:  # 例如 `[::1]` 归一化后与已有的 `::1` 重复
                changed = True
                continue
            seen.add(key)
            entries.append(norm)
        if changed:
            os.environ[name] = ",".join(entries)
            changed_vars[name] = raw
    return changed_vars


_PROXY_ENV_NAMES = (
    "HTTP_PROXY", "http_proxy", "HTTPS_PROXY", "https_proxy",
    "ALL_PROXY", "all_proxy",
)


def _parse_windows_proxy_server(raw: str) -> tuple[str, str]:
    """解析注册表 ProxyServer：普通 ``host:port`` 或 ``http=...;https=...``。"""
    text = str(raw or "").strip()
    if not text:
        return "", ""
    if "=" in text:
        mapping = {}
        for item in text.split(";"):
            name, sep, value = item.partition("=")
            if sep and name.strip() and value.strip():
                mapping[name.strip().lower()] = value.strip()
        http = mapping.get("http") or mapping.get("https") or ""
        https = mapping.get("https") or http
    else:
        http = https = text

    def with_scheme(value: str) -> str:
        value = value.strip()
        if not value:
            return ""
        return value if "://" in value else "http://" + value

    return with_scheme(http), with_scheme(https)


def _windows_no_proxy(override: str) -> str:
    """把 Windows ProxyOverride 转成 httpx 可用的 NO_PROXY，并保留本地直连。"""
    entries = ["localhost", "127.0.0.1", "::1"]
    seen = set(entries)
    for token in re.split(r"[;,]", str(override or "")):
        text = token.strip()
        if not text or text.startswith("<"):
            continue
        if text == "*":
            return "*"
        if text.startswith("*."):
            text = "." + text[2:]
        if "*" in text:
            continue
        if text.startswith(".") and text not in seen:
            seen.add(text)
            entries.append(text)
        elif text.lower() not in {e.lower() for e in seen}:
            seen.add(text.lower())
            entries.append(text)
    return ",".join(entries)


def _read_windows_system_proxy() -> tuple[str, str, str]:
    """读取当前用户 Internet Settings 的静态代理设置（PAC 不展开）。"""
    if os.name != "nt":
        return "", "", ""
    try:
        import winreg
        key_path = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings"
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path) as key:
            enabled = winreg.QueryValueEx(key, "ProxyEnable")[0]
            try:
                server = winreg.QueryValueEx(key, "ProxyServer")[0]
            except OSError:
                server = ""
            try:
                override = winreg.QueryValueEx(key, "ProxyOverride")[0]
            except OSError:
                override = ""
    except OSError:
        return "", "", ""
    if not enabled or not str(server or "").strip():
        return "", "", ""
    http, https = _parse_windows_proxy_server(str(server))
    return http, https, _windows_no_proxy(str(override or ""))


def apply_system_proxy() -> dict[str, str]:
    """没有显式代理环境变量时，为当前进程启用操作系统静态代理。

    httpx/OpenAI SDK 不会读取 Windows 系统代理；只在从 IDE/快捷方式启动、
    且进程未继承 HTTP_PROXY 时补读注册表。已设置任意代理环境变量时完全不介入。
    """
    if any(os.environ.get(name, "").strip() for name in _PROXY_ENV_NAMES):
        return {}
    http, https, no_proxy = _read_windows_system_proxy()
    if not http:
        return {}
    applied = {}
    for name, value in (("HTTP_PROXY", http), ("http_proxy", http),
                        ("HTTPS_PROXY", https or http), ("https_proxy", https or http)):
        os.environ[name] = value
        applied[name] = value
    if no_proxy and not any(os.environ.get(n) for n in ("NO_PROXY", "no_proxy")):
        os.environ["NO_PROXY"] = no_proxy
        os.environ["no_proxy"] = no_proxy
        applied["NO_PROXY"] = no_proxy
    return applied
