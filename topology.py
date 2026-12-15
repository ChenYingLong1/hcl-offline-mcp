"""HCL 5.10.3 topology-only draft subset. No HCL/VM calls. Original implementation."""
from __future__ import annotations

import hashlib
import io
import json
import re
import struct
import zipfile
import zlib
from dataclasses import dataclass

from bounded import Refused, folder, key, project_id, require
from catalog import Catalog, DEFAULT_CATALOG, SCENE, port_key

LIMIT = 512 * 1024
# Previous manifest label remains accepted for files already staged by v0.2.x.
DISCLAIMER = ("离线拓扑草稿。GE_0/n 仅指场景标签，不证明与设备命令行接口一一对应；"
              "F1090 的 G1/0/1 和 G1/0/2 映射未验证，LAC、LNS 的 MSR36-20 型号为样例假设。")
GENERAL_SCOPE = "离线拓扑草稿。场景标签、型号和板卡声明不是 CLI 映射、已安装设备或 HCL 实机导入证据。"
PORT = SCENE
NUMBER = re.compile(r"-?(?:0|[1-9]\d{0,4})(?:\.\d{1,17})?", re.ASCII)
VBOX = "[vbox 127.0.0.1:16600]"
NONVM = "[Non-vBox-DATA]"
STATUS = "offline_only_not_imported_not_booted_not_measured"
STAGE_LABEL = "HCL 格式草稿；未验证 HCL 导入、启动、连通或截图。"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def fingerprint(net, info):
    return digest((digest(net) + ":" + digest(info)).encode("ascii"))


def decode(raw):
    try:
        s = raw.decode("utf-8-sig")
    except UnicodeError:
        raise Refused("仅接受 UTF-8 文本。") from None
    require("\x00" not in s, "输入不得包含 NUL。")
    return s


def loads(raw):
    def unique(pairs):
        value = {}
        for k, v in pairs:
            require(k not in value, "JSON 中有重复键。")
            value[k] = v
        return value

    def reject(_):
        raise Refused("非法 JSON 数字。")

    try:
        return json.loads(decode(raw), object_pairs_hook=unique, parse_constant=reject)
    except (RecursionError, json.JSONDecodeError):
        raise Refused("JSON 格式不正确或嵌套过深。") from None


def dump(obj):
    return (json.dumps(obj, sort_keys=True, ensure_ascii=False, indent=2,
                       allow_nan=False) + "\n").encode("utf-8")


@dataclass
class Graph:
    project: str
    nodes: dict
    edges: list
    resources: dict
    catalog: Catalog = DEFAULT_CATALOG

    def summary(self):
        occupied = {name: set() for name in self.nodes}
        for a, p, b, q in self.edges:
            occupied[a].add(p)
            occupied[b].add(q)
        inventory = [{"name": name, "model": node["model"], "section": node["section"],
                      "device_id": node.get("device_id"), "x": node["x"], "y": node["y"],
                      "allowed_scene_ports": list(self.catalog.get(node["model"]).ports),
                      "occupied_scene_ports": sorted(occupied[name], key=port_key)}
                     for name, node in self.nodes.items()]
        return {"project": self.project, "devices": inventory, "device_count": len(inventory),
                "link_count": len(self.edges), "links": self.edges,
                "unlinked": [name for name in self.nodes if not any(
                    name in (a, b) for a, _, b, _ in self.edges)],
                "reciprocal": True, "status": STATUS, "scope": GENERAL_SCOPE, "catalog_sha256": self.catalog.sha256}


