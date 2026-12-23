# SPDX-License-Identifier: MIT
"""
统一路径入口（packaging-plan.md P0）

两类根目录：
- resource_root：只读资源根（core/、plugins/、resources/、weights/ 模板），
  开发态等于项目根；打包态由启动器通过 VISIONMIND_HOME 指向 <install>\\app。
 - userdata_root：可写数据根（配置、日志、会话、缓存、状态、用户插件），
  开发态与打包态默认都位于 %LOCALAPPDATA%\\VisionMind
  （非 Windows 为 $XDG_DATA_HOME/VisionMind 或 ~/.local/share/VisionMind）。
  不再把可写运行数据写进源码目录；打包启动器也可通过 VISIONMIND_USERDATA 覆盖。

约定：
- 本模块无状态、实时计算，任何 import 顺序下结果一致；
- 启动器/命令行在进程最早期设置环境变量（--userdata 由 main() 最先调用
  init_paths()，必须早于 settings 等模块的 import）。
- 项目目录默认位于当前用户主目录下的 VisionMindProjects（开发态与打包态一致），
  可用 VISIONMIND_PROJECTS_DIR 环境变量或 core.json 的 outputs_root（设置页「项目根目录」）显式覆盖。
"""
import json
import os

# core/common/app_paths.py -> 上三级为项目根
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

def _env(name: str, default: str = None):
    value = os.environ.get(name)
    return value if value else default


def init_paths(userdata: str = None, home: str = None) -> None:
    """进程最早期设置路径环境变量（幂等）。由 main.py 的 --userdata/--home 参数调用。"""
    if home:
        os.environ["VISIONMIND_HOME"] = os.path.abspath(home)
    if userdata:
        os.environ["VISIONMIND_USERDATA"] = os.path.abspath(userdata)


def resource_root() -> str:
    """只读资源根：core/plugins/resources/config/weights 模板所在目录。"""
    return _env("VISIONMIND_HOME", _PROJECT_ROOT)


def userdata_root() -> str:
    """可写数据根（开发态与打包态默认都在当前用户目录下）。"""
    return _env("VISIONMIND_USERDATA", default_userdata_root())


def default_userdata_root() -> str:
    """可写数据根的用户目录默认值。

    Windows: %LOCALAPPDATA%\\VisionMind；
    非 Windows: $XDG_DATA_HOME/VisionMind 或 ~/.local/share/VisionMind。

    与打包版 bootstrap.py 的安装版 fallback 保持一致；源码目录只保留只读资源。
    """
    if os.name == "nt" or _env("LOCALAPPDATA"):
        base = _env("LOCALAPPDATA") or os.path.join(_user_home(), "AppData", "Local")
    else:
        base = _env("XDG_DATA_HOME") or os.path.join(_user_home(), ".local", "share")
    return os.path.join(base, "VisionMind")


def _is_packaged() -> bool:
    """用户数据目录是否与只读资源根分离（默认开发态与打包态都为 True）。"""
    return userdata_root() != resource_root()


def settings_dir() -> str:
    """用户设置目录：core.json、plugins.json、插件配置、env.json。

    - 默认：VisionMind/settings/；
    - 兼容旧布局：显式令 userdata_root 等于 resource_root 时返回资源根。
    """
    if _is_packaged():
        return os.path.join(userdata_root(), "settings")
    return resource_root()


def flow_configs_dir() -> str:
    """录制/回放/自动化测试流程目录：VisionMind/flow_configs。"""
    return os.path.join(userdata_root(), "flow_configs")


def state_dir() -> str:
    """程序运行状态目录：VisionMind/runtime_state。

    存放 first_run.json（首启记录）、remote_servers.json（远程服务器清单）、
    mcp_core.json / mcp_core.token（本机 MCP 服务状态和令牌）。
    """
    return os.path.join(userdata_root(), "runtime_state")


def logs_dir() -> str:
    """日志目录（崩溃日志、MCP 日志等）：VisionMind/logs。"""
    return _env("VISIONMIND_LOGS_DIR", os.path.join(userdata_root(), "logs"))


def cache_dir() -> str:
    """运行缓存目录：VisionMind/cache。"""
    return os.path.join(userdata_root(), "cache")


def qml_cache_dir() -> str:
    """QML 磁盘缓存目录：VisionMind/cache/qmlcache。

    不显式指定时 Qt 会按 OrganizationName/ApplicationName 在
    %LOCALAPPDATA%\\VisionMind\\VisionMind\\cache 再套一层“应用名”，
    与扁平布局重复。启动时通过 QML_DISK_CACHE_PATH 固定到本目录。
    """
    return os.path.join(cache_dir(), "qmlcache")


def configure_qml_disk_cache() -> str:
    """把 Qt QML 磁盘缓存指向用户数据根下的 cache/qmlcache（尊重已有覆盖）。"""
    path = _env("QML_DISK_CACHE_PATH", qml_cache_dir())
    os.environ.setdefault("QML_DISK_CACHE_PATH", path)
    return path


def default_projects_dir() -> str:
    """项目数据的内置默认目录：当前用户主目录下的 VisionMindProjects。"""
    return os.path.join(_user_home(), "VisionMindProjects")


