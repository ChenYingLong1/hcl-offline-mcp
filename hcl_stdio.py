"""HCL offline lab helper, stdio exclusively, no server port or subprocess tools."""
import argparse
import asyncio
import json
from pathlib import Path

import jsonschema
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from bounded import Refused, local_root, require
from catalog import DEFAULT_CATALOG, add_catalog_argument, catalog_from_startup
from capabilities import matrix
from config_drafts import export as config_export, preview as config_preview
from plan import build, validate_plan
import topology
from report_checklist import checklist
from report_profiles import LABS, PLACEHOLDERS
from handoff import open_project
from local_hcl import add_launch_arguments, configured
from lifecycle import DeviceAction, handoff as device_handoff
from windows_bridge import bridge_status
from device_window import open_device_window
from r1_smoke import smoke_run, COMMANDS as R1_COMMANDS

TOOL = Server("hcl-offline", version="0.4.7")
ID = {"type": "string", "minLength": 1, "maxLength": 48,
      "pattern": r"^[A-Za-z0-9_\u4e00-\u9fff][A-Za-z0-9_\u4e00-\u9fff-]{0,47}$"}


HASH = {"type": "string", "pattern": "^[a-f0-9]{64}$"}
PROJECT = {"type": "string", "minLength": 1, "maxLength": 48, "pattern": "^[A-Za-z0-9_][A-Za-z0-9_-]{0,47}$"}
MODEL = {"type": "string", "pattern": "^[A-Za-z][A-Za-z0-9_-]{0,39}$"}
SCENE_PORT = {"type": "string", "pattern": r"^(?:M-GE|FGE|XGE|HGE|GE|FE)_(?:0|[1-9][0-9]?)/(?:0|[1-9][0-9]{0,2})$"}
CONNECTIONS = {"type": "array", "minItems": 1, "maxItems": 32, "items": {
    "type": "object", "properties": {"a_node": ID, "a_port": SCENE_PORT, "b_node": ID, "b_port": SCENE_PORT},
    "required": ["a_node", "a_port", "b_node", "b_port"], "additionalProperties": False}}

COORD = {"type": "integer", "minimum": -99999, "maximum": 99999}
DEVICE = {"type": "object", "properties": {"name": PROJECT, "model": MODEL, "x": COORD, "y": COORD,
          "label": {"type": "string", "minLength": 1, "maxLength": 48}},
          "required": ["name", "model"], "additionalProperties": False}
PLAN = {"type": "object", "properties": {
    "project": PROJECT, "devices": {"type": "array", "minItems": 1, "maxItems": 64, "items": DEVICE},
    "links": {**CONNECTIONS, "minItems": 0, "maxItems": 256},
}, "required": ["project", "devices", "links"], "additionalProperties": False}

IPV4 = {"type": "string", "pattern": r"^[0-9.]{7,15}$"}
CIDR = {"type": "string", "pattern": r"^[0-9.]{7,15}/(?:[1-9]|[1-2][0-9]|30)$"}


def strict_object(properties, required):
    return {"type": "object", "properties": properties, "required": list(required),
            "additionalProperties": False}


MSR_ASSIGNMENT = strict_object({"scene_port": SCENE_PORT, "ipv4": CIDR}, ("scene_port","ipv4"))
STATIC = strict_object({"destination": CIDR, "next_hop": IPV4}, ("destination","next_hop"))
CONFIG_DEVICE = {"oneOf": [
    strict_object({"name":PROJECT, "kind":{"const":"vpcs"}, "ipv4":CIDR, "gateway":IPV4}, ("name","kind","ipv4")),
    strict_object({"name":PROJECT, "kind":{"const":"msr"},
                   "interfaces":{"type":"array","minItems":1,"maxItems":3,"items":MSR_ASSIGNMENT},
                   "routes":{"type":"array","maxItems":12,"items":STATIC}}, ("name","kind","interfaces")),
]}
CONFIG_PLAN = strict_object({"devices":{"type":"array","minItems":1,"maxItems":32,"items":CONFIG_DEVICE}}, ("devices",))
CONFIG_ARGS = {"project":PROJECT, "archive_sha256":HASH, "plan":CONFIG_PLAN}


def definition(name, description, extra=None, required=(), writes=False, template=True):
    return types.Tool(
        name=name, description=description,
        inputSchema={"type": "object", "properties": ({"template": ID} if template else {}) | (extra or {}),
                     "required": (["template"] if template else []) + list(required), "additionalProperties": False},
        annotations=types.ToolAnnotations(readOnlyHint=not writes, destructiveHint=False,
                                          idempotentHint=not writes, openWorldHint=False))


