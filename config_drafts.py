"""Fingerprint-bound, console-readable configuration drafts for isolated HCL labs.

Never opens a console/socket, changes a running project, copies current config,
or permits free text. Known scene-to-CLI mappings are intentionally a short list.
"""
from __future__ import annotations

import hashlib
import io
from ipaddress import IPv4Address, IPv4Interface, IPv4Network
import re
import zipfile

from bounded import Refused, folder, project_id, require
from catalog import DEFAULT_CATALOG
from handoff import read_draft
from topology import digest, dump, parse

RFC1918 = tuple(IPv4Network(n) for n in ("10.0.0.0/8","172.16.0.0/12","192.168.0.0/16"))
MSR_CLI = {"GE_0/0": "GigabitEthernet 0/0", "GE_0/1": "GigabitEthernet 0/1"}
MASKED = re.compile(r"[0-9.]{7,15}/(?:[1-9]|[1-2][0-9]|30)")
BARE = re.compile(r"[0-9.]{7,15}")
STATUS = "offline_config_draft_only"
SCOPE = "仅隔离 HCL 草稿；未启动设备、未提交配置、未验证连通。不是启动配置文件。路由只核对本地邻接，不保证完整前向、回程或无环。"


def lab_network(value):
    require(any(value.subnet_of(block) for block in RFC1918), "只接受 RFC1918 私网范围，不允许默认路由。")
    return value


def interface(value):
    require(isinstance(value, str) and MASKED.fullmatch(value), "接口地址须使用私网 IPv4/CIDR，最多 /30。")
    try:
        assigned = IPv4Interface(value)
    except ValueError:
        raise Refused("接口 IPv4 无效。") from None
    lab_network(assigned.network)
    require(assigned.ip not in {assigned.network.network_address, assigned.network.broadcast_address},
            "接口不能使用网络地址或广播地址。")
    return assigned


def address(value):
    require(isinstance(value, str) and BARE.fullmatch(value), "网关或下一跳须为确切 IPv4 地址。")
    try:
        item = IPv4Address(value)
    except ValueError:
        raise Refused("网关或下一跳 IPv4 无效。") from None
    require(any(item in block for block in RFC1918), "网关或下一跳必须在 RFC1918 私网。")
    return item


def destination(value):
    require(isinstance(value, str) and MASKED.fullmatch(value), "目的地必须是 RFC1918 私网 CIDR；不允许默认路由。")
    try:
        network = IPv4Network(value, strict=True)
    except ValueError:
        raise Refused("静态路由目的地须为规范网络地址，不允许主机位。") from None
    return lab_network(network)


def fields(item, expected, optional=()):
    require(type(item) is dict and set(expected) <= set(item) <= set(expected) | set(optional),
            "配置包含缺失或未允许的字段。仅允许结构化私网配置。")


def get_graph(root, project, archive_sha256, catalog):
    project_id(project)
    with folder(root, "staged") as staged:
        files, manifest = read_draft(staged, project, archive_sha256, catalog)
    return parse(files[project+".net"],files["project.json"],catalog), manifest["draft_sha256"]


