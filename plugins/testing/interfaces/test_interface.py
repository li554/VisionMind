import json
import os
import re
from datetime import datetime

from PySide6.QtWidgets import QVBoxLayout, QFileDialog, QInputDialog

from core.common.widgets.compat import InfoBar
from core.common.widgets.base import Interface
from core.common.action_recorder import ActionRecorder
from core.common.action_registry import action, ActionRegistry


def _scenario_config_dir():
    """测试流程 JSON 的统一目录：开发态为仓库根 config/，打包态为 userdata/config。

    不能依赖 os.getcwd()：agent/自动化执行时 cwd 可能已是 plugins/，
    曾把流程误写进 plugins/config/。也不要直接拼 dirname(...)，那样离开
    源码树（打包安装）就指错位置。
    """
    try:
        from core.common import app_paths
        root = app_paths.userdata_root() if app_paths._is_packaged() else app_paths.resource_root()
        base = os.path.join(root, 'config') if not app_paths._is_packaged() else app_paths.config_dir()
    except Exception:  # noqa: BLE001
        base = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(
                os.path.dirname(os.path.abspath(__file__))))),
            'config')
    try:
        os.makedirs(base, exist_ok=True)
    except OSError:
        pass
    return base


def scenario_defaults():
    """自动化测试的运行参数，取值来自插件配置页（配置 → 自动化测试）。"""
    from core.common.test_engine import default_settings
    return default_settings();


def log_row_limit():
    """运行日志面板保留的最大行数（配置项 test_log_rows）。"""
    from core.common.test_engine import log_row_limit as _limit
    return _limit()



# ─────────────────── 场景文件名 ───────────────────

#: 场景配置统一用 scenario_ 前缀；test_ 是历史前缀，读取时兼容。
SCENARIO_PREFIX = "scenario_"
LEGACY_SCENARIO_PREFIX = "test_"
SCENARIO_PREFIXES = (SCENARIO_PREFIX, LEGACY_SCENARIO_PREFIX)


def scenario_file_name(name: str) -> str:
    """配方名 → 文件名：已带前缀则补 .json，否则加 scenario_ 前缀。"""
    base = str(name or "").strip()
    if base.endswith(".json"):
        base = base[:-5]
    if base.startswith(SCENARIO_PREFIXES):
        return base + ".json"
    return SCENARIO_PREFIX + base + ".json"


def scenario_display_name(file_name: str) -> str:
    """文件名 → 配方名（去掉前缀与扩展名）。"""
    base = file_name
    if base.endswith(".json"):
        base = base[:-5]
    for prefix in SCENARIO_PREFIXES:
        if base.startswith(prefix):
            return base[len(prefix):]
    return base


def list_scenario_files(directory: str) -> list:
    """列出目录下的场景配置文件（新前缀优先，兼容旧前缀）。"""
    if not os.path.isdir(directory):
        return []
    return [fn for fn in sorted(os.listdir(directory))
            if fn.endswith(".json") and fn.startswith(SCENARIO_PREFIXES)]


# ─────────────────── 测试执行（基于 TestEngine） ───────────────────


# ─────────────────── 配方管理器 ───────────────────

