"""Actual MCP SDK client. No GUI, no external services and no device commands."""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import json
import sys
import tempfile
import zipfile
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

import topology

HERE = Path(__file__).absolute().parent
NAMES = {"hcl_inspect", "hcl_stage", "hcl_evidence_headers", "hcl_report_checklist",
         "hcl_status", "hcl_launch", "hcl_open_project", "hcl_connect", "hcl_catalog", "hcl_capabilities",
         "hcl_validate_plan", "hcl_build", "hcl_report_profiles", "hcl_config_preview", "hcl_config_export", "hcl_device_handoff", "hcl_windows_bridge_status", "hcl_open_device_window", "hcl_r1_smoke_run"}
EXPECTED_VERSION = "0.4.7"


def ensure(ok, message):
    if not ok:
        raise RuntimeError(message)


def independently_verify(path, expected, must_match=None):
    """Second check of bytes and explicit endpoint pairs, independent of service response."""
    name = path.stem
    from bounded import folder
    with folder(path.parent.parent, "staged") as output:
        payload = output.read(path.name, 2 * 1024 * 1024)[0]
    with zipfile.ZipFile(io.BytesIO(payload)) as z:
        ensure(z.namelist() == [name + ".net", "project.json", "manifest.json"], "ZIP 清单不符")
        ensure(z.testzip() is None, "ZIP CRC 校验失败")
        net = z.read(name + ".net")
        info = z.read("project.json")
        manifest = json.loads(z.read("manifest.json"))
    for file, raw in [(name + ".net", net), ("project.json", info)]:
        ensure(hashlib.sha256(raw).hexdigest() == manifest["files"][file], "内部文件指纹不匹配")
    graph = topology.parse(net, info)
    ensure(graph.project == name and graph.summary()["links"] == expected["links"], "回读不一致")
    ensure(hashlib.sha256(payload).hexdigest() == expected["archive_sha256"], "草稿指纹不符")
    ensure(manifest["status"] == topology.STATUS, "缺少未实测说明")
    if must_match is not None:
        # Compare raw declarations to a fixed expected matrix, not to parser output.
        raw_pairs = {}
        for line in net.decode("utf-8").splitlines():
            line = line.strip()
            if line.startswith("[["):
                node = line[2:-2].split()[1]
            if line.startswith("GE_"):
                port, peer = line.split(" = ")
                key = (node, port)
                ensure(key not in raw_pairs, "端口重复")
                raw_pairs[key] = tuple(peer.split())
        matrix = {}
        for a, p, b, q in must_match:
            matrix[a, p] = b, q
            matrix[b, q] = a, p
        ensure(raw_pairs == matrix, "原始端口矩阵不符")


