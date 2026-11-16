# SPDX-License-Identifier: AGPL-3.0-or-later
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
"""
import os

# core/common/app_paths.py -> 上三级为项目根
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 项目数据的默认落点（Windows）。可用 VISIONMIND_PROJECTS_DIR 覆盖。
DEFAULT_PROJECTS_DIR = r"D:\VisionMindProjects"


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
    """运行状态目录（first_run.json、mcp_core.json 等）。

    归到可写数据根下的 output/state（开发态即项目根 output/state，与 rec/、
    videos/ 等运行产物同处；打包态为 userdata/output/state），不再在根目录单列
    state/。旧版 <userdata>/state 的内容会在首次访问时搬过来。
    """
    target = os.path.join(userdata_root(), "output", "state")
    _migrate_legacy_state(target)
    return target


_legacy_state_migrated = False


def _migrate_legacy_state(target: str) -> None:
    """把旧版 <userdata>/state 的内容搬到输出目录下（每进程一次，失败忽略）。"""
    global _legacy_state_migrated
    if _legacy_state_migrated:
        return
    _legacy_state_migrated = True
    legacy = os.path.abspath(os.path.join(userdata_root(), "state"))
    if legacy == os.path.abspath(target) or not os.path.isdir(legacy):
        return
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
    """日志目录（打包态落 userdata；开发态为项目根 logs/）。"""
    return _env("VISIONMIND_LOGS_DIR", os.path.join(userdata_root(), "logs"))


def cache_dir() -> str:
    """运行缓存目录。"""
    return os.path.join(userdata_root(), "cache")


def projects_dir() -> str:
    """项目数据目录。

    优先级：VISIONMIND_PROJECTS_DIR 环境变量 > Windows 默认 D:\\VisionMindProjects >
    userdata/projects（非 Windows 或 D: 盘不可用时兜底）。
    """
    if _env("VISIONMIND_PROJECTS_DIR"):
        return _env("VISIONMIND_PROJECTS_DIR")
    if os.name == "nt" and os.path.exists("D:\\"):
        return DEFAULT_PROJECTS_DIR
    return os.path.join(userdata_root(), "projects")


def outputs_dir() -> str:
    """输出目录（设置项 output_dir 未显式配置时的兜底）。"""
    if _env("VISIONMIND_OUTPUTS_DIR"):
        return _env("VISIONMIND_OUTPUTS_DIR")
    if _is_packaged():
        return os.path.join(userdata_root(), "outputs")
    return os.path.join(resource_root(), "outputs")


def weights_dir() -> str:
    """权重目录。开发态为项目根 weights/；打包态可用 VISIONMIND_WEIGHTS_DIR 覆盖。"""
    return _env("VISIONMIND_WEIGHTS_DIR", os.path.join(resource_root(), "weights"))


def ensure_userdata_dirs() -> None:
    """创建 userdata 下的可写子目录（安装/首启动时调用）。"""
    for path in (config_dir(), state_dir(), logs_dir(), cache_dir()):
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
            os.makedirs(os.path.dirname(target), exist_ok=True)
            try:
                import shutil
                shutil.copy2(template, target)
            except Exception as e:
                print(f"[app_paths] 复制配置模板失败，回退模板路径: {e}")
                return template
        else:
            os.makedirs(os.path.dirname(target), exist_ok=True)
    return target
