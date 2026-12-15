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
import topology
from report_checklist import checklist
from handoff import open_project
from local_hcl import add_launch_arguments, configured

TOOL = Server("hcl-offline", version="0.2.1")
ID = {"type": "string", "minLength": 1, "maxLength": 48,
      "pattern": r"^[A-Za-z0-9_\u4e00-\u9fff][A-Za-z0-9_\u4e00-\u9fff-]{0,47}$"}


HASH = {"type": "string", "pattern": "^[a-f0-9]{64}$"}
PROJECT = {"type": "string", "minLength": 1, "maxLength": 48, "pattern": "^[A-Za-z0-9_][A-Za-z0-9_-]{0,47}$"}
SCENE_PORT = {"type": "string", "pattern": r"^GE_0/(?:[0-9]|[1-5][0-9]|6[0-3])$"}
CONNECTIONS = {"type": "array", "minItems": 1, "maxItems": 32, "items": {
    "type": "object", "properties": {"a_node": ID, "a_port": SCENE_PORT, "b_node": ID, "b_port": SCENE_PORT},
    "required": ["a_node", "a_port", "b_node", "b_port"], "additionalProperties": False}}


def definition(name, description, extra=None, required=(), writes=False, template=True):
    return types.Tool(
        name=name, description=description,
        inputSchema={"type": "object", "properties": ({"template": ID} if template else {}) | (extra or {}),
                     "required": (["template"] if template else []) + list(required), "additionalProperties": False},
        annotations=types.ToolAnnotations(readOnlyHint=not writes, destructiveHint=False,
                                          idempotentHint=not writes, openWorldHint=False))


TOOLS = [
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
               {"report": {"type": "string", "enum": ["lab12", "lab13"]}}, ("report",)),
    definition("hcl_status", "查询已核对的 Windows 标准 HCL 进程、可见顶层窗口或停用状态；不读取窗口内容。",
               template=False),
    definition("hcl_launch", "仅在服务启动时人工启用，且校验安装目录和已核对的标准 EXE 后尝试启动；不运行 NoAdmin、不允许指定程序或参数、不提权。",
               writes=True, template=False),
    definition("hcl_open_project", "只核对本工具的草稿 ZIP，生成隔离交接目录并返回 .net 的人工打开指引。不会替你选文件或声称已导入。",
               {"project": PROJECT, "archive_sha256": HASH}, ("project", "archive_sha256"), writes=True, template=False),
]
DISPATCH = {"hcl_inspect": topology.inspect, "hcl_stage": topology.stage,
            "hcl_evidence_headers": topology.evidence, "hcl_report_checklist": checklist,
            "hcl_open_project": open_project, "hcl_connect": topology.connect}
SCHEMAS = {spec.name: spec.inputSchema for spec in TOOLS}


def dispatch(workspace, local, name, arguments):
    """Single strict boundary shared by stdio MCP and the local user panel."""
    require(name in SCHEMAS, "未提供此工具。")
    try:
        jsonschema.validate(instance=arguments, schema=SCHEMAS[name])
    except jsonschema.ValidationError:
        raise Refused("工具参数不符合白名单。") from None
    if name == "hcl_status":
        return local.handle()
    if name == "hcl_launch":
        return local.handle(launch=True)
    return DISPATCH[name](workspace, **arguments)


@TOOL.list_tools()
async def list_tools():
    return TOOLS


@TOOL.call_tool()
async def call(name, arguments):
    try:
        result = dispatch(WORKSPACE, LOCAL, name, arguments)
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
    args = parser.parse_args()
    try:
        WORKSPACE, LOCAL = local_root(args.workspace), configured(args)
    except Refused as error:
        parser.error(str(error))
    asyncio.run(main())