async def run(root, template, project, selftest=False, headers=False, report=None):
    params = StdioServerParameters(command=sys.executable,
        args=["-X", "utf8", "-B", str(HERE / "hcl_stdio.py"), "--workspace", str(root)])
    async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
        init = await s.initialize()
        ensure(init.serverInfo.name == "hcl-offline" and init.serverInfo.version == EXPECTED_VERSION,
               "握手失败或服务版本不符")
        tools = (await s.list_tools()).tools
        ensure({t.name for t in tools} == NAMES and len(tools) == len(NAMES), "工具列表不符")
        print("MCP stdio:", init.protocolVersion, init.serverInfo.name, init.serverInfo.version)
        print("tools:", ", ".join(t.name for t in tools))
        before = await s.call_tool("hcl_inspect", {"template": template})
        ensure(not before.isError, before.content[0].text)
        src = before.structuredContent
        if selftest:
            all_models = await s.call_tool("hcl_catalog", {})
            ensure(not all_models.isError and len(all_models.structuredContent["models"]) >= 3,
                   "离线型号目录未就绪")
            caps = await s.call_tool("hcl_capabilities", {})
            ensure(not caps.isError and caps.structuredContent["api_version"] == EXPECTED_VERSION and set(caps.structuredContent["groups"]) ==
                   {"project", "design", "simulator", "evidence"}, "能力边界不完整")
            generic = json.loads((HERE / "example" / "generic-plan.json").read_bytes())
            preflight = await s.call_tool("hcl_validate_plan", {"plan": generic})
            ensure(not preflight.isError and preflight.structuredContent["status"] == "offline_plan_validated",
                   "独立计划预检未通过")
            plan_sha = preflight.structuredContent["plan_sha256"]
            denied = await s.call_tool("hcl_build", {"plan": generic, "plan_sha256": "0" * 64})
            ensure(denied.isError, "不匹配的计划指纹未拒绝")
            built = await s.call_tool("hcl_build", {"plan": generic, "plan_sha256": plan_sha})
            ensure(not built.isError and built.structuredContent["status"] == "offline_plan_staged",
                   "通用拓扑草稿未生成")
            target = root/"staged"/(generic["project"]+".zip")
            actual = built.structuredContent
            for op in ("status", "start", "stop", "configure", "open_cli"):
                device = await s.call_tool("hcl_device_handoff", {"project": generic["project"],
                    "archive_sha256": actual["archive_sha256"], "device": "RouterA", "action": op})
                ensure(not device.isError and device.structuredContent["status"] == "manual_required"
                       and device.structuredContent["execution_performed"] is False
                       and device.structuredContent["device_runtime_status"] == "unknown_unobserved",
                       "没有原生适配器却返回设备状态或操作成功")
            print("启停/配置诊断：5 种请求均只返回人工交接，未操作真实设备。")
            win_args = {"project":generic["project"], "archive_sha256":actual["archive_sha256"]}
            ready = await s.call_tool("hcl_open_project", win_args)
            ensure(not ready.isError, "隔离交接目录准备失败")
            for k in ("properties", "cli"):
                blocked = await s.call_tool("hcl_open_device_window", {**win_args, "device":"RouterA", "kind":k,"probe_only":True})
                ensure(not blocked.isError and blocked.structuredContent["reason"]=="experimental_control_disabled"
                       and not blocked.structuredContent["verified"], "默认模式不应操作桌面")
            invalid = await s.call_tool("hcl_open_device_window", {**win_args, "device":"RouterA", "kind":"cli", "command":"anything"})
            ensure(invalid.isError, "窗口操作不能接受设备命令")
            smoke_args = {"project":"MCPFlowR1","archive_sha256":"4e9d9dd8ad6b17989a7640f4fa3096fac0fa4cf578e6d0338e8aa2507b79ae59","device":"R1"}
            one = json.loads((HERE / "example" / "single-r1-plan.json").read_bytes())
            plan_reply = await s.call_tool("hcl_validate_plan", {"plan":one})
            ensure(not plan_reply.isError,"单 R1 草稿预检失败")
            staged = await s.call_tool("hcl_build", {"plan":one,"plan_sha256":plan_reply.structuredContent["plan_sha256"]})
            ensure(not staged.isError and staged.structuredContent["archive_sha256"]==smoke_args["archive_sha256"]
                   and staged.structuredContent["links"]==[], "单 R1 草稿无法复现或出现额外连线")
            receipt = await s.call_tool("hcl_open_project", {"project":smoke_args["project"],"archive_sha256":smoke_args["archive_sha256"]})
            ensure(not receipt.isError and receipt.structuredContent["status"]=="manual_open_required","单 R1 交接失败或误报自动导入")
            dormant = await s.call_tool("hcl_r1_smoke_run", {**smoke_args, "command":"display version"})
            ensure(not dormant.isError and dormant.structuredContent["status"]=="blocked"
                   and dormant.structuredContent["reason"]=="r1_smoke_disabled"
                   and not dormant.structuredContent["runtime_verified"]
                   and not any(dormant.structuredContent["requests"].values()),"默认设置不能操作单路由器流程")
            loop_off = await s.call_tool("hcl_r1_smoke_run", {**smoke_args,"cli_mode":"loopback","command":"display version"})
            loop_result=loop_off.structuredContent or {}
            ensure(loop_off.isError or (loop_result.get("status")=="blocked" and not any(loop_result.get("requests",{}).values())),
                   "默认服务不得在回环模式触及设备或端口")
            for extra in ({"command":"help"},{"cli_mode":"unrestricted"},{"native_pair_sha256":"not-a-hash"},
                          {"cli_mode":"loopback","port":9999},{"cli_mode":"loopback","host":"127.0.0.1"}):
                ensure((await s.call_tool("hcl_r1_smoke_run",dict(smoke_args,**extra))).isError,
                       "单路由器接口不得接受白名单外的请求")
            print("R1 自测：工具已注册；默认禁用、拒绝非预设查询和错误指纹，无现场操作。")
            bridge = await s.call_tool("hcl_windows_bridge_status", {})
            ensure(not bridge.isError and not bridge.structuredContent["runtime_verified"]
                   and bridge.structuredContent["registered_action_tools"]==[],
                   "未配置宿主时不应允许运行")
            ensure((await s.call_tool("hcl_windows_bridge_status", {"loc":[1,2]})).isError,
                   "状态工具不能接受坐标或任意控件指令")

            matrix = [tuple(row[k] for k in ("a_node","a_port","b_node","b_port")) for row in generic["links"]]
            independently_verify(target, actual, matrix)
            profiles = await s.call_tool("hcl_report_profiles", {})
            ensure(not profiles.isError and profiles.structuredContent["optional"], "报告应保持可选")
            print("通用目录/能力边界/计划预检通过；未选报告也可生成草稿。")
            settings = json.loads((HERE/"example"/"config-plan.json").read_bytes())
            cfg_spec = json.loads((HERE/"example"/"config-topology-plan.json").read_bytes())
            cfg_topo = await s.call_tool("hcl_validate_plan", {"plan":cfg_spec})
            ensure(not cfg_topo.isError, cfg_topo.content[0].text)
            cfg_stage = await s.call_tool("hcl_build", {"plan":cfg_spec,
                                       "plan_sha256":cfg_topo.structuredContent["plan_sha256"]})
            ensure(not cfg_stage.isError,cfg_stage.content[0].text)
            cfg_args={"project":cfg_spec["project"],"archive_sha256":cfg_stage.structuredContent["archive_sha256"],
                      "plan":settings}
            cfg_preview = await s.call_tool("hcl_config_preview",cfg_args)
            ensure(not cfg_preview.isError,cfg_preview.content[0].text)
            cfg = cfg_preview.structuredContent
            ensure(not list((root/"configs").iterdir()) and
                   "ip route-static 10.2.0.0 255.255.255.0 10.0.0.2" in cfg["preview_files"]["RouterA.txt"],
                   "配置预览不符或发生写入")
            bad = await s.call_tool("hcl_config_export", dict(cfg_args,config_id="Wrong-Config",plan_sha256="0"*64))
            ensure(bad.isError,"过期预览指纹未拒绝")
            bundle_cfg=dict(cfg_args,config_id="Config-Example",plan_sha256=cfg["plan_sha256"])
            cfg_export = await s.call_tool("hcl_config_export",bundle_cfg)
            ensure(not cfg_export.isError,cfg_export.content[0].text)
            result=cfg_export.structuredContent
            with zipfile.ZipFile(root/result["artifact"]) as archive:
                ensure(archive.testzip() is None and set(archive.namelist()) ==
                       {"RouterA.txt","RouterB.txt","VPCS_1.txt","VPCS_2.txt","manifest.json"},
                       "配置压缩包文件核对失败")
            ensure((await s.call_tool("hcl_config_export",bundle_cfg)).isError,"配置同名覆盖未拒绝")
            print("隔离配置：预览不写文件；真 SDK 导出 4 台私网配置草稿，仅作人工审查。")

            for mode in ("hcl_status", "hcl_launch"):
                not_enabled = await s.call_tool(mode, {})
                ensure(not not_enabled.isError and not_enabled.structuredContent["status"]
                       in {"disabled", "unsupported_platform"}, "必须显式启用本地操作")
                ensure((await s.call_tool(mode, {"exe": "example.exe"})).isError,
                       "不能自行指定可执行程序")
            ensure((src["device_count"], src["link_count"]) == (4, 3), "合成样例读取不符")
            wire_plan = json.loads((HERE / "example" / "lab12-connection-plan.json").read_bytes())
            blank = await s.call_tool("hcl_inspect", {"template": wire_plan["template"]})
            ensure(not blank.isError and blank.structuredContent["link_count"] == 0, "无线练习模板不符")
            wire_args = dict(wire_plan, source_sha256=blank.structuredContent["source_sha256"])
            bad_label = await s.call_tool("hcl_connect", dict(wire_args, project="中文工程"))
            ensure(bad_label.isError, "HCL 不接受的中文工程标识未拒绝")
            wired = await s.call_tool("hcl_connect", wire_args)
            ensure(not wired.isError and wired.structuredContent["status"] == "offline_connections_staged"
                   and wired.structuredContent["added_link_count"] == 4, "四线草稿失败")
            planned = wired.structuredContent
            target = root / "staged" / (wire_args["project"] + ".zip")
            independent = [tuple(item[k] for k in ("a_node", "a_port", "b_node", "b_port"))
                           for item in wire_plan["links"]]
            independently_verify(target, planned, independent)
            verify_open = await s.call_tool("hcl_open_project", {"project": wire_args["project"],
                                             "archive_sha256": planned["archive_sha256"]})
            ensure(not verify_open.isError and verify_open.structuredContent["status"] == "manual_open_required",
                   "四线草稿未能准备人工交接")
            ensure((await s.call_tool("hcl_connect", wire_args)).isError, "重复写入同名连线草稿未拒绝")
            print("Lab12 离线连线：四条指定链路，逐端点核对八条声明；尚不代表 HCL 显示了这些线。")

            for bad in [{"template": "../demo"}, {"template": template, "unexpected": "ignored?"}]:
                ensure((await s.call_tool("hcl_inspect", bad)).isError, "越界输入未拒绝")
            missing = await s.call_tool("hcl_evidence_headers", {"template": template})
            ensure(missing.isError, "缺少凭据清单时不应成功")
            for lab, expected in {"lab12": (4, 6), "lab13": (6, 9)}.items():
                actual = await s.call_tool("hcl_report_checklist", {"template": lab, "report": lab})
                ensure(not actual.isError, actual.content[0].text)
                checks = actual.structuredContent
                ensure((checks["placeholder_count"], checks["manual_observation_required"]) == expected
                       and checks["slot_counts"]["topology_draft"] == 1
                       and checks["slot_counts"]["awaiting_manual_observation"] == expected[1] - 1
                       and not checks["manifest_present"], "报告位点或非实测状态不符")
                print(f"{lab}: {expected[0]} 个原始贴图位置、{expected[1]} 个检查项；未提供实测证据。")
        print("template:", template, "source_sha256:", src["source_sha256"])
        if report or headers:
            method = "hcl_report_checklist" if report else "hcl_evidence_headers"
            args = {"template": template, "report": report} if report else {"template": template}
            result = await s.call_tool(method, args)
            ensure(not result.isError, result.content[0].text)
            print(result.content[0].text)
            return
        if project is None:
            print(before.content[0].text)
            return
        args = {"template": template, "source_sha256": src["source_sha256"], "project": project}
        if selftest:
            args.update(layout="vertical", rename={"R1": "A", "R2": "B", "PC1": "左端", "PC2": "右端"})
            for bad in [{"source_sha256": "0" * 64}, {"project": "NUL"}, {"project": "../out"},
                        {"rename": {"R1": "r2"}}, {"rename": {"absent": "alias"}}]:
                ensure((await s.call_tool("hcl_stage", {**args, **bad})).isError, "错误输入未拒绝")
        staged = await s.call_tool("hcl_stage", args)
        ensure(not staged.isError, staged.content[0].text)
        result = staged.structuredContent
        path = root / "staged" / (project + ".zip")
        matrix = None
        if selftest:
            matrix = [("左端", "GE_0/1", "A", "GE_0/0"), ("A", "GE_0/1", "B", "GE_0/1"),
                      ("B", "GE_0/0", "右端", "GE_0/1")]
        independently_verify(path, result, matrix)
        if selftest:
            draft = await s.call_tool("hcl_open_project", {"project": project, "archive_sha256":
                                      result["archive_sha256"]})
            ensure(not draft.isError and draft.structuredContent["status"] == "manual_open_required"
                   and Path(draft.structuredContent["project_file"]).is_file(), "人工交接未就绪")
            ensure((await s.call_tool("hcl_open_project", {"project": project, "archive_sha256":
                                      "0" * 64})).isError, "错误 ZIP 指纹未拒绝")
            ensure(len({node["x"] for node in result["devices"]}) == 1, "布局未重排")
            old = path.read_bytes()
            ensure((await s.call_tool("hcl_stage", args)).isError, "覆盖未拦截")
            ensure(path.read_bytes() == old, "已有输出被改动")
        after = await s.call_tool("hcl_inspect", {"template": template})
        ensure(not after.isError and after.structuredContent == src, "模板指纹或字段发生变化")
        print("HCL 格式草稿:", result["artifact"], result["device_count"], "台设备 /",
              result["link_count"], "条双向链路")
        print("archive_sha256:", result["archive_sha256"])
        print("仅完成离线结构验收，未在 HCL 中验证导入、启动、网络或截图。")


