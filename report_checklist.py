"""Offline evidence checklist derived from the two supplied report templates.

Statuses describe artifacts, not measured outcomes. No classroom documents, screenshots
or packet bytes are stored here. IDs are stable for local evidence manifests.
"""
from __future__ import annotations

from catalog import DEFAULT_CATALOG
from report_profiles import LABS, PLACEHOLDERS

from bounded import require
from topology import evidence, STATUS, source


def checklist(root, template, report, *, catalog=DEFAULT_CATALOG):
    """Map staged topology and optional manifest metadata to explicit report slots."""
    require(report in LABS, "仅支持实验12/13对应的报告清单。")
    title, expected_nodes, expected_edges, slots = LABS[report]
    graph, stamp = source(root, template, catalog)
    # Compare exact role names and connectivity, not assumed firewall CLI port mappings.
    matching = (set(graph.nodes) == set(expected_nodes) and
                sorted(sorted((a, b)) for a, _, b, _ in graph.edges) ==
                sorted(sorted(pair) for pair in expected_edges))
    matching_models = {n: node["model"] for n, node in graph.nodes.items()} == expected_nodes
    locally_listed = evidence(root, template, allow_missing_index=True, expected_stamp=stamp, catalog=catalog)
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
    require(source(root, template, catalog)[1] == stamp, "核验时模板已变化，请重新检查。")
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
