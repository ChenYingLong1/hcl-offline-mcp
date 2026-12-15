"""Host-side guard for a separately authorized Windows MCP 4.2.9 session.

No host client or pixel observer is configured by this package. It never focuses
an app, starts a process, loads a provider, or accepts caller-supplied coordinates
or evidence over stdio. Synthetic tests exercise identical transitions.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import PureWindowsPath
import re
import time
from typing import Protocol

from bounded import project_id, require
from catalog import DEFAULT_CATALOG
from config_drafts import get_graph

WINDOWS_MCP_PROFILE = "windows-mcp:4.2.9"
WINDOWS_MCP_CLICK = "Click"
SHA = re.compile(r"[a-f0-9]{64}")
WINDOWS_APPS = frozenset({"h3c cloud lab.exe", "simwareclient.exe"})


class Operation(str, Enum):
    START = "start"
    CONFIGURE = "configure"


class EvidenceLevel(str, Enum):
    SYNTHETIC = "simulated_downstream"
    LIVE = "locally_observed_windows_mcp"


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int

    def valid(self) -> bool:
        return (all(type(n) is int and 0 <= n <= 16384
                    for n in (self.left, self.top, self.right, self.bottom))
                and self.left < self.right and self.top < self.bottom)

    def contains(self, other: Rect) -> bool:
        return (type(other) is Rect and self.valid() and other.valid()
                and self.left <= other.left < other.right <= self.right
                and self.top <= other.top < other.bottom <= self.bottom)

    def has(self, p: tuple[int, int]) -> bool:
        return self.left <= p[0] < self.right and self.top <= p[1] < self.bottom

    @property
    def center(self) -> tuple[int, int]:
        return ((self.left+self.right)//2, (self.top+self.bottom)//2)


@dataclass(frozen=True)
class HclTarget:
    project: str
    archive_sha256: str
    draft_sha256: str
    device: str
    model: str


def bind_isolated_target(root, project, archive_sha256, device, *, catalog=DEFAULT_CATALOG) -> HclTarget:
    """Verify this exact device belongs to our generated, isolated .net archive."""
    project_id(device)
    graph, stamp=get_graph(root,project,archive_sha256,catalog)
    require(device in graph.nodes,"设备不属于这个已核对的隔离草稿。")
    return HclTarget(project,archive_sha256,stamp,device,graph.nodes[device]["model"])


def safe_local_win_path(value):
    if not isinstance(value, str):
        return None
    candidate=PureWindowsPath(value)
    if (not candidate.is_absolute() or not re.fullmatch(r"[A-Za-z]:", candidate.drive)
            or any(part in {"..","."} or ":" in part or part.rstrip(" .")!=part
                   for part in candidate.parts[1:])):
        return None
    return candidate


@dataclass(frozen=True)
class SessionPin:
    """Supplied only by the trusted host after explicit isolated-project opt-in."""
    project_file: str
    exe_path: str
    exe_sha256: str
    hwnd: int
    pid: int
    archive_sha256: str
    origin_draft_sha256: str


@dataclass(frozen=True)
class DevicePixel:
    # Must be read on these exact screenshot bytes by the trusted local observer.
    item_id: str
    label: str
    model: str
    bounds: Rect
    run_state: str = "unknown"


@dataclass(frozen=True)
class MenuItemPixel:
    label: str
    bounds: Rect
    enabled: bool
    item_id: str


@dataclass(frozen=True)
class ContextMenuPixel:
    owner_hwnd: int
    device_item_id: str
    opened_after_capture: str
    bounds: Rect
    entries: tuple[MenuItemPixel, ...]


@dataclass(frozen=True)
class DialogPixel:
    hwnd: int
    owner_hwnd: int
    device_item_id: str
    kind: str


@dataclass(frozen=True)
class WindowFrame:
    # Process fingerprint and project-file identity are native observations.
    # Pixel app/project/device evidence, unlike focus alone, refers to image_sha256.
    capture_id: str
    time_ns: int
    image_sha256: str
    evidence: EvidenceLevel
    provider: str
    exe_path: str
    exe_sha256: str
    pid: int
    foreground_before: int
    foreground_after: int
    native_project_file: str
    native_origin_draft_sha256: str
    pixel_project: str
    pixel_application: str
    screen: Rect
    window: Rect
    canvas: Rect
    dpi: int
    physical_pixels_verified: bool
    unoccluded: bool
    devices: tuple[DevicePixel, ...]
    menu: ContextMenuPixel | None = None
    dialog: DialogPixel | None = None


@dataclass(frozen=True)
class ClickIdentity:
    kind: str
    item_id: str
    node_id: str
    exact_label: str
    point: tuple[int, int]
    required_run_state: str | None


@dataclass(frozen=True)
class LiveHitTest:
    """Trusted physical hit and identity probe at a point, including current visual identity."""
    capture_id: str
    time_ns: int
    hwnd: int
    pid: int
    window: Rect
    screen: Rect
    dpi: int
    target_owner_hwnd: int
    image_sha256: str
    click: ClickIdentity
    device_run_state: str
    # A stock coordinate-only Click RPC cannot itself provide an atomic HWND guard.
    target_bound_dispatch_available: bool = False


class Observer(Protocol):
    # These methods must originate in independent local native and pixel observations.
    async def capture(self, target: HclTarget) -> WindowFrame: ...
    async def hit_test(self, frame: WindowFrame, target: ClickIdentity) -> LiveHitTest: ...


class GuardedHostClient(Protocol):
    # A verified host adapter, NOT the stock MCP client. It must atomically
    # keep the destination bound or decline without forwarding the Click.
    async def call_guarded_click(self, name: str, arguments: dict, expected: LiveHitTest): ...


@dataclass(frozen=True)
class SyntheticReceipt:
    isError: bool


class SyntheticRecorder:
    """Inert recorder. It never invokes an injected client or other executable."""
    def __init__(self, error_on=0):
        self.calls=[]
        self.error_on=error_on

    def append(self, arguments: dict):
        self.calls.append((WINDOWS_MCP_CLICK,arguments))
        return SyntheticReceipt(len(self.calls)==self.error_on)


# Deliberately exact labels, no text matching "all" or fuzzy targeting.
MENU_LABEL = {
    Operation.START: frozenset({"start", "启动"}),
    Operation.CONFIGURE: frozenset({"configure", "配置"}),
}


class Blocked(ValueError):
    pass


def check(condition, state):
    if not condition:
        raise Blocked(state)


class WindowsMcpCoordinator:
    """Opt-in host library only; no execution service registered over stdio."""
    def __init__(self, client, observer, session, *, evidence=EvidenceLevel.SYNTHETIC,
                 recorder=None, clock=time.monotonic_ns):
        if not isinstance(evidence,EvidenceLevel):
            raise ValueError("Invalid host evidence mode")
        self._client=client if evidence is EvidenceLevel.LIVE else None
        self._recorder=recorder if type(recorder) is SyntheticRecorder else SyntheticRecorder()
        self._observer=observer
        self._pin=session
        self._evidence=evidence
        self._clock=clock

    def _session_valid(self, target: HclTarget) -> bool:
        path=safe_local_win_path(self._pin.project_file)
        exe=safe_local_win_path(self._pin.exe_path)
        return (path is not None and path.name.casefold() == (target.project+".net").casefold()
                and path.parent.name.casefold()==target.project.casefold()
                and exe is not None and exe.name.casefold() in WINDOWS_APPS
                and isinstance(self._pin.exe_sha256,str) and bool(SHA.fullmatch(self._pin.exe_sha256))
                and self._pin.archive_sha256==target.archive_sha256
                and self._pin.origin_draft_sha256==target.draft_sha256
                and self._pin.pid>0 and self._pin.hwnd>0)

    def _fresh(self, value, ttl):
        return type(value) is int and 0 <= self._clock()-value <= ttl

    def _frame(self, frame, target, last=None, *, allow_owned_dialog=False):
        check(type(frame) is WindowFrame and frame.evidence is self._evidence
              and frame.provider==WINDOWS_MCP_PROFILE, "wrong_or_missing_trusted_provider")
        check(self._fresh(frame.time_ns, 1_500_000_000), "stale_visual_evidence")
        check(isinstance(frame.image_sha256,str) and SHA.fullmatch(frame.image_sha256)
              and isinstance(frame.capture_id,str) and bool(frame.capture_id.strip()), "unusable_visual_evidence")
        check(last is None or (frame.capture_id!=last.capture_id and frame.time_ns>last.time_ns
                              and frame.image_sha256!=last.image_sha256), "snapshot_replayed_or_no_new_pixels")
        checked_parent=frame.foreground_after==self._pin.hwnd
        checked_dialog=(allow_owned_dialog and frame.dialog is not None
                        and frame.foreground_after==frame.dialog.hwnd
                        and frame.dialog.owner_hwnd==self._pin.hwnd)
        check(frame.pid==self._pin.pid and frame.foreground_before==frame.foreground_after
              and (checked_parent or checked_dialog), "focus_changed_or_not_hcl")
        check(safe_local_win_path(frame.exe_path)==safe_local_win_path(self._pin.exe_path)
              and frame.exe_sha256==self._pin.exe_sha256
              and safe_local_win_path(frame.native_project_file)==safe_local_win_path(self._pin.project_file)
              and frame.native_origin_draft_sha256==self._pin.origin_draft_sha256,
              "native_project_or_executable_mismatch")
        check(frame.pixel_project==target.project and frame.pixel_application=="H3C Cloud Lab",
              "screenshot_shows_different_app_or_project")
        check(frame.physical_pixels_verified is True and frame.unoccluded is True
              and frame.screen.left==0 and frame.screen.top==0 and frame.dpi>0
              and frame.screen.contains(frame.window) and frame.window.contains(frame.canvas),
              "untrusted_coordinates_or_occluded_window")
        check(last is None or (frame.screen,frame.window,frame.canvas,frame.dpi) ==
              (last.screen,last.window,last.canvas,last.dpi), "window_or_dpi_changed")
        identities=[device.item_id for device in frame.devices]
        check(all(isinstance(identity,str) and identity.strip() for identity in identities)
              and len(set(identities))==len(identities),"device_identity_empty_or_duplicated")
        rows=[d for d in frame.devices if d.label.casefold()==target.device.casefold()]
        check(len(rows)==1 and rows[0].label==target.device and rows[0].model==target.model
              and bool(rows[0].item_id.strip()) and frame.canvas.contains(rows[0].bounds),
              "device_missing_wrong_model_ambiguous_or_off_canvas")
        return rows[0]

    async def _click(self, frame, target, mark_attempt, *, right):
        point=target.point
        exact=await self._observer.hit_test(frame,target)
        check(type(exact) is LiveHitTest and exact.capture_id==frame.capture_id
              and self._fresh(exact.time_ns,250_000_000) and exact.time_ns>=frame.time_ns
              and self._fresh(frame.time_ns,1_500_000_000)
              and exact.hwnd==self._pin.hwnd and exact.pid==self._pin.pid
              and exact.target_owner_hwnd==self._pin.hwnd
              and (exact.window,exact.screen,exact.dpi)==(frame.window,frame.screen,frame.dpi)
              and frame.window.has(point), "last_moment_focus_or_hit_test_failed")
        check(exact.click==target and exact.image_sha256==frame.image_sha256
              and (target.required_run_state is None or target.required_run_state==exact.device_run_state),
              "point_semantics_or_pixels_changed")
        args={"loc":[point[0],point[1]],"button":"right" if right else "left"}
        if self._evidence is EvidenceLevel.SYNTHETIC:
            mark_attempt()
            return SyntheticRecorder.append(self._recorder, args)
        check(exact.target_bound_dispatch_available is True
              and callable(getattr(self._client,"call_guarded_click",None)),
              "coordinate_click_cannot_bind_to_expected_hwnd")
        mark_attempt()
        # Click 4.2.9 only, with a trusted host guard. Never call a generic client directly.
        return await self._client.call_guarded_click(WINDOWS_MCP_CLICK,args,exact)

    async def request(self, target: HclTarget, operation: Operation) -> dict:
        if (self._observer is None or self._pin is None or
                self._evidence is EvidenceLevel.LIVE and self._client is None):
            return self.result("adapter_unavailable","no_trusted_host_bridge",0)
        attempts=0
        def mark_attempt():
            nonlocal attempts
            attempts+=1
        try:
            check(isinstance(target,HclTarget) and isinstance(operation,Operation)
                  and self._session_valid(target), "no_exact_isolated_target")
            before=await self._observer.capture(target)
            node=self._frame(before,target)
            check(before.menu is None and before.dialog is None, "preexisting_menu_or_modal")
            # A retained wire or a visible application does not establish device power state.
            if operation is Operation.START:
                check(node.run_state=="stopped", "start_precondition_not_observed")
            if operation is Operation.CONFIGURE and node.model=="VPCS":
                check(node.run_state=="running","vpcs_configure_requires_observed_running_state")
            required=("stopped" if operation is Operation.START else
                      "running" if node.model=="VPCS" else None)
            node_target=ClickIdentity("canvas_device",node.item_id,node.item_id,node.label,
                                      node.bounds.center,required)
            receipt=await self._click(before,node_target,mark_attempt,right=True)
            check(getattr(receipt,"isError",True) is False, "context_click_not_acknowledged")
            menu_frame=await self._observer.capture(target)
            observed=self._frame(menu_frame,target,before)
            menu=menu_frame.menu
            check(observed.item_id==node.item_id and menu_frame.dialog is None and menu is not None
                  and menu.owner_hwnd==self._pin.hwnd and menu.device_item_id==node.item_id
                  and menu.opened_after_capture==before.capture_id and menu_frame.window.contains(menu.bounds),
                  "requested_device_context_menu_not_observed")
            ids=[item.item_id for item in menu.entries]
            check(all(isinstance(item,str) and item.strip() for item in ids) and len(set(ids))==len(ids),
                  "context_menu_identity_missing_or_duplicated")
            choices=[item for item in menu.entries if item.label.strip().casefold() in MENU_LABEL[operation]]
            check(len(choices)==1 and choices[0].enabled is True and menu.bounds.contains(choices[0].bounds),
                  "exact_menu_item_missing_or_ambiguous")
            choice=choices[0]
            item=ClickIdentity("context_menu_item",choice.item_id,node.item_id,choice.label,
                               choice.bounds.center,required)
            receipt=await self._click(menu_frame,item,mark_attempt,right=False)
            check(getattr(receipt,"isError",True) is False, "menu_click_not_acknowledged")
            final=await self._observer.capture(target)
            current=self._frame(final,target,menu_frame,allow_owned_dialog=operation is Operation.CONFIGURE)
            check(current.item_id==node.item_id and final.menu is None,"result_device_or_menu_not_confirmed")
            if operation is Operation.START:
                check(final.dialog is None and current.run_state=="running","device_running_not_observed")
            else:
                dialog=final.dialog
                check(dialog is not None and dialog.owner_hwnd==self._pin.hwnd
                      and type(dialog.hwnd) is int and dialog.hwnd>0 and dialog.hwnd!=self._pin.hwnd
                      and final.foreground_before==final.foreground_after==dialog.hwnd
                      and dialog.device_item_id==node.item_id and dialog.kind=="device_configuration",
                      "requested_device_configuration_dialog_not_observed")
            # A synthetic positive can never become completed action evidence.
            if self._evidence is EvidenceLevel.SYNTHETIC:
                return self.result("simulated_transition","mock_observation_only",attempts)
            return self.result("verified_hcl_observation","requested_state_observed",attempts)
        except Blocked as error:
            return self.result("blocked" if attempts==0 else "unverified",str(error),attempts)
        except (OSError, ValueError, AttributeError, RuntimeError, TypeError, LookupError):
            return self.result("unverified" if attempts else "blocked","provider_or_evidence_failure",attempts)

    def result(self,status,reason,attempts):
        return {"status":status,"reason":reason,"evidence":self._evidence.value,
                "downstream_click_attempts":attempts,"retry_performed":False,
                "native_action_verified":status=="verified_hcl_observation",
                "note":"MCP 对 Click 的回复只说明收到操作，不是设备状态或窗口已打开的证据。"}



def bridge_status():
    """Public, read-only MCP diagnostic. Never exposes operational click endpoints."""
    return {
        "status": "not_connected",
        "runtime_verified": False,
        "provider_profile": WINDOWS_MCP_PROFILE,
        "registered_action_tools": [],
        "supported_host_contracts": ["start", "configure"],
        "requires": [
            "同一工件和本机 HCL 进程的强身份绑定",
            "前台窗口与当前截图中的工程、目标设备、菜单和结果一致",
            "同一物理坐标系中的即时窗口命中核对，且点击转发必须可绑定目标 HWND",
        ],
        "known_limit": "Windows MCP 的普通坐标 Click 没有原子绑定目标窗口的参数；本 stdio 服务也没有可信的像素观察器。不会从操作成功回复推断 HCL 状态。",
    }
