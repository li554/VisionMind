# SPDX-License-Identifier: AGPL-3.0-or-later
"""模型清单与下载（packaging-plan.md P4 / §10 / §11 / §14）

- 清单：resources/models.json（UI 唯一事实源；只列第三方直链，无哈希校验）；
- 状态：已就绪 / 缺失可下载 / 下载中 / 不适用（给原因）/ 由第三方包自动下载；
- 大小比对：保留但仅提示不阻断（§11 弱校验）；
- 离线处理：下载失败后可“指定本地文件”，四要素 = 文件名、期望大小、目标路径、本地入口；
- 镜像：环境变量 VISIONMIND_MODEL_MIRROR 替换直链的 scheme://host（path/query 保留）。

清单条目可选字段（均由清单驱动，UI 不硬编码模型列表）：
- ``bundled_in_setup``：安装包内置，不允许删除；
- ``reuses``：复用另一个模型的权重（如 fs_* / hybrid），不重复下载；
- ``auto_download``：权重由第三方包自动下载（cascadepsp）；
- ``requires``：运行前置（torch_min / ultralytics_min / module），不满足 → 不适用；
- ``not_applicable_reason``：静态不适用原因（如程序未接入）；
- 文件级 ``optional`` / ``manual_hint`` / ``size_hint``。

本模块为纯数据层（无 UI），下载阻塞式执行，由界面层放入工作线程调用
（运行中下载不得卡住画布）。前置判定只做轻量探测（importlib.metadata / find_spec），
不导入 torch 等重依赖。
"""
import importlib.metadata
import importlib.util
import json
import os
import shutil

from core.common.app_paths import resource_root


