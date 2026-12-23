# SPDX-License-Identifier: MIT
"""
统一路径入口（packaging-plan.md P0）

两类根目录：
- resource_root：只读资源根（core/、plugins/、resources/、config/、weights/ 模板），
  开发态等于项目根；打包态由启动器通过 VISIONMIND_HOME 指向 <install>\\app。
- userdata_root：可写数据根（配置、项目、输出、日志、缓存、状态），
  开发态等于项目根（与旧行为完全一致）；打包态由启动器通过
  VISIONMIND_USERDATA 指向安装目录的 userdata 或 %LOCALAPPDATA%\\VisionMind\\userdata。

约定：
- 本模块无状态、实时计算，任何 import 顺序下结果一致；
- 启动器/命令行在进程最早期设置环境变量（--userdata 由 main() 最先调用
  init_paths()，必须早于 settings 等模块的 import）。
- 项目目录默认位于当前用户主目录下的 VisionMindProjects（开发态与打包态一致），
  不再依赖 D 盘或 userdata 位置；可用 VISIONMIND_PROJECTS_DIR 环境变量或 core.json 的
  outputs_root（设置页「项目根目录」）显式覆盖。旧的 D:\\VisionMindProjects 仅作为
  历史数据位置保留（legacy_projects_dir()/migrate_legacy_projects()），不会自动搬动。
"""
import json
import os
import shutil

# core/common/app_paths.py -> 上三级为项目根
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 旧版本硬编码的项目数据默认落点（仅用于历史数据提示/显式迁移，不再作为默认值）。
LEGACY_PROJECTS_DIR = r"D:\VisionMindProjects"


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
    """可写数据根。未设置（开发态）时返回项目根，保持旧行为。"""
    return _env("VISIONMIND_USERDATA", resource_root())


def _is_packaged() -> bool:
    return userdata_root() != resource_root()


def config_dir() -> str:
    """用户配置目录（core.json、plugins.json、插件配置、env.json）。

    - 开发态：返回资源根，使 user_config_path 的目标与模板重合（core/core.json 等原位置不变）；
    - 打包态：userdata/config/（注意不能是项目根 config/，那是测试流程 JSON 目录）。
    """
    if _is_packaged():
        return os.path.join(userdata_root(), "config")
    return resource_root()


def state_dir() -> str:
    """运行状态目录（first_run.json、mcp_core.json 等）：outputs/states。

    开发态即项目根 outputs/states，打包态为 userdata/outputs/states。
    旧版 <userdata>/state 与 <userdata>/output/state 的内容会在首次访问时搬过来。
    """
    target = os.path.join(outputs_dir(), "states")
    _migrate_legacy_state(target)
    return target


_legacy_state_migrated = False


def _migrate_legacy_state(target: str) -> None:
    """把旧版 <userdata>/state 的内容搬到输出目录下（每进程一次，失败忽略）。"""
    global _legacy_state_migrated
    if _legacy_state_migrated:
        return
    _legacy_state_migrated = True
    legacy_dirs = [
        os.path.join(userdata_root(), "output", "state"),
        os.path.join(userdata_root(), "state"),
    ]
    for legacy in legacy_dirs:
        legacy = os.path.abspath(legacy)
        if legacy == os.path.abspath(target) or not os.path.isdir(legacy):
            continue
        try:
            import shutil
            os.makedirs(target, exist_ok=True)
            for name in os.listdir(legacy):
                src = os.path.join(legacy, name)
                dst = os.path.join(target, name)
                if not os.path.exists(dst):
                    shutil.move(src, dst)
            try:
                os.rmdir(legacy)
            except OSError:
                pass
        except Exception as exc:
            print(f"[app_paths] 迁移旧 state 目录失败（已忽略）: {exc}")


def logs_dir() -> str:
    """日志目录（崩溃日志、MCP 日志等）：outputs/logs。"""
    return _env("VISIONMIND_LOGS_DIR", os.path.join(outputs_dir(), "logs"))


def cache_dir() -> str:
    """运行缓存目录。"""
    return os.path.join(userdata_root(), "cache")


def default_projects_dir() -> str:
    """项目数据的内置默认目录：当前用户主目录下的 VisionMindProjects。"""
    return os.path.join(_user_home(), "VisionMindProjects")


def _user_home() -> str:
    """当前用户主目录（独立成函数便于测试隔离真实用户目录）。"""
    return os.path.abspath(os.path.expanduser("~"))


