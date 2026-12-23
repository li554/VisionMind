# SPDX-License-Identifier: MIT
"""导入源注册表（纯 Python，不依赖 Qt）。

为什么需要这一层
----------------
`DatasetService.import_and_normalize` 过去把「怎么找图片、怎么找标注、怎么猜类别、
怎么判 train/val/test」全部写死在一个函数里，于是任何新数据源（平台导出包、压缩包、
自有格式）都必须改内核。现在把「发现阶段」抽成可注册的 `ImportSource`：

    detect(source_dir) -> int                 # 0..100，分数最高者被选中
    load(source_dir, progress=None) -> ImportBundle

落盘仍由 DatasetService 负责（复制图片、转 labelme、合并类别、写 dataset_split），
所以替换导入源不会改变导入结果的结构。

贡献点写法
----------
    "importers": [{
      "id": "platform_x", "label": "平台 X 导出包", "priority": 500,
      "class": "@importer.py:PlatformXImporter", "extensions": [".zip"]
    }]

类只需继承 `ImportSource`（或鸭子类型：有 id / detect / load）。
"""
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple


@dataclass
class ImportBundle:
    """一次导入发现的结果（尚未落盘）。

    images: 唯一名（通常是相对路径）→ 源图片绝对路径
    labels: 唯一名 → 标注文件绝对路径（None 表示该图没有标注）
    splits: 唯一名 → "train" / "val" / "test"
    """

    images: Dict[str, str] = field(default_factory=dict)
    labels: Dict[str, Optional[str]] = field(default_factory=dict)
    categories: List[str] = field(default_factory=list)
    splits: Dict[str, str] = field(default_factory=dict)
    importer: str = ""
    notes: List[str] = field(default_factory=list)

    def __len__(self) -> int:
        return len(self.images)

    def label_of(self, name: str) -> Optional[str]:
        return self.labels.get(name)

    def split_of(self, name: str) -> str:
        return self.splits.get(name) or "train"


class ImportSource:
    """导入源基类。插件只需实现 id / label / detect / load。"""

    id: str = ""
    label: str = ""
    priority: int = 500

    def detect(self, source_dir: str) -> int:
        """返回 0..100 的匹配度；0 表示不认这个目录。"""
        return 0

    def load(self, source_dir: str, progress: Optional[Callable[[int], None]] = None) -> ImportBundle:
        raise NotImplementedError

    def as_dict(self) -> dict:
        return {"id": self.id, "label": self.label, "priority": self.priority,
                "class": type(self).__name__}


class ImporterRegistry:
    """全局导入源表（先注册者赢：内置三个在启动早期占位）。"""

    def __init__(self) -> None:
        self._items: Dict[str, dict] = {}

    def register(self, source, owner: str = "core") -> bool:
        sid = (getattr(source, "id", "") or "").strip()
        if not sid:
            print("[Importers] 跳过导入源：id 为空")
            return False
        if not callable(getattr(source, "detect", None)) or not callable(getattr(source, "load", None)):
            print("[Importers] 跳过导入源 %r：缺少 detect/load" % sid)
            return False
        existing = self._items.get(sid)
        if existing is not None and existing["owner"] != owner:
            print("[Importers] 跳过导入源 %r：已被 %s 占用（先注册者赢）"
                  % (sid, existing["owner"]))
            return False
        self._items[sid] = {"source": source, "owner": owner}
        return True

    def unregister(self, source_id: str, owner: Optional[str] = None) -> bool:
        item = self._items.get(source_id)
        if item is None:
            return False
        if owner is not None and item["owner"] != owner:
            return False
        self._items.pop(source_id, None)
        return True

    def unregister_owner(self, owner: str) -> int:
        ids = [sid for sid, item in self._items.items() if item["owner"] == owner]
        for sid in ids:
            self._items.pop(sid, None)
        return len(ids)

    def get(self, source_id: str):
        item = self._items.get((source_id or "").strip())
        return item["source"] if item else None

    def owner_of(self, source_id: str) -> str:
        item = self._items.get(source_id)
        return item["owner"] if item else ""

    def ids(self) -> List[str]:
        return list(self._items.keys())

    def list(self) -> List:
        """按 (priority 升序、id) 排序的导入源实例列表。"""
        items = sorted(self._items.values(),
                       key=lambda it: (int(getattr(it["source"], "priority", 500) or 500),
                                       getattr(it["source"], "id", "")))
        return [it["source"] for it in items]

    def select(self, source_dir: str) -> Optional[Tuple[object, int]]:
        """选出最匹配的导入源，返回 (source, score)；都不认返回 None。"""
        best = None
        for source in self.list():
            try:
                score = int(source.detect(source_dir) or 0)
            except Exception as exc:  # noqa: BLE001
                print("[Importers] 导入源 %r 探测失败: %s" % (getattr(source, "id", "?"), exc))
                continue
            if score <= 0:
                continue
            if best is None or score > best[1]:
                best = (source, score)
        return best

    def describe(self) -> dict:
        return {sid: {"owner": item["owner"],
                      "priority": int(getattr(item["source"], "priority", 500) or 500),
                      "label": getattr(item["source"], "label", "")}
                for sid, item in self._items.items()}


#: 全局导入源注册表
importers = ImporterRegistry()