TOOLS = [

    definition("hcl_catalog", "列出离线目录中明确核验的型号声明、场景端口及来源。不枚举活动设备或猜测 CLI 映射。",
               {"model": MODEL}, template=False),
    definition("hcl_capabilities", "查看项目、拓扑、模拟器和证据四类功能及其已核验边界。", template=False),
    definition("hcl_validate_plan", "预检独立新拓扑的设备、场景端口及显式连线；返回计划指纹，不写文件。",
               {"plan": PLAN}, ("plan",), template=False),
    definition("hcl_build", "按刚预检的计划指纹，写入新的隔离拓扑草稿。不会启动或导入到 HCL。",
               {"plan": PLAN, "plan_sha256": HASH}, ("plan", "plan_sha256"), writes=True, template=False),
    definition("hcl_config_preview", "核对隔离草稿的私网地址和直连下一跳，预览 VPCS 表及 MSR36-20 文本；不会执行。",
               CONFIG_ARGS, ("project","archive_sha256","plan"), template=False),
    definition("hcl_config_export", "凭匹配的预览指纹，生成一个不覆盖的文本草稿 ZIP；不是启动文件，不连接设备。",
               {**CONFIG_ARGS,"config_id":PROJECT,"plan_sha256":HASH},
               ("project","archive_sha256","plan","config_id","plan_sha256"), writes=True, template=False),
    definition("hcl_report_profiles", "列出可选实验报告核对模板；通用拓扑不依赖这些模板。", template=False),
    definition("hcl_inspect", "读取隔离模板；校验两类节点、清单和每条连线的反向声明。返回源指纹。"),
    definition("hcl_stage", "按源指纹生成不覆盖的 HCL 格式草稿 ZIP，不导入或启动。项目名为输出文件名。",
               {"source_sha256": HASH,
                "project": PROJECT, "layout": {"type": "string", "enum": ["preserve", "horizontal", "vertical"]},
                "rename": {"type": "object", "propertyNames": ID, "maxProperties": 64,
                           "additionalProperties": ID}}, ("source_sha256", "project"), writes=True),
    definition("hcl_connect", "按明确的设备与 HCL 场景端口，将连线双向写入一个新的隔离草稿；不改原工程、不连实际网络。",
               {"source_sha256": HASH, "project": PROJECT, "links": CONNECTIONS},
               ("source_sha256", "project", "links"), writes=True),
    definition("hcl_evidence_headers", "按模板对应的本地 index.json 只核对 PNG/PCAP/PCAPNG 的首部与大小，不认定实测成功。"),
    definition("hcl_report_checklist", "按原始实验12/13模板的贴图位置给出拓扑草稿、证据头信息或待实测状态，不代做实验。",
               {"report": {"type": "string", "enum": list(LABS)}}, ("report",)),
    definition("hcl_device_handoff", "只读核对校验过的隔离草稿中的指定设备，列出人工启停、配置界面/CLI或核对状态步骤。不操作任何设备。",
               {"project": PROJECT, "archive_sha256": HASH, "device": PROJECT,
                "action": {"type": "string", "enum": [a.value for a in DeviceAction], "default": "status"}},
               ("project", "archive_sha256", "device"), template=False),
    definition("hcl_open_device_window", "仅在指定隔离工程，按设备名打开属性或运行设备的 CLI；可只读探测。不启动设备、不输入或保存配置。",
               {"project": PROJECT, "archive_sha256": HASH, "device": PROJECT,
                "kind": {"type":"string","enum":["properties","cli"]},
                "probe_only":{"type":"boolean","default":False},"native_pair_sha256":HASH},
               ("project","archive_sha256","device","kind"),writes=True,template=False),
    definition("hcl_r1_smoke_run", "默认禁用。仅限固定无连线单 R1 工程。loopback 通过绑定的 Oracle 虚机核对预置内存，不读属性窗；需要单独宿主开关。只执行白名单本机诊断查询，核对新响应后才请求停止。Qt 属性和共享终端仍按原方式核验，不自动发回车；cli_mode=observe_operator 用于观察操作者输入。不是在线写配置。失败后请检查 cleanup。",
               {"project":PROJECT, "archive_sha256":HASH, "device":PROJECT,
                "native_pair_sha256":HASH, "command":{"type":"string","enum":list(R1_COMMANDS)},
                "cli_mode":{"type":"string","enum":["auto","observe_operator","loopback"],"default":"auto"}},
               ("project","archive_sha256","device"),writes=True,template=False),
    definition("hcl_windows_bridge_status", "只读查看 Windows MCP 协作的信任条件；本服务不接收坐标或执行真启停。",
               template=False),
    definition("hcl_status", "查询服务选择且已核对的 Windows HCL 进程、可见顶层窗口或停用状态；不读取窗口内容。",
               template=False),
    definition("hcl_launch", "按服务固定的 standard 或 noadmin 程序请求启动及观察窗口。NoAdmin 从不请求UAC。不会输入命令或启动设备。",
               {"wait_seconds":{"type":"integer","minimum":0,"maximum":12,"default":0},
                "request_uac":{"type":"boolean","default":False}},
               writes=True, template=False),
    definition("hcl_open_project", "只核对本工具的草稿 ZIP，生成隔离交接目录并返回 .net 的人工打开指引。不会替你选文件或声称已导入。",
               {"project": PROJECT, "archive_sha256": HASH}, ("project", "archive_sha256"), writes=True, template=False),
]
DISPATCH = {"hcl_inspect": topology.inspect, "hcl_stage": topology.stage,
            "hcl_evidence_headers": topology.evidence, "hcl_report_checklist": checklist,
            "hcl_open_project": open_project, "hcl_connect": topology.connect,
            "hcl_validate_plan": validate_plan, "hcl_build": build,
            "hcl_config_preview": config_preview, "hcl_config_export": config_export,
            "hcl_device_handoff": device_handoff}