def parse_net(net, catalog=DEFAULT_CATALOG):
    lines = [line.strip() for line in decode(net).splitlines() if line.strip()]
    require(1 < len(lines) <= 3500 and lines[0] == "version = 5.10.3",
            "只支持 version = 5.10.3 的拓扑子集。")
    group = None
    sections, seen, ids = set(), set(), set()
    nodes, peers, global_fields = {}, {}, {}
    current = None
    for number, line in enumerate(lines[1:], 2):
        err = f".net 非空行 {number}：格式、字段或引用不在允许范围。"
        require(len(line) <= 180, err)
        if line in {VBOX, NONVM}:
            require(line not in sections, "分区重复。")
            require((line == VBOX and not sections) or (line == NONVM and VBOX in sections), err)
            sections.add(line)
            group = "vbox" if line == VBOX else "Non-vBox-DATA"
            current = None
            global_fields = {}
            continue
        require(group is not None, err)
        match = re.fullmatch(r"\[\[([^ ]+) ([^ ]+)\]\]", line)
        if match:
            model, name = match.groups()
            key(name)
            require(catalog.get(model).section == group, err)
            require(len(nodes) < 64 and name.casefold() not in seen, "节点过多或重名。")
            seen.add(name.casefold())
            current = name
            nodes[name] = {"model": model, "section": group}
            continue
        field, equals, val = line.partition("=")
        field, val = field.strip(), val.strip()
        require(equals and len(field) <= 32, err)
        if current is None:
            require(field not in global_fields, err)
            if group == "vbox":
                require((field == "udp" and val == "10000")
                        or (field == "workingdir" and val in {"", ".", "None"}), err)
            else:
                require(field in {"m11", "m12", "m21", "m22", "dx", "dy"}
                        and NUMBER.fullmatch(val), err)
            global_fields[field] = val
            continue
        node = nodes[current]
        require(field not in node, "设备字段重复。")
        if PORT.fullmatch(field):
            endpoint = current, field
            require(endpoint not in peers and len(peers) < 512, "本端端口被复用或链路过多。")
            parts = val.split()
            require(len(parts) == 2 and PORT.fullmatch(parts[1]), err)
            other, port = parts
            require(other != current, "不能连接到自身。")
            peers[endpoint] = (key(other), port)
        elif field == "device_id":
            require(re.fullmatch(r"[1-9][0-9]{0,5}", val), "设备 ID 无效。")
            namespace = (group, int(val))
            require(namespace not in ids, "同一 vbox 或 Non-vBox 分区的设备 ID 重复。")
            ids.add(namespace)
            node[field] = int(val)
        elif field in {"x", "y", "z"}:
            require(NUMBER.fullmatch(val), err)
            node[field] = float(val)
        elif field == "symbol" and node["model"] == val == "VPCS":
            node[field] = val
        elif field == "slot0" and val == catalog.get(node["model"]).slot0:
            node[field] = val
        elif field == "bridge_mac" and group == "vbox":
            require(re.fullmatch(r"(?:[0-9a-fA-F]{2}-){5}[0-9a-fA-F]{2}", val), err)
            # Never carry the native MAC address over into a derived file.
            node[field] = None
        else:
            raise Refused(err)
    require(sections == {VBOX, NONVM} and nodes, "缺少明确的 vbox / Non-vBox-DATA 分区或没有节点。")
    for node in nodes.values():
        require("x" in node and "y" in node, "缺少设备坐标。")
        require(node["model"] == "VPCS" or "device_id" in node, "虚拟设备缺少 device_id。")
    for here, there in peers.items():
        require(there[0] in nodes, "远端节点不存在。")
        require(peers.get(there) == here, "链路反向声明缺失、端口不一致或远端端口被复用。")
        require(here[1] in catalog.get(nodes[here[0]]["model"]).ports,
                "该型号在此原型中不支持此场景端口。")
    return nodes, sorted([*a, *b] for a, b in peers.items() if a < b)


def parse(net, info, catalog=DEFAULT_CATALOG):
    require(0 < len(net) <= LIMIT and 0 < len(info) <= LIMIT, "工程文本大小超限。")
    nodes, edges = parse_net(net, catalog)
    data = loads(info)
    require(type(data) is dict and set(data) == {"projectInfo", "deviceInfoList"},
            "工程描述仅接受 projectInfo 与 deviceInfoList。")
    header = data["projectInfo"]
    require(type(header) is dict and set(header) in ({"name"}, {"name", "path"})
            and header.get("path", "") in ("", "."), "不支持外部工程路径。")
    name = key(header["name"])
    devices = data["deviceInfoList"]
    require(type(devices) is list and len(devices) <= 64, "设备清单无效。")
    by_name = {}
    for device in devices:
        fields = {"resourceName", "resourceModel", "resourceCategory", "resourceVersion", "configPath"}
        require(type(device) is dict and {"resourceName", "resourceModel"} <= set(device) <= fields,
                "设备字段超出允许范围。")
        n = key(device["resourceName"])
        require(n in nodes and n not in by_name and nodes[n]["model"] == device["resourceModel"],
                "project.json 与 .net 的设备名称或型号不匹配。")
        model = nodes[n]["model"]
        profile = catalog.get(model)
        category = device.get("resourceCategory", profile.category)
        version = device.get("resourceVersion", "")
        require(category == profile.category and isinstance(version, str)
                and re.fullmatch(r"[A-Za-z0-9_-]{0,24}", version)
                and device.get("configPath", "") == "", "设备类别、版本或配置引用不符合安全子集。")
        by_name[n] = {"resourceName": n, "resourceModel": model, "resourceCategory": category,
                      "resourceVersion": version, "configPath": ""}
    require(all(n in by_name for n, node in nodes.items() if node["model"] != "VPCS"),
            "project.json 缺少虚拟设备。")
    return Graph(name, nodes, edges, by_name, catalog)