def user_settings_path() -> str:
    """用户修改的配置覆盖文件：用户主目录下的 ``.vm-settings.json``。

    核心 ``core/core.json`` 只是随程序发布的模板，应用运行期间只读它；所有用户
    修改都写入本文件。``VISIONMIND_SETTINGS_FILE`` 仅用于隔离测试/便携部署。
    """
    override = _env("VISIONMIND_SETTINGS_FILE")
    if override:
        return os.path.abspath(os.path.expanduser(override))
    return os.path.join(_user_home(), ".vm-settings.json")


def user_plugins_dir() -> str:
    """用户自行安装/放置的插件目录，与程序内置的 ``plugins/`` 分离。

    程序升级只替换内置目录时，这里的旧插件不会被覆盖或删除。
    """
    override = _env("VISIONMIND_USER_PLUGINS_DIR")
    if override:
        return os.path.abspath(os.path.expanduser(override))
    return os.path.join(userdata_root(), "plugins_user")


def _read_user_settings_entries() -> list:
    """读取 ``.vm-settings.json`` 中的条目（列表或 key-value 覆盖都归一为列表）。"""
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

    优先读取用户目录的 ``.vm-settings.json``；仅当其中没有 outputs_root 时，才
    兼容读取旧版 ``core/core.json`` 中遗留的值（自动迁移到用户文件之前）。
    读取阶段不创建文件；输出值为空/非字符串时视为未设置。
    """
    user_path = user_settings_path()
    if os.path.isfile(user_path):
        for item in _read_user_settings_entries():
            if item.get("key") == "outputs_root":
                value = item.get("value")
                if isinstance(value, str) and value.strip():
                    return os.path.abspath(os.path.expanduser(value.strip()))
                return ""
    path = os.path.join(config_dir(), "core", "core.json")
    if not os.path.isfile(path):
        return ""
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            loaded = json.load(f)
    except Exception as exc:
        print(f"[app_paths] 读取项目根目录配置 {path} 失败，已忽略: {exc}")
        return ""
    value = ""
    if isinstance(loaded, dict):
        value = loaded.get("outputs_root")
    elif isinstance(loaded, list):
        for item in loaded:
            if isinstance(item, dict) and item.get("key") == "outputs_root":
                value = item.get("value")
                break
    if isinstance(value, str) and value.strip():
        return os.path.abspath(os.path.expanduser(value.strip()))
    return ""


_legacy_notice_shown = set()


def projects_dir() -> str:
    """项目数据目录。

    优先级：VISIONMIND_PROJECTS_DIR 环境变量 >
    用户 .vm-settings.json（迁移前兼容 core.json）的 outputs_root >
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
    default = default_projects_dir()
    _notify_legacy_projects_once(default)
    return default


def legacy_projects_dir() -> str:
    """旧版本硬编码的项目目录（D:\\VisionMindProjects）；仅用于提示与显式迁移。"""
    return _env("VISIONMIND_LEGACY_PROJECTS_DIR", LEGACY_PROJECTS_DIR)


def _notify_legacy_projects_once(default_target: str) -> None:
    """默认目录为空而旧目录有数据时，打印一次可读提示（不改动任何目录）。"""
    legacy = legacy_projects_dir()
    try:
        if os.path.abspath(default_target) == os.path.abspath(legacy):
            return
        if not os.path.isdir(legacy) or not os.listdir(legacy):
            return
        if os.path.isdir(default_target) and os.listdir(default_target):
            return
    except OSError:
        return
    key = (os.path.abspath(default_target), os.path.abspath(legacy))
    if key in _legacy_notice_shown:
        return
    _legacy_notice_shown.add(key)
    core_json = os.path.join(config_dir(), "core", "core.json")
    print(
        f"[app_paths] 检测到旧项目数据目录 {legacy}。新默认目录为 {default_target}，"
        f"旧数据原样保留在旧目录，未自动复制或覆盖。继续使用旧目录：设置环境变量 "
        f"VISIONMIND_PROJECTS_DIR={legacy}，或在 {core_json} 的 outputs_root 填入该路径"
        f"（设置页「项目根目录」）；也可以调用 "
        f"core.common.app_paths.migrate_legacy_projects() 安全迁移（不覆盖已有项）。"
    )