def isolated_examples(root):
    (root / "staged").mkdir()
    (root / "configs").mkdir()
    from bounded import folder
    for name in ("demo", "lab12", "lab13", "lab12-unwired"):
        dest = root / "templates" / name
        dest.mkdir(parents=True)
        (root / "evidence" / name).mkdir(parents=True)
        # Only the fixed, sanitized example bytes; no scan of the user's files.
        with folder(HERE / "example", "templates", name) as sample:
            for fname in (name + ".net", "project.json"):
                (dest / fname).write_bytes(sample.read(fname, topology.LIMIT)[0])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="HCL MCP 真实 stdio 客户端。默认在临时目录自测。")
    parser.add_argument("--workspace", type=Path)
    parser.add_argument("--template", default="demo")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--report", choices=["lab12", "lab13"], help="显示对应报告的位点和覆盖状态。")
    mode.add_argument("--headers", action="store_true", help="按模板读取用户提供的证据清单，仅核对文件头。")
    mode.add_argument("--project", help="仅设置该项时才保留输出；必须是新名称。")
    options = parser.parse_args()
    if options.workspace:
        from bounded import key, local_root, project_id
        try:
            if options.project is not None:
                project_id(options.project)
            asyncio.run(run(local_root(options.workspace), key(options.template), options.project, headers=options.headers, report=options.report))
        except Exception as exc:
            while isinstance(exc, BaseExceptionGroup) and exc.exceptions:
                exc = exc.exceptions[0]
            raise SystemExit(f"检查未通过：{exc}") from None
    elif options.project is None and options.template == "demo" and not options.headers and not options.report:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).absolute()
            isolated_examples(base)
            asyncio.run(run(base, "demo", "Acceptance-Sample", selftest=True))
            print("PASS: SDK 握手、调用、端口矩阵、人工打开交接、拒绝覆盖、模板不变。")
    else:
        parser.error("请指定 --workspace 本地绝对目录。")
