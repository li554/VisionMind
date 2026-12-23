"""plugin.vm 插件包：zip 封装的打包 / 校验 / 解包。

包约定（见 docs/architecture/visionmind/03-contribution-points.md）：
- 后缀 .vm（内部就是 zip，deflate），任何解压工具都能打开；
- 根级必须有 plugin.json；可选 PLUGIN.md / README.md / checksums.json；
- 安装时逐文件校验：拒绝绝对路径、盘符、`..`、符号链接、__pycache__ 与 .git；
- 单文件 <= 32MB、总量 <= 64MB、文件数 <= 2000；
- 不做代码签名：插件代码以当前用户权限运行，安装即信任（预留 signature.json）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
import zipfile
from typing import Dict, List, Optional, Tuple

PACKAGE_SUFFIX = ".vm"
MANIFEST_NAME = "plugin.json"
CHECKSUM_NAME = "checksums.json"

MAX_FILE_BYTES = 32 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_FILES = 2000

SKIP_DIRS = {"__pycache__", ".git", ".idea", ".vscode", ".pytest_cache"}
SKIP_SUFFIXES = (".pyc", ".pyo")


class PackageError(RuntimeError):
    """插件包不合法（结构、安全或超限）。"""


def sha256_of(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _collect_files(root: str) -> List[Tuple[str, str]]:
    """(相对路径, 绝对路径)，跳过缓存与版本库目录。"""
    items: List[Tuple[str, str]] = []
    root = os.path.abspath(root)
    for current, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for name in sorted(files):
            if name.endswith(SKIP_SUFFIXES):
                continue
            full = os.path.join(current, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            items.append((rel, full))
    return items


def checksums_of(root: str) -> Dict[str, str]:
    """目录内全部文件的 sha256（相对路径 -> 十六进制摘要）。"""
    return {rel: sha256_of(full) for rel, full in _collect_files(root)}


def _write_zip(folder: str, out_path: str, include_checksums: bool = True) -> str:
    files = _collect_files(folder)
    if not files:
        raise PackageError("插件目录为空: %s" % folder)
    if len(files) > MAX_FILES:
        raise PackageError("文件数 %d 超过上限 %d" % (len(files), MAX_FILES))

    total = sum(os.path.getsize(full) for _rel, full in files)
    if total > MAX_TOTAL_BYTES:
        raise PackageError("总大小 %.1fMB 超过上限 %.1fMB"
                           % (total / 1048576.0, MAX_TOTAL_BYTES / 1048576.0))
    for rel, full in files:
        size = os.path.getsize(full)
        if size > MAX_FILE_BYTES:
            raise PackageError("文件 %s 大小 %.1fMB 超过上限 %.1fMB"
                               % (rel, size / 1048576.0, MAX_FILE_BYTES / 1048576.0))

    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    tmp_fd, tmp_path = tempfile.mkstemp(suffix=".tmp", dir=os.path.dirname(os.path.abspath(out_path)) or ".")
    os.close(tmp_fd)
    try:
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for rel, full in files:
                archive.write(full, rel)
            if include_checksums and not any(rel == CHECKSUM_NAME for rel, _ in files):
                data = json.dumps({rel: sha256_of(full) for rel, full in files},
                                  indent=2, ensure_ascii=False).encode("utf-8")
                archive.writestr(CHECKSUM_NAME, data)
        os.replace(tmp_path, out_path)
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
    return out_path


def pack_plugin(folder: str, out_path: Optional[str] = None,
                include_checksums: bool = True) -> str:
    """把插件目录打包为 .vm，返回生成的包路径。"""
    folder = os.path.abspath(folder)
    if not os.path.isdir(folder):
        raise PackageError("插件目录不存在: %s" % folder)
    manifest_path = os.path.join(folder, MANIFEST_NAME)
    if not os.path.isfile(manifest_path):
        raise PackageError("缺少 %s: %s" % (MANIFEST_NAME, folder))
    if not out_path:
        out_path = folder.rstrip("\\/") + PACKAGE_SUFFIX
    return _write_zip(folder, out_path, include_checksums=include_checksums)


def _safe_rel(name: str) -> str:
    """规范化包内路径；不安全时抛 PackageError。"""
    raw = name.replace("\\", "/")
    if raw.startswith("/") or (len(raw) > 1 and raw[1] == ":"):
        raise PackageError("包内路径不安全（绝对路径）: %s" % name)
    parts = [p for p in raw.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise PackageError("包内路径不安全（含 ..）: %s" % name)
    if any(p in SKIP_DIRS for p in parts):
        raise PackageError("包内不应包含缓存/版本库目录: %s" % name)
    return "/".join(parts)


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0o170000
    return mode == 0o120000


def _strip_common_prefix(names: List[str]) -> Tuple[List[str], str]:
    """若所有条目都在同一个顶层目录下（GitHub 打包习惯），剥离该前缀。"""
    if not names:
        return names, ""
    first = [n.split("/")[0] for n in names]
    if len(set(first)) == 1 and all("/" in n for n in names):
        prefix = first[0] + "/"
        return [n[len(prefix):] for n in names], prefix
    return names, ""


def _read_manifest(archive: zipfile.ZipFile, name: str) -> dict:
    try:
        raw = archive.read(name)
    except KeyError:
        raise PackageError("缺少 %s" % MANIFEST_NAME)
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except Exception as exc:  # noqa: BLE001
        raise PackageError("%s 不是合法 JSON: %s" % (MANIFEST_NAME, exc))
    if not isinstance(data, dict):
        raise PackageError("%s 顶层必须是对象" % MANIFEST_NAME)
    return data


def inspect_package(path: str) -> dict:
    """只读检查 .vm 包，返回 {ok, issues, plugin, files, totalBytes,...}。"""
    result = {"path": os.path.abspath(path), "ok": False, "issues": [],
              "plugin": {}, "files": 0, "totalBytes": 0, "prefix": ""}
    if not os.path.isfile(path):
        result["issues"].append("文件不存在: %s" % path)
        return result
    try:
        with zipfile.ZipFile(path, "r") as archive:
            infos = [i for i in archive.infolist() if not i.is_dir()]
            names: List[str] = []
            for info in infos:
                if _is_symlink(info):
                    raise PackageError("包含符号链接: %s" % info.filename)
                names.append(_safe_rel(info.filename))
            if len(names) > MAX_FILES:
                raise PackageError("文件数 %d 超过上限 %d" % (len(names), MAX_FILES))
            total = sum(i.file_size for i in infos)
            if total > MAX_TOTAL_BYTES:
                raise PackageError("总大小超过上限 %.1fMB" % (MAX_TOTAL_BYTES / 1048576.0))
            for info in infos:
                if info.file_size > MAX_FILE_BYTES:
                    raise PackageError("文件 %s 超过 32MB" % info.filename)
            stripped, prefix = _strip_common_prefix(names)
            if MANIFEST_NAME not in stripped:
                raise PackageError("根级缺少 %s" % MANIFEST_NAME)
            index = {s: i for s, i in zip(stripped, infos)}
            manifest = _read_manifest(archive, index[MANIFEST_NAME].filename)
            checksum_data = None
            if CHECKSUM_NAME in index:
                try:
                    checksum_data = json.loads(archive.read(index[CHECKSUM_NAME].filename)
                                              .decode("utf-8-sig"))
                except Exception:  # noqa: BLE001
                    checksum_data = None
            mismatched = []
            if isinstance(checksum_data, dict):
                for rel, expected in checksum_data.items():
                    if not isinstance(expected, str):
                        continue
                    info = index.get(rel)
                    if info is None:
                        mismatched.append(rel + "（缺失）")
                        continue
                    actual = hashlib.sha256(archive.read(info.filename)).hexdigest()
                    if actual != expected:
                        mismatched.append(rel)
            result.update({
                "ok": True,
                "plugin": {
                    "id": str(manifest.get("id") or prefix.rstrip("/") or ""),
                    "name": manifest.get("name", ""),
                    "version": str(manifest.get("version", "?")),
                    "description": manifest.get("description", ""),
                },
                "files": len(stripped),
                "totalBytes": total,
                "prefix": prefix,
                "manifest": manifest,
                "checksumVerified": bool(checksum_data) and not mismatched,
                "checksumMismatched": mismatched,
            })
            if mismatched:
                result["issues"].append("校验和不匹配: %s" % ", ".join(mismatched[:5]))
    except PackageError as exc:
        result["issues"].append(str(exc))
    except zipfile.BadZipFile:
        result["issues"].append("不是合法的 zip/vm 包")
    return result


def unpack_package(path: str, dest_dir: str, overwrite: bool = False) -> dict:
    """把 .vm 解包到 dest_dir（该目录将直接包含 plugin.json）。"""
    info = inspect_package(path)
    if not info.get("ok"):
        raise PackageError("; ".join(info.get("issues") or ["插件包不合法"]))
    dest_dir = os.path.abspath(dest_dir)
    if os.path.isdir(dest_dir) and os.listdir(dest_dir) and not overwrite:
        raise PackageError("目标目录非空: %s" % dest_dir)
    prefix = info.get("prefix") or ""
    os.makedirs(dest_dir, exist_ok=True)
    written = 0
    with zipfile.ZipFile(path, "r") as archive:
        for member in archive.infolist():
            if member.is_dir():
                continue
            name = member.filename.replace("\\", "/")
            if prefix and name.startswith(prefix):
                name = name[len(prefix):]
            try:
                rel = _safe_rel(name)
            except PackageError:
                continue
            if not rel:
                continue
            target = os.path.join(dest_dir, *rel.split("/"))
            if not os.path.abspath(target).startswith(dest_dir + os.sep):
                raise PackageError("解包路径越界: %s" % rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with archive.open(member) as src, open(target, "wb") as dst:
                dst.write(src.read())
            written += 1
    return {"dest": dest_dir, "files": written, "plugin": info.get("plugin", {})}


# ----------------------------------------------------------------------
# CLI：python -m core.plugin_pack pack|inspect|unpack
# ----------------------------------------------------------------------
def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="plugin_pack", description="plugin.vm 插件包工具")
    sub = parser.add_subparsers(dest="command")

    p_pack = sub.add_parser("pack", help="把插件目录打包为 .vm")
    p_pack.add_argument("folder")
    p_pack.add_argument("-o", "--out", default="")
    p_pack.add_argument("--no-checksums", action="store_true")

    p_inspect = sub.add_parser("inspect", help="检查 .vm 包内容")
    p_inspect.add_argument("package")

    p_unpack = sub.add_parser("unpack", help="解包 .vm 到目录")
    p_unpack.add_argument("package")
    p_unpack.add_argument("dest")
    p_unpack.add_argument("--overwrite", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.command == "pack":
            out = pack_plugin(args.folder, args.out or None,
                              include_checksums=not args.no_checksums)
            print(out)
            return 0
        if args.command == "inspect":
            info = inspect_package(args.package)
            print(json.dumps(info, indent=2, ensure_ascii=False, default=str))
            return 0 if info.get("ok") else 1
        if args.command == "unpack":
            result = unpack_package(args.package, args.dest, overwrite=args.overwrite)
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return 0
    except PackageError as exc:
        print("错误: %s" % exc, file=sys.stderr)
        return 1
    parser.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
