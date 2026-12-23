# SPDX-License-Identifier: MIT
"""Agent 对话侧栏（唯一实现）：QtQuick 渲染 + QmlHost 装载。

侧栏早期有一套 QWebEngineView + QWebChannel 的 Web 版（core/agent/webui）。
那套实现进程内多一个 Chromium，内存和启动时间都上去了；主界面本身已经是
QML，侧栏跟它共用一套渲染栈才能一致地处理主题、字体缩放与高 DPI。
QML 版补齐业务逻辑后 Web 版已删除，这里就是侧栏的唯一出口。

状态与业务逻辑不在这一层：消息、工具行、审批、会话都归 SidebarCore，
这里只做两件事——
    1. AgentQmlBridge：把 core 的信号翻译成 QML 可直接绑定的模型与属性；
    2. AgentQmlSidebar：QmlHost 外壳，对外暴露稳定的信号契约
       （message_sent / stop_requested / model_selected / history_loaded /
       debug_requested / suggestion_clicked），main_window 无需分支。
"""

import json
import os

from PySide6.QtCore import (Property, QAbstractListModel, QModelIndex, QObject,
                            QTimer, Qt, Signal, Slot)
from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import QFrame, QHBoxLayout

from core.agent.markdown_blocks import render_markdown
from core.agent.sidebar_core import SidebarCore
from core.agent.sidebar_tokens import DshTokens
from core.qml_support.host import QmlHost


def qml_entry():
    """AgentSidebar.qml 的绝对路径（与 Python 壳同目录下的 qml/）。"""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), 'qml',
                        'AgentSidebar.qml')


class ChatModel(QAbstractListModel):
    """对话行模型：一行一个 dict，token 流只刷新最后一行。

    为什么不用 QVariantList 属性：QML 里 ListView 的 model 每次整体替换都会
    重建全部 delegate，流式输出时几十 token/秒地重建整列会闪屏并打断滚动。
    按行 dataChanged 只重绘正在变的那一行。
    """

    RowRole = Qt.UserRole + 1

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows = []

    # ── QAbstractListModel ──
    def rowCount(self, parent=QModelIndex()):
        if parent is not None and parent.isValid():
            return 0
        return len(self._rows)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None
        if role in (Qt.DisplayRole, self.RowRole):
            return self._rows[index.row()]
        return None

    def roleNames(self):
        return {self.RowRole: b'row'}

    # ── 变更入口 ──
    def append_row(self, row):
        self.beginInsertRows(QModelIndex(), len(self._rows), len(self._rows))
        self._rows.append(row)
        self.endInsertRows()
        return len(self._rows) - 1

    def update_row(self, index, **fields):
        if not (0 <= index < len(self._rows)):
            return
        self._rows[index].update(fields)
        idx = self.index(index, 0)
        self.dataChanged.emit(idx, idx, [self.RowRole])

    def append_block(self, index, block):
        if not (0 <= index < len(self._rows)):
            return
        row = self._rows[index]
        blocks = row.setdefault('blocks', [])
        block['_blockIndex'] = len(blocks)
        blocks.append(block)
        row.setdefault('timeline', []).append(block)
        idx = self.index(index, 0)
        self.dataChanged.emit(idx, idx, [self.RowRole])

    def append_text_block(self, index, block):
        if not (0 <= index < len(self._rows)):
            return
        row = self._rows[index]
        row.setdefault('timeline', []).append(block)
        idx = self.index(index, 0)
        self.dataChanged.emit(idx, idx, [self.RowRole])

    def patch_block(self, index, block_index, **fields):
        if not (0 <= index < len(self._rows)):
            return
        blocks = self._rows[index].get('blocks') or []
        if not (0 <= block_index < len(blocks)):
            return
        blocks[block_index].update(fields)
        idx = self.index(index, 0)
        self.dataChanged.emit(idx, idx, [self.RowRole])

    def clear_rows(self):
        if not self._rows:
            return
        self.beginResetModel()
        self._rows = []
        self.endResetModel()

    def row(self, index):
        if 0 <= index < len(self._rows):
            return self._rows[index]
        return {}

    def rows(self):
        return self._rows


