# SPDX-License-Identifier: MIT
"""工具能力索引 — 全量 agent action 的确定性混合检索（BM25 + 字段加权）。

解决的核心问题
--------------
旧实现（lru 窗口策略）暴露哪些工具，取决于两张**人工维护**的表：
``_DOMAIN_KEYWORDS``（分类触发词）和 ``INTERFACE_CATEGORIES``（界面默认分类）。
分类词表没覆盖的说法（如「添加为示例」「基于示例标注整张图」「抠出左上角窗户」）
会让语义上完全正确的工具**连候选集都进不去**，Agent 只能靠 search_tools /
activate_tools 绕路，甚至直接失败。白名单只是补少数工具，不改变这套机制。

本模块把「工具可见性」从人工规则改为**单一口径的检索问题**：

1. **单一事实源**：索引直接从 ActionRegistry 构建（全部 scope=agent 的工具），
   不需要任何人工词表；新增插件/action 自动纳入。
2. **全量检索**：候选集 = 全部 agent 工具，不再先按分类过滤。
3. **混合打分**：名称/参数/分类/描述加权 BM25。IDF 由工具目录自身统计得到，
   「标注/图片」这类泛词权重自动降低，「示例/一键/划分」这类区分词权重自动升高。
4. **零依赖、确定性**：纯本地词法检索，无网络、无额外 LLM 调用，可离线复现。
5. **渐进披露**：同一索引可渲染「全部能力目录」注入系统提示词，模型始终知道
   系统里有哪些工具；词法没覆盖的同义说法（如「抠出来」→ predict_mask_with_bbox）
   由模型在目录里自行对应，不再需要「搜不到 → 猜 → 激活」。
"""

from __future__ import annotations

import math
import re
import threading
from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Set, Tuple

_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_EN_RE = re.compile(r"[a-z0-9][a-z0-9_\-]*")

#: 字段权重：工具名 > 分类 > 参数名 > 描述
_FIELD_WEIGHTS = {
    "name": 5.0,
    "category": 2.0,
    "params": 1.5,
    "description": 1.0,
}

#: 单字段词频上限：防止“长描述堆词”虚高（如画布类工具描述里反复出现“标注”）
_FIELD_TF_CAPS = {
    "name": 3.0,
    "category": 2.0,
    "params": 2.0,
    "description": 1.5,
}

#: 中英术语对照（**通用语言资源**，不是工具白名单）：中文指令词 → 英文工具名常用词。
#: 与工具无关，新增插件无需维护；只解决“中文查询检索英文工具名”的词形鸿沟。
_BILINGUAL_ALIASES: Dict[str, Tuple[str, ...]] = {
    "项目": ("project",), "图片": ("image", "picture"), "图像": ("image",),
    "标注": ("annotation", "annotate", "label"), "示例": ("example", "support"),
    "提示词": ("prompt",), "类别": ("category", "class"), "导出": ("export",),
    "版本": ("version",), "模型": ("model",), "训练": ("train",), "推理": ("inference", "predict"),
    "预测": ("predict",), "分割": ("segment", "mask", "polygon"), "画框": ("rect", "draw"),
    "矩形": ("rect",), "多边形": ("polygon",), "选择": ("select", "choose"),
    "打开": ("open", "load"), "加载": ("load", "open"), "保存": ("save",), "添加": ("add",),
    "删除": ("delete", "remove"), "清除": ("clear", "delete"), "清空": ("clear",),
    "重命名": ("rename", "merge"), "合并": ("merge",), "复制": ("copy",), "粘贴": ("paste",),
    "搜索": ("search", "find"), "查找": ("search", "find"), "筛选": ("filter",),
    "隐藏": ("visibility", "hide"), "显示": ("show", "visibility", "view"),
    "导入": ("import",), "划分": ("split", "dataset"), "数据集": ("dataset", "split"),
    "统计": ("count", "stats"), "数量": ("count",), "查看": ("get", "view", "state"),
    "获取": ("get",), "设置": ("set", "update"), "更新": ("update", "set"),
    "切换": ("switch", "navigate", "select"), "导航": ("navigate", "switch"),
    "下一张": ("next", "navigate"), "上一张": ("prev", "navigate"),
    "放大": ("zoom", "scale"), "缩小": ("zoom",), "精修": ("refine",), "细化": ("refine",),
    "分析": ("analyze", "analysis"), "报告": ("report",), "文档": ("doc",),
    "难样本": ("hard", "sample"), "规则": ("rule",), "裁剪": ("crop",),
    "局部": ("local", "crop"), "区域": ("roi", "region"), "位置": ("position", "at"),
    "正交": ("orthogonal",), "刷新": ("refresh",), "关闭": ("close",), "打开项目": ("open", "project"),
}