def source(root, template, catalog=DEFAULT_CATALOG):
    with folder(root, "templates", template) as selected:
        names = selected.names()
        require(len(names) == 2 and "project.json" in names,
                "模板目录只能包含一个 .net 文件和一个 project.json。")
        filename = next(x for x in names if x != "project.json")
        require(filename.endswith(".net"), "缺少 .net 工程文本。")
        net, _ = selected.read(filename, LIMIT)
        info, _ = selected.read("project.json", LIMIT)
    return parse(net, info, catalog), fingerprint(net, info)


def inspect(root, template, *, catalog=DEFAULT_CATALOG):
    graph, stamp = source(root, template, catalog)
    return dict(graph.summary(), source_sha256=stamp)


def draft(graph, project, layout, rename):
    project_id(project)
    require(layout in {"preserve", "horizontal", "vertical"}, "布局不支持。")
    require(type(rename) is dict and set(rename) <= graph.nodes.keys(), "改名目标必须在原模板中。")
    names = {old: key(rename.get(old, old)) for old in graph.nodes}
    require(len({v.casefold() for v in names.values()}) == len(names), "重命名后设备名重复。")
    ports = {n: {} for n in graph.nodes}
    for a, p, b, q in graph.edges:
        ports[a][p] = names[b] + " " + q
        ports[b][q] = names[a] + " " + p
    # Put endpoints first/last for linear lab layouts, without changing the device graph.
    todo = sorted(ports, key=lambda n: (len(ports[n]), n))
    order = []
    while todo:
        name = todo[0]
        while name in todo:
            todo.remove(name)
            order.append(name)
            next_names = [v.split()[0] for v in ports[name].values()]
            name = next((n for n in todo if names[n] in next_names), None)
    lines = ["version = 5.10.3"]
    for group, header in (("vbox", [VBOX, "    udp = 10000"]), ("Non-vBox-DATA", [NONVM, "    m11 = 1.0"])):
        lines.extend(header)
        for old, node in graph.nodes.items():
            if node["section"] != group:
                continue
            lines.append(f"    [[{node['model']} {names[old]}]]")
            attrs = {k: node[k] for k in ("device_id", "slot0", "symbol") if k in node}
            attrs.update(sorted(ports[old].items()))
            offset = 100.0 + order.index(old) * 160.0
            if layout == "horizontal":
                x, y = offset, 100.0
            elif layout == "vertical":
                x, y = 100.0, offset
            else:
                x, y = node["x"], node["y"]
            for axis, value in (("x", x), ("y", y), ("z", node.get("z", 5.0))):
                attrs[axis] = f"{value:.1f}" if value.is_integer() else f"{value:.6f}".rstrip("0")
            lines.extend(f"        {k} = {v}" for k, v in attrs.items())
    net = ("\r\n".join(lines) + "\r\n").encode("utf-8")
    metadata = {"projectInfo": {"name": project}, "deviceInfoList": [
        dict(item, resourceName=names[n]) for n, item in graph.resources.items()]}
    info = dump(metadata)
    check = parse(net, info, graph.catalog)
    want = sorted(list(min((names[a], p, names[b], q), (names[b], q, names[a], p)))
                  for a, p, b, q in graph.edges)
    require(check.edges == want and {n: v["model"] for n, v in check.nodes.items()} ==
            {names[n]: v["model"] for n, v in graph.nodes.items()}, "生成后拓扑交叉校验失败。")
    return net, info, check


def make_archive(name, net, info, manifest):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_STORED) as archive:
        for fname, raw in [(name + ".net", net), ("project.json", info), ("manifest.json", dump(manifest))]:
            member = zipfile.ZipInfo(fname)
            member.create_system = 3
            member.external_attr = 0o100644 << 16
            archive.writestr(member, raw)
    ready = buf.getvalue()
    with zipfile.ZipFile(io.BytesIO(ready)) as check:
        require(check.testzip() is None and check.read(name + ".net") == net
                and check.read("project.json") == info and check.read("manifest.json") == dump(manifest),
                "离线草稿校验失败。")
    return ready