SCHEMAS = {spec.name: spec.inputSchema for spec in TOOLS}


def dispatch(workspace, local, name, arguments, catalog=DEFAULT_CATALOG):
    """Single strict boundary shared by stdio MCP and the local user panel."""
    require(name in SCHEMAS, "未提供此工具。")
    try:
        jsonschema.validate(instance=arguments, schema=SCHEMAS[name])
    except jsonschema.ValidationError:
        raise Refused("工具参数不符合白名单。") from None
    if name == "hcl_status":
        return local.handle()
    if name == "hcl_launch":
        if arguments.get("wait_seconds") or arguments.get("request_uac"):
            return local.launch_and_wait(arguments.get("wait_seconds",0),request_uac=arguments.get("request_uac",False))
        return local.handle(launch=True)
    if name in ("hcl_open_device_window","hcl_r1_smoke_run"):
        from r1_local_consent import operation
        with operation(workspace,local,name,arguments,catalog) as pinned:
            if pinned is not None and "native_pair_sha256" not in arguments:
                arguments={**arguments,"native_pair_sha256":pinned}
            if name=="hcl_open_device_window":
                return open_device_window(workspace,local,**arguments,catalog=catalog)
            return smoke_run(workspace,local,**arguments,catalog=catalog)
    if name == "hcl_windows_bridge_status":
        return bridge_status()
    if name == "hcl_catalog":
        overview = catalog.inventory()
        if "model" in arguments:
            overview["models"] = [catalog.get(arguments["model"]).public()]
        return overview
    if name == "hcl_capabilities":
        return matrix(catalog)
    if name == "hcl_report_profiles":
        return {"optional": True, "profiles": [
            {"id": name, "title": LABS[name][0], "placeholder_count": len(PLACEHOLDERS[name])}
            for name in LABS
        ]}
    return DISPATCH[name](workspace, **arguments, catalog=catalog)


@TOOL.list_tools()
async def list_tools():
    return TOOLS


@TOOL.call_tool()
async def call(name, arguments):
    try:
        result = dispatch(WORKSPACE, LOCAL, name, arguments, CATALOG)
        return types.CallToolResult(content=[types.TextContent(
            type="text", text=json.dumps(result, ensure_ascii=False, indent=2))],
            structuredContent=result, isError=False)
    except Refused as exc:
        message = str(exc)
    except (OSError, ValueError, TypeError, KeyError):
        message = "已拒绝：请检查本地目录、普通文件、权限和支持的模板格式；不会尝试绕过或覆盖。"
    return types.CallToolResult(content=[types.TextContent(type="text", text=message)], isError=True)


async def main():
    async with stdio_server() as (reader, writer):
        await TOOL.run(reader, writer, TOOL.create_initialization_options())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="HCL offline draft tools; stdio only")
    parser.add_argument("--workspace", type=Path, required=True)
    add_launch_arguments(parser)
    parser.add_argument("--enable-r1-smoke",action="store_true",help="允许在固定的单 R1 隔离工程运行一次有界的原生窗口流程。")
    parser.add_argument("--enable-r1-loopback", action="store_true", help="仅允许这次宿主新开的单 R1，使用本轮已核验的本地模拟器控制台和固定只读查询；默认关闭。")
    add_catalog_argument(parser)
    args = parser.parse_args()
    try:
        WORKSPACE, LOCAL = local_root(args.workspace), configured(args)
        require(not args.enable_r1_smoke or (LOCAL.enable_device_windows and LOCAL.profile=="noadmin" and LOCAL.gui_pin),
                "--enable-r1-smoke 还需显式启用设备窗口、NoAdmin 和固定同源 GUI。")
        require(not args.enable_r1_loopback or (args.enable_r1_smoke and LOCAL.r1_session_root is not None),
                "--enable-r1-loopback 只在同一临时宿主 --allow-r1-session-workspace + --enable-r1-smoke 下允许。")
        LOCAL.enable_r1_smoke=args.enable_r1_smoke
        LOCAL.enable_r1_loopback=args.enable_r1_loopback
        CATALOG = catalog_from_startup(WORKSPACE, args.catalog_sha256)
    except Refused as error:
        parser.error(str(error))
    asyncio.run(main())
