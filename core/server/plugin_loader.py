# SPDX-License-Identifier: MIT
"""服务端插件模型装载：与客户端**完全同一条链路**。

服务端不解析模型、不维护自己的模型表，它做的事情和客户端启动时一样：

1. 扫插件目录里的 `plugin.json`；
2. `core.plugin_api.parse_manifest` 校验（同一份校验器）；
3. `core.plugin_registry.contribution_registry.apply_manifest` 应用贡献点
   ——`contributes.models` 由此进 `core/backend/models/registry.py`。

类型从清单来，实例（权重）从 `instance_store` 来，创建走 `ModelFactory.create`，
和本地界面里的「添加自定义模型」是同一份数据、同一段代码。

注意：这里不调用插件的 `on_load` / `plugin.py`（那是 Qt 侧的页面装载）。
"""

from __future__ import annotations

import os
from typing import Dict, List, Optional

from core.backend.models.registry import register_wrapper
from core.plugin_api import parse_manifest
from core.plugin_bootstrap import (bootstrap_manifest_contributions,
                                   iter_plugin_folders, read_manifest_meta)
from core.plugin_registry import contribution_registry

from .backends import StubModel

__all__ = ["bootstrap_manifest_contributions", "builtin_models", "iter_plugin_folders",
           "load_models_from_plugins", "load_server_plugins"]

#: 内置契约桩：不依赖任何插件，用于联调与契约测试
STUB_MODEL_ID = "stub"


def builtin_models() -> int:
    """把内置契约桩注册成模型类型（幂等）；返回本次新增的类型数。"""
    ok = register_wrapper(
        StubModel, STUB_MODEL_ID, img_size=640, weight_path_key=None,
        category=STUB_MODEL_ID, role="plain", roles=["plain"],
        tasks=[], owner="core",
    )
    return 1 if ok else 0


def load_models_from_plugins(plugins_dir: str,
                             only: Optional[List[str]] = None) -> Dict[str, object]:
    """按客户端同一套清单流程装载插件里的模型类型。

    Args:
        plugins_dir: 插件根目录；可用 os.pathsep 分隔多个目录（用户目录在前，
            内置 plugins/ 在后），也可直接传目录列表
        only: 只加载这些插件 id（默认全部）

    Returns:
        {"plugins": [...], "models": [...], "errors": [...]}
    """
    plugins: List[str] = []
    models: List[str] = []
    errors: List[str] = []
    wanted = {str(v).strip() for v in (only or []) if str(v).strip()}

    if isinstance(plugins_dir, (list, tuple)):
        roots = [str(p).strip() for p in plugins_dir if str(p).strip()]
    else:
        roots = [p.strip() for p in str(plugins_dir or "").split(os.pathsep) if p.strip()]
    loaded_ids = set()
    for root in roots:
        for folder in iter_plugin_folders(root):
            plugin_id = os.path.basename(folder.rstrip("\\/"))
            if plugin_id in loaded_ids:
                continue            # 先出现的目录优先（用户插件可覆盖同名内置副本）
            if wanted and plugin_id not in wanted:
                continue
            meta = read_manifest_meta(folder)
            if meta is None:
                errors.append("%s：plugin.json 不是合法 JSON 对象" % plugin_id)
                continue
            manifest, issues = parse_manifest(meta, folder, plugin_id)
            fatal = [i for i in issues if getattr(i, "level", "error") == "error"]
            for issue in issues:
                if getattr(issue, "level", "error") != "error":
                    print("[server] 清单提示 %s.%s：%s"
                          % (plugin_id, getattr(issue, "field", ""), issue.message))
            if fatal:
                errors.append("%s：%s" % (plugin_id, "；".join(i.message for i in fatal[:3])))
                continue
            try:
                handles = contribution_registry.apply_manifest(manifest)
            except Exception as exc:  # noqa: BLE001
                errors.append("%s：应用清单失败（%s）" % (plugin_id, exc))
                continue
            applied = sorted({h.ident for h in handles if getattr(h, "kind", "") == "models"})
            if not applied:
                continue                # 纯界面插件，服务端没有可用模型
            loaded_ids.add(plugin_id)
            plugins.append(plugin_id)
            models.extend(applied)

    if plugins:
        print("[server] 插件模型装载完成：%d 个插件，%d 个类型（%s）"
              % (len(plugins), len(models), ", ".join(sorted(set(models)))))
    for message in errors:
        print("[server] 插件装载失败：%s" % message)
    return {"plugins": plugins, "models": sorted(set(models)), "errors": errors}


def load_server_plugins(plugins_dir: str,
                        only: Optional[List[str]] = None) -> Dict[str, object]:
    """兼容旧名字：等价于 `load_models_from_plugins`。"""
    return load_models_from_plugins(plugins_dir, only=only)