def migrate_legacy_projects(target: str = None, legacy: str = None, move: bool = False) -> dict:
    """把旧项目目录的数据安全合并到新项目目录（显式调用，不在默认读取流程中自动执行）。

    - 默认复制（move=False）：旧目录完整保留作为兜底；
    - 目标目录中已存在的同名条目一律跳过，不覆盖、不合并替换，旧条目原样保留；
    - move=True 时只删除已成功复制到目标的旧条目（逐个顶层条目处理）；
    - 卸载/升级流程不会调用本函数，也不会自动删除任何旧目录。

    返回 {"ok": bool, "target", "legacy", "copied": [...], "moved": [...],
    "skipped": [...], "errors": [...]}。ok 仅在无错误时为 True。
    """
    target = os.path.abspath(target or default_projects_dir())
    legacy = os.path.abspath(legacy or legacy_projects_dir())
    result = {"ok": False, "target": target, "legacy": legacy,
              "copied": [], "moved": [], "skipped": [], "errors": []}
    if target == legacy:
        result["errors"].append("源目录与目标目录相同，无需迁移")
        return result
    if not os.path.isdir(legacy):
        result["errors"].append(f"旧项目目录不存在: {legacy}")
        return result
    try:
        os.makedirs(target, exist_ok=True)
        names = sorted(os.listdir(legacy))
    except OSError as exc:
        result["errors"].append(f"准备目标目录失败: {exc}")
        return result
    for name in names:
        src = os.path.join(legacy, name)
        dst = os.path.join(target, name)
        if os.path.lexists(dst):
            result["skipped"].append(name)
            continue
        try:
            if os.path.isdir(src) and not os.path.islink(src):
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst, follow_symlinks=False)
        except Exception as exc:
            result["errors"].append(f"{name}: 复制失败: {exc}")
            # 清理可能留下的半成品目标，保证旧项仍只在旧目录中完整存在
            try:
                if os.path.isdir(dst) and not os.path.islink(dst):
                    shutil.rmtree(dst)
                elif os.path.lexists(dst):
                    os.remove(dst)
            except OSError:
                pass
            continue
        result["copied"].append(name)
        if move:
            try:
                if os.path.isdir(src) and not os.path.islink(src):
                    shutil.rmtree(src)
                else:
                    os.remove(src)
                result["moved"].append(name)
            except OSError as exc:
                result["errors"].append(f"{name}: 已复制但移除旧项失败: {exc}")
    result["ok"] = not result["errors"]
    return result


def outputs_dir() -> str:
    """输出目录（设置项 output_dir 未显式配置时的兜底）。"""
    if _env("VISIONMIND_OUTPUTS_DIR"):
        return _env("VISIONMIND_OUTPUTS_DIR")
    if _is_packaged():
        return os.path.join(userdata_root(), "outputs")
    return os.path.join(resource_root(), "outputs")


def sessions_dir() -> str:
    """会话与测试报告目录：outputs/sessions（agent 会话、test_action/review 报告等）。"""
    return _env("VISIONMIND_SESSIONS_DIR", os.path.join(outputs_dir(), "sessions"))


def weights_dir() -> str:
    """权重目录。开发态为项目根 weights/；打包态可用 VISIONMIND_WEIGHTS_DIR 覆盖。"""
    return _env("VISIONMIND_WEIGHTS_DIR", os.path.join(resource_root(), "weights"))


def ensure_userdata_dirs() -> None:
    """创建 userdata 下的可写子目录（安装/首启动时调用）。"""
    for path in (config_dir(), state_dir(), logs_dir(), sessions_dir(), cache_dir()):
        os.makedirs(path, exist_ok=True)


def user_config_path(filename: str) -> str:
    """返回用户可写的配置文件路径（相对资源根，如 "core/core.json"）。

    - 开发态（userdata == resource）：返回原路径，行为与旧版完全一致；
    - 打包态：返回 config_dir 下同名路径，首次从资源根模板复制（复制失败回退模板）。
    settings / path_resolver / plugins.json 等配置读写统一走本函数。
    """
    template = os.path.join(resource_root(), filename)
    target = os.path.join(config_dir(), filename)
    if target == template:
        return target
    if not os.path.exists(target):
        if os.path.exists(template):
            try:
                from .config_io import atomic_copy_file
                atomic_copy_file(template, target)
            except Exception as e:
                print(f"[app_paths] 复制配置模板失败，回退模板路径: {e}")
                return template
        else:
            os.makedirs(os.path.dirname(target), exist_ok=True)
    return target
