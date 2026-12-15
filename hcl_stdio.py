"""HCL offline lab helper, stdio exclusively, no server port or subprocess tools."""
import argparse
import asyncio
import json
from pathlib import Path

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from bounded import Refused, local_root, require
import topology
from report_checklist import checklist

TOOL = Server("hcl-offline", version="0.1.1")
ID = {"type": "string", "minLength": 1, "maxLength": 48,
      "pattern": r"^[A-Za-z0-9_\u4e00-\u9fff][A-Za-z0-9_\u4e00-\u9fff-]{0,47}$"}


def definition(name, description, extra=None, required=(), writes=False):
    return types.Tool(
        name=name, description=description,
        inputSchema={"type": "object", "properties": {"template": ID, **(extra or {})},
                     "required": ["template", *required], "additionalProperties": False},
        annotations=types.ToolAnnotations(readOnlyHint=not writes, destructiveHint=False,
                                          idempotentHint=not writes, openWorldHint=False))


TOOLS = [
    definition("hcl_inspect", "读取隔离模板；校验两类节点、清单和每条连线的反向声明。返回源指纹。"),
    definition("hcl_stage", "按源指纹生成不覆盖的 HCL 格式草稿 ZIP，不导入或启动。项目名为输出文件名。",
               {"source_sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
                "project": ID, "layout": {"type": "string", "enum": ["preserve", "horizontal", "vertical"]},
                "rename": {"type": "object", "propertyNames": ID, "maxProperties": 64,
                           "additionalProperties": ID}}, ("source_sha256", "project"), writes=True),
    definition("hcl_evidence_headers", "按模板对应的本地 index.json 只核对 PNG/PCAP/PCAPNG 的首部与大小，不认定实测成功。"),
    definition("hcl_report_checklist", "按原始实验12/13模板的贴图位置给出拓扑草稿、证据头信息或待实测状态，不代做实验。",
               {"report": {"type": "string", "enum": ["lab12", "lab13"]}}, ("report",)),
]
DISPATCH = {"hcl_inspect": topology.inspect, "hcl_stage": topology.stage,
            "hcl_evidence_headers": topology.evidence, "hcl_report_checklist": checklist}


@TOOL.list_tools()
async def list_tools():
    return TOOLS


@TOOL.call_tool()
async def call(name, arguments):
    try:
        require(name in DISPATCH, "未提供此工具。")
        result = DISPATCH[name](WORKSPACE, **arguments)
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
    WORKSPACE = local_root(parser.parse_args().workspace)
    asyncio.run(main())
