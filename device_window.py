"""Open an existing lab node's properties or CLI, never start/configure it."""
from __future__ import annotations

from dataclasses import dataclass
import threading
import time

from bounded import Refused, folder, project_id, require
from catalog import DEFAULT_CATALOG
from handoff import read_draft
from topology import LIMIT, parse

PROPERTIES = "properties"
CLI = "cli"
BUSY = threading.Lock()


class Stop(Exception):
    """Closed, named failure. Never pass through OS/UI text or command buffers."""


def check(ok, reason):
    if not ok:
        raise Stop(reason)


@dataclass(frozen=True)
class Target:
    # All fields come from the validated archive / workspace, not a desktop caller.
    project: str
    name: str
    model: str
    path: str
    kind: str
    unique_project_directory: bool = False
    native_pair_sha256: str | None = None


def validate_files(root, project, archive_sha256, name, kind, catalog):
    project_id(project)
    project_id(name)
    require(kind in (PROPERTIES, CLI), "kind 只能为 properties 或 cli。")
    with folder(root, "staged") as archive:
        files, _ = read_draft(archive, project, archive_sha256, catalog)
    net = project + ".net"
    graph = parse(files[net], files["project.json"], catalog)
    require(name in graph.nodes, "设备不属于已核对的工程。")
    try:
        with folder(root, "staged", project) as stage:
            for file, original in files.items():
                require(stage.read(file, LIMIT)[0] == original,
                        "交接工程与草稿指纹不一致，不操作桌面。")
            path = str(stage.path / net)
    except FileNotFoundError:
        raise Refused("请先用 hcl_open_project 准备隔离交接目录，并在 HCL 打开相同的 .net。") from None
    return Target(project, name, graph.nodes[name]["model"], path, kind)


HINTS = {
    "experimental_control_disabled": "启动本地服务时先显式启用标准 HCL 启动校验和 --enable-device-windows。",
    "unsupported_platform": "本机窗口操作仅适用于 Windows 交互式桌面。",
    "optional_dependency_missing": "在 MCP 使用的 Windows 虚拟环境安装 requirements-windows-uia.txt，再重启该服务。",
    "noninteractive_or_elevated_host": "只支持普通用户的交互式桌面，不要提升 MCP 权限。",
    "noadmin_gui_lineage_unverified": "仅接受本服务本次 NoAdmin 启动并核对父子链、固定映像、普通权限和 Workspace 主窗的 GUI；不认领手动启动的实例。",
    "hcl_not_visible_or_ambiguous": "用 hcl_status 核对同一份已批准的 HCL 安装，等待唯一的标准应用就绪。",
    "not_hcl_foreground": "HCL 不在前台或焦点已改变。请自行切回隔离工程后重新核对，不自动抢焦点。",
    "project_identity_unverified": "无法从活动窗口或选中的工程标签核对 .net 全路径；仅标题同名不够。请手动交接。",
    "session_changed": "原工程或窗口已改变。不会继续或重试。",
    "target_missing_or_ambiguous": "找不到同名同型号的唯一可访问设备对象。可在 HCL 展开设备列表；仅有画布时请人工打开。",
    "model_unverified": "HCL 未在此节点的可访问属性中提供与隔离工程一致的设备型号。",
    "unbound_context_menu": "菜单未明确绑定指定设备。请在 HCL 手动右键目标设备，不使用屏幕坐标替代。",
    "preexisting_surface": "已有菜单或对话框，请先人工核对；不会把已有窗口算作本次成功。",
    "new_menu_not_observed": "没有观察到新的、属于本工程的设备菜单；不重试。",
    "menu_action_unavailable": "没有唯一、启用的对应菜单项。检查设备型号与运行状态。",
    "running_not_observed": "CLI 或虚拟 PC 配置需要设备已启动；未验证时不会代为启动。",
    "cli_not_supported_for_model": "该虚拟 PC 应在启动完毕后打开 properties 配置 IP，不使用此 CLI 入口。",
    "result_window_not_verified": "未确认前台出现属于指定设备及类型的新窗口；只有标题、错误提示、隐藏或禁用控件、外部终端等均不算成功。",
    "provider_failed": "Windows 未提供所需的 UI Automation 操作或拒绝访问；不会改权限或发送鼠标输入。",
    "probe_timed_out": "本次 Windows 控件探测超时，停止操作；不会盲点或重试。",
    "provider_limits": "控件树超过探测边界，不能安全确认唯一设备。",
    "another_request_in_progress": "已有窗口请求正在运行；不会并发操作。",
    "project_bytes_changed": "隔离工程文件已变化。请重新核对工程。",
}