#: BM25 参数（b 取 0.5：弱化长描述的长度惩罚/优势）
_K1 = 1.2
_B = 0.5


def tokenize(text: str) -> List[str]:
    """中英文混合分词（无外部依赖）。

    - 英文/标识符：按非字母数字切分，并把 snake_case 拆成子词（search_images → search, images, search_images）
    - 中文：连续汉字切二元组（长度 1 时保留单字）
    """
    if not text:
        return []
    text = str(text).lower()
    tokens: List[str] = []
    for raw in _EN_RE.findall(text):
        parts = [p for p in raw.split("_") if p]
        tokens.extend(parts)
        if len(parts) > 1:
            tokens.append(raw)
    for zh in _CJK_RE.findall(text):
        if len(zh) == 1:
            tokens.append(zh)
        else:
            tokens.extend(zh[i:i + 2] for i in range(len(zh) - 1))
    return tokens


@dataclass
class ToolCapability:
    """一个 scope=agent 工具的可检索条目。"""

    full_name: str
    display_name: str
    category: str
    description: str
    params: Dict[str, object]
    term_freq: Counter = field(default_factory=Counter)
    doc_len: float = 0.0
    est_tokens: int = 0

    def short_description(self, limit: int = 42) -> str:
        desc = (self.description or "").replace("\n", " ").strip()
        # 去掉参数段（第一个 "- " 之后）只保留一句话用途
        desc = desc.split(" - ")[0].split("\\n-")[0].strip()
        if len(desc) > limit:
            desc = desc[: limit - 1] + "…"
        return desc


