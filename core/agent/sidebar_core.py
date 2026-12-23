# SPDX-License-Identifier: MIT
"""Agent 侧栏的状态与事件层（与界面实现解耦）。

侧栏界面从 WebEngine 换成 QML 时，消息流、工具行、审批、ask_user、计划审批、
历史回放、上下文统计这些逻辑不该跟着抄一遍，所以统一收在这里。Web 版删除后，
这里仍是侧栏唯一的业务状态层，QML 只负责渲染。

- 对外信号稳定：message_sent / stop_requested / model_selected / history_loaded /
  debug_requested / suggestion_clicked，main_window 可以无差别调用。
- 渲染事件按「前端未就绪先排队」的约定发出，前端就绪后 mark_ready() 重放，
  页面加载期间到达的消息流不会丢。
- 这里只发数据，不生成任何 HTML/样式：userPayload 是结构化 JSON
  （文本 + 图片 dataURL），由前端自己排版。
"""

import html
import json
from typing import Optional

from PySide6.QtCore import QObject, Signal


def _user_parts(content):
    """把消息内容拆成 (纯文本, 图片 dataURL 列表) 两份数据。"""
    parts = []
    images = []
    if isinstance(content, str):
        parts.append(content)
    elif isinstance(content, list):
        for p in content:
            if not isinstance(p, dict):
                continue
            if p.get("type") == "text":
                parts.append(p.get("text", ""))
            elif p.get("type") == "image_url":
                url = (p.get("image_url") or {}).get("url", "")
                if url:
                    images.append(url)
    return "\n".join(x for x in parts if x), images


def _tool_payload(input_data: str = "", output_data: str = "",
                  steps=None, duration: str = "", status: str = "running") -> str:
    return json.dumps(
        {
            "input": input_data or "",
            "output": output_data or "",
            "steps": [
                {"label": s.get("label", ""), "status": s.get("status", "pending")}
                for s in (steps or [])
            ],
            "duration": duration or "",
            "status": status or "running",
        },
        ensure_ascii=False,
    )


