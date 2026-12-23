# SPDX-License-Identifier: MIT
"""模型清单合并层：内置清单（resources/models.json）+ 插件贡献的模型条目。

为什么单独一层
--------------
- 型号元数据随模型插件提供（`contributes.models[].catalog`），启停插件即增减，不写回磁盘；
- 内置清单是磁盘资源，人人可改，默认留空，只作内置扩展位；
- 冲突规则：同 id 只允许一个来源；插件之间重复时先注册者赢，后来者 warn。
"""
import json
import os
from typing import Any, Dict, List, Optional

from core.common.app_paths import resource_root

_manifest_cache = {"path": None, "mtime": None, "data": None}

#: owner -> [descriptor, ...]
_plugin_entries: Dict[str, List[dict]] = {}

#: 插件条目版本号（合并结果缓存失效用）
_revision = 0


def manifest_path() -> str:
    return os.path.join(resource_root(), "resources", "models.json")


def revision() -> int:
    return _revision


def _read_builtin(refresh: bool = False) -> dict:
    path = manifest_path()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {"models": [], "cloud": []}
    if (not refresh and _manifest_cache["path"] == path
            and _manifest_cache["mtime"] == mtime and _manifest_cache["data"] is not None):
        return _manifest_cache["data"]
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        print("[ModelCatalog] 读取内置清单失败: %s" % exc)
        return {"models": [], "cloud": []}
    _manifest_cache.update(path=path, mtime=mtime, data=data)
    return data


def builtin_ids() -> List[str]:
    return [m.get("id") for m in _read_builtin().get("models", []) if m.get("id")]


def register_descriptor(owner: str, descriptor: dict) -> bool:
    """登记插件模型条目。返回是否登记成功（id 与内置或已存在条目冲突则失败）。"""
    global _revision
    mid = (descriptor or {}).get("id")
    if not mid:
        print("[ModelCatalog] 拒绝登记：缺少 id")
        return False
    if mid in builtin_ids():
        print("[ModelCatalog] 跳过模型 %r：已被内置清单占用" % mid)
        return False
    for items in _plugin_entries.values():
        for item in items:
            if item.get("id") == mid:
                print("[ModelCatalog] 跳过模型 %r：已被 %s 占用" % (mid, item.get("_owner", "?")))
                return False
    entry = dict(descriptor)
    entry["_owner"] = owner
    entry.setdefault("plugin", owner)
    _plugin_entries.setdefault(owner, []).append(entry)
    _revision += 1
    return True


def unregister_owner(owner: str) -> int:
    global _revision
    removed = _plugin_entries.pop(owner, [])
    if removed:
        _revision += 1
    return len(removed)


def snapshot(refresh: bool = False) -> dict:
    """合并后的清单（形状与 resources/models.json 一致：models / cloud）。"""
    data = _read_builtin(refresh=refresh)
    models = [dict(m) for m in data.get("models", [])]
    for owner in sorted(_plugin_entries):
        for item in _plugin_entries[owner]:
            clean = {k: v for k, v in item.items() if not k.startswith("_")}
            models.append(clean)
    return {"models": models, "cloud": list(data.get("cloud", []) or [])}


def all_models(refresh: bool = False) -> List[dict]:
    return snapshot(refresh=refresh)["models"]


def get_model(model_id: str) -> Optional[dict]:
    for m in all_models():
        if m.get("id") == model_id:
            return m
    return None


def plugin_model_ids() -> List[str]:
    return [item.get("id") for items in _plugin_entries.values() for item in items if item.get("id")]