class TestRecipeManager:
    """测试流程配方管理器，管理 config/scenario_*.json 文件"""

    def __init__(self):
        self.config_dir = _scenario_config_dir()

    @action("get_test_recipe_list", description="获取所有测试流程配方", category="测试")
    def get_recipe_list(self):
        return [scenario_display_name(fn) for fn in list_scenario_files(self.config_dir)]

    @action("load_test_recipe", description="加载测试流程配方", category="测试",
            params={"recipe_name": "str"})
    def load_recipe(self, recipe_name):
        file_name = scenario_file_name(recipe_name)
        file_path = os.path.join(self.config_dir, file_name)
        if not os.path.exists(file_path):
            return None
        with open(file_path, 'r', encoding='utf-8') as f:
            recipe_data = json.load(f)
        recipe_data['_source_file'] = file_path
        return recipe_data

    @action("save_test_recipe", description="保存测试流程配方", category="测试",
            params={"recipe_name": "str"})
    def save_recipe(self, recipe_name, recipe_data):
        file_name = scenario_file_name(recipe_name)
        file_path = os.path.join(self.config_dir, file_name)
        save_data = {k: v for k, v in recipe_data.items() if not k.startswith('_')}
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(save_data, f, ensure_ascii=False, indent=2)
        return True

    @action("delete_test_recipe", description="删除测试流程配方", category="测试",
            params={"recipe_name": "str"})
    def delete_recipe(self, recipe_name):
        file_name = scenario_file_name(recipe_name)
        file_path = os.path.join(self.config_dir, file_name)
        if os.path.exists(file_path):
            os.remove(file_path)
            return True
        return False

    @action("export_test_recipe", description="导出测试流程配方", category="测试",
            params={"recipe_name": "str", "export_path": "str"})
    def export_recipe(self, recipe_name, export_path):
        data = self.load_recipe(recipe_name)
        if not data:
            return False
        save_data = {k: v for k, v in data.items() if not k.startswith('_')}
        with open(export_path, 'w', encoding='utf-8') as f:
            json.dump(save_data, f, ensure_ascii=False, indent=2)
        return True

    @action("import_test_recipe", description="导入测试流程配方", category="测试",
            params={"import_path": "str"})
    def import_recipe(self, import_path, recipe_name=None):
        if not os.path.exists(import_path):
            return False
        with open(import_path, 'r', encoding='utf-8') as f:
            recipe_data = json.load(f)
        if not recipe_name:
            recipe_name = os.path.splitext(os.path.basename(import_path))[0]
            if recipe_name.startswith(SCENARIO_PREFIXES):
                recipe_name = scenario_display_name(recipe_name)
        original_name = recipe_name
        counter = 1
        while self._recipe_exists(recipe_name):
            recipe_name = f"{original_name}_{counter}"
            counter += 1
        self.save_recipe(recipe_name, recipe_data)
        return recipe_name

    def _recipe_exists(self, recipe_name):
        file_name = scenario_file_name(recipe_name)
        return os.path.exists(os.path.join(self.config_dir, file_name))



# ─────────────────── 主界面 ───────────────────

