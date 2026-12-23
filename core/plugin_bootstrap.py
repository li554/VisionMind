# SPDX-License-Identifier: MIT
"""按 `plugin.json` 清单把插件贡献补登记到各注册表。

这里只依赖清单解析（`core.plugin_api`）与贡献注册表（`core.plugin_registry`），
不 import 任何服务端、模型或 Qt 模块，因此客户端、服务端、MCP 与测试都能直接调用。

典型用途：服务端/MCP 进程不跑 Qt 插件管理器，启动时用它把 `contributes.formats`
等贡献点补上；重复调用是幂等的。
"""

from __future__ import annotations

import json
import os
from typing import Dict, List, Optional

from core.plugin_api import parse_manifest
from core.plugin_registry import contribution_registry

__all__ = ["bootstrap_manifest_contributions", "iter_plugin_folders", "read_manifest_meta"]


def iter_plugin_folders(plugins_dir: str) -> List[str]:
    """列出插件目录下所有含 plugin.json 的子目录（按名字排序）。"""
    if not plugins_dir or not os.path.isdir(plugins_dir):
        return []
    folders: List[str] = []
    for name in sorted(os.listdir(plugins_dir)):
        if name.startswith(".") or name == "__pycache__":
            continue
        folder = os.path.join(plugins_dir, name)
        if os.path.isdir(folder) and os.path.isfile(os.path.join(folder, "plugin.json")):
            folders.append(folder)
    return folders


def read_manifest_meta(folder: str) -> Optional[dict]:
    """读 `folder/plugin.json`；不是合法 JSON 对象时返回 None。"""
    path = os.path.join(folder, "plugin.json")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception:  # noqa: BLE001
        return None
    return data if isinstance(data, dict) else None


def _default_plugins_dir() -> str:
    """仓库根下的 `plugins/`（core/plugin_bootstrap.py 的上两级）。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "plugins")


def bootstrap_manifest_contributions(kinds: Optional[List[str]] = None,
                                     plugins_dir: Optional[str] = None) -> Dict[str, object]:
    """把插件清单里的贡献点补登记到注册表（幂等）。

    Args:
        kinds: 只应用这些贡献点（如 `("formats",)`）；留空表示全部
        plugins_dir: 插件根目录；留空用仓库根下的 `plugins/`

    Returns:
        {"plugins": [...], "applied": [...], "errors": [...]}
    """
    plugins_dir = plugins_dir or _default_plugins_dir()
    wanted = {str(k).strip() for k in (kinds or []) if str(k).strip()}
    plugins: List[str] = []
    applied: List[str] = []
    errors: List[str] = []

    for folder in iter_plugin_folders(plugins_dir):
        plugin_id = os.path.basename(folder.rstrip("\\/"))
        meta = read_manifest_meta(folder)
        if meta is None:
            continue
        if wanted:
            contribs = meta.get("contributes") or {}
            filtered = {k: v for k, v in contribs.items() if k in wanted}
            if not filtered:
                continue
            meta = dict(meta)
            meta["contributes"] = filtered
        manifest, issues = parse_manifest(meta, folder, plugin_id)
        fatal = [i for i in issues if getattr(i, "level", "error") == "error"]
        if fatal:
            errors.append("%s：%s" % (plugin_id, "；".join(i.message for i in fatal[:3])))
            continue
        try:
            handles = contribution_registry.apply_manifest(manifest)
        except Exception as exc:  # noqa: BLE001
            errors.append("%s：应用清单失败（%s）" % (plugin_id, exc))
            continue
        idents = sorted({h.ident for h in handles
                         if not wanted or getattr(h, "kind", "") in wanted})
        if not idents:
            continue
        plugins.append(plugin_id)
        applied.extend(idents)

    return {"plugins": plugins, "applied": sorted(set(applied)), "errors": errors}
