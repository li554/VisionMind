# SPDX-License-Identifier: MIT
"""请求/响应模型：与 core/backend/remote_model.py 的契约逐字段对应。"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class RunRequest(BaseModel):
    """POST /v1/run 的请求体。"""

    model_id: str = ""
    task: str = ""
    image: str = Field(..., description="镜像的 base64（PNG/JPEG）")
    prompts: Dict[str, Any] = Field(default_factory=dict)

    #: 客户端可能带上的提示字段（这里只是说明，实际读 prompts 里的同名键）
    #: boxes[[x1,y1,x2,y2]] / points[[x,y]] / labels[int] / texts[str] / conf[float]


class RunResponse(BaseModel):
    """POST /v1/run 的响应体；字段名与 RemoteModel._to_results 一一对应。"""

    model_id: str = ""
    task: str = ""
    boxes: List[List[float]] = Field(default_factory=list)
    scores: List[float] = Field(default_factory=list)
    classes: List[int] = Field(default_factory=list)
    points: List[List[float]] = Field(default_factory=list)
    masks: List[str] = Field(default_factory=list, description="灰度 PNG 的 base64")
    polygons: List[List[List[float]]] = Field(default_factory=list)
    texts: List[str] = Field(default_factory=list)
    count: Optional[int] = None
    elapsed_ms: float = 0.0
