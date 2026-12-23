# SPDX-License-Identifier: MIT
"""界面知识查询服务（agent scope）。

`ui.list` / `ui.search` / `ui.describe` / `ui.dialog_steps` / `ui.rescan` / `ui.coverage`：
agent 用它回答「这个软件有什么按钮 / 对话框 / 导航页 / 快捷键」「某个对话框里的字段顺序」
「这个插件是干什么的、界面扫到了多少」。

查询统一走 `core/agent/ui_merge.py` 的三层合并视图（动作 > 手写声明 > 页面扫描 > 源码扫描），
因此同一个按钮既能看到界面文案，也能拿到可精确调用的 action。
"""

from typing import Any, Dict

from core.common.action_registry import action

_KIND_ENUM = ["nav", "plugin", "dialog", "panel", "button", "shortcut", "tool", "input", "option", "label", "menu"]


class UiGuideService:
    """界面元素检索与详解（只读）。"""

    def __init__(self, main_window=None):
        self._main_window = main_window

    @action("ui.list",
            description="列出软件界面构成：导航页、插件、对话框、面板、按钮、快捷键的数量与导航页清单",
            category="界面", scope="agent", read_only=True,
            params={"kind": {"type": "str",
                             "enum": _KIND_ENUM,
                             "description": "只列某一类；留空=全部"}})
    def list_elements(self, kind: str = "") -> Dict[str, Any]:
        from core.agent import ui_merge
        merged = ui_merge.merge_knowledge(self._main_window)
        wanted = (kind or "").strip()
        if not wanted:
            navs = [{"id": item["id"], "title": item["title"]}
                    for item in merged if item.get("kind") == "nav"]
            return {"status": "ok", "counts": ui_merge.counts(self._main_window),
                    "navs": navs, "total": len(merged),
                    "sources": ui_merge.coverage(self._main_window)["sources"],
                    "hint": ("页面的按钮、菜单与快捷键在该页第一次打开后才有控件树可扫；"
                             "要查某页的元素，先切到该页（nav.switch_to）再 ui.search")}
        items = [item for item in merged if item.get("kind") == wanted]
        payload: Dict[str, Any] = {"status": "ok", "kind": wanted, "count": len(items)}
        if len(items) > 30:
            # 快捷键/控件这类大类一次可能有几十条，整表回传会撑爆工具结果预算：
            # 只给分组计数与前几条样例，细节让 agent 用 ui.search 精确查。
            groups: Dict[str, int] = {}
            for item in items:
                key = str(item.get("extra", {}).get("source_kind") or item.get("source") or "other")
                groups[key] = groups.get(key, 0) + 1
            payload["groups"] = groups
            payload["sample"] = items[:8]
            payload["hint"] = ("条目较多，用 ui.search(query=..., kind=%r) 精确查；"
                               "样例只展示前 8 条" % wanted)
        else:
            payload["items"] = items
        return payload

    @action("ui.search",
            description="按自然语言查软件界面元素（按钮在哪、某个对话框叫什么、某个插件是干什么的）",
            category="界面", scope="agent", read_only=True,
            params={
                "query": {"type": "str", "required": True,
                          "description": "要找的界面元素，如 安装插件、导出、关键点"},
                "kind": {"type": "str",
                         "enum": _KIND_ENUM,
                         "description": "限定种类；留空=全部"},
                "limit": {"type": "int", "default": 10, "description": "返回条数上限"},
            })
    def search(self, query: str = "", kind: str = "", limit: int = 10) -> Dict[str, Any]:
        from core.agent import ui_merge
        items = ui_merge.search(query, kind=kind, limit=limit, main_window=self._main_window)
        result: Dict[str, Any] = {"status": "ok", "query": query, "count": len(items),
                                  "items": items}
        if not items:
            result["hint"] = ("没有命中。若它属于某个还没打开的页面（如标注页的右栏），"
                              "先用 nav.switch_to 切到该页再查一次")
        return result

    @action("ui.describe",
            description="查看某个界面元素的详情（id 可来自 ui.search；action: 开头的给出动作完整参数，dialog: 开头的给出对话框字段顺序）",
            category="界面", scope="agent", read_only=True,
            params={"id": {"type": "str", "required": True,
                           "description": "元素 id，如 plugin:annotation、dialog:addcustommodeldialog 或 action:annotation.save_current"}})
    def describe(self, id: str = "") -> Dict[str, Any]:
        from core.agent import ui_merge
        info = ui_merge.describe(id, main_window=self._main_window)
        if not info:
            return {"status": "error",
                    "message": "未找到界面元素 %r；可用 ui.search 先检索" % id}
        info["status"] = "ok"
        return info

    @action("ui.dialog_steps",
            description="列出某个对话框里的字段与按钮顺序（不需要打开对话框：源码静态扫描得到）",
            category="界面", scope="agent", read_only=True,
            params={"name": {"type": "str",
                             "description": "对话框名或类名，如 添加自定义模型、SmartParameterDialog；留空=列出全部对话框"}})
    def dialog_steps(self, name: str = "") -> Dict[str, Any]:
        from core.common import dialog_scan
        dialog_scan.ensure_dialog_scan()
        query = (name or "").strip()
        if not query:
            items = dialog_scan.dialogs()
            return {"status": "ok", "count": len(items),
                    "dialogs": [{"title": item["title"], "class": item["class"],
                                 "step_count": item["step_count"]} for item in items]}
        info = dialog_scan.dialog_steps(query)
        if not info.get("steps"):
            return {"status": "error",
                    "message": "未找到对话框 %r" % query,
                    "dialogs": info.get("dialogs") or [item["title"] for item in dialog_scan.dialogs()]}
        info["status"] = "ok"
        return info

    @action("ui.rescan",
            description="重新扫描插件页面控件（改了界面或按钮文字后用）；留空=扫描全部已构建页面",
            category="界面", scope="agent", read_only=True,
            params={"page": {"type": "str",
                             "description": "页面 objectName 或显示名；留空=全部"}})
    def rescan(self, page: str = "") -> Dict[str, Any]:
        from core.common import ui_scanner
        wanted = (page or "").strip()
        reports = []
        interfaces = getattr(self._main_window, "_plugin_interfaces", None) or {}
        for widget, info in list(interfaces.items()):
            title = info[1] if len(info) > 1 else ""
            key = ""
            try:
                key = widget.objectName()
            except Exception:  # noqa: BLE001
                key = ""
            if wanted and wanted not in {key, str(title)}:
                continue
            report = ui_scanner.ensure_scanned(widget, page_title=title, page_key=key, force=True)
            if report is not None:
                reports.append(report.to_dict())
        return {"status": "ok", "pages": reports, "count": len(reports),
                "message": "已重扫 %d 个页面" % len(reports)}

    @action("ui.coverage",
            description="报告界面知识的覆盖情况：四个来源各多少条、合并掉多少、每页跳过了多少、有哪些插件摘要",
            category="界面", scope="agent", read_only=True,
            params={"plugin_id": {"type": "str",
                                  "description": "只看某个插件的摘要条目；留空=全部"}})
    def coverage(self, plugin_id: str = "") -> Dict[str, Any]:
        from core.agent import ui_merge
        from core.common import ui_scanner
        merged = ui_merge.merge_knowledge(self._main_window)
        stats = ui_merge.coverage(self._main_window)
        plugins = [item for item in merged if item.get("kind") == "plugin"]
        if (plugin_id or "").strip():
            plugins = [item for item in plugins
                       if item.get("id") == "plugin:%s" % plugin_id.strip()]
        reports = {key: report.to_dict() for key, report in ui_scanner.last_reports().items()}
        skipped: Dict[str, int] = {}
        for report in reports.values():
            for reason, count in (report.get("skipped") or {}).items():
                skipped[reason] = skipped.get(reason, 0) + int(count)
        hint = stats.get("hint", "")
        if not stats.get("sources", {}).get("runtime"):
            hint = ("还没有扫描到任何页面控件：页面可能尚未构建（懒加载页首次显示时才扫），"
                    "可先用 nav.switch_to 打开再调 ui.rescan")
        else:
            hint = ("要看某一页是否被扫到：查 pages 里该页的 count/items 是否非空、"
                    "skipped 是否只有 duplicate；新加的控件没出现就先 ui.rescan 再查。"
                    + ((" " + hint) if hint else ""))
        return {
            "status": "ok",
            "summary": {"counts": stats.get("by_kind", {}), "total": stats.get("merged_total", 0)},
            "sources": stats.get("sources", {}),
            "source_labels": stats.get("source_labels", {}),
            "raw_total": stats.get("raw_total", 0),
            "merged_away": stats.get("merged_away", 0),
            "scanned_pages": stats.get("scanned_pages", 0),
            "pages": reports,
            "skipped": skipped,
            "plugins": plugins,
            "hint": hint,
        }