def prepare(graph, plan):
    fields(plan, ("devices",))
    items=plan["devices"]
    require(type(items) is list and 1 <= len(items) <= 32, "配置计划须列出 1–32 台设备。")
    wired={}
    for a,p,b,q in graph.edges:
        wired[a,p], wired[b,q] = (b,q),(a,p)
    typed, by_socket, ips = {}, {}, set()

    def add_assignment(name, port, value):
        require((name,port) in wired, "配置仅支持已明确连线的场景口。")
        require((name,port) not in by_socket, "同一设备接口被重复配置。")
        require(value.ip not in ips, "隔离计划里不能重复分配 IPv4。")
        ips.add(value.ip)
        by_socket[name,port] = value

    for item in items:
        fields(item, ("name","kind"), ("ipv4","gateway","interfaces","routes"))
        name=project_id(item["name"])
        kind=item["kind"]
        require(name in graph.nodes and name not in typed, "设备不存在或重复。")
        model=graph.nodes[name]["model"]
        if kind == "vpcs":
            fields(item, ("name","kind","ipv4"), ("gateway",))
            require(model == "VPCS", "仅 VPCS 节点可用终端配置表。")
            host=interface(item["ipv4"])
            add_assignment(name,"GE_0/1",host)
            typed[name] = {"kind": kind, "addresses": {"GE_0/1":host},
                           "gateway":address(item["gateway"]) if "gateway" in item else None}
        elif kind == "msr":
            fields(item, ("name","kind","interfaces"), ("routes",))
            require(model == "MSR36-20", "暂只启用已知 MSR36-20 CLI 映射；F1090 及其他型号拒绝配置草稿。")
            raw=item["interfaces"]
            routes_raw=item.get("routes",[])
            require(type(raw) is list and 1 <= len(raw) <= len(MSR_CLI) and type(routes_raw) is list
                    and len(routes_raw) <= 12, "接口或路由数量不支持。")
            assigned={}
            for row in raw:
                fields(row, ("scene_port","ipv4"))
                port=row["scene_port"]
                require(isinstance(port,str) and port in MSR_CLI, "不存在已知的 MSR36-20 场景口到 CLI 映射。")
                value=interface(row["ipv4"])
                require(not any(value.network.overlaps(x.network) for x in assigned.values()),
                        "同台路由器的直连接口网段不能重叠。")
                add_assignment(name,port,value)
                assigned[port]=value
            routes={}
            for row in routes_raw:
                fields(row, ("destination","next_hop"))
                net=destination(row["destination"])
                require(not any(net.overlaps(x.network) for x in assigned.values()),
                        "不允许对直连或重叠网段生成静态路由。")
                require(net not in routes, "重复的静态路由目的网段。")
                routes[net]=address(row["next_hop"])
            typed[name]={"kind":kind,"addresses":assigned,"routes":routes}
        else:
            raise Refused("只支持 vpcs 和 msr。没有任意命令或其他设备配置入口。")

    # Test end-to-end correspondences from the stage, not an arbitrary user next-hop string.
    for here, value in by_socket.items():
        there=wired[here]
        if there in by_socket:
            require(by_socket[there].network == value.network,
                    "同一链路两端 IPv4 网络或掩码不一致。")
    known_networks={a.network for a in by_socket.values()}
    for name, device in typed.items():
        if device["kind"] == "vpcs" and device["gateway"] is not None:
            peer=wired[name,"GE_0/1"]
            adjacent=by_socket.get(peer)
            require(adjacent is not None and typed[peer[0]]["kind"] == "msr"
                    and adjacent.ip == device["gateway"],
                    "VPCS 网关须是图中直接相连且同网段的已声明 MSR 接口地址。")
        if device["kind"] == "msr":
            for net, hop in device["routes"].items():
                require(net in known_networks, "只支持路由到本计划内已明确声明的隔离网段。")
                reachable=False
                for port in device["addresses"]:
                    peer=wired[name,port]
                    if peer in by_socket and typed[peer[0]]["kind"] == "msr" and by_socket[peer].ip == hop:
                        reachable=True
                require(reachable, "下一跳必须是草稿中直接相连且已声明的邻接 MSR 地址。")

    files={}
    for name, item in sorted(typed.items()):
        if item["kind"] == "vpcs":
            value=item["addresses"]["GE_0/1"]
            files[name+".txt"] = (f"VPCS {name} — 手工填写表，不是命令或启动配置\n"
                                  f"IPv4: {value.ip}\n子网掩码: {value.netmask}\n"
                                  f"网关: {item['gateway'] or '未指定'}\n{SCOPE}\n")
        else:
            commands=["system-view"]
            for port, value in sorted(item["addresses"].items()):
                commands.extend([f"interface {MSR_CLI[port]}",f"ip address {value.ip} {value.netmask}","quit"])
            for net, hop in sorted(item["routes"].items()):
                commands.append(f"ip route-static {net.network_address} {net.netmask} {hop}")
            commands.append("quit")
            files[name+".txt"]="\n".join(commands)+"\n"
    return files


def preview(root, project, archive_sha256, plan, *, catalog=DEFAULT_CATALOG):
    graph, draft_sha=get_graph(root,project,archive_sha256,catalog)
    files=prepare(graph,plan)
    fields_hash={name:digest(content.encode("utf-8")) for name,content in files.items()}
    manifest={"status":STATUS,"project":project,"archive_sha256":archive_sha256,
              "draft_sha256":draft_sha,"catalog_sha256":catalog.sha256,"files":fields_hash,
              "manual_review_required":True,"note":SCOPE}
    pin=digest(dump(manifest))
    return dict(manifest,plan_sha256=pin,preview_files=files)


def export(root, project, archive_sha256, plan, config_id, plan_sha256, *, catalog=DEFAULT_CATALOG):
    config_id=project_id(config_id)
    result=preview(root,project,archive_sha256,plan,catalog=catalog)
    require(result["plan_sha256"]==plan_sha256, "预览指纹失效，请用当前拓扑和计划重新预览。")
    data=result.pop("preview_files")
    extra={"manifest.json":dump(dict(result, config_id=config_id))}
    payload={name:value.encode("utf-8") for name,value in data.items()} | extra
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",compression=zipfile.ZIP_STORED) as z:
        for name,value in sorted(payload.items()):
            member=zipfile.ZipInfo(name)
            member.create_system=3
            member.external_attr=0o100644 << 16
            z.writestr(member,value)
    raw=buf.getvalue()
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        require(z.testzip() is None and all(z.read(name)==value for name,value in payload.items()),
                "配置草稿 ZIP 回读失败。")
    # Source check immediately before publish; never touch the user's active app or setup directories.
    get_graph(root,project,archive_sha256,catalog)
    with folder(root,"configs") as target:
        target.publish(config_id+".zip",raw)
    return dict(result,artifact="configs/"+config_id+".zip",config_archive_sha256=hashlib.sha256(raw).hexdigest(),
                instruction="先逐台检查文本，再决定是否在隔离 HCL 实例里手工填写或粘贴。不是 startup.cfg，不会自动应用。")
