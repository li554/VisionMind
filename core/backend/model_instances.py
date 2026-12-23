# SPDX-License-Identifier: MIT
"""模型实例（model instance）存储。

概念区分：
- 类型（type）：插件清单 contributes.models 的条目，声明 wrapper 类、roles、tasks、
  是否必须外接权重（requireWeights）、权重扩展名白名单等。类型自身可能有内置权重。
- 实例（instance）：用户为某个类型挂的一份具体权重，记录形如
  {"name", "type", "weight_path", "roles", "tasks", "source", "created_at"}。
  roles/tasks 为空列表表示继承类型声明；非空表示覆盖（界面上的"恢复继承"即清空）。

持久化在 core.json 的 custom_models.instances。旧格式（{"interactive": [...],
"auto": [...], ...} 按角色分组的列表）在首次加载时自动迁移：category 映射到具体
类型、role 映射到 roles（auto→example）、tasks 留空继承。迁移失败项保留在
failures 里，供启动提示，不删除用户数据。
"""
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

from core.backend.models.registry import canonical_role

DEFAULT_EXTS = [".pt", ".pth", ".onnx", ".engine", ".safetensors"]

#: 允许的实例名：不含路径分隔符与空白，长度 1-64
_NAME_RE = re.compile(r"^[^\\/:*?\"<>|\s][^\\/:*?\"<>|]{0,63}$")

def _registry() -> Dict[str, dict]:
    from core.backend.models.registry import get_registry
    return get_registry()


def type_ids() -> set:
    """所有已注册模型类型 id（含 requireWeights 类型）。"""
    return set(_registry().keys())


def type_entry(type_id: str) -> Optional[dict]:
    return _registry().get((type_id or "").strip())


def roles_of(entry: dict) -> List[str]:
    """类型声明的角色；旧条目只有 role 单值时折算成列表（统一规范 id）。"""
    if not entry:
        return []
    roles = entry.get("roles")
    raw = ([str(r) for r in roles if r] if isinstance(roles, list) and roles
           else ([str(entry.get("role"))] if entry.get("role") else []))
    return [canonical_role(r) for r in dict.fromkeys(raw)]


def tasks_of(entry: dict) -> List[str]:
    if not entry:
        return []
    tasks = entry.get("tasks")
    return [str(t) for t in tasks if t] if isinstance(tasks, list) else []


def accepted_exts(entry: dict) -> List[str]:
    exts = (entry or {}).get("accepted_exts")
    if isinstance(exts, list) and exts:
        return [str(e).lower() for e in exts]
    return list(DEFAULT_EXTS)


def resolve_type_for_category(category: str) -> Optional[str]:
    """旧格式迁移用：按 category 找第一个注册类型的 model_type。"""
    category = (category or "").strip()
    if not category:
        return None
    for model_type, info in _registry().items():
        if info.get("category") == category:
            return model_type
    return None