def publish_graph(root, stamp, project, graph, layout, rename, guard=None):
    # Use the reviewed board profile only in a new draft, never in a live project.
    nodes = {}
    for name, old in graph.nodes.items():
        node = dict(old)
        slot = graph.catalog.get(node["model"]).slot0
        if slot is not None:
            node.setdefault("slot0", slot)
        nodes[name] = node
    graph = Graph(graph.project, nodes, graph.edges, graph.resources, graph.catalog)
    net, info, check = draft(graph, project, layout, rename)
    manifest = {
        "label": STAGE_LABEL,
        "status": STATUS, "scope": GENERAL_SCOPE, "source_sha256": stamp, "draft_sha256": fingerprint(net, info),
        "device_count": len(check.nodes), "link_count": len(check.edges),
        "files": {project + ".net": digest(net), "project.json": digest(info)}}
    payload = make_archive(project, net, info, manifest)
    if guard is not None:
        require(guard() == stamp, "生成时模板已变化，未发布。")
    with folder(root, "staged") as dest:
        dest.publish(project + ".zip", payload)
    return dict(check.summary(), artifact="staged/" + project + ".zip", archive_sha256=digest(payload),
                source_sha256=stamp, draft_sha256=manifest["draft_sha256"], label=manifest["label"])


def write_stage(root, template, stamp, project, graph, layout, rename):
    return publish_graph(root, stamp, project, graph, layout, rename,
                         guard=lambda: source(root, template, graph.catalog)[1])


def stage(root, template, source_sha256, project, layout="preserve", rename=None, *, catalog=DEFAULT_CATALOG):
    project_id(project)
    graph, stamp = source(root, template, catalog)
    require(stamp == source_sha256, "源模板已变化，请重新检查后再生成。")
    return write_stage(root, template, stamp, project, graph, layout, {} if rename is None else rename)


def merge_links(graph, links, *, new_limit=32, allow_empty=False):
    """Shared link validator for planned and template-derived drafts."""
    require(type(links) is list and (0 if allow_empty else 1) <= len(links) <= new_limit,
            "链路条数不受支持。请显式指定两端，不会自动选接口。")
    used = {(node, port) for a, p, b, q in graph.edges for node, port in ((a, p), (b, q))}
    planned_edges = []
    for link in links:
        require(type(link) is dict and set(link) == {"a_node", "a_port", "b_node", "b_port"},
                "每条链路都必须明确指定两端设备和场景端口。")
        a, b = key(link["a_node"]), key(link["b_node"])
        p, q = link["a_port"], link["b_port"]
        require(a in graph.nodes and b in graph.nodes and a != b, "拒绝不存在的设备或设备自连。")
        for node, port in ((a, p), (b, q)):
            require(isinstance(port, str) and PORT.fullmatch(port),
                    "需要目录中的 HCL 场景端口标签，不能使用设备 CLI 接口代替。")
            require(port in graph.catalog.get(graph.nodes[node]["model"]).ports,
                    "该型号的场景端口未列入支持范围，未自动选择其他端口。")
            require((node, port) not in used,
                    "端口已占用，或输入重复/反向重复了同一接口。没有改动源模板。")
            used.add((node, port))
        planned_edges.append(list(min((a, p, b, q), (b, q, a, p))))
    require(len(graph.edges) + len(planned_edges) <= 256, "超出支持的链路数量。")
    staged = Graph(graph.project, graph.nodes, sorted(graph.edges + planned_edges), graph.resources, graph.catalog)
    return staged, planned_edges


def connect(root, template, source_sha256, project, links, *, catalog=DEFAULT_CATALOG):
    """Stage explicit scene-port declarations on a NEW topology-only copy."""
    project_id(project)
    graph, stamp = source(root, template, catalog)
    require(stamp == source_sha256, "源模板已变化，请重新检查后再连线。")
    staged, planned_edges = merge_links(graph, links)
    result = write_stage(root, template, stamp, project, staged, "preserve", {})
    result.update(
        status="offline_connections_staged", runtime_status=STATUS,
        added_link_count=len(planned_edges), added_links=sorted(planned_edges),
        mapping_status="scene_ports_explicit_cli_mapping_not_verified",
        confirmation="已将每条连线的双向声明写入新草稿并回读。HCL 尚未显示或运行这些链路；不自动选择接口，也不把 CLI 端口等同于场景端口。",
    )
    return result