def _env_var(name: str):
    """读环境变量；未设置时兜底解析 userdata/.env（python-dotenv 可缺失）。"""
    v = os.environ.get(name)
    if v:
        return v.strip()
    try:
        from core.common.app_paths import userdata_root
        env_file = os.path.join(userdata_root(), ".env")
        if os.path.exists(env_file):
            with open(env_file, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith(name) and "=" in line:
                        return line.split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:
        pass
    return None


def _manifest_path() -> str:
    return os.path.join(resource_root(), "resources", "models.json")


_manifest_cache = {"path": None, "mtime": None, "data": None}

# §11 "仍要使用"：用户对大小不符文件的会话内确认（键为绝对路径）。
# 不落盘（重启后回到"缺失+可再确认"），不自动删除/覆盖用户文件。
_accepted_mismatch = set()


def accept_mismatch(model_id: str, filename: str) -> bool:
    """把大小不符的文件标记为“已确认使用”（仍要使用）。"""
    for x in model_status(model_id)["files"]:
        if x["filename"] == filename:
            _accepted_mismatch.add(os.path.abspath(x["path"]))
            return True
    return False


def load_manifest(refresh: bool = False) -> dict:
    path = _manifest_path()
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return {"models": [], "cloud": []}
    if (not refresh and _manifest_cache["path"] == path
            and _manifest_cache["mtime"] == mtime and _manifest_cache["data"] is not None):
        return _manifest_cache["data"]
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    _manifest_cache.update(path=path, mtime=mtime, data=data)
    return data


def mirror_url(url: str) -> str:
    """VISIONMIND_MODEL_MIRROR：替换 scheme://host，保留 path/query。"""
    mirror = _env_var("VISIONMIND_MODEL_MIRROR")
    if not mirror or "://" not in url:
        return url
    rest = url.split("://", 1)[1]
    path = "/" + rest.split("/", 1)[1] if "/" in rest else "/"
    query = ""
    if "?" in path:
        path, query = path.split("?", 1)
        query = "?" + query
    return mirror.rstrip("/") + path + query


def human_size(n) -> str:
    if not n:
        return "未知"
    f = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if f < 1024 or unit == "GB":
            return ("%.1f %s" % (f, unit)) if unit != "B" else ("%d B" % f)
        f /= 1024
    return str(n)


def get_model(model_id: str):
    for m in load_manifest().get("models", []):
        if m.get("id") == model_id:
            return m
    return None


def target_path(target_rel: str) -> str:
    return os.path.normpath(os.path.join(resource_root(), target_rel))


# ---------------- 来源标注（每行"来源"列） ----------------
_SOURCE_HOSTS = (
    ("github.com/ultralytics", "Ultralytics 官方"),
    ("github.com/CVHub520", "X-AnyLabeling 发布页"),
    ("github.com/hkchengrex/CascadePSP", "CascadePSP 官方发布页"),
    ("dl.fbaipublicfiles.com", "Meta 官方（SAM）"),
    ("huggingface.co", "HuggingFace"),
    ("download.pytorch.org", "PyTorch 官方"),
)


def source_label(url):
    """直链 → 人类可读来源；无直链说明需手动获取。"""
    if not url:
        return "需手动获取"
    for host, label in _SOURCE_HOSTS:
        if host in url:
            return label
    try:
        return url.split("://", 1)[1].split("/", 1)[0]
    except IndexError:
        return url


# ---------------- 运行前置判定（轻量：不导入 torch） ----------------
_runtime_cache = {}


def _pkg_version(name: str):
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None
    except Exception:
        return None


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except Exception:
        return False


def runtime_snapshot(refresh: bool = False) -> dict:
    """当前解释器的轻量运行时快照（版本号 + 关键模块是否存在）。"""
    if refresh or not _runtime_cache:
        _runtime_cache.clear()
        _runtime_cache.update({
            "torch": _pkg_version("torch"),
            "torchvision": _pkg_version("torchvision"),
            "ultralytics": _pkg_version("ultralytics"),
            "onnxruntime": _pkg_version("onnxruntime"),
            "segment_anything_hq": _has_module("segment_anything_hq"),
        })
    return dict(_runtime_cache)


def _ver_tuple(text):
    """'8.4.3' / '2.10.0.dev20251213+cu128' → (8, 4, 3)。解析失败返回 ()。"""
    if not text:
        return ()
    nums = []
    for part in str(text).replace("-", ".").split("."):
        digits = ""
        for ch in part:
            if ch.isdigit():
                digits += ch
            else:
                break
        if not digits:
            break
        nums.append(int(digits))
    return tuple(nums)


def _ver_lt(a, b) -> bool:
    ta, tb = _ver_tuple(a), _ver_tuple(b)
    if not ta or not tb:
        return False
    n = max(len(ta), len(tb))
    ta = ta + (0,) * (n - len(ta))
    tb = tb + (0,) * (n - len(tb))
    return ta < tb


def applicability(model: dict):
    """(是否适用, 不适用原因)。仅依据清单 requires / not_applicable_reason。"""
    static_reason = model.get("not_applicable_reason")
    if static_reason:
        return False, static_reason
    req = model.get("requires") or {}
    if not req:
        return True, None
    snap = runtime_snapshot()
    mod = req.get("module")
    if mod:
        present = (snap.get(mod) if mod in snap else None)
        if present is None:
            present = _has_module(mod)
        if not present:
            return False, "缺少 Python 包：%s（pip install %s）" % (
                req.get("module_label") or mod, req.get("module_label") or mod)
    torch_min = req.get("torch_min")
    if torch_min:
        cur = snap.get("torch")
        if not cur:
            return False, "未安装 PyTorch（当前环境 import torch 失败）"
        if _ver_lt(cur, torch_min):
            return False, "需要 PyTorch ≥ %s（当前 %s）" % (torch_min, cur)
    ultra_min = req.get("ultralytics_min")
    if ultra_min:
        cur = snap.get("ultralytics")
        if not cur:
            return False, "未安装 ultralytics（需要 ≥ %s）" % ultra_min
        if _ver_lt(cur, ultra_min):
            return False, "需要 ultralytics ≥ %s（当前 %s）" % (ultra_min, cur)
    return True, None


def resolve_owner(model: dict):
    """复用型模型（reuses）解析到真正持有权重的模型；防止循环。"""
    seen = {model.get("id")}
    cur = model
    for _ in range(8):
        nxt = cur.get("reuses")
        if not nxt or nxt in seen:
            break
        owner = get_model(nxt)
        if owner is None:
            break
        seen.add(owner.get("id"))
        cur = owner
    return cur


def file_state(model: dict, f: dict) -> dict:
    """单文件状态：exists / path / size / expected / mismatch（弱校验仅提示）。"""
    path = target_path(f["target"])
    exists = os.path.isfile(path)
    size = os.path.getsize(path) if exists else None
    expected = f.get("size_bytes")
    mismatch = bool(exists and expected and size != expected)
    accepted = os.path.abspath(path) in _accepted_mismatch
    return {
        "filename": f["filename"], "target": f["target"], "path": path,
        "url": f.get("url"), "exists": exists, "size": size,
        "expected": expected, "mismatch": mismatch, "accepted": accepted,
        "optional": bool(f.get("optional")),
        "size_hint": f.get("size_hint"),
        "manual_hint": f.get("manual_hint"),
        "source": source_label(f.get("url")),
        "downloadable": bool(f.get("url")),
        # §11 落地：已就绪 = 存在且大小匹配（或用户已确认使用）
        "ok": bool(exists and (not mismatch or accepted)),
    }


def model_status(model_id: str, downloading: bool = False) -> dict:
    """模型状态：ready / missing / downloading / not_applicable / external。

    - ready：必需文件全部就绪（optional 文件缺失不影响）；
    - missing：缺失且可直接下载（或需手动指定本地路径）；
    - downloading：界面侧正在下载；
    - not_applicable：运行前置不满足 / 程序未接入，附 reason；
    - external：权重由第三方包自动下载（cascadepsp）。
    """
    model = get_model(model_id)
    if model is None:
        return {"status": "missing", "files": [], "model": None, "reason": None,
                "ready": False, "reuses": None, "owner": None}
    owner = resolve_owner(model)
    files = [file_state(owner, f) for f in owner.get("files", [])]
    required = [x for x in files if not x["optional"]]
    required_ready = bool(required) and all(x["ok"] for x in required)
    applicable, reason = applicability(model)
    if not applicable:
        status = "not_applicable"
    elif downloading:
        status = "downloading"
    elif required_ready:
        status = "ready"
    elif model.get("auto_download"):
        status = "external"
        reason = "权重由 %s 在首次使用时自动下载" % model["auto_download"]
    else:
        status = "missing"
    return {"status": status, "files": files, "model": model,
            "reason": reason, "ready": required_ready and applicable,
            "applicable": applicable,
            "reuses": model.get("reuses"),
            "owner": owner if owner is not model else None,
            "bundled": bool(model.get("bundled_in_setup"))}


def missing_files(model_id: str) -> list:
    """缺失且可下载的文件（复用型模型落空；无直链/不适用模型不参与）。"""
    model = get_model(model_id)
    if model is None or model.get("reuses"):
        return []
    applicant, _ = applicability(model)
    if not applicant:
        return []
    return [x for x in model_status(model_id)["files"]
            if not x["ok"] and x["downloadable"]]


def download_progress_bytes(model_id: str, filename: str):
    """下载中临时文件（.part）大小，供界面轮询做进度（不改底层下载实现）。"""
    model = get_model(model_id)
    if not model:
        return None
    for f in model.get("files", []):
        if f["filename"] == filename:
            part = target_path(f["target"]) + ".part"
            try:
                return os.path.getsize(part)
            except OSError:
                return None
    return None


def download_one(model_id: str, filename: str, cancel_check=None):
    """阻塞式下载单个文件（须在工作线程执行）。

    返回 (ok, warn)：warn 为“大小比对不一致”类弱校验提示，不影响 ok。
    `cancel_check` 透传给底层下载器（暂停时保留 .part，下次续传）。
    无公开直链（需授权 / HuggingFace 整目录）→ 返回失败并提示改用「指定本地路径」。
    """
    model = get_model(model_id)
    if not model:
        return False, "清单中不存在模型 %s" % model_id
    if model.get("reuses"):
        return False, "%s 复用 %s 的权重，无需单独下载" % (model_id, model["reuses"])
    f = next((x for x in model.get("files", []) if x["filename"] == filename), None)
    if not f:
        return False, "清单中不存在文件 %s" % filename
    if not f.get("url"):
        return False, "%s 无公开直链（%s）；请点「指定本地路径…」导入，或按提示手动获取" % (
            filename, f.get("manual_hint") or "需授权/由第三方包获取")
    from core.backend.utils import download_file
    path = target_path(f["target"])
    ok = download_file(mirror_url(f["url"]), path, cancel_check=cancel_check)
    if not ok:
        return False, "下载失败或已暂停：%s" % filename
    _accepted_mismatch.discard(os.path.abspath(path))
    warn = None
    expected = f.get("size_bytes")
    if expected:
        actual = os.path.getsize(path)
        if actual != expected:
            warn = "大小比对不一致（仅提示，不阻断）：期望 %s，实际 %s —— %s" % (
                human_size(expected), human_size(actual), filename)
    return True, warn


def install_local_file(model_id: str, filename: str, local_path: str):
    """离线安装：把用户指定的本地文件放到 target（§10 离线处理入口）。

    返回 (ok, warn)；大小比对不一致仅提示不阻断（§11）。
    """
    model = get_model(model_id)
    if not model:
        return False, "清单中不存在模型 %s" % model_id
    f = next((x for x in model.get("files", []) if x["filename"] == filename), None)
    if not f:
        return False, "清单中不存在文件 %s" % filename
    local_path = os.path.abspath(local_path)
    if not os.path.isfile(local_path):
        return False, "本地文件不存在：%s" % local_path
    path = target_path(f["target"])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    shutil.copy2(local_path, path)
    _accepted_mismatch.discard(os.path.abspath(path))
    warn = None
    expected = f.get("size_bytes")
    if expected:
        actual = os.path.getsize(path)
        if actual != expected:
            warn = ("大小比对不一致（仅提示，不阻断）：期望 %s，实际 %s —— %s"
                    % (human_size(expected), human_size(actual), filename))
    return True, warn


def offline_info(model_id: str, filename: str) -> dict:
    """离线面板四要素：文件名、期望大小、目标路径、本地文件入口（由界面绑定）。"""
    st = model_status(model_id)
    for x in st["files"]:
        if x["filename"] == filename:
            return {"filename": filename,
                    "expected_human": human_size(x["expected"]),
                    "expected": x["expected"],
                    "target": x["path"]}
    return {"filename": filename, "expected_human": "未知",
            "expected": None, "target": "-"}


def import_folder(folder: str) -> dict:
    """V14：按「文件名 + 大小」从文件夹批量导入。

    - 目标缺失且同名文件大小一致 → 复制到 target（imported）；
    - 同名但大小不符 → 跳过并给原因；
    - 清单要求的文件在目录中找不到 → 「文件名不符」；
    - 目录中的文件不在清单 → 「未在清单中」。

    返回 {"imported": [{filename, target}], skipped: [{filename, reason}]}。
    阻塞式执行（复制），由界面层放入工作线程。
    """
    wanted = {}  # filename -> (model_id, file_entry)
    for m in load_manifest().get("models", []):
        for f in m.get("files", []):
            wanted[f["filename"]] = (m.get("id"), f)

    found = {}          # filename -> 绝对路径（首个命中）
    dir_files = []      # 目录内全部文件（用于“未在清单中”）
    for root, _dirs, names in os.walk(folder):
        for name in names:
            p = os.path.join(root, name)
            dir_files.append(p)
            if name in wanted and name not in found:
                found[name] = p

    imported, skipped = [], []
    for filename, (_mid, f) in wanted.items():
        path = target_path(f["target"])
        if os.path.isfile(path):
            continue  # 已就绪的不重复导入
        src = found.get(filename)
        if not src:
            skipped.append({"filename": filename,
                            "reason": "文件名不符（目录中未找到同名文件）"})
            continue
        expected = f.get("size_bytes")
        actual = os.path.getsize(src)
        if expected and actual != expected:
            skipped.append({"filename": filename,
                            "reason": "大小不符（期望 %s，实际 %s）"
                            % (human_size(expected), human_size(actual))})
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.copy2(src, path)  # 用户主动导入：覆盖已存在的目标
        _accepted_mismatch.discard(os.path.abspath(path))
        imported.append({"filename": filename, "target": path})

    for p in dir_files:
        name = os.path.basename(p)
        if name not in wanted:
            skipped.append({"filename": name, "reason": "未在清单中"})
    return {"imported": imported, "skipped": skipped}


def cloud_endpoint() -> dict:
    """云端 endpoint 解析（P6 接线）：环境变量（或 userdata/.env）优先，
    模型清单 cloud 占位的显式 endpoint 兜底。恒返回 dict，无网络探测。"""
    cloud_list = load_manifest().get("cloud", []) or []
    env_name = "VISIONMIND_CLOUD_API_BASE"
    for c in cloud_list:
        if c.get("endpoint_env"):
            env_name = c["endpoint_env"]
            break
    endpoint = (_env_var(env_name) or "").strip()
    if not endpoint:
        for c in cloud_list:
            if c.get("endpoint"):
                endpoint = str(c["endpoint"]).strip()
                break
    token = (_env_var("VISIONMIND_CLOUD_API_TOKEN") or "").strip()
    return {"endpoint": endpoint.rstrip("/"), "token": token or None,
            "endpoint_env": env_name}


def cloud_status() -> list:
    """云端清单项：接入（P6）前恒为「云端·需连接」。"""
    return [{"id": c.get("id"), "name": c.get("name"),
             "status": "云端·需连接", "note": c.get("note", "")}
            for c in load_manifest().get("cloud", [])]
