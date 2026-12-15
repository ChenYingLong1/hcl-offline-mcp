"""Read-only handoff; no native renderer, UI injection, sockets or process actions."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from bounded import project_id, require
from catalog import DEFAULT_CATALOG
from config_drafts import get_graph


DOCS = "https://knowledge-jp.h3c.com/EnclosureTechDoc/ziliao/16962377876896.pdf"


class DeviceAction(str, Enum):
    READ_STATUS = "status"
    START = "start"
    STOP = "stop"
    CONFIGURE = "configure"
    OPEN_CLI = "open_cli"


class RuntimeState(str, Enum):
    UNKNOWN = "unknown_unobserved"
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"


@dataclass(frozen=True)
class DeviceBinding:
    """Identity of a synthetic device in an authorized staged topology only."""
    project: str
    archive_sha256: str
    draft_sha256: str
    name: str
    model: str
    section: str
    device_id: int | None


@dataclass(frozen=True)
class NativeObservation:
    """Reserved for an audited semantic backend, never manufactured from an archive."""
    target: DeviceBinding
    state: RuntimeState
    native_window_id: str
    native_canvas_item_id: str


class LocalSemanticObserver(Protocol):
    """Future read-only contract. No implementation or loading path in this release.

    An implementation must independently match the live isolated project instance,
    canvas device and model, or decline. App-window/process/line-color are not
    per-device state evidence. Inaccessible or ambiguous objects yield None.
    """
    def observe_exact_device(self, target: DeviceBinding) -> NativeObservation | None: ...


def instructions(binding, action):
    match = f"先确认 HCL 当前打开的是隔离草稿 {binding.project}，按名称和型号选 {binding.name}（{binding.model}）。"
    default_refs = [{"label": "H3C 设备右键菜单（Start/Stop、Configure、Start CLI）",
                     "url": DOCS+"#page=60"}]
    if action is DeviceAction.START:
        steps = [match, "只右键该设备，若设备已停止且菜单显示「启动 / Start」，由你选择。不要使用全部启动。",
                 "等待 HCL 自己显示该设备已启动；若不可见或报错，保留原消息，不把连线颜色当设备在线。"]
    elif action is DeviceAction.STOP:
        steps = [match, "先确认是否有需要保留的未保存改动。若该设备正在运行且右键菜单出现「停止 / Stop」，由你选择。",
                 "只观察指定设备的停止状态，不停止同一工作区内其他设备。"]
    elif action is DeviceAction.CONFIGURE and binding.model == "VPCS":
        steps = [match, "按 H3C 指南，虚拟 PC 完全启动后，右键该节点选「配置 / Configure」（若菜单可用）。",
                 "设备配置需由你确认；现有 hcl_config_preview 只是准备 IPv4、掩码、网关的填写表。"]
        default_refs = [{"label":"H3C 虚拟 PC 配置说明","url":DOCS+"#page=52"}]
    elif action is DeviceAction.CONFIGURE:
        steps = [match, "若右键菜单有「配置 / Configure」，由你打开该设备的属性窗口。",
                 "MSR36-20 的此窗口是设备信息和内存等属性，不能代替运行设备中的 CLI 接口/路由配置。"]
    elif action is DeviceAction.OPEN_CLI and binding.model == "VPCS":
        steps = [match, "这个 VPCS 的独立 CLI 入口未在此 HCL 版本验证。若要配置 IP，在完全启动后查看本节点配置菜单。"]
        default_refs = [{"label":"H3C 虚拟 PC 配置说明","url":DOCS+"#page=52"}]
    elif action is DeviceAction.OPEN_CLI:
        steps = [match, "设备实际启动并可用后，若该节点的右键菜单显示「启动 CLI / Start CLI」，由你打开。",
                 "打开控制台不等于已执行配置、启动其他设备或已连通。不是每种节点都支持 CLI。"]
    else:
        steps = [match, "在 HCL 内看该设备自己的状态；绿色连线、离线端口和 HCL 进程都不能证明设备在运行。"]
    return steps, default_refs


def handoff(root, project, archive_sha256, device, action="status", *,
            catalog=DEFAULT_CATALOG):
    project_id(device)
    try:
        operation=DeviceAction(action)
    except (TypeError, ValueError):
        require(False,"只支持读取状态、启动/停止、属性界面和 CLI 的人工指引。")
    graph,stamp=get_graph(root,project,archive_sha256,catalog)
    require(device in graph.nodes,"指定设备不属于校验通过的隔离拓扑。")
    found=graph.nodes[device]
    bound=DeviceBinding(project,archive_sha256,stamp,device,found["model"],
                        found["section"],found.get("device_id"))
    occupied=sorted(port for a,p,b,q in graph.edges for name, port in ((a,p),(b,q)) if name==device)
    steps,docs=instructions(bound,operation)
    return {
        "status":"manual_required",
        "requested_action":operation.value,
        "execution_performed":False,
        "native_device_adapter":"unavailable",
        "device_runtime_status":RuntimeState.UNKNOWN.value,
        "evidence_level":"offline_artifact_only",
        "project":bound.project,"archive_sha256":bound.archive_sha256,"draft_sha256":bound.draft_sha256,
        "device":{"name":bound.name,"model":bound.model,"section":bound.section,
                  "device_id":bound.device_id,"wired_scene_ports":occupied},
        "steps":steps,"references":docs,
        "message":"已核对离线草稿中的设备身份。这个工具不会打开界面、启动、停止或读取实际设备运行状态。",
    }
