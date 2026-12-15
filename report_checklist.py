"""Offline evidence checklist derived from the two supplied report templates.

Statuses describe artifacts, not measured outcomes. No classroom documents, screenshots
or packet bytes are stored here. IDs are stable for local evidence manifests.
"""
from __future__ import annotations

from dataclasses import dataclass

from bounded import require
from topology import evidence, STATUS, source


@dataclass(frozen=True)
class Slot:
    id: str
    section: str
    page: int
    label: str
    observation: str
    formats: tuple[str, ...] = ("PNG",)


LABS = {
    "lab12": (
        "实验12 · 防火墙 IPsec VPN",
        {"HostA": "VPCS", "DeviceA": "F1090", "R3": "MSR36-20", "DeviceB": "F1090", "HostB": "VPCS"},
        [("HostA", "DeviceA"), ("DeviceA", "R3"), ("R3", "DeviceB"), ("DeviceB", "HostB")],
        [
            Slot("topology", "三 · 实验组网与 IP 规划", 3, "组网拓扑图", "实际 HCL 窗口能辨认 5 个节点、4 条链路和各端口。草稿不能替代截图。"),
            Slot("device-a-sa", "五 · 5.1 安全联盟", 9, "DeviceA 的 IPsec SA", "实际控制台、设备名及收发方向 SA 回显可辨认；不分享密钥。"),
            Slot("device-b-sa", "五 · 5.1 安全联盟", 9, "DeviceB 的 IPsec SA", "实际控制台、设备名及收发方向 SA 回显可辨认；不分享密钥。"),
            Slot("ping-a-b", "五 · 5.2 连通性", 9, "HostA → HostB", "在真实隔离实验内记录目标与响应统计，连通与否按实际结果填写。"),
            Slot("ping-b-a", "五 · 5.2 连通性", 9, "HostB → HostA", "补反向试验，不把正向结果当作反向成功。"),
            Slot("esp", "五 · 5.3 ESP 报文", 10, "Wireshark ESP 抓包", "模板要的是实际 Wireshark 截图，在授权的隔离实验中取得；可附本地抓包文件。回显应保留可见外层和 ESP 字段，不宣称看到了加密载荷。",
                 ("PNG", "PCAP", "PCAPNG")),
        ],
    ),
    "lab13": (
        "实验13 · L2TP over IPsec",
        {"PC3": "VPCS", "LAC": "MSR36-20", "LNS": "MSR36-20", "PC4": "VPCS"},
        [("PC3", "LAC"), ("LAC", "LNS"), ("LNS", "PC4")],
        [
            Slot("topology", "二 · 实验组网与 IP 规划", 4, "组网拓扑图", "实际 HCL 窗口能辨认分支、总部设备及两侧终端。草稿不能替代截图。"),
            Slot("pc3-ip", "三 · 步骤3 主机配置", 9, "PC3 IP 配置", "实际视图中的设备、IP、掩码和网关可辨认。"),
            Slot("pc4-ip", "三 · 步骤3 主机配置", 9, "PC4 IP 配置", "实际视图中的设备、IP、掩码和网关可辨认。"),
            Slot("l2tp-tunnel", "四 · 4.1 L2TP 隧道及会话", 9, "L2TP 隧道回显", "真实 display l2tp tunnel 回显。只记录可见状态和标识。"),
            Slot("l2tp-session", "四 · 4.1 L2TP 隧道及会话", 9, "L2TP 会话回显", "真实 display l2tp session 回显。区分隧道与会话。"),
            Slot("ike-sa", "四 · 4.2 安全联盟", 10, "IKE SA 回显", "真实 display ike sa 回显。不要用 IPsec SA 替代。"),
            Slot("ipsec-sa", "四 · 4.2 安全联盟", 10, "IPsec SA 回显", "真实 display ipsec sa 回显。注意与 IKE SA 的区别。"),
            Slot("ping-pc3-pc4", "四 · 4.3 连通性", 10, "PC3 → PC4", "按模板保留实际目标与响应统计。"),
            Slot("esp", "四 · 4.4 报文抓包分析", 10, "Wireshark ESP 抓包", "模板要的是实际 Wireshark 截图，可附授权隔离实验中的本地抓包文件。只标注外层 IP 和可见的 ESP 封装，不声称看到了加密的 L2TP 载荷。",
                 ("PNG", "PCAP", "PCAPNG")),
        ],
    ),
}

