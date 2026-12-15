"""Report-independent offline topology preflight and build."""
from __future__ import annotations

import re

from bounded import project_id, require
from catalog import DEFAULT_CATALOG
from topology import Graph, STATUS, digest, draft, dump, fingerprint, merge_links, publish_graph

NATIVE_VPCS = re.compile(r"VPCS_([1-9][0-9]{0,5})")
LABEL = re.compile(r"[A-Za-z0-9\u4e00-\u9fff _-]{1,48}")


def prepare(plan, catalog):
    require(type(plan) is dict and set(plan) == {"project", "devices", "links"},
            "计划仅接受 project、devices 和 links。")
    project = project_id(plan["project"])
    devices = plan["devices"]
    require(type(devices) is list and 1 <= len(devices) <= 64, "计划须列出 1–64 台设备。")
    nodes, resources, shown_names = {}, {}, {}
    unique = set()
    next_vbox_id = 1
    for index, device in enumerate(devices):
        fields = {"name", "model"}
        require(type(device) is dict and fields <= set(device) <= fields | {"x", "y", "label"},
                "设备计划只接收名称、型号、可选坐标与显示标签。")
        name = project_id(device["name"])
        require(name.casefold() not in unique, "计划中的设备名不能重复。")
        unique.add(name.casefold())
        profile = catalog.get(device["model"])
        label = device.get("label", name)
        require(isinstance(label, str) and LABEL.fullmatch(label) and label.strip(), "显示标签无效。")
        shown_names[name] = label
        x = device.get("x", 100 + index % 8 * 160)
        y = device.get("y", 100 + index // 8 * 120)
        require(type(x) is int and type(y) is int and -99999 <= x <= 99999 and -99999 <= y <= 99999,
                "坐标须为 -99999 至 99999 的整数。")
        node = {"model": profile.model, "section": profile.section, "x": float(x), "y": float(y), "z": 5.0}
        if profile.section == "Non-vBox-DATA":
            native = NATIVE_VPCS.fullmatch(name)
            require(profile.model == "VPCS" and native,
                    "VPCS 的工程标识请使用 VPCS_1、VPCS_2 等原生格式；人读名字可放在 label。")
            node.update(device_id=int(native[1]), symbol="VPCS")
        else:
            node["device_id"] = next_vbox_id
            next_vbox_id += 1
            if profile.slot0 is not None:
                node["slot0"] = profile.slot0
            resources[name] = {
                "resourceName": name, "resourceModel": profile.model, "resourceCategory": profile.category,
                "resourceVersion": profile.resource_version, "configPath": "",
            }
        nodes[name] = node
    graph, _ = merge_links(Graph(project, nodes, [], resources, catalog), plan["links"],
                           new_limit=256, allow_empty=True)
    net, meta, checked = draft(graph, project, "preserve", {})
    stamp = digest(dump({"catalog_sha256": catalog.sha256, "draft_sha256": fingerprint(net, meta),
                         "display_labels": shown_names}))
    return checked, shown_names, stamp


def validate_plan(root, plan, *, catalog=DEFAULT_CATALOG):
    graph, labels, stamp = prepare(plan, catalog)
    result = graph.summary()
    for node in result["devices"]:
        node["display_label"] = labels[node["name"]]
    result.update(status="offline_plan_validated", runtime_status=STATUS, plan_sha256=stamp,
                  native_import_status="not_verified",
                  note="未写文件。label 仅出现在预检结果，不改变 .net 的设备名或连线引用。")
    return result


def build(root, plan, plan_sha256, *, catalog=DEFAULT_CATALOG):
    graph, _, stamp = prepare(plan, catalog)
    require(stamp == plan_sha256, "计划、坐标或型号目录有变动，请先重新预检。")
    result = publish_graph(root, stamp, graph.project, graph, "preserve", {})
    result.update(status="offline_plan_staged", runtime_status=STATUS, native_import_status="not_verified",
                  source_kind="validated_plan", plan_sha256=stamp,
                  note="已写入隔离 ZIP，未启动、导入或连接实际设备。请用 hcl_open_project 准备手动交接。")
    return result
