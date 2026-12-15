"""Prepare only our staged topology as a new directory for manual HCL Open."""
from __future__ import annotations

import errno
import io
import os
import re
import secrets
import sys
import zipfile

from bounded import Refused, folder, project_id, require
from catalog import DEFAULT_CATALOG
from topology import (DISCLAIMER, GENERAL_SCOPE, LIMIT, STAGE_LABEL, STATUS, digest, draft, fingerprint,
                      loads, make_archive, parse)

MAX_ARCHIVE = 2 * LIMIT + 48 * 1024


def read_draft(staged, project, sha256, catalog=DEFAULT_CATALOG):
    project_id(project)
    raw, _ = staged.read(project + ".zip", MAX_ARCHIVE)
    require(digest(raw) == sha256, "草稿指纹不一致，请从 hcl_stage 获取该 ZIP 的新指纹。")
    net_name = project + ".net"
    names = [net_name, "project.json", "manifest.json"]
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entries = z.infolist()
            require([i.filename for i in entries] == names, "不是本工具生成的草稿。")
            for e in entries:
                cap = 16 * 1024 if e.filename == "manifest.json" else LIMIT
                require(0 < e.file_size <= cap and e.compress_type == zipfile.ZIP_STORED
                        and e.compress_size == e.file_size and e.flag_bits & 1 == 0,
                        "草稿 ZIP 容器格式不受支持。")
            net, project_json, manifest_raw = [z.read(name) for name in names]
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError):
        raise Refused("草稿 ZIP 损坏，未发布任何工程文件。") from None
    manifest = loads(manifest_raw)
    keys = {"label", "status", "scope", "source_sha256", "draft_sha256", "files", "device_count", "link_count"}
    require(type(manifest) is dict and set(manifest) == keys
            and manifest["status"] == STATUS and manifest["label"] == STAGE_LABEL
            and manifest["scope"] in (DISCLAIMER, GENERAL_SCOPE) and isinstance(manifest["source_sha256"], str)
            and re.fullmatch(r"[a-f0-9]{64}", manifest["source_sha256"])
            and manifest["draft_sha256"] == fingerprint(net, project_json)
            and manifest["files"] == {net_name: digest(net), "project.json": digest(project_json)},
            "草稿清单包含外来字段或与内部文件不一致。")
    graph = parse(net, project_json, catalog)
    require(graph.project == project and type(manifest["device_count"]) is int
            and type(manifest["link_count"]) is int and manifest["device_count"] == len(graph.nodes)
            and manifest["link_count"] == len(graph.edges),
            "草稿身份或拓扑数量不符。")
    # A caller-supplied hash does not by itself prove these are stage-produced bytes.
    # Whitelist every payload and require the published normalized representation.
    require(draft(graph, project, "preserve", {})[:2] == (net, project_json),
            "草稿内容并非本工具的规范化输出。")
    normalized = make_archive(project, net, project_json, manifest)
    require(normalized == raw, "ZIP 并非当前工具的标准草稿。请用当前版本重新生成。")
    return {net_name: net, "project.json": project_json, "manifest.json": manifest_raw}, manifest


def publish_directory(staged, pending, target):
    """One atomic, no-replace same-directory rename or no publication."""
    if staged.fd is None:
        # Windows MoveFile (used by os.rename without replace flags) fails on collisions.
        os.rename(staged.path / pending, staged.path / target)
        return
    require(sys.platform == "linux", "当前系统不支持原子目录交接。")
    import ctypes
    lib = ctypes.CDLL(None, use_errno=True)
    move = getattr(lib, "renameat2", None)
    require(move is not None, "文件系统不支持不覆盖目录交接，未发布。")
    move.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    move.restype = ctypes.c_int
    if move(staged.fd, os.fsencode(pending), staged.fd, os.fsencode(target), 1) != 0:
        error = ctypes.get_errno()
        if error in (errno.EEXIST, errno.ENOTEMPTY):
            raise FileExistsError(error, "草稿交接目录已存在。")
        raise OSError(error, os.strerror(error))


def open_project(root, project, archive_sha256, *, catalog=DEFAULT_CATALOG):
    files = {}
    project_id(project)
    with folder(root, "staged") as staged:
        files, manifest = read_draft(staged, project, archive_sha256, catalog)
        pending = "handoff-" + secrets.token_hex(12)
        location = pending if staged.fd is not None else staged.path / pending
        os.mkdir(location, 0o700, dir_fd=staged.fd)
        moved = False
        try:
            with folder(root, "staged", pending) as draft:
                for name, data in files.items():
                    draft.publish(name, data)
                for name, data in files.items():
                    checked, _ = draft.read(name, LIMIT)
                    require(checked == data, "草稿交接回读失败。")
            try:
                publish_directory(staged, pending, project)
            except FileExistsError:
                # A previous verified directory can be reused, never changed.
                with folder(root, "staged", project) as existing:
                    require(set(existing.names()) == set(files), "同名目录不是原样草稿，拒绝覆盖。")
                    for name, data in files.items():
                        require(existing.read(name, LIMIT)[0] == data, "同名目录已改动，拒绝覆盖。")
            else:
                moved = True
        finally:
            if not moved:
                with folder(root, "staged", pending) as temp:
                    for name in files:
                        try:
                            os.unlink(temp.loc(name), dir_fd=temp.fd)
                        except FileNotFoundError:
                            pass
                os.rmdir(location, dir_fd=staged.fd)
        path = staged.path / project / (project + ".net")
    return {
        "status": "manual_open_required", "draft_kind": STATUS,
        "project": project, "archive_sha256": archive_sha256,
        "draft_sha256": manifest["draft_sha256"], "archive_verified": True,
        "project_file": str(path), "relative_project_file": f"staged/{project}/{project}.net",
        "instruction": "在 HCL 中选「工程 → 打开 → 浏览」，选择这个 .net 草稿文件。未验证 HCL 能否导入、启动设备或加载实验。",
    }
