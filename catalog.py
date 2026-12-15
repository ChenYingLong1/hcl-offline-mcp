"""Small pinned declarative HCL model registry. No installer or runtime discovery."""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
import json
import re
from types import MappingProxyType
from typing import Mapping

from bounded import Refused, folder, require


MODEL = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,39}")
SCENE = re.compile(r"(?:M-GE|FGE|XGE|HGE|GE|FE)_(?:0|[1-9][0-9]?)/(?:0|[1-9][0-9]{0,2})")
FAMILY = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,31}")
REVISION = re.compile(r"[A-Za-z0-9_-]{0,24}")
CATEGORIES = frozenset({"router", "switch", "firewall"})
VERSION = "5.10.3"


@dataclass(frozen=True)
class Device:
    model: str
    section: str
    category: str
    ports: tuple[str, ...]
    slot0: str | None = None
    resource_version: str = ""
    source: str = "bundled_offline_subset"

    def public(self) -> dict:
        return {
            "model": self.model, "hcl_format": VERSION, "section": self.section,
            "category": self.category, "scene_ports": list(self.ports),
            "board_slot_declared": self.slot0 is not None, "source": self.source,
            "offline_schema_status": "declared", "native_import_status": "not_verified",
        }


def port_key(port):
    left, right = port.split("/")
    prefix, unit = left.rsplit("_", 1)
    return prefix, int(unit), int(right)


BUILTIN = MappingProxyType({item.model: item for item in [
    Device("MSR36-20", "vbox", "router", ("GE_0/0", "GE_0/1", "GE_0/2"), "MSR36 384"),
    Device("F1090", "vbox", "firewall", tuple("GE_0/" + str(n) for n in (0, 1, 2, 3, 13, 14, 15)),
           "F1060 768", source="observed_hcl_5.10.3_saved_board_profile"),
    Device("VPCS", "Non-vBox-DATA", "host", ("GE_0/1",)),
]})


@dataclass(frozen=True)
class Catalog:
    models: Mapping[str, Device]
    registry_sha256: str | None = None

    @property
    def sha256(self):
        shape = [[d.model, d.section, d.category, d.ports, d.slot0, d.resource_version, d.source]
                 for d in sorted(self.models.values(), key=lambda d: d.model)]
        return hashlib.sha256(json.dumps(
            {"version": VERSION, "models": shape, "registry_sha256": self.registry_sha256},
            sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")).hexdigest()

    def get(self, model):
        require(isinstance(model, str) and model in self.models, "型号不在已核对的离线目录中。")
        return self.models[model]

    def inventory(self):
        return {
            "status": "offline_catalog", "hcl_format": VERSION, "catalog_sha256": self.sha256,
            "locally_pinned_extension": self.registry_sha256 is not None,
            "scope": "只是应用允许的型号和场景口声明，不检测安装了哪些设备，不等同 CLI 接口，也不证明 HCL 已支持导入。",
            "models": [item.public() for item in sorted(self.models.values(), key=lambda d: d.model)],
        }


DEFAULT_CATALOG = Catalog(BUILTIN)


def unique_keys(values):
    result = {}
    for key, value in values:
        require(key not in result, "目录 JSON 有重复键。")
        result[key] = value
    return result


def parse_local_registry(raw: bytes, sha256: str) -> Catalog:
    require(isinstance(raw, bytes) and 0 < len(raw) <= 64 * 1024 and isinstance(sha256, str)
            and re.fullmatch(r"[a-f0-9]{64}", sha256) and hashlib.sha256(raw).hexdigest() == sha256,
            "本地模型目录 SHA-256 不符。扩展未启用。")
    try:
        document = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_keys)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise Refused("本地模型目录 JSON 格式无效。") from None
    require(type(document) is dict and set(document) == {"schema", "hcl_format", "models"}
            and type(document["schema"]) is int and document["schema"] == 1 and document["hcl_format"] == VERSION,
            "只接受明确的模型目录 schema 1 / HCL 5.10.3。")
    items = document["models"]
    require(type(items) is list and 1 <= len(items) <= 24, "扩展目录支持 1–24 个型号。")
    models = dict(BUILTIN)
    labels = {name.casefold() for name in models}
    for item in items:
        required = {"model", "category", "scene_ports"}
        require(type(item) is dict and required <= set(item) <= required | {"board", "resource_version"},
                "模型不能声明路径、命令、镜像、凭据或陌生字段。")
        model, category, ports = (item[key] for key in ("model", "category", "scene_ports"))
        require(isinstance(model, str) and MODEL.fullmatch(model) and model.casefold() not in labels,
                "型号标识无效、重复或试图覆盖内置型号。")
        require(isinstance(category, str) and category in CATEGORIES,
                "扩展目录只描述 vbox 路由器、交换机或防火墙。")
        require(type(ports) is list and 1 <= len(ports) <= 128
                and all(isinstance(port, str) and SCENE.fullmatch(port) for port in ports)
                and len(set(ports)) == len(ports), "场景接口无效、过多或有重复。")
        slot = None
        if "board" in item:
            board = item["board"]
            require(type(board) is dict and set(board) == {"family", "memory_mib"}
                    and isinstance(board["family"], str) and FAMILY.fullmatch(board["family"])
                    and type(board["memory_mib"]) is int and 64 <= board["memory_mib"] <= 8192,
                    "板卡仅接受安全的族名和 64–8192 的整数内存标注。")
            slot = f"{board['family']} {board['memory_mib']}"
        version = item.get("resource_version", "")
        require(isinstance(version, str) and REVISION.fullmatch(version), "版本号不支持。")
        models[model] = Device(model, "vbox", category, tuple(sorted(ports, key=port_key)), slot,
                               version, "local_pinned_declaration")
        labels.add(model.casefold())
    return Catalog(MappingProxyType(models), sha256)


def add_catalog_argument(parser: argparse.ArgumentParser):
    parser.add_argument("--catalog-sha256", help="手工核对后，填写工作区 catalog/models.json 的 SHA-256。默认不读扩展。")


def catalog_from_startup(workspace, pin=None):
    if pin is None:
        return DEFAULT_CATALOG
    require(isinstance(pin, str) and re.fullmatch(r"[0-9a-fA-F]{64}", pin), "目录指纹须为 SHA-256。")
    try:
        with folder(workspace, "catalog") as selected:
            raw, _ = selected.read("models.json", 64 * 1024)
    except OSError:
        raise Refused("工作区缺少固定的 catalog/models.json，或它不是可读的本地普通文件。") from None
    return parse_local_registry(raw, pin.lower())