def _user_home() -> str:
    """当前用户主目录（独立成函数便于测试隔离真实用户目录）。"""
    return os.path.abspath(os.path.expanduser("~"))


def user_settings_path() -> str:
    """用户修改的核心设置覆盖文件：VisionMind/settings/core.json。

    核心 ``core/core.json`` 只是随程序发布的模板，应用运行期间只读它；所有用户
    修改都写入本文件，与插件配置、流程文件一起集中放在用户数据目录。
    ``VISIONMIND_SETTINGS_FILE`` 仅用于隔离测试/便携部署。
    """
    override = _env("VISIONMIND_SETTINGS_FILE")
    if override:
        return os.path.abspath(os.path.expanduser(override))
    return os.path.join(settings_dir(), "core.json")


def user_plugins_dir() -> str:
    """用户自行安装/放置的插件目录：VisionMind/plugins，与内置 ``plugins/`` 分离。

    程序升级只替换内置目录时，这里的旧插件不会被覆盖或删除。
    """
    override = _env("VISIONMIND_USER_PLUGINS_DIR")
    if override:
        return os.path.abspath(os.path.expanduser(override))
    return os.path.join(userdata_root(), "plugins")


def _read_user_settings_entries() -> list:
    """读取 config/core.json 中的条目（列表或 key-value 覆盖都归一为列表）。"""
    path = user_settings_path()
    if not os.path.isfile(path):
        return []
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            loaded = json.load(f)
    except Exception:
        return []
    if isinstance(loaded, dict):
        return [{"key": k, "value": v} for k, v in loaded.items()]
    if isinstance(loaded, list):
        return [it for it in loaded if isinstance(it, dict) and it.get("key")]
    return []


def user_outputs_root() -> str:
    """读取用户设置的「项目根目录」outputs_root（未配置/损坏时返回 ""）。

    读取用户配置文件 config/core.json；读取阶段不创建文件；
    输出值为空/非字符串时视为未设置。
    """
    user_path = user_settings_path()
    if not os.path.isfile(user_path):
        return ""
    for item in _read_user_settings_entries():
        if item.get("key") == "outputs_root":
            value = item.get("value")
            if isinstance(value, str) and value.strip():
                return os.path.abspath(os.path.expanduser(value.strip()))
            return ""
    return ""


def projects_dir() -> str:
    """项目数据目录。

    优先级：VISIONMIND_PROJECTS_DIR 环境变量 >
    用户 config/core.json 的 outputs_root >
    <用户主目录>/VisionMindProjects（内置默认）。

    仅当用户显式设置环境变量或 outputs_root 时才使用其它位置（如旧的
    D:\\VisionMindProjects）；不会因为 D: 盘存在或旧目录有数据而自动切回。
    """
    env_value = _env("VISIONMIND_PROJECTS_DIR")
    if env_value:
        return env_value
    override = user_outputs_root()
    if override:
        return override
    return default_projects_dir()


def test_outputs_dir() -> str:
    """自动化测试产物目录（非软件运行数据）：仓库根 _test_outputs。

    测试报告、运行日志、截图等只在这里生成，并按仓库 .gitignore 的 ``_*/``
    规则自动忽略。可用 VISIONMIND_TEST_OUTPUTS_DIR 覆盖（测试隔离用）。
    """
    return _env("VISIONMIND_TEST_OUTPUTS_DIR") or os.path.join(_PROJECT_ROOT, "_test_outputs")


def sessions_dir() -> str:
    """Agent 对话历史目录：VisionMind/agent_sessions。"""
    return _env("VISIONMIND_SESSIONS_DIR", os.path.join(userdata_root(), "agent_sessions"))


def weights_dir() -> str:
    """权重目录。开发态为项目根 weights/；打包态可用 VISIONMIND_WEIGHTS_DIR 覆盖。"""
    return _env("VISIONMIND_WEIGHTS_DIR", os.path.join(resource_root(), "weights"))


def ensure_userdata_dirs() -> None:
    """创建用户数据根下的可写子目录（安装/首启动时调用）。"""
    for path in (settings_dir(), flow_configs_dir(), state_dir(), logs_dir(), sessions_dir(), cache_dir()):
        os.makedirs(path, exist_ok=True)


def plugins_config_path() -> str:
    """插件启停状态与来源标记：VisionMind/settings/plugins.json。

    首次使用时从只读模板 core/plugins.json 复制；升级覆盖模板不会丢用户开关。
    核心设置 settings/core.json、插件开关 settings/plugins.json、各插件配置
    settings/plugins/<id>/config.json，全部位于用户数据目录的 settings/ 下。
    """
    template = os.path.join(resource_root(), "core", "plugins.json")
    target = os.path.join(settings_dir(), "plugins.json")
    if target == template:
        return target
    if not os.path.exists(target):
        os.makedirs(os.path.dirname(target), exist_ok=True)
        if os.path.exists(template):
            try:
                from .config_io import atomic_copy_file
                atomic_copy_file(template, target)
            except Exception as e:
                print(f"[app_paths] 复制插件配置模板失败，回退模板路径: {e}")
                return template
    return target