def run(target, session, check_files, *, probe_only, live=False, clock=time.monotonic,
        sleep=time.sleep, timeout=3.0):
    """Injectable state machine. Only the built-in native entry marks evidence live."""
    menu_attempted = action_attempted = False

    def result(status, reason):
        return {"status": status, "reason": reason, "hint": HINTS.get(reason, ""),
                "device": target.name, "model": target.model, "kind": target.kind,
                "model_source": getattr(session,"model_source","not_observed"),
                "identity_gate": getattr(session,"identity_gate","not_evaluated"),
                "verified": status == "window_verified" and live,
                "evidence": "windows_uia" if live else "test_double",
                "menu_requested": menu_attempted, "action_requested": action_attempted,
                "device_commands_sent": False, "device_started": False}

    def files_ok():
        try:
            check_files()
        except (OSError, Refused):
            raise Stop("project_bytes_changed") from None

    def poll(fn, reason):
        deadline = clock() + timeout
        while True:
            value = fn()
            now = clock()
            if value is not None and now <= deadline:
                return value
            if now >= deadline:
                raise Stop(reason)
            sleep(min(.08, max(0, deadline - clock())))

    try:
        session.preflight()
        if target.kind == CLI and target.model == "VPCS":
            raise Stop("cli_not_supported_for_model")
        if probe_only:
            files_ok()  # The UIA preflight may have overlapped an HCL save.
            return result("target_observed" if live else "simulated_target",
                          "no_action_probe_only")
        # Re-resolve before every mutation; no focus/keyboard/global-coordinate fallback.
        session.check_pre_menu()
        files_ok()  # As close to the one-shot semantic operation as possible.
        menu_attempted = True
        session.show_menu()
        poll(session.find_action, "new_menu_not_observed")
        files_ok()
        action = session.find_action()
        check(action is not None, "unbound_context_menu")
        invoke = session.prepare_invoke(action)
        files_ok()
        action_attempted = True
        invoke()
        first = poll(session.result_window, "result_window_not_verified")
        files_ok()
        check(session.result_window() == first, "result_window_not_verified")
        files_ok()
        return result("window_verified" if live else "simulated_transition",
                      "new_target_window_observed")
    except Stop as exc:
        return result("unverified" if (menu_attempted or action_attempted) else "blocked", str(exc))
    except Exception:
        # COM/provider exceptions may contain unrelated titles; do not echo them.
        return result("unverified" if (menu_attempted or action_attempted) else "blocked", "provider_failed")


def open_device_window(root, local, project, archive_sha256, device, kind,
                       probe_only=False, *, catalog=DEFAULT_CATALOG,native_pair_sha256=None):
    """Caller cannot supply evidence, HWND, coordinates, paths, provider or commands."""
    from r1_native_binding import validate_runtime_files
    def require_files():
        return validate_runtime_files(root,local,project,archive_sha256,device,kind,catalog,native_pair_sha256=native_pair_sha256)
    target = require_files()
    def failure(reason):
        return {"status": "blocked", "reason": reason, "hint": HINTS[reason],
                "device": device, "model": target.model, "kind": kind, "verified": False,
                "evidence": "none", "menu_requested": False, "action_requested": False,
                "device_commands_sent": False, "device_started": False}
    if not getattr(local, "enable_device_windows", False):
        return failure("experimental_control_disabled")
    if local.platform != "nt":
        return failure("unsupported_platform")
    if not BUSY.acquire(blocking=False):
        return failure("another_request_in_progress")
    try:
        from native_device_uia import native_session
        with native_session(local, target) as session:
            # Recheck the published file bytes immediately before each isolated operation.
            return run(target, session,
                       require_files,
                       probe_only=probe_only, live=True)
    except Stop as exc:
        reason = str(exc)
        return failure(reason if reason in HINTS else "provider_failed")
    except Exception:
        return failure("provider_failed")
    finally:
        BUSY.release()
