# SPDX-License-Identifier: MIT
"""客户端维护的「远端服务器列表」+ 实时模型目录。

- 服务器列表：<用户数据根>/runtime_state/remote_servers.json（不写 core.json、不写插件清单）
- 模型缓存：<用户数据根>/cache/remote_models.json（服务器离线时回退，仅作展示）
- 远端模型对外 id：remote:<server_id>:<model_id>

服务器只装插件即可；客户端不必安装服务器那份插件代码，菜单数据全部来自
服务器 /health 返回的 models / details。
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from core.common.app_paths import cache_dir, state_dir

REMOTE_PREFIX = "remote:"
DEFAULT_TOKEN_ENV = "VISIONMIND_REMOTE_TOKEN"
REFRESH_TIMEOUT = 5.0
SERVERS_FILE = "remote_servers.json"
CACHE_FILE = "remote_models.json"


def make_remote_id(server_id: str, model_id: str) -> str:
    sid = str(server_id or "").strip()
    mid = str(model_id or "").strip()
    if not sid or not mid:
        return ""
    return "%s%s:%s" % (REMOTE_PREFIX, sid, mid)


def parse_remote_id(model_id: str) -> Optional[Tuple[str, str]]:
    """remote:<server_id>:<model_id> -> (server_id, model_id)；不是远端 id 返回 None。"""
    text = str(model_id or "").strip()
    if not text.startswith(REMOTE_PREFIX):
        return None
    body = text[len(REMOTE_PREFIX):]
    if ":" not in body:
        return None
    sid, real = body.split(":", 1)
    sid, real = sid.strip(), real.strip()
    if not sid or not real:
        return None
    return sid, real


_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
_URL_ERROR = ("地址不合法：远端地址必须使用 HTTPS（明文 HTTP 仅允许 localhost，"
              "或显式开启 allow_insecure）")


def normalize_base_url(url: str, allow_insecure: bool = False) -> str:
    """规范化远端地址；不合规返回空字符串。

    默认只接受 HTTPS；明文 HTTP 仅允许本机回环地址，或调用方显式传入
    allow_insecure=True（用于可信内网）。带用户名密码、查询串或片段的
    地址一律拒绝。
    """
    text = str(url or "").strip()
    if not re.match(r"^https?://", text, re.IGNORECASE):
        return ""
    try:
        parts = urlsplit(text)
        host = (parts.hostname or "").strip().lower().rstrip(".")
        _ = parts.port  # 端口非法会抛 ValueError
    except ValueError:
        return ""
    if not host or not parts.netloc:
        return ""
    if parts.username or parts.password:
        return ""
    if parts.query or parts.fragment:
        return ""
    scheme = parts.scheme.lower()
    if scheme == "http":
        if host not in _LOCAL_HOSTS and not allow_insecure:
            return ""
    elif scheme != "https":
        return ""
    return text.rstrip("/")


def _slug(name: str) -> str:
    text = re.sub(r"[^0-9A-Za-z_\-]+", "-", str(name or "").strip()).strip("-").lower()
    return text or "server"


def _default_fetch(base_url: str, token: str, timeout: float) -> Dict[str, Any]:
    url = str(base_url).rstrip("/") + "/health"
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    if token:
        req.add_header("Authorization", "Bearer %s" % token)
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        raw = resp.read().decode("utf-8", "replace")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("健康检查返回的不是 JSON 对象")
    return data


class RemoteServerRegistry:
    """服务器登记表 + 目录缓存。线程安全（读多写少）。"""

    def __init__(self, path: Optional[str] = None,
                 cache_path: Optional[str] = None,
                 fetch: Optional[Callable[[str, str, float], Dict[str, Any]]] = None,
                 timeout: float = REFRESH_TIMEOUT):
        self._lock = threading.RLock()
        self._path = path
        self._cache_path = cache_path
        self._fetch = fetch or _default_fetch
        self.timeout = float(timeout)
        self._servers: List[Dict[str, Any]] = []
        self._catalogs: Dict[str, Dict[str, Any]] = {}
        #: 本次进程确认在线的服务器 id（不落盘）。catalog 缓存只是「上次看到的目录」，
        #: 不能当作在线证据——否则重启客户端后停掉的服务器仍会把模型挂进菜单。
        self._verified: set = set()
        self._loaded = False

    # -- 路径 -------------------------------------------------------
    def servers_path(self) -> str:
        return self._path or os.path.join(state_dir(), SERVERS_FILE)

    def cache_path(self) -> str:
        return self._cache_path or os.path.join(cache_dir(), CACHE_FILE)

    # -- 读写 -------------------------------------------------------
    def load(self, force: bool = False) -> List[Dict[str, Any]]:
        with self._lock:
            if self._loaded and not force:
                return [dict(s) for s in self._servers]
            self._servers = self._read_servers()
            self._catalogs = self._read_caches()
            # 磁盘缓存来自上次运行，本次还没探测过：清掉 ok 并标 stale，
            # 保留 models 只用于界面显示「上次看到的目录」。
            for record in self._catalogs.values():
                if record.get("ok"):
                    record["ok"] = False
                    record["stale"] = True
            self._verified = set()
            self._loaded = True
            return [dict(s) for s in self._servers]

    def save(self) -> None:
        with self._lock:
            rows = [dict(s) for s in self._servers]
        target = self.servers_path()
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8") as fp:
                json.dump({"version": 1, "servers": rows}, fp, ensure_ascii=False, indent=2)
        except Exception as exc:  # noqa: BLE001
            print("[RemoteServer] 保存服务器列表失败: %s" % exc)

    def _read_servers(self) -> List[Dict[str, Any]]:
        target = self.servers_path()
        if not os.path.exists(target):
            return []
        try:
            with open(target, "r", encoding="utf-8-sig") as fp:
                data = json.load(fp)
        except Exception as exc:  # noqa: BLE001
            print("[RemoteServer] 读取服务器列表失败: %s" % exc)
            return []
        rows = data.get("servers") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            return []
        out: List[Dict[str, Any]] = []
        seen = set()
        for raw in rows:
            if not isinstance(raw, dict):
                continue
            allow_insecure = bool(raw.get("allow_insecure", False))
            url = normalize_base_url(raw.get("base_url") or raw.get("url") or "",
                                     allow_insecure=allow_insecure)
            if not url:
                continue
            sid = str(raw.get("id") or "").strip() or _slug(url)
            if sid in seen:
                continue
            seen.add(sid)
            out.append({
                "id": sid,
                "name": str(raw.get("name") or sid).strip() or sid,
                "base_url": url,
                "token_env": str(raw.get("token_env") or "").strip(),
                "enabled": bool(raw.get("enabled", True)),
                "allow_insecure": allow_insecure,
                "created_at": float(raw.get("created_at") or time.time()),
            })
        return out

    def _read_caches(self) -> Dict[str, Dict[str, Any]]:
        target = self.cache_path()
        if not os.path.exists(target):
            return {}
        try:
            with open(target, "r", encoding="utf-8-sig") as fp:
                data = json.load(fp)
        except Exception:  # noqa: BLE001
            return {}
        catalogs = data.get("catalogs") if isinstance(data, dict) else None
        if not isinstance(catalogs, dict):
            return {}
        return {str(k): dict(v) for k, v in catalogs.items() if isinstance(v, dict)}

    def _save_caches(self) -> None:
        with self._lock:
            payload = {"version": 1, "catalogs": {k: dict(v) for k, v in self._catalogs.items()}}
        target = self.cache_path()
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8") as fp:
                json.dump(payload, fp, ensure_ascii=False, indent=2)
        except Exception as exc:  # noqa: BLE001
            print("[RemoteServer] 保存模型缓存失败: %s" % exc)

    # -- 登记表 -----------------------------------------------------
    def list(self) -> List[Dict[str, Any]]:
        return self.load()

    def get(self, server_id: str) -> Optional[Dict[str, Any]]:
        sid = str(server_id or "").strip()
        if not sid:
            return None
        for item in self.load():
            if item.get("id") == sid:
                return item
        return None

    def add(self, name: str, base_url: str, token_env: str = "",
            allow_insecure: bool = False) -> Tuple[bool, str, str]:
        label = str(name or "").strip()
        allow_insecure = bool(allow_insecure)
        url = normalize_base_url(base_url, allow_insecure=allow_insecure)
        if not label:
            return False, "服务器名称不能为空", ""
        if not url:
            return False, _URL_ERROR, ""
        with self._lock:
            self.load()
            for item in self._servers:
                if item.get("base_url") == url:
                    return False, "地址 %s 已经登记过了（名称：%s）" % (url, item.get("name")), ""
                if item.get("name") == label:
                    return False, "名称 %s 已经存在，请换一个" % label, ""
            sid = _slug(label)
            base = sid
            counter = 2
            while any(it.get("id") == sid for it in self._servers):
                sid = "%s-%d" % (base, counter)
                counter += 1
            self._servers.append({
                "id": sid, "name": label, "base_url": url,
                "token_env": str(token_env or "").strip(),
                "enabled": True, "allow_insecure": allow_insecure,
                "created_at": time.time(),
            })
        self.save()
        return True, "已添加服务器 %s" % label, sid

    def update(self, server_id: str, **fields: Any) -> Tuple[bool, str]:
        sid = str(server_id or "").strip()
        with self._lock:
            self.load()
            target = None
            for item in self._servers:
                if item.get("id") == sid:
                    target = item
                    break
            if target is None:
                return False, "服务器 %s 不存在" % sid
            if "name" in fields:
                label = str(fields.get("name") or "").strip()
                if not label:
                    return False, "服务器名称不能为空"
                target["name"] = label
            if "allow_insecure" in fields:
                allow = bool(fields.get("allow_insecure"))
                url = normalize_base_url(fields.get("base_url", target.get("base_url", "")),
                                         allow_insecure=allow)
                if not url:
                    return False, _URL_ERROR
                target["base_url"] = url
                target["allow_insecure"] = allow
            elif "base_url" in fields:
                url = normalize_base_url(
                    fields.get("base_url"),
                    allow_insecure=bool(target.get("allow_insecure", False)))
                if not url:
                    return False, _URL_ERROR
                target["base_url"] = url
            if "token_env" in fields:
                target["token_env"] = str(fields.get("token_env") or "").strip()
            if "enabled" in fields:
                target["enabled"] = bool(fields.get("enabled"))
        self.save()
        return True, "已更新服务器 %s" % sid

    def remove(self, server_id: str) -> Tuple[bool, str]:
        sid = str(server_id or "").strip()
        with self._lock:
            self.load()
            before = len(self._servers)
            self._servers = [s for s in self._servers if s.get("id") != sid]
            if len(self._servers) == before:
                return False, "服务器 %s 不存在" % sid
            self._catalogs.pop(sid, None)
        self.save()
        self._save_caches()
        return True, "已移除服务器 %s" % sid

    def enabled_servers(self) -> List[Dict[str, Any]]:
        return [s for s in self.list() if s.get("enabled", True)]

    def token_for(self, server: Dict[str, Any]) -> str:
        env_name = str(server.get("token_env") or "").strip() or DEFAULT_TOKEN_ENV
        return str(os.environ.get(env_name) or "").strip()

    # -- 目录 -------------------------------------------------------
    def catalog(self, server_id: str) -> Dict[str, Any]:
        sid = str(server_id or "").strip()
        with self._lock:
            self.load()
            return dict(self._catalogs.get(sid) or {})

    # -- 状态 -------------------------------------------------------
    def status_of(self, server_id: str) -> Dict[str, Any]:
        """界面用的服务器状态，区分「本次确认在线」与「上次的缓存」。

        catalog 缓存来自磁盘，重启后 load() 会清掉 ok 但保留 offline 的原值，
        界面只看 offline 就会把陈旧缓存显示成「在线」（本机服务端明明没起，
        列表却说在线、按钮却是启动）。这里统一成四种状态：
        online（本次进程刷新成功）、stale（有上次的目录但本次没刷新）、
        offline（本次刷新失败或已被显式标离线）、unknown（没有缓存）。
        """
        sid = str(server_id or "").strip()
        with self._lock:
            self.load()
            state = dict(self._catalogs.get(sid) or {})
            verified = sid in self._verified
        count = len(state.get("models") or [])
        if not state:
            return {"state": "unknown", "count": 0, "verified": False, "error": ""}
        if verified and state.get("ok") and not state.get("offline"):
            status = "online"
        elif state.get("offline"):
            status = "offline"
        elif count:
            status = "stale"
        else:
            status = "unknown"
        return {"state": status, "count": count, "verified": verified,
                "error": str(state.get("error") or "")}

    def mark_offline(self, server_id: str, reason: str = "") -> bool:
        """显式标记离线并落盘缓存。

        本地服务端停止、或服务器被移除时调用：缓存里的 models 保留（界面仍能
        显示「上次看到的目录」），但 ok 清掉、offline 置位，避免继续按在线用。
        """
        sid = str(server_id or "").strip()
        if not sid:
            return False
        with self._lock:
            self.load()
            record = dict(self._catalogs.get(sid) or {})
            if not record:
                return False
            record.update({"ok": False, "offline": True,
                           "error": reason or record.get("error") or "",
                           "checked_at": time.time()})
            self._catalogs[sid] = record
            self._verified.discard(sid)
        self._save_caches()
        return True

    @staticmethod
    def _parse_catalog(data: Dict[str, Any]) -> List[Dict[str, Any]]:
        details = data.get("details")
        items: List[Dict[str, Any]] = []
        if isinstance(details, list) and details:
            for raw in details:
                if not isinstance(raw, dict) or not str(raw.get("id") or "").strip():
                    continue
                items.append({
                    "id": str(raw.get("id")).strip(),
                    "kind": str(raw.get("kind") or "type"),
                    "type": str(raw.get("type") or raw.get("id") or ""),
                    "ready": bool(raw.get("ready", True)),
                    "roles": [str(r) for r in (raw.get("roles") or []) if str(r).strip()],
                    "tasks": [str(t) for t in (raw.get("tasks") or []) if str(t).strip()],
                    "img_size": int(raw.get("img_size") or 640),
                    "reason": str(raw.get("reason") or ""),
                })
            return items
        for mid in data.get("models") or []:
            text = str(mid or "").strip()
            if text:
                items.append({"id": text, "kind": "type", "type": text, "ready": True,
                              "roles": [], "tasks": [], "img_size": 640, "reason": ""})
        return items

    def refresh(self, server_id: Optional[str] = None) -> Dict[str, Any]:
        sid = str(server_id or "").strip()
        targets = self.enabled_servers()
        if sid:
            targets = [s for s in targets if s.get("id") == sid]
            if not targets:
                return {"status": "error", "message": "服务器 %s 不存在或已停用" % sid,
                        "ok": [], "failed": []}
        ok_items: List[Dict[str, Any]] = []
        failed: List[Dict[str, Any]] = []
        if not targets:
            return {"status": "ok", "message": "没有启用中的服务器", "ok": [], "failed": []}

        def one(server: Dict[str, Any]) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]], str]:
            try:
                data = self._fetch(server["base_url"], self.token_for(server), self.timeout)
            except Exception as exc:  # noqa: BLE001
                return server, None, str(exc)
            return server, data, ""

        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(targets))) as pool:
            futures = [pool.submit(one, s) for s in targets]
            for fut in concurrent.futures.as_completed(futures):
                server, data, error = fut.result()
                key = server.get("id")
                if data is None:
                    with self._lock:
                        previous = dict(self._catalogs.get(key) or {})
                    record = dict(previous)
                    record.update({"ok": False, "offline": True, "error": error,
                                   "checked_at": time.time()})
                    with self._lock:
                        self._catalogs[key] = record
                        self._verified.discard(key)
                    failed.append({"id": key, "name": server.get("name"), "error": error})
                    continue
                items = self._parse_catalog(data)
                with self._lock:
                    self._verified.add(key)
                    self._catalogs[key] = {
                        "ok": True, "offline": False, "error": "", "models": items,
                        "version": str(data.get("version") or ""),
                        "plugins": list(data.get("plugins") or []),
                        "checked_at": time.time(),
                    }
                ok_items.append({"id": key, "name": server.get("name"), "count": len(items)})
        self._save_caches()
        message = "刷新完成：%d 台在线，%d 台失败" % (len(ok_items), len(failed))
        if failed:
            message += "（" + "；".join("%s: %s" % (f["name"] or f["id"], f["error"][:80]) for f in failed) + "）"
        return {"status": "ok" if not failed else "partial", "message": message,
                "ok": ok_items, "failed": failed}

    def catalog_models(self, server_id: str) -> List[Dict[str, Any]]:
        return list(self.catalog(server_id).get("models") or [])

    def models(self, role: Optional[str] = None, task: Optional[str] = None,
               ready_only: bool = True, online_only: bool = True) -> List[str]:
        """远端模型 id 列表。

        online_only=True（默认）时只返回「本次运行确认在线」的服务器目录：
        磁盘缓存只是上次看到的快照，不构成在线证据（重启客户端后服务器可能
        已经停了），所以这里只认本次进程 refresh 成功的服务器。
        """
        from core.backend.models.registry import PLACEHOLDER_MODEL_IDS

        want_role = str(role or "").strip()
        want_task = str(task or "").strip()
        result: List[str] = []
        self.load()
        for server in self.enabled_servers():
            sid = server.get("id")
            if online_only and sid not in self._verified:
                continue
            state = self.catalog(sid)
            if online_only and (not state.get("ok") or state.get("offline")):
                continue
            for item in state.get("models") or []:
                # 契约桩不是可用模型：菜单里出现 "stub（服务器名·远端）" 只会误导。
                if str(item.get("id") or "") in PLACEHOLDER_MODEL_IDS:
                    continue
                if ready_only and not item.get("ready", True):
                    continue
                roles = item.get("roles") or []
                tasks = item.get("tasks") or []
                if want_role and roles and want_role not in roles:
                    continue
                if want_task and tasks and want_task not in tasks:
                    continue
                rid = make_remote_id(sid, item.get("id"))
                if rid and rid not in result:
                    result.append(rid)
        return result

    def online_models(self, role: Optional[str] = None,
                      task: Optional[str] = None) -> List[str]:
        """只关心在线服务器的模型 id（语义别名，便于调用点自述意图）。"""
        return self.models(role, task, online_only=True)

    def detail(self, remote_id: str) -> Optional[Dict[str, Any]]:
        parsed = parse_remote_id(remote_id)
        if not parsed:
            return None
        sid, real = parsed
        for item in self.catalog_models(sid):
            if item.get("id") == real:
                merged = dict(item)
                merged["server_id"] = sid
                merged["server_name"] = (self.get(sid) or {}).get("name") or sid
                return merged
        return None

    def label(self, remote_id: str) -> str:
        parsed = parse_remote_id(remote_id)
        if not parsed:
            return str(remote_id or "")
        sid, real = parsed
        server = self.get(sid) or {}
        name = server.get("name") or sid
        state = self.catalog(sid)
        # 本次运行没验证过（stale 缓存）同样算离线，避免菜单标签误导。
        offline = bool(state.get("offline")) or not bool(state.get("ok"))
        suffix = "离线" if offline else "远端"
        return "%s（%s·%s）" % (real, name, suffix)

    def resolve(self, remote_id: str) -> Tuple[Optional[Dict[str, Any]], str, Optional[Dict[str, Any]]]:
        parsed = parse_remote_id(remote_id)
        if not parsed:
            return None, "", None
        sid, real = parsed
        return self.get(sid), real, self.detail(remote_id)

    def snapshot(self) -> Dict[str, Any]:
        return {"servers": self.list(), "catalogs": self.catalog_snapshot()}

    def catalog_snapshot(self) -> Dict[str, Any]:
        with self._lock:
            self.load()
            return {k: dict(v) for k, v in self._catalogs.items()}

    def reset_for_tests(self, path: Optional[str] = None,
                        cache_path: Optional[str] = None) -> None:
        with self._lock:
            if path is not None:
                self._path = path
            if cache_path is not None:
                self._cache_path = cache_path
            self._servers = []
            self._catalogs = {}
            self._loaded = False


remote_servers = RemoteServerRegistry()