def _clean_list(value) -> List[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    return [str(v).strip() for v in value if str(v).strip()]


def _clean_roles(value) -> List[str]:
    """角色列表清洗 + 归一（auto -> example），去重保序。"""
    return [canonical_role(r) for r in dict.fromkeys(_clean_list(value))]


def _role_exists(role_id: str) -> bool:
    try:
        from core import model_api
        return model_api.has_role(canonical_role(role_id))
    except Exception:  # noqa: BLE001
        return True


def _task_exists(task_id: str) -> bool:
    try:
        from core.common import task_registry
        # normalize 永不返回 None（未知任务回落默认），用它校验会让任何字符串都通过；
        # 这里必须先 canonical 再 get，未知任务才真的被拒。
        tid = task_registry.canonical_task_id(task_id)
        return bool(tid) and task_registry.task_registry.get(tid) is not None
    except Exception:  # noqa: BLE001
        return True


class InstanceStore:
    """实例表：进程内唯一，load() 幂等，写操作即时落盘。"""

    def __init__(self):
        self._lock = threading.RLock()
        self._instances: Dict[str, dict] = {}
        self._loaded = False
        self._failures: List[dict] = []

    # ---- 载入与迁移 ------------------------------------------------
    def load(self, force: bool = False) -> List[dict]:
        with self._lock:
            if self._loaded and not force:
                return list(self._failures)
            from core.backend.path_resolver import get_custom_models_value
            raw = get_custom_models_value()
            instances, failures, migrated = self._migrate(raw)
            self._instances = instances
            self._failures = failures
            self._loaded = True
            if migrated:
                try:
                    self._write(instances)
                except Exception as exc:  # noqa: BLE001
                    print(f"[ModelInstance] 迁移写入失败（下次启动重试）: {exc}")
            return list(failures)

    def _migrate(self, raw: dict) -> Tuple[Dict[str, dict], List[dict], bool]:
        instances: Dict[str, dict] = {}
        failures: List[dict] = []
        migrated = False
        if not isinstance(raw, dict):
            return instances, failures, False
        rows = raw.get("instances")
        if isinstance(rows, list):
            for rec in rows:
                if not isinstance(rec, dict):
                    continue
                name = str(rec.get("name", "")).strip()
                if not name:
                    continue
                record = dict(rec)
                record.setdefault("type", "")
                record.setdefault("weight_path", "")
                record.setdefault("roles", [])
                record.setdefault("tasks", [])
                record.setdefault("source", "user")
                instances[name] = record
            return instances, failures, False
        # 旧格式：role -> [{name, category, weight_path}]
        for role, items in raw.items():
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                name = str(item.get("name", "")).strip()
                category = str(item.get("category", "")).strip()
                weight_path = str(item.get("weight_path", "")).strip()
                if not name or not category:
                    continue
                migrated = True
                type_id = resolve_type_for_category(category)
                if not type_id:
                    failures.append({
                        "name": name,
                        "type": category,
                        "error": "找不到该类别对应的模型类型（对应 models_* 插件未启用？）",
                    })
                    continue
                instances[name] = {
                    "name": name,
                    "type": type_id,
                    "weight_path": weight_path,
                    "roles": [canonical_role(role)],
                    "tasks": [],
                    "source": "user",
                    "created_at": item.get("created_at", ""),
                }
        return instances, failures, migrated

    # ---- 查询 ------------------------------------------------------
    def get(self, name: str) -> Optional[dict]:
        self.load()
        return self._instances.get((name or "").strip())

    def list(self) -> List[dict]:
        self.load()
        with self._lock:
            return [dict(rec) for rec in self._instances.values()]

    def names(self) -> List[str]:
        return [rec["name"] for rec in self.list()]

    def by_type(self, type_id: str) -> List[dict]:
        return [rec for rec in self.list() if rec.get("type") == type_id]

    def by_role(self, role_id: str) -> List[dict]:
        role_id = canonical_role(role_id)
        out = []
        for rec in self.list():
            roles = self.roles_for(rec["name"])
            if role_id in roles:
                out.append(rec)
        return out

    def roles_for(self, name: str) -> List[str]:
        rec = self.get(name)
        if not rec:
            return []
        roles = _clean_list(rec.get("roles"))
        return roles or roles_of(type_entry(rec.get("type", "")))

    def tasks_for(self, name: str) -> List[str]:
        rec = self.get(name)
        if not rec:
            return []
        tasks = _clean_list(rec.get("tasks"))
        return tasks or tasks_of(type_entry(rec.get("type", "")))

    def failures(self) -> List[dict]:
        self.load()
        return list(self._failures)

    def orphans(self) -> List[dict]:
        """类型未注册（对应模型插件未启用/已卸载）的实例。

        这些记录仍保留在 core.json，重装插件后会自动恢复可用；返回副本并
        附带 missing_type=True，供启动提示与资源面板展示，避免用户以为
        模型已经丢了。
        """
        out = []
        for rec in self.list():
            if type_entry(rec.get("type", "")) is None:
                item = dict(rec)
                item["missing_type"] = True
                out.append(item)
        return out

    def orphans_by_type(self) -> Dict[str, List[str]]:
        """类型 id -> 该类型下已不可用的实例名列表。"""
        grouped: Dict[str, List[str]] = {}
        for rec in self.orphans():
            grouped.setdefault(str(rec.get("type", "")), []).append(str(rec.get("name", "")))
        return grouped

    # ---- 写入 ------------------------------------------------------
    def add(self, name: str, type_id: str, weight_path: str,
            roles: Optional[List[str]] = None, tasks: Optional[List[str]] = None,
            source: str = "user", check_path: bool = True) -> Tuple[bool, str]:
        """添加实例。roles/tasks 为空表示继承类型声明。"""
        self.load()
        name = (name or "").strip()
        type_id = (type_id or "").strip()
        weight_path = (weight_path or "").strip()

        if not name:
            return False, "模型名称不能为空"
        if not _NAME_RE.match(name):
            return False, f"模型名称不合法（不能含路径分隔符、空白或 < > : \" | ? *）: {name}"
        entry = type_entry(type_id)
        if entry is None:
            available = "、".join(sorted(type_ids())) or "无"
            return False, f"未知模型类型: {type_id}；可用类型: {available}"
        with self._lock:
            if name in self._instances:
                return False, f"模型名称 '{name}' 已存在（与已有实例重名）"
            if name in type_ids():
                return False, f"模型名称 '{name}' 与内置模型类型同名，请换一个名字"
            if not weight_path:
                return False, "权重文件路径不能为空"
            if check_path and not os.path.exists(weight_path):
                return False, f"权重文件不存在: {weight_path}"
            ext = os.path.splitext(weight_path)[1].lower()
            exts = accepted_exts(entry)
            if ext and ext not in exts:
                return False, f"权重扩展名 {ext} 不受该类型支持；可用: {', '.join(exts)}"
            role_list = _clean_roles(roles) or roles_of(entry)
            if not role_list:
                return False, "该模型类型未声明角色，请至少指定一个角色"
            unknown_roles = [r for r in role_list if not _role_exists(r)]
            if unknown_roles:
                return False, f"未知角色: {unknown_roles}"
            task_list = _clean_list(tasks) or tasks_of(entry)
            unknown_tasks = [t for t in task_list if not _task_exists(t)]
            if unknown_tasks:
                return False, f"未知任务类型: {unknown_tasks}"

            record = {
                "name": name,
                "type": type_id,
                "weight_path": weight_path,
                "roles": role_list,
                "tasks": task_list,
                "source": source or "user",
                "created_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }
            previous = {k: dict(v) for k, v in self._instances.items()}
            self._instances[name] = record
            try:
                self._write(self._instances)
            except Exception as exc:  # noqa: BLE001
                self._instances = previous
                return False, f"保存配置失败: {exc}"
            return True, ""

    def update(self, name: str, weight_path: Optional[str] = None,
               roles: Optional[List[str]] = None,
               tasks: Optional[List[str]] = None) -> Tuple[bool, str]:
        """修改实例；roles/tasks 传 None 保持不变，传 [] 表示恢复继承。"""
        self.load()
        with self._lock:
            rec = self._instances.get((name or "").strip())
            if rec is None:
                return False, f"模型实例不存在: {name}"
            new = dict(rec)
            if weight_path is not None:
                wl = weight_path.strip()
                if not wl:
                    new["weight_path"] = ""
                elif not os.path.exists(wl):
                    return False, f"权重文件不存在: {wl}"
                else:
                    new["weight_path"] = wl
            if roles is not None:
                role_list = _clean_roles(roles)
                unknown = [r for r in role_list if not _role_exists(r)]
                if unknown:
                    return False, f"未知角色: {unknown}"
                new["roles"] = role_list
            if tasks is not None:
                task_list = _clean_list(tasks)
                unknown = [t for t in task_list if not _task_exists(t)]
                if unknown:
                    return False, f"未知任务类型: {unknown}"
                new["tasks"] = task_list
            previous = dict(rec)
            self._instances[rec["name"]] = new
            try:
                self._write(self._instances)
            except Exception as exc:  # noqa: BLE001
                self._instances[rec["name"]] = previous
                return False, f"保存配置失败: {exc}"
            return True, ""

    def remove(self, name: str) -> Tuple[bool, str]:
        self.load()
        with self._lock:
            key = (name or "").strip()
            if key not in self._instances:
                return False, f"模型实例不存在: {name}"
            previous = dict(self._instances[key])
            self._instances.pop(key, None)
            try:
                self._write(self._instances)
            except Exception as exc:  # noqa: BLE001
                self._instances[key] = previous
                return False, f"保存配置失败: {exc}"
            return True, ""

    def replace_all(self, records: List[dict]) -> Tuple[bool, str]:
        """整体替换（测试/导入用），仍落盘。"""
        self.load()
        with self._lock:
            previous = {k: dict(v) for k, v in self._instances.items()}
            self._instances = {r["name"]: dict(r) for r in records if r.get("name")}
            try:
                self._write(self._instances)
            except Exception as exc:  # noqa: BLE001
                self._instances = previous
                return False, f"保存配置失败: {exc}"
            return True, ""

    def set_records(self, records: List[dict]) -> Tuple[bool, str]:
        """只替换内存中的实例表，**不落盘**。

        供远端服务端用：`--core-config` 指向的那份 core.json 是"借来的实例表"，
        服务端不应改写它（更不该改本机那份）。
        """
        self.load()
        with self._lock:
            self._instances = {r["name"]: dict(r) for r in records if r.get("name")}
            self._loaded = True
            return True, ""

    def reset_for_tests(self):
        with self._lock:
            self._instances = {}
            self._failures = []
            self._loaded = False

    def _write(self, instances: Dict[str, dict]):
        from core.backend.path_resolver import save_custom_models_value
        rows = list(instances.values())
        save_custom_models_value({"instances": rows})


#: 全局单例
instance_store = InstanceStore()