class AgentQmlBridge(QObject):
    """QML 侧栏的桥：属性 + 槽，不含业务状态（状态在 SidebarCore）。"""

    runningChanged = Signal()
    sessionChanged = Signal()
    modelChanged = Signal()
    toast = Signal(str)
    imagesChanged = Signal()
    ctxChanged = Signal()
    referenceAdded = Signal(str)          # 「添加到对话」引用：追加进输入框
    turnFinished = Signal()               # 一轮结束：收到 core.turnFinished 后转发给 QML

    def __init__(self, core, parent=None):
        super().__init__(parent)
        self._core = core
        self._chat = ChatModel(self)
        self._running = False
        self._session_title = '新会话'
        self._model_name = ''
        self._assistant_index = -1
        self._reasoning_index = -1
        self._active_text_block = None
        self._images = []
        self._ctx_text = ''
        self._ctx_percent = 0
        # 流式 token 每来一次就重新解析 markdown 太浪费：60ms 合并一次，
        # 结束时再强制刷一次，保证最后一段不丢。
        self._md_timer = QTimer(self)
        self._md_timer.setSingleShot(True)
        self._md_timer.setInterval(60)
        self._md_timer.timeout.connect(self._flush_markdown)

        core.userPayload.connect(self._on_user_payload)
        core.systemAdded.connect(self._on_system)
        core.assistantStarted.connect(self._on_assistant_started)
        core.assistantToken.connect(self._on_assistant_token)
        core.assistantFinished.connect(self._on_assistant_finished)
        core.cleared.connect(self._on_cleared)
        core.historyCleared.connect(self._on_history_cleared)
        core.statePayload.connect(self._on_state)
        core.execStatus.connect(self._on_exec_status)
        core.toolAdded.connect(self._on_tool_added)
        core.toolUpdated.connect(self._on_tool_updated)
        core.toolRemoved.connect(self._on_tool_removed)
        core.reasoningStarted.connect(self._on_reasoning_started)
        core.reasoningToken.connect(self._on_reasoning_token)
        core.reasoningFinished.connect(self._on_reasoning_finished)
        core.approvalRequested.connect(self._on_approval)
        core.askUserRequested.connect(self._on_ask_user)
        core.planApprovalRequested.connect(self._on_plan)
        core.referenceAdded.connect(self._on_reference)
        core.contextStats.connect(self._on_context_stats)
        core.turnFinished.connect(self._on_turn_finished)

    # ── 属性 ──
    chatModel = Property(QObject, lambda self: self._chat, constant=True)

    def _get_running(self):
        return self._running

    running = Property(bool, _get_running, notify=runningChanged)

    sessionTitle = Property(str, lambda self: self._session_title,
                            notify=sessionChanged)
    modelName = Property(str, lambda self: self._model_name, notify=modelChanged)
    pendingImages = Property('QVariantList', lambda self: list(self._images),
                             notify=imagesChanged)
    ctxText = Property(str, lambda self: self._ctx_text, notify=ctxChanged)
    ctxPercent = Property(int, lambda self: self._ctx_percent, notify=ctxChanged)

    # ── core 事件 → 模型 ──
    def _on_user_payload(self, payload_json):
        try:
            payload = json.loads(payload_json)
        except Exception:  # noqa: BLE001
            payload = {'text': payload_json, 'images': []}
        text = payload.get('text') or ''
        images = payload.get('images') or []
        # 头部标题取第一条用户消息（Web 版同样用首条提问当会话名）
        if self._session_title == '新会话' and text.strip():
            first = text.strip().splitlines()[0]
            self._session_title = first[:28] + ('…' if len(first) > 28 else '')
            self.sessionChanged.emit()
        # 每条用户消息后开一个新的助手段（与 Web 前端一致：一次提问一段回复）
        self._assistant_index = -1
        self._active_text_block = None
        self._chat.append_row({'kind': 'user', 'text': text, 'images': images,
                               'blocks': []})

    def _on_system(self, text):
        self._chat.append_row({'kind': 'system', 'text': text, 'blocks': []})

    def _on_assistant_started(self):
        """开一段助手输出。

        同一轮里主窗口会多次 start（工具调用前后各一次），Web 前端此时把内容
        并进「尚未结束的气泡」，QML 侧必须复用当前行，否则一次提问会裂成好几个
        独立气泡、每行之间隔着整套消息间距。换轮的边界由 turnFinished →
        finishTurn() 复位 _assistant_index。
        """
        index = self._assistant_index
        if 0 <= index < self._chat.rowCount() and \
                self._chat.row(index).get('kind') == 'assistant':
            # 工具调用前后的两段正文属于不同时间点，必须各起一段文本块。
            self._active_text_block = None
            self._chat.update_row(index, done=False)
            return
        self._active_text_block = None
        self._assistant_index = self._chat.append_row(
            {'kind': 'assistant', 'text': '', 'md': [], 'blocks': [],
             'timeline': [], 'done': False})

    def _on_assistant_token(self, text):
        index = self._assistant_index
        if index < 0 or index >= self._chat.rowCount():
            index = self._chat.append_row(
                {'kind': 'assistant', 'text': '', 'md': [], 'blocks': [],
                 'timeline': [], 'done': False})
            self._assistant_index = index
            self._active_text_block = None
        row = self._chat.row(index)
        block = self._active_text_block
        if block is None:
            block = {'type': 'text', 'text': text, 'md': []}
            self._chat.append_text_block(index, block)
            self._active_text_block = block
        else:
            block['text'] = (block.get('text') or '') + text
        self._chat.update_row(index, text=row.get('text', '') + text)
        if not self._md_timer.isActive():
            self._md_timer.start()

    def _flush_markdown(self):
        """把当前助手行的正文重算成 markdown 块（节流后的实际渲染点）。"""
        index = self._assistant_index
        if not (0 <= index < self._chat.rowCount()):
            return
        row = self._chat.row(index)
        text = row.get('text', '')
        for block in row.get('timeline') or []:
            if block.get('type') != 'text':
                continue
            mds = render_markdown(block.get('text') or '')
            if mds != block.get('md'):
                block['md'] = mds
        block_list = render_markdown(text)
        if block_list != row.get('md'):
            self._chat.update_row(index, md=block_list)

    def _on_assistant_finished(self):
        self._md_timer.stop()
        self._flush_markdown()
        if 0 <= self._assistant_index < self._chat.rowCount():
            self._chat.update_row(self._assistant_index, done=True)

    def _on_turn_finished(self):
        """轮次结束：转发给 QML，由 QML 调 finishTurn() 收尾残留行。"""
        self.turnFinished.emit()

    @Slot()
    def finishTurn(self):
        """一轮结束的收尾（对齐原 Web 版 sweepStuckRows 的语义）。

        没等到回执 ≠ 执行失败：工具可能已经成功、只是回执丢了，或者这一轮被
        用户中断。所以只把残留行收成中性的「未知」，不画成错误。顺带复位助手
        行指针，让下一轮的 start 新起气泡，而不是并进上一轮。
        """
        for i in range(self._chat.rowCount()):
            blocks = self._chat.row(i).get('blocks') or []
            for j, block in enumerate(blocks):
                if block.get('type') != 'tool':
                    continue
                if (block.get('status') or 'running') != 'running':
                    continue
                summary = block.get('summary') or ''
                if '（未收到回执）' not in summary:
                    summary = (summary + ' ' if summary else '') + '（未收到回执）'
                self._chat.patch_block(i, j, status='unknown', summary=summary)
        self._assistant_index = -1
        self._reasoning_index = -1
        self._active_text_block = None

    @Slot(str)
    def copyText(self, text):
        """把文本写进系统剪贴板（气泡上的「复制」按钮用）。"""
        clipboard = QGuiApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(str(text or ''))

    def _on_cleared(self):
        self._md_timer.stop()
        self._chat.clear_rows()
        self._assistant_index = -1
        self._reasoning_index = -1
        self._active_text_block = None

    def _on_history_cleared(self, mode):
        if mode in ('new', 'load'):
            self._md_timer.stop()
            self._chat.clear_rows()
            self._assistant_index = -1
            self._reasoning_index = -1
            self._active_text_block = None
        if mode == 'new':
            self._session_title = '新会话'
            self.sessionChanged.emit()

    def _on_state(self, payload_json):
        try:
            state = json.loads(payload_json)
        except Exception:  # noqa: BLE001
            return
        model = state.get('model') or ''
        if model != self._model_name:
            self._model_name = model
            self.modelChanged.emit()

    def _on_exec_status(self, text):
        running = bool((text or '').strip())
        if running != self._running:
            self._running = running
            self.runningChanged.emit()

    # 工具行：先建折叠行占位，B-3 起渲染工具体
    def _on_tool_added(self, tool_id, name, summary, payload_json):
        index = self._assistant_index
        if index < 0 or index >= self._chat.rowCount():
            index = self._chat.append_row(
                {'kind': 'assistant', 'text': '', 'md': [], 'blocks': [],
                 'timeline': [], 'done': False})
            self._assistant_index = index
        # 工具行是时间线分界：此后的正文另起 text 块，不能并回工具调用前。
        self._active_text_block = None
        self._chat.append_block(index, {
            'type': 'tool', 'id': tool_id, 'name': name,
            'summary': summary, 'payload': payload_json,
            'status': 'running', 'open': False,
        })

    def _on_tool_updated(self, tool_id, status, output):
        for i in range(self._chat.rowCount()):
            row = self._chat.row(i)
            blocks = row.get('blocks') or []
            for j, block in enumerate(blocks):
                if block.get('type') == 'tool' and block.get('id') == tool_id:
                    self._chat.patch_block(i, j, status=status, output=output)
                    return

    def _on_tool_removed(self, tool_id):
        for i in range(self._chat.rowCount()):
            row = self._chat.row(i)
            blocks = row.get('blocks') or []
            kept = [b for b in blocks
                    if not (b.get('type') == 'tool' and b.get('id') == tool_id)]
            if len(kept) != len(blocks):
                for j, b in enumerate(kept):
                    b['_blockIndex'] = j
                timeline = [b for b in (row.get('timeline') or [])
                            if not (b.get('type') == 'tool' and b.get('id') == tool_id)]
                self._chat.update_row(i, blocks=kept, timeline=timeline)
                return

    def _on_reasoning_started(self):
        index = self._assistant_index
        if index < 0 or index >= self._chat.rowCount():
            index = self._chat.append_row(
                {'kind': 'assistant', 'text': '', 'md': [], 'blocks': [],
                 'timeline': [], 'done': False})
            self._assistant_index = index
        self._active_text_block = None
        self._chat.append_block(index, {
            'type': 'reasoning', 'text': '', 'open': False, 'done': False,
        })
        self._reasoning_index = len(self._chat.row(index).get('blocks') or []) - 1

    def _on_reasoning_token(self, text):
        if self._assistant_index < 0 or self._reasoning_index < 0:
            return
        row = self._chat.row(self._assistant_index)
        blocks = row.get('blocks') or []
        if self._reasoning_index >= len(blocks):
            return
        block = blocks[self._reasoning_index]
        self._chat.patch_block(self._assistant_index, self._reasoning_index,
                               text=(block.get('text') or '') + text)

    def _on_reasoning_finished(self):
        if self._assistant_index >= 0 and self._reasoning_index >= 0:
            self._chat.patch_block(self._assistant_index, self._reasoning_index,
                                   done=True)

    # ── 审批 / 提问 / 计划 / 引用（卡片行）──
    def _on_approval(self, req_id, tool, reason):
        self._chat.append_row({'kind': 'approval', 'reqId': req_id, 'tool': tool,
                               'reason': reason, 'answered': False, 'result': ''})

    def _answer_approval(self, req_id, ok):
        for i in range(self._chat.rowCount()):
            if self._chat.row(i).get('reqId') == req_id:
                self._chat.update_row(i, answered=True,
                                      result=('已允许' if ok else '已拒绝'))
                return i
        return -1

    def _on_ask_user(self, req_id, questions_json):
        try:
            questions = json.loads(questions_json) or []
        except Exception:  # noqa: BLE001
            questions = []
        self._chat.append_row({'kind': 'ask', 'reqId': req_id,
                               'questions': questions, 'answered': False,
                               'digest': ''})

    def _answer_question(self, req_id, answers_json, digest=''):
        for i in range(self._chat.rowCount()):
            if self._chat.row(i).get('reqId') == req_id:
                self._chat.update_row(i, answered=True, digest=digest)
                return i
        return -1

    def _on_plan(self):
        for i in range(self._chat.rowCount()):
            if self._chat.row(i).get('kind') == 'plan':
                self._chat.update_row(i, answered=False, result='')
                return
        self._chat.append_row({'kind': 'plan', 'answered': False, 'result': ''})

    def _on_reference(self, reference):
        # 与 Web 版 app.js 的 referenceAdded 一致：引用进输入框，不往聊天记录插行。
        text = (reference or '').strip()
        if text:
            self.referenceAdded.emit(text)

    def _on_context_stats(self, stats_json):
        try:
            stats = json.loads(stats_json or '{}')
        except Exception:  # noqa: BLE001
            stats = {}
        total = float(stats.get('total') or 0)
        cap = float(stats.get('max') or 0) or 1.0
        pct = stats.get('percentage')
        self._ctx_percent = max(0, min(100, int(round(
            float(pct) if pct is not None else total * 100.0 / cap))))
        self._ctx_text = '上下文已用 %d%%  ~%dK / ~%dK' % (
            self._ctx_percent, round(total / 1000), round(cap / 1000))
        self.ctxChanged.emit()

    # ── QML → core ──
    @Slot(str)
    def sendText(self, text):
        text = (text or '').strip()
        if not text:
            return
        self._core.send_text(text)

    @Slot(str)
    def sendPayload(self, payload_json):
        try:
            json.loads(payload_json)
        except Exception:  # noqa: BLE001
            self.toast.emit('消息格式错误')
            return
        self._core.send_payload(payload_json)

    @Slot()
    def stopClicked(self):
        self._core.stop()

    @Slot()
    def newChat(self):
        self._core.start_new_session()

    @Slot()
    def clearView(self):
        self._core.clear_messages()

    @Slot(result=str)
    def modelsJson(self):
        return self._core.models_json()

    @Slot(str, str)
    def selectModel(self, pid, model):
        self._core.select_model(pid, model)

    @Slot(result=str)
    def sessionsJson(self):
        return self._core.sessions_json()

    @Slot(str)
    def openSession(self, session_id):
        self._core.open_session(session_id)

    @Slot(str)
    def deleteSession(self, session_id):
        self._core.delete_session(session_id)

    @Slot(str, bool)
    def respondApproval(self, req_id, ok):
        self._answer_approval(req_id, bool(ok))
        self._core.resolve_approval(req_id, bool(ok))

    @Slot(str, str)
    def answerQuestion(self, req_id, answers_json):
        try:
            data = json.loads(answers_json or '{}')
            answers = data.get('answers') if isinstance(data, dict) else data
        except Exception:  # noqa: BLE001
            answers = []
        digest = '；'.join(
            ' / '.join([x for x in (a.get('selected') or []) + [a.get('custom') or '']
                        if x])
            for a in (answers or []) if isinstance(a, dict))
        self._answer_question(req_id, answers_json, digest)
        self._core.resolve_ask_user(req_id, answers_json)

    @Slot(bool)
    def planApprove(self, execute):
        for i in range(self._chat.rowCount()):
            if self._chat.row(i).get('kind') == 'plan':
                self._chat.update_row(
                    i, answered=True,
                    result=('✅ 已批准，开始执行' if execute else '✎ 继续修改（保持计划模式）'))
                break
        self._core.plan_approve(bool(execute))

    @Slot(int, int)
    def toggleBlock(self, row_index, block_index):
        """展开/收起某个助手行里的折叠块（思考、工具）。"""
        blocks = self._chat.row(row_index).get('blocks') or []
        if not (0 <= block_index < len(blocks)):
            return
        self._chat.patch_block(row_index, block_index,
                               open=not blocks[block_index].get('open', False))

    # ── 附件 / 文件引用 ──
    @Slot()
    def pickImages(self):
        from PySide6.QtWidgets import QFileDialog
        paths, _ = QFileDialog.getOpenFileNames(
            None, '选择图片', '', '图片 (*.png *.jpg *.jpeg *.bmp *.webp)')
        for path in paths[:6]:
            self.addImage(path)

    @Slot(str)
    def addImage(self, path):
        import base64
        import mimetypes
        import os
        if len(self._images) >= 6:
            self.toast.emit('最多附带 6 张图片')
            return
        try:
            if os.path.getsize(path) > 8 * 1024 * 1024:
                self.toast.emit('图片超过 8MB，已跳过')
                return
            mime = mimetypes.guess_type(path)[0] or 'image/png'
            with open(path, 'rb') as handle:
                data = base64.b64encode(handle.read()).decode('ascii')
        except Exception as exc:  # noqa: BLE001
            self.toast.emit('图片读取失败: %s' % exc)
            return
        self._images.append({'url': 'data:%s;base64,%s' % (mime, data),
                             'name': os.path.basename(path)})
        self.imagesChanged.emit()

    @Slot(int)
    def removeImage(self, index):
        if 0 <= index < len(self._images):
            self._images.pop(index)
            self.imagesChanged.emit()

    @Slot(str, result=str)
    def searchFiles(self, prefix):
        return self._core.search_files(prefix or '')

    @Slot(str, str)
    def sendMessage(self, text, images_json=''):
        """发送：无附件走纯文本，有附件按多模态 payload 交给 core。"""
        if not self._images:
            self._core.send_text(text or '')
            return
        payload = {'text': text or '',
                   'images': [item['url'] for item in self._images]}
        self._images = []
        self.imagesChanged.emit()
        self._core.send_payload(json.dumps(payload, ensure_ascii=False))

    @Slot(result=str)
    def pollState(self):
        return self._core.state_json()

    @Slot()
    def frontendReady(self):
        self._core.emit_ready()

    # ── 状态查询（测试与调试用） ──
    def rows(self):
        return self._chat.rows()