class TestInterface(Interface):
    """自动化测试界面 — 界面全部由 TestPage.qml 渲染，本类只管流程与引擎"""

    #: 主窗口与 QML 冒烟测试按这个标记识别「纯 QML 页」
    _qml_page = True

    def __init__(self, main_window, parent=None):
        super().__init__("自动化测试", parent)
        self.main_window = main_window
        self._steps = []          # 步骤数据列表
        self._test_engine = None
        self._current_file_path = None
        self._loaded_scenarios = []
        self._loaded_settings = {}

        self.recipe_manager = TestRecipeManager()

        self._setup_ui()
        self._connect_signals()

    # ───────── UI ─────────

    def _setup_ui(self):
        """界面只有 QML 一版：三栏、参数面板与日志都由 TestPage.qml 渲染。"""
        page = self._setup_qml_ui()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(page, 1)
        self._qml_view = page
        self._install_qml_compat(page)

    def _setup_qml_ui(self):
        """装载 QML 页；装载失败直接抛错——没有 QWidget 回退版可以顶替"""
        from .qml_page import TestQmlPage

        page = TestQmlPage(self)
        if not page.load_ok:
            raise RuntimeError('自动化测试页的 QML 装载失败：%s'
                               % (page.load_error or '未知原因'))
        return page

    def _install_qml_compat(self, page):
        """给旧代码里的 log_text 挂一个代理，把日志转进 QML 日志模型。

        其余旧控件（status_label、step_table、prop_panel 等）的调用点已随
        QWidget 界面一起删除，不再需要空操作占位。
        """
        bridge = getattr(page, 'bridge', None)

        class _LogProxy:
            """旧的 log_text（QTextEdit）代理，转写 QML 日志模型。"""

            def append(self, text):
                if bridge is None:
                    return
                clean = re.sub(r'<[^>]+>', '', str(text or ''))
                for line in clean.splitlines():
                    line = line.strip()
                    if line:
                        bridge.log_model.append(line, 'info')

            def clear(self):
                if bridge is not None:
                    bridge.log_model.clear()

            def setText(self, text):
                if text:
                    self.append(text)

            def setPlaceholderText(self, text):
                pass

        self.log_text = _LogProxy()

    # ───────── 信号连接 ─────────

    def _connect_signals(self):
        """界面信号全部由 QML 侧发起（TestPage.qml + TestQmlBridge），这里没有要接的。"""
        # 快捷键由 TestPage.qml 的 Shortcut 声明（F5 / Ctrl+Return / Delete / Ctrl+S）

    # ───────── 步骤运行状态 ─────────

    def _sync_step_states(self):
        """保持 _step_states 与 _steps 等长（新步骤默认「待运行」）。"""
        states = getattr(self, '_step_states', None)
        if not isinstance(states, list):
            states = []
        if len(states) < len(self._steps):
            states.extend(['待运行'] * (len(self._steps) - len(states)))
        elif len(states) > len(self._steps):
            del states[len(self._steps):]
        self._step_states = states
        return states

    def _qml_running(self, running):
        """把回放流程的运行状态推给 QML 顶栏（与 runAll 的自动切换一致）。"""
        bridge = getattr(getattr(self, '_qml_view', None), 'bridge', None)
        setter = getattr(bridge, 'setRunning', None)
        if callable(setter):
            setter(bool(running))

    def _step_model(self):
        """QML 侧的步骤模型（TestPage.qml 按它的 state 列渲染状态）。"""
        bridge = getattr(getattr(self, '_qml_view', None), 'bridge', None)
        return getattr(bridge, 'step_model', None)

    def _paint_step_row(self, row):
        """把某一行的运行状态推给 QML 步骤模型。"""
        states = self._sync_step_states()
        if row < 0 or row >= len(states):
            return
        model = self._step_model()
        if model is not None:
            model.set_state(row, states[row])

    def _set_step_state(self, row, state):
        states = self._sync_step_states()
        if 0 <= row < len(states):
            states[row] = state
            self._paint_step_row(row)
            return True
        return False

    def _reset_step_states(self):
        self._step_states = ['待运行'] * len(self._steps)
        model = self._step_model()
        if model is not None:
            model.reset_states()

    # ───────── 步骤操作 ─────────

    def _refresh_step_list(self):
        """把 self._steps 同步进 QML 步骤模型，行与状态由 TestPage.qml 渲染。"""
        page = getattr(self, '_qml_view', None)
        reload_fn = getattr(page, 'reload', None)
        if callable(reload_fn):
            reload_fn()

    def _load_json_config(self, file_path):
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                config = json.load(f)

            scenarios = config.get('test_scenarios', [])
            self._loaded_scenarios = scenarios

            # 合并所有启用场景的步骤
            all_steps = []
            for scenario in scenarios:
                if scenario.get('enabled', True):
                    all_steps.extend(scenario.get('steps', []))

            self._steps = all_steps
            self._current_file_path = file_path
            self._refresh_step_list()
            InfoBar.success("已加载", f"加载了 {len(all_steps)} 个步骤", parent=self)
            self._log(f'已加载: {file_path}，共 {len(all_steps)} 个步骤', 'info')
        except Exception as e:
            InfoBar.error("加载失败", str(e), parent=self)

    def _save_to_file(self, file_path):
        try:
            config = self.get_current_recipe_data()
            with open(file_path, 'w', encoding='utf-8') as f:
                json.dump(config, f, ensure_ascii=False, indent=2)
            InfoBar.success("已保存", f"保存到 {os.path.basename(file_path)}", parent=self)
        except Exception as e:
            InfoBar.error("保存失败", str(e), parent=self)

    # ───────── 配方 ─────────

    def _on_recipe(self):
        """打开配方管理对话框（RecipeDialog.qml，数据与动作经 QML bridge 转发）。"""
        bridge = getattr(getattr(self, '_qml_view', None), 'bridge', None)
        if bridge is None:
            return
        bridge.openRecipe()

    @action("testing.apply_test_recipe", description="应用测试流程配方", category="自动化测试")
    def apply_recipe(self, recipe_data):
        if not recipe_data or 'test_scenarios' not in recipe_data:
            return
        self._loaded_scenarios = recipe_data.get('test_scenarios', [])
        all_steps = []
        for scenario in self._loaded_scenarios:
            if scenario.get('enabled', True):
                all_steps.extend(scenario.get('steps', []))
        self._steps = all_steps
        self._refresh_step_list()
        source = recipe_data.get('_source_file', '')
        if source:
            self._current_file_path = source
        self._log(f'已应用配方，共 {len(all_steps)} 个步骤', 'success')

    @action("testing.get_current_recipe_data", description="获取当前配方数据", category="自动化测试")
    def get_current_recipe_data(self):
        return {
            "test_scenarios": [{
                "name": "测试流程",
                "description": "",
                "enabled": True,
                "steps": self._steps,
            }],
            "settings": scenario_defaults()
        }

    # ───────── 刷新 ─────────

    def refresh_toolbox(self):
        """刷新 QML 动作库（插件加载完成、动作注册变化时调用）。"""
        bridge = getattr(getattr(self, '_qml_view', None), 'bridge', None)
        if bridge is not None:
            bridge.refreshActions()

    # ───────── 录制 / 回放 ─────────

    _RECORD_SELF_ACTIONS = (
        "testing.start_test_recording",
        "testing.stop_test_recording",
        "testing.replay_test_recipe",
        "testing.get_test_recording_state",
        "testing.scenario_draft",
        "testing.create_scenario",
        "testing.set_step_param",
        "testing.explain_scenario",
    )

    @staticmethod
    def _recipe_dir():
        return _scenario_config_dir()

    def _recipe_path(self, name):
        safe = ''.join(ch for ch in str(name) if ch not in '\\/:*?"<>|').strip()
        return os.path.join(self._recipe_dir(), scenario_file_name(safe or "recorded"))

    def _sync_record_button(self):
        """返回当前是否在录制；录制按钮的外观由 TestPage.qml 自己维护。"""
        try:
            return bool(ActionRecorder.instance().is_recording)
        except Exception:
            return False

    def _record_steps(self, name=''):
        """切换录制状态：未录制则开始，正在录制则停止并保存到 config/scenario_*.json。"""
        rec = ActionRecorder.instance()
        if rec.is_recording:
            scenario = rec.stop()
            steps = [s for s in (scenario.get('steps') or [])
                     if s.get('action') not in self._RECORD_SELF_ACTIONS]
            scenario['steps'] = steps
            self._sync_record_button()
            if not steps:
                InfoBar.warning('录制为空', '没有捕获到任何操作步骤', parent=self)
                return {'status': 'empty', 'steps': 0}
            label = str(scenario.get('name') or '录制流程')
            path = self._recipe_path(label)
            rec.save_to_file(path, scenario)
            self._load_scenario_into_editor(path)
            InfoBar.success('录制完成', f'已保存 {len(steps)} 步到 {path}', parent=self)
            return {'status': 'saved', 'path': path, 'steps': len(steps)}

        if not str(name).strip():
            default = f'录制_{datetime.now():%H%M%S}'
            name, ok = QInputDialog.getText(self, '开始录制', '场景名称：', text=default)
            if not ok or not str(name).strip():
                return {'status': 'cancelled'}
        label = str(name).strip()
        rec.start(label)
        self._sync_record_button()
        InfoBar.info('开始录制', '在其它界面上的操作会被记录，完成后回到本页点击「停止录制」', parent=self)
        return {'status': 'recording', 'name': label}

    def _load_scenario_into_editor(self, path):
        """把流程文件载入步骤列表（复用 _load_json_config），并记住文件里的 settings。"""
        if not path or not os.path.isfile(path):
            InfoBar.warning('加载失败', f'流程文件不存在: {path}', parent=self)
            return False
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except Exception as exc:
            InfoBar.error('加载失败', f'{path}: {exc}', parent=self)
            return False
        if not (data.get('test_scenarios') or []):
            InfoBar.warning('加载失败', '文件里没有 test_scenarios', parent=self)
            return False
        self._load_json_config(path)
        self._loaded_settings = dict(data.get('settings') or {})
        return bool(self._loaded_scenarios)

    def _replay_file(self, path):
        """用内置引擎回放一个流程文件。"""
        from core.common.test_engine import TestEngine

        engine = TestEngine(self.main_window)
        if not engine.load_scenarios(path):
            InfoBar.warning('回放失败', f'无法加载流程: {path}', parent=self)
            return {'status': 'error', 'message': f'无法加载流程: {path}'}
        self._load_scenario_into_editor(path)
        result = self._start_engine(engine)
        result['path'] = path
        return result

    def _on_record_clicked(self):
        self._record_steps()

    def _on_replay(self):
        start_dir = self._recipe_dir()
        path, _ = QFileDialog.getOpenFileName(
            self, '回放测试流程', start_dir, '测试流程 (test_*.json);;JSON (*.json)')
        if path:
            self._replay_file(path)

    @action('testing.start_test_recording',
            description='开始录制操作流程；若正在录制则停止并保存为 config/scenario_*.json',
            category='自动化测试', scope='agent',
            params={'name': {'type': 'str', 'description': '场景名称（可选，缺省自动命名）'}})
    def start_test_recording(self, name=''):
        return self._record_steps(name)

    @action('testing.stop_test_recording',
            description='停止录制并把已录制的步骤保存为 config/scenario_*.json',
            category='自动化测试', scope='agent')
    def stop_test_recording(self):
        if not ActionRecorder.instance().is_recording:
            return {'status': 'idle', 'message': '当前没有在录制'}
        return self._record_steps()

    @action('testing.replay_test_recipe',
            description='回放指定的测试流程文件（config/scenario_*.json）',
            category='自动化测试', scope='agent',
            params={'path': {'type': 'str', 'description': '流程文件路径'}})
    def replay_test_recipe(self, path):
        if not path or not os.path.isfile(path):
            return {'status': 'error', 'message': f'流程文件不存在: {path}'}
        return self._replay_file(path)


    @action('testing.get_test_recording_state',
            description='查询是否正在录制以及已录制步数',
            category='自动化测试', scope='agent', read_only=True)
    def get_test_recording_state(self):
        rec = ActionRecorder.instance()
        return {'recording': rec.is_recording, 'steps': rec.step_count}

    # ───────── 由 agent 生成 / 检查流程 ─────────

    @staticmethod
    def _coerce_value(value):
        """把界面/agent 传进来的字符串尽量转成 bool/int/float/list/dict。"""
        if not isinstance(value, str):
            return value
        text = value.strip()
        if not text:
            return value
        low = text.lower()
        if low in ('true', 'false'):
            return low == 'true'
        if low in ('none', 'null'):
            return None
        if text[0] in '{["' or text[0].isdigit() or (text[0] == '-' and text[1:2].isdigit()):
            try:
                return json.loads(text)
            except Exception:  # noqa: BLE001
                return value
        return value

    @staticmethod
    def _registry():
        from core.common.action_registry import ActionRegistry
        return ActionRegistry.instance()

    def _draft_actions(self, intent, limit=10):
        """按意图给动作打分（名称/描述/类别/参数名都参与）。"""
        from core.common.ui_guide import term_tokens

        registry = self._registry()
        words = term_tokens(intent)
        scored = []
        for meta in registry.list_actions():
            haystack = ' '.join([meta.name, meta.description or '', meta.category or '',
                                 ' '.join(meta.params or {})]).lower()
            score = 0
            for word in words:
                if word in meta.name.lower():
                    score += 5
                if word in (meta.description or '').lower():
                    score += 3
                if word in haystack:
                    score += 1
            if not words and meta.scope == 'ui':
                score = 1
            if score > 0:
                scored.append((score, meta))
        scored.sort(key=lambda pair: (-pair[0], pair[1].name))
        top = [meta for _score, meta in scored[:max(1, min(int(limit or 10), 30))]]
        return [registry.describe_action(meta.name) for meta in top]

    @action('testing.scenario_draft',
            description='按一句话需求草拟测试流程：返回可用动作（含参数与示例）与流程骨架，供再调 testing.create_scenario',
            category='自动化测试', scope='agent', read_only=True,
            params={
                'intent': {'type': 'str', 'required': True,
                           'description': '想测什么，如 导入图片后画一个框并保存'},
                'limit': {'type': 'int', 'default': 10, 'description': '候选动作数量上限'},
            })
    def scenario_draft(self, intent, limit=10):
        actions = self._draft_actions(intent, limit)
        if not actions:
            return {'status': 'empty', 'intent': intent,
                    'message': '没有匹配的动作，可先用 action.search 或 ui.search 检索',
                    'template': None}
        steps = []
        for info in actions[:3]:
            example = (info.get('usage') or {}).get('params') or {}
            steps.append({'action': info['name'],
                          'description': info.get('description') or '',
                          'params': example})
        return {
            'status': 'ok',
            'intent': intent,
            'actions': actions,
            'template': {
                'test_scenarios': [{
                    'name': str(intent)[:20] or '新流程',
                    'description': str(intent),
                    'enabled': True,
                    'steps': steps,
                }],
                'settings': scenario_defaults(),
            },
            'next': '挑出需要的动作后调用 testing.create_scenario(name=..., steps=[...])',
        }

    def _suggest_actions(self, names, limit=5):
        """给未知动作名找近似候选（按 2-gram 命中数）。"""
        from core.common.ui_guide import term_tokens

        registry = self._registry()
        known = [meta.name for meta in registry.list_actions()]
        out = []
        for raw in names:
            words = term_tokens(raw)
            hits = []
            for name in known:
                score = sum(1 for word in words if word in name.lower())
                if score:
                    hits.append((score, name))
            hits.sort(key=lambda pair: (-pair[0], pair[1]))
            out.extend(name for _score, name in hits[:limit])
        return list(dict.fromkeys(out))

    @action('testing.create_scenario',
            description='用给定步骤创建测试流程文件（config/scenario_<name>.json）并载入编辑器',
            category='自动化测试', scope='agent',
            params={
                'name': {'type': 'str', 'required': True, 'description': '流程文件名（不带 test_ 前缀）'},
                'steps': {'type': 'str', 'required': True,
                          'description': '步骤数组（JSON 字符串或列表），每步 {action, description, params}'},
                'description': {'type': 'str', 'description': '流程说明'},
                'save': {'type': 'bool', 'default': True, 'description': '是否落盘'},
            })
    def create_scenario(self, name, steps, description='', save=True):
        registry = self._registry()
        if isinstance(steps, str):
            try:
                steps = json.loads(steps)
            except Exception as exc:  # noqa: BLE001
                return {'status': 'error', 'message': '步骤不是合法 JSON: %s' % exc}
        if not isinstance(steps, list) or not steps:
            return {'status': 'error', 'message': '步骤必须是非空数组'}
        normalized = []
        unknown = []
        for index, raw in enumerate(steps, 1):
            if not isinstance(raw, dict) or not raw.get('action'):
                return {'status': 'error', 'message': '第 %d 步缺少 action' % index}
            action_name = str(raw['action']).strip()
            if not registry.has_action(action_name):
                unknown.append(action_name)
                continue
            meta = registry.describe_action(action_name) or {}
            params = raw.get('params') if isinstance(raw.get('params'), dict) else {}
            if not params:
                params = {k: v for k, v in raw.items()
                          if k not in ('action', 'description', 'params', 'wait_after')}
            step = {'action': action_name,
                    'description': raw.get('description') or meta.get('description') or action_name,
                    'params': {k: self._coerce_value(v) for k, v in params.items()}}
            if raw.get('wait_after') is not None:
                step['wait_after'] = raw['wait_after']
            normalized.append(step)
        if unknown:
            suggestions = self._suggest_actions(unknown)
            return {'status': 'error',
                    'message': '未知动作: %s' % ', '.join(unknown),
                    'suggestions': suggestions,
                    'hint': '可用 action.search 或 action.describe 查动作名'}
        scenario = {'test_scenarios': [{
            'name': str(name) or '新流程',
            'description': str(description or ''),
            'enabled': True,
            'steps': normalized,
        }], 'settings': scenario_defaults()}
        path = ''
        if save:
            path = self._recipe_path(name)
            try:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, 'w', encoding='utf-8') as f:
                    json.dump(scenario, f, ensure_ascii=False, indent=2)
            except Exception as exc:  # noqa: BLE001
                return {'status': 'error', 'message': '写入失败: %s' % exc}
        if path:
            self._load_scenario_into_editor(path)
        self._log('已由 agent 创建流程 %s（%d 步）' % (path or scenario['test_scenarios'][0]['name'],
                                                      len(normalized)), 'success')
        return {'status': 'ok', 'path': path, 'steps': len(normalized),
                'scenario': scenario['test_scenarios'][0]}

    @action('testing.set_step_param',
            description='修改当前流程里某一步的参数',
            category='自动化测试', scope='agent',
            params={
                'row': {'type': 'int', 'required': True, 'description': '步骤序号（从 1 开始）'},
                'key': {'type': 'str', 'required': True, 'description': '参数名'},
                'value': {'type': 'str', 'required': True, 'description': '参数值（会自动转类型）'},
            })
    def set_step_param(self, row, key, value):
        try:
            index = int(row) - 1
        except (TypeError, ValueError):
            return {'status': 'error', 'message': '步骤序号必须是整数'}
        if index < 0 or index >= len(self._steps):
            return {'status': 'error',
                    'message': '步骤序号超出范围（共 %d 步）' % len(self._steps)}
        step = self._steps[index]
        params = step.get('params')
        if not isinstance(params, dict):
            params = {k: v for k, v in step.items() if k not in ('action', 'description', 'wait_after')}
            step['params'] = params
        params[str(key)] = self._coerce_value(value)
        self._refresh_step_list()
        return {'status': 'ok', 'row': index + 1, 'action': step.get('action'),
                'params': params}

    @action('testing.explain_scenario',
            description='逐条解释一个测试流程文件在做什么（动作中文说明与参数）',
            category='自动化测试', scope='agent', read_only=True,
            params={'path': {'type': 'str', 'description': '流程文件路径；留空=当前编辑中的流程'}})
    def explain_scenario(self, path=''):
        registry = self._registry()
        if path:
            if not os.path.isfile(path):
                return {'status': 'error', 'message': '流程文件不存在: %s' % path}
            try:
                with open(path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
            except Exception as exc:  # noqa: BLE001
                return {'status': 'error', 'message': '读取失败: %s' % exc}
            scenarios = data.get('test_scenarios') or []
        else:
            scenarios = (self._loaded_scenarios
                         or [{'name': '当前编辑', 'steps': self._steps}])
        out = []
        for scenario in scenarios:
            steps = []
            for index, step in enumerate(scenario.get('steps') or [], 1):
                name = step.get('action') or ''
                meta = registry.describe_action(name) if name else None
                params = step.get('params')
                if not isinstance(params, dict):
                    params = {k: v for k, v in step.items()
                              if k not in ('action', 'description', 'params', 'wait_after')}
                steps.append({
                    'index': index,
                    'action': name,
                    'title': (meta or {}).get('description') or step.get('description') or name,
                    'known': bool(meta),
                    'description': step.get('description') or '',
                    'params': params,
                })
            out.append({'name': scenario.get('name') or '未命名',
                        'description': scenario.get('description') or '',
                        'enabled': scenario.get('enabled', True),
                        'steps': steps})
        return {'status': 'ok', 'path': path or (self._current_file_path or ''),
                'scenarios': out,
                'total_steps': sum(len(s['steps']) for s in out)}


    # ───────── 运行/停止 ─────────

    def _start_engine(self, engine=None):
        """启动测试引擎。engine 为 None 时用当前步骤列表构造场景。"""
        from core.common.test_engine import TestEngine

        self._qml_running(True)
        self.log_text.clear()
        self._run_started_at = datetime.now()
        self._active_step_index = -1
        self._reset_step_states()

        if engine is None:
            engine = TestEngine(self.main_window)
            if self._loaded_scenarios:
                engine.scenarios = [dict(s) for s in self._loaded_scenarios]
            else:
                engine.scenarios = [{
                    "name": "测试流程",
                    "description": "",
                    "enabled": True,
                    "steps": self._steps,
                }]
            engine.settings = scenario_defaults()
            engine.settings.update(self._loaded_settings or {})

        # 连接信号
        engine.test_started.connect(self._on_engine_scenario_started)
        engine.test_step_started.connect(self._on_engine_step_started)
        engine.test_step_completed.connect(self._on_engine_step_completed)
        engine.test_completed.connect(self._on_engine_scenario_completed)
        engine.all_tests_completed.connect(self._on_engine_all_completed)

        self._test_engine = engine
        engine.start_tests()
        return {"status": "running", "scenarios": len(engine.scenarios)}

    def _on_engine_scenario_started(self, scenario_name):
        self._log(f'开始场景: {scenario_name}', 'info')

    def _on_engine_step_started(self, action, description):
        self._log(f'▶ {action} - {description}', 'info')
        # 顺序推进匹配动作名，避免同名动作错位
        start = max(0, int(getattr(self, '_active_step_index', -1)) + 1)
        index = -1
        for i in range(start, len(self._steps)):
            if self._steps[i].get('action') == action:
                index = i
                break
        if index < 0:
            for i, step in enumerate(self._steps):
                if step.get('action') == action:
                    index = i
                    break
        self._active_step_index = index
        if index >= 0:
            self._set_step_state(index, '运行中')

    def _on_engine_step_completed(self, action, description, success):
        status = '✓' if success else '✗'
        self._log(f'{status} {action}', 'success' if success else 'error')
        index = int(getattr(self, '_active_step_index', -1))
        if not (0 <= index < len(self._steps)):
            index = -1
            for i, step in enumerate(self._steps):
                if step.get('action') == action:
                    index = i
                    break
        if 0 <= index < len(self._steps):
            self._set_step_state(index, '成功' if success else '失败')

    def _on_engine_scenario_completed(self, scenario_name, success, message):
        status = '成功' if success else '失败'
        self._log(f'场景 {scenario_name}: {status} - {message}', 'success' if success else 'error')

    def _on_engine_all_completed(self, success_count, total_count):
        self._qml_running(False)

        if total_count > 0 and success_count == total_count:
            InfoBar.success("测试完成", f"全部 {total_count} 个场景通过", parent=self)
        elif total_count > 0:
            InfoBar.warning("测试完成", f"{success_count}/{total_count} 个场景通过", parent=self)

    # ───────── 日志 ─────────

    def _log(self, message, level='info'):
        ts = datetime.now().strftime('%H:%M:%S')
        color_map = {'info': '#00A1FF', 'success': '#00CC00', 'warning': '#FFA500', 'error': '#FF3300'}
        color = color_map.get(level, '#00A1FF')
        self.log_text.append(f'<span style="color:gray;">[{ts}]</span> <span style="color:{color};">{message}</span>')

    # ───────── @action 方法 ─────────

    @action("testing.load_test_scenario", description="从配置文件加载测试场景", category="自动化测试",
            params={"scenario_file": "str"})
    def load_scenario(self, scenario_file: str = ""):
        if not scenario_file:
            return False
        config_dir = _scenario_config_dir()
        file_path = os.path.join(config_dir, scenario_file) if not os.path.isabs(scenario_file) else scenario_file
        if not os.path.exists(file_path):
            return False
        self._load_json_config(file_path)
        return True

    @action("testing.get_test_scenario", description="获取指定索引的场景数据", category="自动化测试",
            params={"scenario_index": "int"})
    def get_scenario(self, scenario_index: int = 0):
        if 0 <= scenario_index < len(self._loaded_scenarios):
            return str(self._loaded_scenarios[scenario_index])
        return ""

    @action("testing.get_test_step_data", description="获取指定步骤的数据", category="自动化测试",
            params={"step_index": "int"})
    def get_step_data(self, step_index: int = 0):
        if 0 <= step_index < len(self._steps):
            return str(self._steps[step_index])
        return ""