# Template placeholders are counted once; each may require multiple observations.
PLACEHOLDERS = {
    "lab12": {
        "topology": ("topology",),
        "ipsec-sa": ("device-a-sa", "device-b-sa"),
        "ping": ("ping-a-b", "ping-b-a"),
        "esp": ("esp",),
    },
    "lab13": {
        "topology": ("topology",),
        "host-ip": ("pc3-ip", "pc4-ip"),
        "l2tp": ("l2tp-tunnel", "l2tp-session"),
        "sa": ("ike-sa", "ipsec-sa"),
        "ping": ("ping-pc3-pc4",),
        "esp": ("esp",),
    },
}



def checklist(root, template, report):
    """Map staged topology and optional manifest metadata to explicit report slots."""
    require(report in LABS, "仅支持实验12/13对应的报告清单。")
    title, expected_nodes, expected_edges, slots = LABS[report]
    graph, stamp = source(root, template)
    # Compare exact role names and connectivity, not assumed firewall CLI port mappings.
    matching = (set(graph.nodes) == set(expected_nodes) and
                sorted(sorted((a, b)) for a, _, b, _ in graph.edges) ==
                sorted(sorted(pair) for pair in expected_edges))
    matching_models = {n: node["model"] for n, node in graph.nodes.items()} == expected_nodes
    locally_listed = evidence(root, template, allow_missing_index=True, expected_stamp=stamp)
    metadata = {head["slot"].casefold(): head for head in locally_listed["headers"]}
    result = []
    for slot in slots:
        header = metadata.pop(slot.id, None)
        usable = (header is not None and header["format"] in slot.formats and
                  not header.get("header_only_file", False))
        row = {
            "id": slot.id, "section": slot.section, "template_page": slot.page,
            "label": slot.label, "manual_observation": slot.observation,
            "formats_for_index_only": list(slot.formats),
            "status": "header_only_metadata" if usable else "topology_draft"
                if slot.id == "topology" and matching else "awaiting_manual_observation",
        }
        if header is not None:
            row["header"] = {k: v for k, v in header.items() if k != "slot"}
            if header["format"] not in slot.formats:
                row["header_note"] = "此贴图位置不接受这一文件类型。"
            elif header.get("header_only_file"):
                row["header_note"] = "文件只有容器头，未见报文；仍需真实 Wireshark 截图。"
            elif header["format"] != "PNG":
                row["header_note"] = "抓包文件是附录；这个原始贴图位仍需真实 Wireshark 截图。"
        result.append(row)
    counts = {name: sum(row["status"] == name for row in result)
              for name in ("topology_draft", "header_only_metadata", "awaiting_manual_observation")}
    slot_lookup = {row["id"]: row for row in result}
    groups = []
    for group, ids in PLACEHOLDERS[report].items():
        first = slot_lookup[ids[0]]
        groups.append({"id": group, "section": first["section"],
                       "template_page": first["template_page"], "constituents": list(ids)})
    # Recheck identity, as we never certify observations from an index entry or media headers.
    require(source(root, template)[1] == stamp, "核验时模板已变化，请重新检查。")
    return {
        "report": report, "title": title, "source_sha256": stamp, "status": STATUS,
        "topology_roles_and_edges_match": matching, "sample_models_match": matching_models,
        "device_count": len(graph.nodes),
        "link_count": len(graph.edges), "manifest_present": locally_listed["manifest_present"],
        "unused_slot_count": len(metadata), "slot_counts": counts, "slots": result,
        "template_placeholders": groups, "placeholder_count": len(groups),
        "manual_observation_required": len(result),
        "label": "页码对应输入的报告模板。文件头和拓扑草稿不证明实验执行、连通、SA、抓包内容或截图来源；每项仍需人工核对。",
    }