class AgentQmlSidebar(QFrame):
    """QML 侧栏外壳：QmlHost + 左缘拖拽调宽。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('AgentSidebarQml')
        self.setMinimumWidth(300)
        self.setMaximumWidth(720)

        self.core = SidebarCore(self)
        self.tokens = DshTokens(self)
        self.bridge = AgentQmlBridge(self.core, self)
        self._host = QmlHost(qml_entry(), self.bridge, parent=self,
                             object_name='AgentQmlView', tokens=self.tokens)
        self.load_ok = self._host.load_ok
        self.load_error = self._host.load_error
        if not self.load_ok:
            print('[AgentQmlSidebar] QML 装载失败: %s' % self.load_error)

        # 前端就绪：QmlHost 用 setSource 同步加载，走到这里 QML 树与桥的连接都已建好。
        # QML 的 Component.onCompleted 会调一次 frontendReady，这里再兜底一次
        # （emit_ready 幂等，第二次只是重放空队列）。缺这一步时 _ready 恒为 False，
        # 所有 emit_event 永久排队：侧栏不显示消息、徽标停在「选择模型」。
        if self.load_ok and not self.core.ready:
            self.core.emit_ready()

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._host, 1)

        # 拖拽手柄覆盖在 QML 之上，不进布局：进布局会常驻一条 6px 亮带，还把内容
        # 整体右推。它自身透明，占位处露出来的其实是父容器背景色。
        try:
            from core.agent.resize_handle import ResizeHandle
            self._handle = ResizeHandle(self._host)
            self._handle.setFixedWidth(6)
            self._sync_handle_geometry()
        except Exception as exc:  # noqa: BLE001
            print('[AgentQmlSidebar] 拖拽手柄不可用: %s' % exc)
            self._handle = None

        self._drag_line = QFrame(self)
        self._drag_line.setStyleSheet('background-color: #2563eb; border: none;')
        self._drag_line.setFixedWidth(2)
        self._drag_line.hide()
        self._drag_width = None
        if self._handle is not None:
            self._handle.width_changed.connect(self._on_handle_width)
            self._handle.resize_finished.connect(self._on_resize_finished)

        try:
            from core.common.theme_manager import theme_manager
            theme_manager.theme_changed.connect(self.core.on_theme_changed)
        except Exception:  # noqa: BLE001
            pass

        # QML 根 Rectangle 之外还有 widget 自身重绘区与 QQuickWidget 的透明处，
        # 让它们填同一个底色，主题切换时不会闪出另一种灰。
        self.tokens.changed.connect(self._sync_widget_background)
        self._sync_widget_background()

    def __getattr__(self, name):
        """未定义的名字委托给 SidebarCore（侧栏对外的调用面只有这一套）。"""
        core = self.__dict__.get('core')
        if core is not None and hasattr(core, name):
            return getattr(core, name)
        raise AttributeError(name)

    # ── 底色与手柄几何 ──
    def _sync_widget_background(self, *_args):
        """widget 层底色跟随 token（QML 根 Rectangle 已铺满，这里管透明处）。"""
        try:
            base = self.tokens.base
        except Exception:  # noqa: BLE001
            return
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor(base))
        self.setPalette(palette)
        self.setAutoFillBackground(True)

    def _sync_handle_geometry(self):
        """把手柄贴到左缘：宽度固定 6，高度跟宿主走。"""
        if getattr(self, '_handle', None) is None:
            return
        self._handle.setGeometry(0, 0, 6, max(0, self._host.height()))
        self._handle.raise_()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._sync_handle_geometry()

    # ── 拖拽调宽（指示线预览，松手应用） ──
    def _on_handle_width(self, w):
        self._drag_width = w
        win = self.window()
        if self._drag_line.parent() is not win:
            self._drag_line.setParent(win)
        self._drag_line.setGeometry(max(0, win.width() - w - 1), 0, 2, win.height())
        self._drag_line.show()
        self._drag_line.raise_()

    def _on_resize_finished(self, width):
        self._drag_line.hide()
        self.setFixedWidth(self._drag_width or width)

    def shutdown(self):
        # 先隐藏再清场景：直接 setSource(QUrl()) 会让所有绑定重算一次，
        # 此时 Tokens 可能已随 Python 侧回收，日志会刷一片 null 噪声。
        try:
            self.hide()
        except Exception:  # noqa: BLE001
            pass
        try:
            self._host.shutdown()
        except Exception:  # noqa: BLE001
            pass