class SidebarCore(QObject):
    """侧栏的消息流 / 审批 / 会话状态，不含任何控件。"""

    # ---- 渲染事件（前端消费） ----
    userPayload = Signal(str)            # JSON {text, images}（侧栏渲染用）
    systemAdded = Signal(str)
    assistantStarted = Signal()
    assistantToken = Signal(str)
    assistantFinished = Signal()
    reasoningStarted = Signal()
    reasoningToken = Signal(str)
    reasoningFinished = Signal()
    toolAdded = Signal(str, str, str, str)   # id, name, summary, payloadJson
    toolUpdated = Signal(str, str, str)      # id, status, output
    toolRemoved = Signal(str)                # id
    execStatus = Signal(str)                 # 空串 = 隐藏
    cleared = Signal()
    approvalRequested = Signal(str, str, str)  # id, tool, reason
    askUserRequested = Signal(str, str)        # id, questionsJson
    referenceAdded = Signal(str)               # 「添加到对话」引用文本
    planBannerChanged = Signal(bool)
    planApprovalRequested = Signal()
    contextStats = Signal(str)
    turnFinished = Signal()
    historyCleared = Signal(str)               # mode: load / new
    statePayload = Signal(str)                 # {model, theme}

    # ---- 与经典侧栏同构的对外信号（main_window 消费） ----
    message_sent = Signal(object)
    stop_requested = Signal()
    model_selected = Signal(str, str)
    history_loaded = Signal(object)
    debug_requested = Signal()
    suggestion_clicked = Signal(str, dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tool_names: dict = {}              # tool_id -> 名字
        self._tool_seq = 0
        self._pending_approvals: dict = {}       # req_id -> 回调
        self._approval_seq = 0
        self._pending_questions: dict = {}       # req_id -> 回调
        self._question_seq = 0
        self._pending_plan_cb = None
        self._assistant_open = False
        self._event_bus = None
        self._ref_router = None
        # 前端就绪前的排队（页面加载期间事件不丢）
        self._ready = False
        self._queue: list = []
        try:
            from core.common.theme_manager import theme_manager
            self.is_light = theme_manager.is_light_theme()
        except Exception:
            self.is_light = False
        self.model_display = ""

    # ---------------- 就绪与事件分发 ----------------

    @property
    def ready(self) -> bool:
        return self._ready

    def emit_ready(self):
        """前端完成信号连接：放开队列并重放。"""
        self._ready = True
        queue, self._queue = self._queue, []
        for signal, args in queue:
            signal.emit(*args)

    def emit_event(self, signal, *args):
        """前端就绪则立即发，否则排队。"""
        if self._ready:
            signal.emit(*args)
        else:
            self._queue.append((signal, args))

    def state_json(self) -> str:
        return json.dumps(
            {"model": self.model_display,
             "theme": "light" if self.is_light else "dark"},
            ensure_ascii=False,
        )

    # ---------------- 主题 / 模型 ----------------

    def on_theme_changed(self, *_):
        try:
            from core.common.theme_manager import theme_manager
            self.is_light = theme_manager.is_light_theme()
        except Exception:
            self.is_light = False
        self.emit_event(self.statePayload, self.state_json())

    def set_model(self, model_name: str):
        if model_name:
            self.model_display = model_name
            self.emit_event(self.statePayload, self.state_json())

    def get_model(self) -> str:
        return self.model_display

    def set_event_bus(self, bus):
        """订阅「添加到对话」引用事件（幂等）。"""
        if bus is None or self._event_bus is bus:
            return
        self._event_bus = bus
        from core.event_bus import StateRouter, StateType

        self._ref_router = StateRouter(bus).register(
            StateType.REFERENCE_ADDED, self._on_reference_added
        )

    def _on_reference_added(self, ref_text):
        if ref_text:
            self.emit_event(self.referenceAdded, str(ref_text))

    # ---------------- 消息流 ----------------

    def add_message(self, role: str, content):
        if role == "user":
            text, images = _user_parts(content)
            self.emit_event(self.userPayload,
                            json.dumps({"text": text, "images": images},
                                       ensure_ascii=False))
        elif role == "system":
            text = content if isinstance(content, str) else str(content)
            self.emit_event(self.systemAdded, html.escape(text))
        else:
            text = content if isinstance(content, str) else ""
            self.emit_event(self.assistantStarted)
            if text.strip():
                self.emit_event(self.assistantToken, text)
            self.emit_event(self.assistantFinished)

    def start_assistant_message(self, initial_text: str = ""):
        self._assistant_open = True
        self.emit_event(self.assistantStarted)
        if initial_text.strip():
            self.emit_event(self.assistantToken, initial_text)

    def append_to_assistant(self, text: str):
        if text:
            self.emit_event(self.assistantToken, text)

    def finalize_assistant(self):
        self._assistant_open = False
        self.emit_event(self.assistantFinished)

    def add_tool_call(self, tool_name: str, status: str, duration: str = "",
                      input_data: str = "", output_data: str = "", steps=None):
        self._tool_seq += 1
        tool_id = str(self._tool_seq)
        self._tool_names[tool_id] = tool_name
        summary = (input_data or "").strip().splitlines()
        summary = summary[0][:120] if summary else tool_name
        self.emit_event(
            self.toolAdded, tool_id, tool_name, summary,
            _tool_payload(input_data, output_data, steps, duration, status),
        )
        return tool_id

    def update_tool_status(self, tool_name_or_block, status: str, output: str = ""):
        tool_id = ""
        if isinstance(tool_name_or_block, str) and tool_name_or_block in self._tool_names:
            tool_id = tool_name_or_block
        else:
            for tid, name in self._tool_names.items():
                if name == tool_name_or_block:
                    tool_id = tid
                    break
        if tool_id:
            self.emit_event(self.toolUpdated, tool_id, status, output)

    def show_exec_status(self, text: str = ""):
        self.emit_event(self.execStatus, text or "正在执行...")

    def update_exec_status(self, text: str):
        self.emit_event(self.execStatus, text or "正在执行...")

    def hide_exec_status(self):
        self.emit_event(self.execStatus, "")

    def show_thinking(self, thinking: bool):
        pass  # 思考以 reasoning 流呈现；占位保持 API 兼容

    def clear_messages(self):
        self._tool_names.clear()
        self.emit_event(self.cleared)

    def add_session(self, *args, **kwargs):
        return 0

    def new_session(self):
        self.clear_messages()

    # ---------------- 前端动作（槽的实现在前端桥里） ----------------

    def send_text(self, text: str):
        text = (text or "").strip()
        if text:
            self.add_message("user", text)
            self.message_sent.emit(text)

    def send_payload(self, payload_json: str):
        """带附件的发送：{text, images:[dataURL...]} → 多模态 content list。"""
        try:
            payload = json.loads(payload_json or "{}")
        except Exception:
            payload = {}
        text = (payload.get("text") or "").strip()
        images = [u for u in (payload.get("images") or [])
                  if isinstance(u, str) and u.startswith("data:image/")]
        if not text and not images:
            return
        content = text
        try:
            from core.agent.multimodal import ReferenceResolver
            content = ReferenceResolver().resolve_message(text)
        except Exception:
            content = text
        if images:
            if isinstance(content, str):
                content = [{"type": "text", "text": content}] if content else []
            for url in images:
                content.append({"type": "image_url", "image_url": {"url": url}})
        self.add_message("user", content)
        self.message_sent.emit(content)

    def models_json(self) -> str:
        try:
            from core.common.ai_providers import get_active_provider, grouped_models
            active = get_active_provider()
            data = [
                {"pid": pid, "name": pname, "models": models,
                 "active": pid == active.get("id", ""),
                 "active_model": active.get("default_model", "")}
                for pid, pname, models in grouped_models()
            ]
            return json.dumps(data, ensure_ascii=False)
        except Exception:
            return "[]"

    def select_model(self, pid: str, model: str):
        self.model_selected.emit(pid, model)

    def stop(self):
        self.stop_requested.emit()

    def sessions_json(self) -> str:
        try:
            from corecoder.session import list_sessions
            out = []
            for s in list_sessions():
                saved = str(s.get("saved_at", ""))
                out.append({
                    "id": s.get("id", ""),
                    "time": saved[5:16] if len(saved) >= 16 else saved,
                    "preview": str(s.get("preview", ""))[:80],
                    "model": s.get("model", ""),
                })
            return json.dumps(out, ensure_ascii=False)
        except Exception:
            return "[]"

    def open_session(self, session_id: str):
        """加载历史会话：清空对话区并回放消息，同时写入 Agent 历史。"""
        try:
            from corecoder.session import load_session
            result = load_session(session_id)
            if result is None:
                return
            messages, _model = result
            try:
                from core.agent.multimodal import replace_image_urls_with_captions
                messages = replace_image_urls_with_captions(messages)
            except Exception:
                pass
        except Exception as e:
            print(f"[AgentSidebar] 会话加载失败: {e}")
            return
        self.history_loaded.emit(messages)
        self.replay_history(messages)

    def start_new_session(self):
        self.history_loaded.emit([])
        self.mark_new_session()

    def delete_session(self, session_id: str):
        try:
            from core.corecoder.session import sessions_root
            path = sessions_root() / f"{session_id}.json"
            if path.exists():
                path.unlink()
        except Exception as e:
            print(f"[AgentSidebar] 会话删除失败: {e}")

    def search_files(self, prefix: str) -> str:
        """@ 引用的文件名搜索（与经典侧栏 _search_image_paths 同源）。"""
        try:
            from core.common.action_registry import ActionRegistry
            result = ActionRegistry.instance().call(
                "annotation.manual.search_images", keyword=prefix)
            files = (result.get("files") or []) if isinstance(result, dict) else []
            out = []
            for entry in files:
                p = entry[0] if isinstance(entry, (list, tuple)) else entry
                if isinstance(p, str) and p.lower().endswith(
                        (".jpg", ".jpeg", ".png", ".bmp", ".webp")):
                    out.append(p)
                if len(out) >= 20:
                    break
            return json.dumps(out, ensure_ascii=False)
        except Exception:
            return "[]"

    # ---------------- 工具解锁审批 ----------------

    def request_bash_approval(self, reason: str, respond) -> None:
        self.request_tool_approval("bash", reason, respond)

    def request_tool_approval(self, tool: str, reason: str, respond) -> None:
        self._approval_seq += 1
        req_id = "approval-%d" % self._approval_seq
        self._pending_approvals[req_id] = respond
        self.emit_event(self.approvalRequested, req_id, tool, reason)

    def resolve_approval(self, req_id: str, ok: bool):
        respond = self._pending_approvals.pop(req_id, None)
        if respond is not None:
            try:
                respond(ok)
            except Exception as e:
                print(f"[AgentSidebar] 审批回调失败: {e}")

    # ---------------- ask_user 提问 ----------------

    def request_ask_user(self, qlist, respond) -> None:
        self._question_seq += 1
        req_id = "ask-%d" % self._question_seq
        self._pending_questions[req_id] = respond
        self.emit_event(self.askUserRequested, req_id,
                        json.dumps(qlist or [], ensure_ascii=False))

    def resolve_ask_user(self, req_id: str, answers_json: str):
        respond = self._pending_questions.pop(req_id, None)
        if respond is None:
            return
        try:
            data = json.loads(answers_json)
            answers = data.get("answers") if isinstance(data, dict) else data
            respond(answers or [])
        except Exception as e:
            print(f"[AgentSidebar] 提问回答解析失败: {e}")
            try:
                respond(None)
            except Exception:
                pass

    # ---------------- 计划模式 ----------------

    def set_plan_banner(self, on: bool):
        """横幅已按需求移除；保留接口兼容 main_window 调用。"""

    def show_plan_approval(self, on_decide) -> None:
        self._pending_plan_cb = on_decide
        self.emit_event(self.planApprovalRequested)

    def plan_approve(self, execute: bool):
        cb = self._pending_plan_cb
        self._pending_plan_cb = None
        if cb is not None:
            try:
                cb(execute)
            except Exception as e:
                print(f"[AgentSidebar] 计划审批回调失败: {e}")

    # ---------------- 历史回放 / 上下文 ----------------

    def replay_history(self, messages):
        """历史消息 → 渲染事件（tool_calls 与 tool 结果按 id 配对成工具行）。"""
        self.emit_event(self.historyCleared, "load")
        tool_results = {}
        for m in messages:
            if m.get("role") == "tool":
                tool_results[m.get("tool_call_id", "")] = m.get("content", "")

        n = 0
        for m in messages:
            role = m.get("role")
            content = m.get("content")
            if role == "user":
                self.add_message("user", content)
            elif role == "system":
                self.emit_event(self.systemAdded, html.escape(str(content or "")))
            elif role == "assistant":
                if isinstance(content, str) and content.strip():
                    self.emit_event(self.assistantStarted)
                    self.emit_event(self.assistantToken, content)
                    self.emit_event(self.assistantFinished)
                for tc in m.get("tool_calls") or []:
                    fn = tc.get("function") or {}
                    n += 1
                    args = fn.get("arguments", "")
                    summary = args.splitlines()[0][:120] if args else fn.get("name", "")
                    res = tool_results.get(tc.get("id", ""), "")
                    self.emit_event(self.toolAdded, "hist-%d" % n,
                                    fn.get("name", ""), summary,
                                    _tool_payload(args, res, None, "", "success"))

    def push_context_stats(self, stats_json: str):
        self.emit_event(self.contextStats, stats_json)

    def mark_new_session(self):
        self.emit_event(self.historyCleared, "new")

    def mark_turn_finished(self):
        self.emit_event(self.turnFinished)

    def shutdown(self):
        pass