class CapabilityIndex:
    """全局工具能力索引（进程内单例，可增量重建）。"""

    _instance: Optional["CapabilityIndex"] = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        self._entries: List[ToolCapability] = []
        self._by_name: Dict[str, ToolCapability] = {}
        self._by_full: Dict[str, ToolCapability] = {}
        self._idf: Dict[str, float] = {}
        self._avg_doc_len: float = 1.0
        self._fingerprint: Tuple = ()
        self._catalog_cache_dict: Dict[str, str] = {}

    @classmethod
    def instance(cls) -> "CapabilityIndex":
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance
    # ------------------------------------------------------------------
    # 构建
    # ------------------------------------------------------------------
    def ensure(self, registry) -> "CapabilityIndex":
        """确保索引与当前注册表一致；注册表变化时自动重建。"""
        fingerprint = self._fingerprint_of(registry)
        if fingerprint != self._fingerprint or not self._entries:
            self.build(registry)
        return self

    @staticmethod
    def _fingerprint_of(registry) -> Tuple:
        try:
            return (len(registry._actions), id(registry))
        except Exception:
            return (0, id(registry))

    def build(self, registry) -> None:
        entries: List[ToolCapability] = []
        seen: Set[str] = set()
        for meta in registry.list_actions():
            if getattr(meta, "scope", None) != "agent":
                continue
            name = getattr(meta, "name", "") or ""
            if not name:
                continue
            full_name = self._resolve_full_name(registry, name)
            display_name = full_name.split(".", 1)[1] if "." in full_name else full_name
            # 去重必须按 full_name：`ui.search` 与 `action.search` 都是 scope=agent，
            # 去前缀后同名；按短名去重会让后注册的界面知识工具整个消失。
            if full_name in seen:
                continue
            seen.add(full_name)
            params = getattr(meta, "params", None) or {}
            entry = ToolCapability(
                full_name=full_name,
                display_name=display_name,
                category=getattr(meta, "category", "") or "",
                description=getattr(meta, "description", "") or "",
                params=dict(params),
            )
            entry.term_freq = self._build_term_freq(entry)
            entry.doc_len = float(sum(entry.term_freq.values()))
            entry.est_tokens = 120 + 40 * len(params)
            entries.append(entry)

        entries.sort(key=lambda e: (e.display_name, e.full_name))
        n = max(1, len(entries))
        df: Counter = Counter()
        for entry in entries:
            for term in entry.term_freq:
                df[term] += 1
        idf = {term: math.log(1.0 + (n - d + 0.5) / (d + 0.5)) for term, d in df.items()}
        total_len = sum(e.doc_len for e in entries) or 1.0

        self._entries = entries
        self._by_name = {}
        self._by_full = {}
        for entry in entries:
            self._by_name.setdefault(entry.display_name, entry)
            self._by_full[entry.full_name] = entry
        self._idf = idf
        self._avg_doc_len = total_len / n
        self._fingerprint = self._fingerprint_of(registry)
        self._catalog_cache_dict = {}

    @staticmethod
    def _resolve_full_name(registry, meta_name: str) -> str:
        try:
            for full_name in registry._actions:
                if full_name == meta_name or full_name.endswith(f".{meta_name}"):
                    return full_name
        except Exception:
            pass
        return meta_name

    @staticmethod
    def _build_term_freq(entry: ToolCapability) -> Counter:
        tf: Counter = Counter()

        def _add(text: str, field_name: str):
            weight = _FIELD_WEIGHTS[field_name]
            cap = _FIELD_TF_CAPS[field_name]
            for tok in tokenize(text):
                tf[tok] = min(cap, tf.get(tok, 0.0) + weight)

        _add(entry.display_name.replace(".", " ").replace("_", " "), "name")
        _add(entry.display_name, "name")
        _add(entry.category, "category")
        param_text = []
        for pname, pdef in entry.params.items():
            param_text.append(str(pname).replace("_", " "))
            if isinstance(pdef, dict):
                param_text.append(str(pdef.get("description", "")))
        _add(" ".join(param_text), "params")
        _add(entry.description, "description")
        return tf

    # ------------------------------------------------------------------
    # 检索
    # ------------------------------------------------------------------
    def entries(self) -> List[ToolCapability]:
        return list(self._entries)

    def get(self, display_name: str) -> Optional[ToolCapability]:
        return self._by_name.get(display_name)

    def get_full(self, full_name: str) -> Optional[ToolCapability]:
        """按完整 action 名取条目（`ui.search` 与 `action.search` 短名相同，必须能区分）。"""
        return self._by_full.get(full_name)

    def search(self, query: str, limit: int = 20, boost_categories: Optional[Iterable[str]] = None,
               pinned: Optional[Iterable[str]] = None,
               category_filter: str = "") -> List[Tuple[ToolCapability, float]]:
        """按查询文本检索工具；返回 [(entry, score)] 降序。

        Args:
            query: 用户指令 + 当前界面名 + 最近使用的分类等上下文文本
            limit: 最多返回条数
            boost_categories: 当前界面对应的分类（软加权，不排除其它分类）
            pinned: 已激活/显式指定的工具（置顶，不参与截断排序前的打分）
            category_filter: 仅返回该分类（search_tools 的 category 参数用）
        """
        query_tokens = set(tokenize(query))
        pinned_set = set(pinned or [])
        boost = set(boost_categories or [])
        # 查询扩展：中文指令词 → 英文工具名常用词（通用中英术语对照，非工具白名单）
        weighted_terms: Dict[str, float] = {t: 1.0 for t in query_tokens}
        query_text = (query or "").lower()
        for zh, ens in _BILINGUAL_ALIASES.items():
            if zh in query_text:
                for en in ens:
                    if en not in weighted_terms:
                        weighted_terms[en] = 0.9

        scored: List[Tuple[ToolCapability, float]] = []

        for entry in self._entries:
            if category_filter and entry.category != category_filter:
                continue
            score = 0.0
            if weighted_terms:
                for term, weight in weighted_terms.items():
                    idf = self._idf.get(term)
                    if idf is None:
                        continue
                    tf = entry.term_freq.get(term, 0.0)
                    if tf <= 0:
                        continue
                    denom = tf + _K1 * (1.0 - _B + _B * entry.doc_len / self._avg_doc_len)
                    score += weight * idf * (tf * (_K1 + 1.0)) / denom
            # 精确短语加成：指令中直接出现工具名
            if entry.display_name.lower() in query_text:
                score += 8.0
            if entry.category and entry.category in (query or ""):
                score += 1.5
            # 当前界面对应分类软加权
            if entry.category in boost:
                score += 0.8
            # 已激活/指定：置顶（给一个远高于 BM25 的常数，保持激活顺序由调用方处理）
            if entry.display_name in pinned_set or entry.full_name in pinned_set:
                score += 1000.0
            if score > 0:
                scored.append((entry, score))

        scored.sort(key=lambda item: (-item[1], item[0].display_name))
        return scored[:limit] if limit > 0 else scored

    # ------------------------------------------------------------------
    # 渲染
    # ------------------------------------------------------------------
    def render_catalog(self, per_desc: int = 40, detail: str = "auto") -> str:
        """渲染全量能力目录（分层模式/预算裁剪时的兜底）。

        detail:
          - auto：工具数 > 150 时用 names（每类一行工具名，省 token），否则用 desc（名称+一句话）
          - names：只列工具名（按分类分组）
          - desc：名称 + 一句话用途
        """
        if detail == "auto":
            detail = "names" if len(self._entries) > 150 else "desc"
        cache_key = f"{detail}:{per_desc}"
        cache = getattr(self, "_catalog_cache_dict", None)
        if cache is None:
            cache = {}
            self._catalog_cache_dict = cache
        if cache_key in cache:
            return cache[cache_key]
        if not self._entries:
            cache[cache_key] = ""
            return ""

        groups: Dict[str, List[ToolCapability]] = {}
        for entry in self._entries:
            groups.setdefault(entry.category or "其他", []).append(entry)

        total = len(self._entries)
        lines = [
            f"## 可用工具目录（共 {total} 个，名称即工具名，全部属于本系统）",
            "本目录是系统全部能力；本轮工具列表因数量/预算只加载了部分工具。"
            "目录内的工具**都真实存在**：可直接调用（执行器会校验参数），"
            "或 `activate_tools([\"工具名\"])` 激活，下一轮获得完整参数说明。",
        ]
        for category in sorted(groups.keys()):
            entries = sorted(groups[category], key=lambda e: e.display_name)
            lines.append(f"### {category}（{len(entries)}）")
            if detail == "names":
                lines.append("- " + ", ".join(e.display_name for e in entries))
            else:
                for entry in entries:
                    lines.append(f"- `{entry.display_name}` — {entry.short_description(per_desc)}")
        text = "\n".join(lines)
        cache[cache_key] = text
        return text

    def catalog_tokens_estimate(self, detail: str = "auto") -> int:
        """能力目录的大致 token 数（用于预算保护，约 1.6 字符/token 中文混合）。"""
        return int(len(self.render_catalog(detail=detail)) / 1.6)