def media_header(name, raw, size):
    if name.endswith(".png"):
        require(size >= 57 and len(raw) >= 33 and raw[:16] == b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
                and zlib.crc32(raw[12:29]) == int.from_bytes(raw[29:33], "big"), "PNG 首部不完整或校验失败。")
        width, height = struct.unpack(">II", raw[16:24])
        require(0 < width <= 65535 and 0 < height <= 65535, "图片尺寸不受支持。")
        legal_depths = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
        require(raw[24] in legal_depths.get(raw[25], ()) and raw[26:28] == b"\x00\x00"
                and raw[28] in (0, 1), "PNG 图像头参数不合法。")
        return {"format": "PNG", "width": width, "height": height}
    if name.endswith(".pcapng"):
        require(len(raw) == 28 and raw[:4] == b"\x0a\x0d\x0d\x0a",
                "PCAPNG 缺少 Section Header Block。")
        order = {b"\x4d\x3c\x2b\x1a": "<", b"\x1a\x2b\x3c\x4d": ">"}.get(raw[8:12])
        require(order, "PCAPNG 首部的字节序无效。")
        length, = struct.unpack(order + "I", raw[4:8])
        major, minor, section = struct.unpack(order + "HHq", raw[12:24])
        require((major, minor) == (1, 0) and 28 <= length <= size and length % 4 == 0
                and (section == -1 or 0 <= section <= size - length and section % 4 == 0),
                "PCAPNG 首块的版本或长度无效。")
        if length == 28:
            require(raw[4:8] == raw[24:28], "PCAPNG 首块的尾部长度校验失败。")
        return {"format": "PCAPNG", "version": "1.0", "section_header_bytes": length,
                "header_only_file": size == length}
    magics = {b"\xd4\xc3\xb2\xa1": "<", b"\xa1\xb2\xc3\xd4": ">",
              b"\x4d\x3c\xb2\xa1": "<", b"\xa1\xb2\x3c\x4d": ">"}
    order = magics.get(raw[:4])
    require(name.endswith(".pcap") and order and len(raw) == 24, "经典 PCAP 全局头无效。")
    major, minor, _, _, snaplen, network = struct.unpack(order + "HHIIII", raw[4:24])
    require((major, minor) == (2, 4) and snaplen > 0, "PCAP 文件头无效。")
    return {"format": "PCAP", "version": "2.4", "snaplen": snaplen,
            "link_type": network & 65535, "header_only_file": size == 24}


MEDIA_HEADER_BYTES = {".png": 33, ".pcap": 24, ".pcapng": 28}


def evidence(root, template, *, allow_missing_index=False, expected_stamp=None, catalog=DEFAULT_CATALOG):
    _, stamp = source(root, template, catalog)
    require(expected_stamp is None or stamp == expected_stamp, "源模板已变化，请重新检查。")
    rows = []
    reading_index = True
    found = False
    try:
        with folder(root, "evidence", template) as src:
            index_raw, _ = src.read("index.json", 16 * 1024)
            reading_index = False
            found = True
            index = loads(index_raw)
            require(type(index) is dict and set(index) == {"source_sha256", "files"}
                    and index["source_sha256"] == stamp, "清单未绑定到当前模板。")
            items = index["files"]
            require(type(items) is list and 1 <= len(items) <= 32, "清单须有 1–32 个文件。")
            slots, files = set(), set()
            for item in items:
                require(type(item) is dict and set(item) in ({"slot", "name"}, {"slots", "name"}),
                        "清单仅接受 name 和 slot 或 slots，不能两者都有。")
                declared = item["slots"] if "slots" in item else [item["slot"]]
                require(type(declared) is list and 1 <= len(declared) <= 12,
                        "同一文件应对应 1–12 个不同槽位。")
                names = [key(value) for value in declared]
                canonical = {value.casefold() for value in names}
                require(len(canonical) == len(names) and not slots & canonical
                        and len(slots) + len(names) <= 32, "槽位重名或超过 32 项。")
                slots.update(canonical)
                name = item["name"]
                require(isinstance(name, str) and "." in name, "证据文件名应带后缀。")
                stem, ext = name.rsplit(".", 1)
                key(stem)
                require("." + ext in MEDIA_HEADER_BYTES, "只接受 PNG、经典 PCAP 和 PCAPNG。")
                require(name.casefold() not in files, "文件重复；请在同一文件的 slots 中列多个槽位。")
                files.add(name.casefold())
                raw, size = src.read(name, 128 * 1024 * 1024, head=MEDIA_HEADER_BYTES["." + ext])
                header = media_header(name, raw, size)
                rows.extend(dict(header, slot=slot, bytes=size) for slot in names)
    except FileNotFoundError:
        if not reading_index:
            raise Refused("清单列出的证据文件不存在；没有标记为已核对。") from None
        if not allow_missing_index:
            raise Refused("缺少当前模板的证据目录或 index.json。") from None
    return {"headers": rows, "source_sha256": stamp, "manifest_present": found, "status": STATUS,
            "label": "只核对文件头和大小。未读取图像内容或报文载荷，不能证明实验结果或来源。"}
