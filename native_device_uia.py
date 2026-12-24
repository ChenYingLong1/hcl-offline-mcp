"""Conservative Windows UI Automation adapter; no coordinates, keyboard, shell or arbitrary selectors.

The GUI may not expose sufficient accessibility data (notably Qt graphics-only
canvases). This is a supported *failure*, never grounds to guess a target.
"""
from __future__ import annotations

from collections import deque
from contextlib import contextmanager, ExitStack
import ctypes
from ctypes import wintypes as w
import ntpath
import re
import sys
import time

from device_window import CLI, Stop, check
from local_hcl import Windows
from windows_bridge import safe_local_win_path

# Stable Microsoft UI Automation identifiers (UIAutomationClient.h).
TREE_ITEM, LIST_ITEM, DATA_ITEM, CUSTOM = 50024, 50007, 50029, 50025
TREE, LIST, DATA_GRID, PANE, GROUP, DOCUMENT = 50023, 50008, 50028, 50033, 50026, 50030
TAB, TAB_ITEM, MENU, MENU_ITEM, EDIT, WINDOW = 50018, 50019, 50009, 50011, 50004, 50032
SELECTION_ITEM, INVOKE = 10010, 10000
DEVICE_TYPES = {TREE_ITEM, LIST_ITEM, DATA_ITEM, CUSTOM}
# Guide fig. 83 shows instances under "Topology summary". "Devices and links"
# (fig. 52) is a palette of device *models*, not objects in the active project.
SCOPES = {"设备列表", "拓扑", "拓扑图", "device list", "topology", "topology view", "topology summary"}
# Observed on local HCL 5.10.3; Qt exports an empty Name on this instance tree.
TOPOLOGY_TREE_QT_CLASS = "topologySummaryTreeWidget"
TOPOLOGY_TREE_QT_ID = ("MainWindow.centralWidget.splitter.widget_splitter.tabWidget_Tab."
                       "qt_tabwidget_stackedwidget.tab_Design.widgetRight.splitter_captureDock."
                       "treeWidget_TopologySummary")
PALETTE_SCOPES = {"devices and links", "devices & links", "设备与链路", "设备和链路",
                  "设备和连线", "设备与连线"}
PATH_TABS = {"工程", "工程标签", "工作区", "projects", "project tabs", "workspace"}
ITEM_NAMES = {"properties":{"configure", "配置", "设备配置"},
              "cli":{"start cli", "启动 cli", "启动cli"}}
SHELLS = {"h3c cloud lab", "hcl"}
START = {"start", "启动"}
STOP = {"stop", "停止"}
TEXT = 50020
BUTTON, CHECKBOX, COMBO, LINK, RADIO, SLIDER = 50000, 50002, 50003, 50005, 50013, 50015
# Microsoft UIA ControlType ids, not window titles or coordinates.
TERMINAL_ROLES = {WINDOW, PANE, CUSTOM, DOCUMENT, EDIT}
MEMORY_NAMES = {"memory", "memory size", "device memory", "memory (mb)", "memory size (mb)",
                "内存", "内存大小", "内存 (mb)", "内存大小 (mb)"}
DEVICE_INFO_NAMES = {"device info", "device information", "设备信息", "设备详情"}
OK_NAMES = {"ok", "apply", "确定", "应用"}
APPLY_NAMES = {"apply", "应用"}
IP_ADDR_NAMES = {"ip address", "ipv4 address", "ipv6 address", "ip 地址", "ipv4 地址", "ipv6 地址",
                 "ip地址", "ipv4地址", "ipv6地址"}
IP_ROUTE_NAMES = {"subnet mask", "mask", "gateway", "default gateway", "prefix length",
                  "子网掩码", "掩码", "网关", "默认网关", "前缀长度"}
V4_GROUPS = {"ipv4", "ipv4 configuration", "ipv4 config", "ipv4 配置", "ipv4配置"}
V6_GROUPS = {"ipv6", "ipv6 configuration", "ipv6 config", "ipv6 配置", "ipv6配置"}
KINDS = {"properties":{"properties", "configure", "configuration", "device properties",
                       "device configuration", "配置", "设备配置", "属性", "设备属性"},
         "cli":{"cli", "console", "terminal", "终端", "控制台", "命令行"}}
TERMINAL_CLASSES = {"qtermwidget", "qterminal", "terminalwidget", "consolewindowclass"}


def normal(value):
    # UIA names should not include Qt mnemonic markers, but tolerate a single trailing ellipsis.
    return (value or "").strip().removesuffix("...").removesuffix("…").rstrip().casefold()


def exact_path(value, expect):
    # A recent-project list, bare project name, substring, or filename is not active-project evidence.
    raw = (value or "").strip()
    wanted = safe_local_win_path(expect)
    got = safe_local_win_path(raw)
    return bool(wanted and got and wanted == got)


def caption_value(title):
    """Only parse an entire application caption; never scan unrelated text for a path."""
    title=(title or "").strip()
    for logo in ("H3C Cloud Lab", "HCL"):
        for prefix,suffix in ((logo+" - ",""),(logo+" [","]"),("", " - "+logo),("[","] - "+logo)):
            if title.casefold().startswith(prefix.casefold()) and title.casefold().endswith(suffix.casefold()):
                end=len(title)-len(suffix) if suffix else len(title)
                return title[len(prefix):end].strip().strip("[]")
    return title


def vendor_directory_caption(title,target):
    # Native HCL documents "HCL - Test[D:\HCL\Projects\Test]".
    # A bare name, recent-project row, substring or different selected tab never suffices.
    m=re.fullmatch(r"(?:HCL|H3C Cloud Lab) - ([A-Za-z0-9_][A-Za-z0-9_-]{0,47}) ?\[([^\[\]]+)\]",(title or "").strip(),re.I)
    if not m:return None
    # HCL clips long native titles. A visually abbreviated path is never a pin.
    if "..." in m[2] or "…" in m[2]:return False
    own=ntpath.dirname(target.path)
    if (m[1].casefold()!=target.project.casefold() or not exact_path(m[2],own)
            or ntpath.basename(own).casefold()!=target.project.casefold()
            or ntpath.basename(target.path).casefold()!=(target.project+".net").casefold()):return False
    return True if getattr(target,"unique_project_directory",False) else None


def project_caption(title, path):
    return exact_path(caption_value(title),path)


def project_piece(value, target):
    """True for exact path, False for contradictory evidence, None for weak/missing data."""
    raw=(value or "").strip()
    if not raw: return None
    if safe_local_win_path(raw):
        return exact_path(raw,target.path)
    if raw.casefold().endswith((".net",".hcl")):
        return None if raw.casefold()==(target.project+".net").casefold() else False
    return None


def node_label(text):
    """Split display identity independently of expected model; R1 is not R10."""
    value=(text or "").strip()
    match=re.fullmatch(r"([A-Za-z0-9_][A-Za-z0-9_-]{0,47})(?:\s*\(([^()]{1,80})\)|（([^（）]{1,80})）)?",value)
    return (match.group(1),match.group(2) or match.group(3)) if match else (None,None)


def node_name_matches(text, target):
    return node_label(text)[0]==target.name


def looks_model(value,target):
    return value==target.model or value=="VPCS" or bool(
        re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,39}",value) and re.search(r"\d",value))


def explicit_models(name, facts, target):
    explicit=set()
    _,model=node_label(name)
    if model:explicit.add(model)
    for fact in facts:
        for row in (fact or "").splitlines():
            row=row.strip()
            m=re.fullmatch(r"(?:Model|Device model|型号|设备型号)\s*[:：=]\s*(.+)",row,re.I)
            if m: explicit.add(m.group(1).strip())
            else:
                typ=re.fullmatch(r"(?:Type|Device type|类型|设备类型)\s*[:：=]\s*(.+)",row,re.I)
                if typ and looks_model(typ[1].strip(),target): explicit.add(typ[1].strip())
                elif looks_model(row,target):explicit.add(row)
    return explicit


def model_bound(name,facts,target):
    return explicit_models(name,facts,target)=={target.model}


def target_caption(title, target, words):
    """Finite whole-string grammar; do not tokenize or prefix-match R1 and R10."""
    title = (title or "").strip()
    for kind in words:
        typ = "(?i:" + re.escape(kind) + ")"
        device = re.escape(target.name)
        for left,right in ((typ,device),(device,typ)):
            for form in (left+" - "+right, left+": "+right, left+"："+right,
                         left+r" \("+right+r"\)", left+"（"+right+"）", left+r" \["+right+r"\]",
                         left+" "+right):
                if re.fullmatch(form,title): return True
    return False


class OSView:
    def __init__(self, native, pid):
        self.n = native
        self.pid = pid
        self.fg = native.api(native.user,"GetForegroundWindow",w.HWND)
        self.getpid = native.api(native.user,"GetWindowThreadProcessId",w.DWORD,w.HWND,ctypes.POINTER(w.DWORD))
        self.owner_of = native.api(native.user,"GetWindow",w.HWND,w.HWND,w.UINT)
        self.visible = native.api(native.user,"IsWindowVisible",w.BOOL,w.HWND)
        self.minimized = native.api(native.user,"IsIconic",w.BOOL,w.HWND)
        self.enabled = native.api(native.user,"IsWindowEnabled",w.BOOL,w.HWND)
        self.checkproc = native.api(native.k,"WaitForSingleObject",w.DWORD,w.HANDLE,w.DWORD)
        self.proc = native.api(native.k,"OpenProcess",w.HANDLE,w.DWORD,w.BOOL,w.DWORD)(0x00101000,False,pid)
        check(self.proc,"hcl_not_visible_or_ambiguous")

    def close(self):
        self.n.api(self.n.k,"CloseHandle",w.BOOL,w.HANDLE)(self.proc)

    def same_pid(self, h):
        p = w.DWORD()
        return bool(h and self.getpid(h,ctypes.byref(p)) and p.value == self.pid
                    and self.checkproc(self.proc,0) == 258)  # WAIT_TIMEOUT: pinned process is live

    def owned(self, h, owner):
        if not self.same_pid(h):
            return False
        for _ in range(8):
            h = self.owner_of(h, 4)  # GW_OWNER
            if not h or not self.same_pid(h):
                return False
            if h == owner:
                return True
        return False

    def handles(self):
        found = set()
        cb = ctypes.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
        @cb
        def visit(h, _):
            if self.same_pid(h):
                found.add(int(h))
            return True
        check(self.n.api(self.n.user,"EnumWindows",w.BOOL,cb,w.LPARAM)(visit,0),"provider_failed")
        return found


class SemanticSession:
    """Scoped to one original process/window, one verified artifact and one exact UIA element."""
    def __init__(self, target, osview, ui, types):
        self.t, self.o, self.ui, self.ty = target, osview, ui, types
        self.deadline = time.monotonic()+18.0
        self.main = self.o.fg()
        check(self.o.same_pid(self.main) and not self.o.owner_of(self.main,4)
              and self.o.visible(self.main) and not self.o.minimized(self.main)
              and self.o.enabled(self.main),"not_hcl_foreground")
        self.root = self.ui.ElementFromHandle(self.main)
        check(self.root.CurrentProcessId == self.o.pid and
              self.root.CurrentNativeWindowHandle == self.main,"session_changed")
        self.walker = self.ui.ControlViewWalker
        self.node = self.active_menu = self.active_item = None
        self.composite_node = self.properties_proven_node = None
        self.model_source = "not_observed"
        self.identity_gate = "not_evaluated"
        self.before = set()

    def same(self, a, b):
        return a is not None and b is not None and bool(a) and bool(b) and bool(self.ui.CompareElements(a,b))

    def parent(self, el):
        p = self.walker.GetParentElement(el)
        return p if p and p.CurrentProcessId == self.o.pid else None

    def within(self, el, ancestor):
        for _ in range(20):
            if not el:
                return False
            if self.same(el,ancestor):
                return True
            el = self.parent(el)
        return False

    def budget(self):
        check(time.monotonic() <= self.deadline,"probe_timed_out")

    def walk(self, root, *, stop=()):
        # Bounded HCL-only tree. Do not read contents of text editors or terminals.
        queue=deque([(root,0)])
        seen=0
        while queue:
            self.budget()
            el,depth=queue.popleft()
            check(depth <= 25,"provider_limits")
            if el.CurrentProcessId != self.o.pid:
                continue
            yield el
            if el.CurrentControlType in (EDIT,DOCUMENT) or (depth and el.CurrentControlType in stop):
                continue
            child=self.walker.GetFirstChildElement(el)
            while child:
                self.budget()
                seen+=1
                check(seen<=1500,"provider_limits")
                queue.append((child,depth+1))
                child=self.walker.GetNextSiblingElement(child)

    def app_project(self):
        check(self.o.same_pid(self.main) and self.o.visible(self.main) and not self.o.minimized(self.main)
              and self.root.CurrentNativeWindowHandle == self.main,"session_changed")
        self.budget()
        cap=caption_value(self.root.CurrentName)
        pieces=[project_piece(cap,self.t),vendor_directory_caption(self.root.CurrentName,self.t)]
        if cap != (self.root.CurrentName or "").strip() and re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,47}",cap):
            if cap.casefold()!=self.t.project.casefold(): pieces.append(False)
        # Inspect all active path sources even when the caption matches: never let one override a contradiction.
        checked_tabs=0
        for e in self.walk(self.root,stop=(MENU,WINDOW)):
            if e.CurrentControlType != TAB_ITEM or e.CurrentIsOffscreen:
                continue
            p=self.parent(e)
            if not p or p.CurrentControlType!=TAB or normal(p.CurrentName) not in PATH_TABS:
                continue
            pattern=e.GetCurrentPattern(SELECTION_ITEM)
            if not pattern or not pattern.QueryInterface(self.ty.IUIAutomationSelectionItemPattern).CurrentIsSelected:
                continue
            checked_tabs+=1
            name=(e.CurrentName or "").strip()
            if getattr(self.t,"native_pair_sha256",None) and any(
                    flag in text.casefold() for text in (name,e.CurrentHelpText or "")
                    for flag in ("*", "•", "(modified)", "(unsaved)", "未保存", "已修改")):
                pieces.append(False)
            pieces.extend((project_piece(name,self.t),project_piece(e.CurrentHelpText,self.t)))
            if re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_-]{0,47}",name) and name.casefold()!=self.t.project.casefold():
                pieces.append(False)
        check(checked_tabs<=1 and True in pieces and False not in pieces,"project_identity_unverified")

    def qt_instance_tree(self,p):
        return (p is not None and p.CurrentControlType==TREE and p.CurrentName in ("",None)
                and p.CurrentClassName==TOPOLOGY_TREE_QT_CLASS
                and getattr(p,"CurrentAutomationId","")==TOPOLOGY_TREE_QT_ID)

    def qt_r1_session(self):
        t=self.t
        return (t.unique_project_directory and re.fullmatch(r"[0-9a-f]{64}",t.native_pair_sha256 or "")
                and (t.project,t.name,t.model)==("MCPFlowR1","R1","MSR36-20")
                and self.o.same_pid(self.main) and self.root.CurrentNativeWindowHandle==self.main
                and self.root.CurrentClassName=="Workspace" and self.root.CurrentControlType==WINDOW
                and vendor_directory_caption(self.root.CurrentName,t) is True)

    def qt_ancestor_gate(self,parent):
        cur=parent
        for _ in range(26):
            if not cur or cur.CurrentProcessId!=self.o.pid:return "missing_workspace_ancestor"
            if cur.CurrentIsOffscreen:return "hidden_topology_ancestor"
            if not cur.CurrentIsEnabled:return "disabled_topology_ancestor"
            if self.same(cur,self.root):return "ok"
            if cur.CurrentControlType in (WINDOW,MENU,DOCUMENT):return "nested_surface_ancestor"
            cur=self.parent(cur)
        return "workspace_ancestry_limit"

    def unique_qt_child(self,tree):
        first=self.walker.GetFirstChildElement(tree)
        if not first:return "topology_has_no_rows",None
        if self.walker.GetNextSiblingElement(first):return "topology_has_multiple_rows",None
        if first.CurrentProcessId!=self.o.pid or first.CurrentControlType!=TREE_ITEM or first.CurrentName!="R1":
            return "topology_has_unexpected_child",None
        rows=[x for x in self.walk(tree,stop=(MENU,WINDOW)) if self.rowlike(x)]
        if len(rows)!=1:return "topology_has_multiple_rows" if rows else "topology_has_no_rows",None
        return "ok",first

    def qt_row_stamp(self,e):
        # HCL 5.10.3 / Qt qwindows.dll exports a fresh virtual row proxy on every
        # enumeration. Only the last RuntimeId component differs; its owning
        # real Qt tree is stable. Screen rectangles are corroboration, never clicks.
        if not e or e.CurrentProcessId!=self.o.pid or e.CurrentControlType!=TREE_ITEM or e.CurrentName!="R1":
            return None
        def framework(x):return (getattr(x,"CurrentFrameworkId","") or "").casefold()
        def rect(x):
            r=x.CurrentBoundingRectangle
            box=tuple(int(getattr(r,k)) for k in ("left","top","right","bottom"))
            return box if box[2]>box[0] and box[3]>box[1] else None
        def rid(x):
            seq=tuple(int(i) for i in x.GetRuntimeId())
            if len(seq)!=4 or seq[:3]!=(42,self.main,4) or not (-2**31<=seq[3]<0):return None
            return seq
        try:
            parent=self.parent(e)
            if (not self.qt_instance_tree(parent) or self.qt_ancestor_gate(parent)!="ok" or e.CurrentIsOffscreen or not e.CurrentIsEnabled or
                parent.CurrentIsOffscreen or not parent.CurrentIsEnabled or
                e.CurrentNativeWindowHandle!=0 or parent.CurrentNativeWindowHandle!=0 or
                any((getattr(e,a,"") or "").strip() for a in ("CurrentClassName","CurrentAutomationId","CurrentItemType","CurrentAriaRole","CurrentAriaProperties")) or
                framework(e)!="qt"):return None
            provider=(e.CurrentProviderDescription or "").casefold()
            if not re.search(r"(?<![a-z0-9_.-])qwindows[.]dll(?![a-z0-9_.-])",provider):return None
            rect0,rect1,r0,r1=rect(e),rect(parent),rid(e),rid(parent)
            if not (r0 and r1 and r0!=r1 and rect0 and rect1):return None
            if not (rect1[0]<=rect0[0]<rect0[2]<=rect1[2] and rect1[1]<=rect0[1]<rect0[3]<=rect1[3]):return None
            for meta in (e.CurrentHelpText,e.CurrentItemStatus):
                if any(x.strip() and not re.fullmatch(r"(?:(?:state|status|device state|状态|设备状态)\s*[:：]\s*)?(?:running|started|stopped|已启动|运行中|正在运行|已停止|已关闭)",x.strip(),re.I)
                       for x in (meta or "").splitlines()):return None
            return parent,(r0[:3],r1,rect0,rect1)
        except Exception:return None

    @staticmethod
    def rowlike(x):
        return (x.CurrentControlType in {TREE_ITEM,LIST_ITEM,DATA_ITEM} or
                (x.CurrentControlType==CUSTOM and node_label(x.CurrentName)[0] is not None))

    def same_device(self,a,b,*,proven_tree=None):
        # Never replace generic CompareElements for menus, dialogs, other nodes
        # or other projects. A current unique direct row anchors this join.
        if self.same(a,b):return True
        if not a or not b or not self.qt_r1_session():return False
        left,right=self.qt_row_stamp(a),self.qt_row_stamp(b)
        if not left or not right or left[1]!=right[1] or not self.same(left[0],right[0]):return False
        if proven_tree is not None:return self.same(left[0],proven_tree)
        trees=[x for x in self.walk(self.root,stop=(MENU,WINDOW)) if self.qt_instance_tree(x)]
        if len(trees)!=1 or not self.same(trees[0],left[0]):return False
        reason,direct=self.unique_qt_child(trees[0])
        if reason!="ok":return False
        current=self.qt_row_stamp(direct)
        return current is not None and current[1]==left[1] and self.same(current[0],trees[0])

    def leaf_gate(self,e):
        # Named failure codes, never raw desktop strings. No actuation or file
        # access: this distinguishes absent Qt model text from insufficient scope.
        t=self.t
        if not t.unique_project_directory or not re.fullmatch(r"[0-9a-f]{64}",t.native_pair_sha256 or ""):
            return "no_exact_native_file_pair"
        if (t.project,t.name,t.model)!=("MCPFlowR1","R1","MSR36-20"):return "not_fixed_single_r1"
        if self.root.CurrentClassName!="Workspace" or self.root.CurrentControlType!=WINDOW:return "not_hcl_workspace"
        if vendor_directory_caption(self.root.CurrentName,t) is not True:return "workspace_complete_directory_not_proven"
        if e.CurrentControlType!=TREE_ITEM or e.CurrentName!="R1":return "not_exact_r1_tree_item"
        parent=self.parent(e)
        if not self.qt_instance_tree(parent):return "not_observed_direct_qt_topology_tree"
        if parent.CurrentIsOffscreen or not parent.CurrentIsEnabled:return "topology_tree_not_active"
        if (e.CurrentItemType or "").strip() or any((getattr(e,k,"") or "").strip()
                                                   for k in ("CurrentAriaRole","CurrentAriaProperties")):
            return "unexpected_row_type_or_aria"
        for raw in (e.CurrentHelpText,e.CurrentItemStatus):
            for value in (raw or "").splitlines():
                if value.strip() and not re.fullmatch(r"(?:(?:state|status|device state|状态|设备状态)\s*[:：]\s*)?(?:running|started|stopped|已启动|运行中|正在运行|已停止|已关闭)",value.strip(),re.I):
                    return "unexpected_row_status_or_help"
        reason=self.qt_ancestor_gate(parent)
        if reason!="ok":return reason
        trees=[x for x in self.walk(self.root,stop=(MENU,WINDOW)) if self.qt_instance_tree(x)]
        if len(trees)!=1:return "topology_tree_not_unique" if trees else "topology_tree_not_in_workspace"
        if not self.same(trees[0],parent):return "topology_parent_changed"
        # The sampled HCL Qt tree has exactly one *direct* child, with no
        # foreign row represented under a different role, hidden or otherwise.
        reason,row=self.unique_qt_child(parent)
        if reason!="ok":return reason
        if not self.same_device(row,e,proven_tree=parent):return "topology_unique_row_changed"
        # Keep the unique direct child for any scoped action, not the whole-
        # window enumeration's transient virtual Qt row pointer.
        self.canonical_r1=row
        return "bound_unique_r1"

    def only_native_leaf(self,e):
        self.identity_gate=self.leaf_gate(e)
        return self.identity_gate=="bound_unique_r1"

    def named_scope(self, element):
        # An instance-labeled inner tree must not override being inside the model
        # palette. Inspect the whole ancestry back to the pinned application.
        candidate=False
        p=self.parent(element)
        for _ in range(26):
            if not p:
                return False
            if self.same(p,self.root):
                return candidate
            scope_name=normal(p.CurrentName)
            if scope_name in PALETTE_SCOPES:
                return False
            # A member of the observed R1 instance tree, *not* a class/id substring,
            # model template palette, arbitrary Qt tree, or a sibling QLabel.
            if (_==0 and getattr(self.t,"unique_project_directory",False)
                    and (self.t.project,self.t.name,self.t.model)==("MCPFlowR1","R1","MSR36-20")
                    and self.root.CurrentControlType==WINDOW and self.root.CurrentClassName=="Workspace"
                    and element.CurrentControlType==TREE_ITEM and self.qt_instance_tree(p)
                    and p.CurrentIsEnabled and not p.CurrentIsOffscreen):
                candidate=True
            if (p.CurrentControlType in {TREE,LIST,DATA_GRID,PANE,GROUP,CUSTOM} and
                    scope_name in SCOPES):
                candidate=True
            p=self.parent(p)
        return False

    def target_node(self):
        hits=[]
        for e in self.walk(self.root,stop=(MENU,)):
            if (e.CurrentControlType in DEVICE_TYPES and not e.CurrentIsOffscreen and
                    node_name_matches(e.CurrentName,self.t) and self.named_scope(e)):
                hits.append(e)
        check(len(hits)==1 and hits[0].CurrentIsEnabled,"target_missing_or_ambiguous")
        e=hits[0]
        facts=explicit_models(e.CurrentName,[e.CurrentItemType,e.CurrentHelpText,e.CurrentItemStatus],self.t)
        if facts=={self.t.model}:
            self.identity_gate="explicit_node_model"
            self.model_source="uia_device_node"
        else:
            # This evidence only grants a read of the bound R1 properties. A fresh
            # CLI request cannot borrow it; a later stage in *this* request also
            # has to have seen the new real properties form explicitly identify R1+model.
            if facts:
                self.identity_gate="explicit_node_model_conflicts"
                raise Stop("model_unverified")
            check(self.only_native_leaf(e), "model_unverified")
            e=self.canonical_r1
            if self.t.kind!="properties" and not self.same_device(e,self.properties_proven_node):
                self.identity_gate="properties_proof_required_first"
                raise Stop("model_unverified")
            self.composite_node=e
            self.model_source=("uia_properties_device_model" if self.same_device(e,self.properties_proven_node)
                               else "reviewed_native_file_model_and_unique_uia_name")
        return e

    def preflight(self):
        check(self.o.fg()==self.main,"not_hcl_foreground")
        self.app_project()
        self.before=self.o.handles()
        check(not any(self.o.visible(h) and self.o.owned(h,self.main) for h in self.before),
              "preexisting_surface")
        check(not self.menu_roots(),"preexisting_surface")
        self.node=self.target_node()
        check(self.o.fg()==self.main,"not_hcl_foreground")

    def check_pre_menu(self):
        check(self.o.fg()==self.main and self.o.enabled(self.main),"not_hcl_foreground")
        self.app_project()
        check(not self.menu_roots(),"preexisting_surface")
        fresh=self.target_node()
        check(self.same_device(fresh,self.node),"session_changed")
        self.node=fresh
        check(self.o.fg()==self.main,"not_hcl_foreground")

    def show_menu(self):
        # May return the parent's menu: do not Invoke ANY item until menu_target() proves origin.
        self.node.QueryInterface(self.ty.IUIAutomationElement3).ShowContextMenu()

    def menu_roots(self):
        roots = [self.root]
        for h in self.o.handles():
            if self.o.visible(h) and self.o.owned(h,self.main):
                roots.append(self.ui.ElementFromHandle(h))
        menus=[]
        for r in roots:
            for e in self.walk(r,stop=(MENU,)):
                if e.CurrentControlType==MENU and not e.CurrentIsOffscreen:
                    if not any(self.same(e,old) for old in menus):
                        menus.append(e)
        return menus

    def menu_target(self, menu):
        label=menu.CurrentLabeledBy
        # A named popup alone is not proof: ShowContextMenu can fall back to a parent.
        if label and not self.same_device(label,self.node):
            return False
        p=self.parent(menu);bound_parent=False
        for _ in range(20):
            if not p or self.same(p,self.root): break
            if p.CurrentControlType in DEVICE_TYPES and self.named_scope(p):
                if not self.same_device(p,self.node):return False
                bound_parent=True
            p=self.parent(p)
        return bound_parent or self.within(menu,self.node) or self.same_device(label,self.node)

    def check_menu_focus(self, menu):
        h = self.o.fg()
        if h==self.main:
            return
        f = self.ui.ElementFromHandle(h) if self.o.owned(h,self.main) else None
        check(f and self.within(menu,f),"not_hcl_foreground")

    def find_action(self):
        h=self.o.fg()
        check(h==self.main or self.o.owned(h,self.main),"not_hcl_foreground")
        self.app_project()
        check(self.same_device(self.target_node(),self.node),"session_changed")
        menus=self.menu_roots()
        if not menus:
            return None
        check(len(menus)==1 and self.menu_target(menus[0]),"unbound_context_menu")
        menu=menus[0]
        self.check_menu_focus(menu)
        entries=[e for e in self.walk(menu,stop=(MENU,MENU_ITEM)) if e.CurrentControlType==MENU_ITEM and not e.CurrentIsOffscreen]
        selectable = {normal(e.CurrentName) for e in entries if e.CurrentIsEnabled}
        if self.t.kind==CLI or self.t.model=="VPCS":
            check(bool(selectable & STOP) and not (selectable & START),"running_not_observed")
        valid=[e for e in entries if normal(e.CurrentName) in ITEM_NAMES[self.t.kind]]
        check(len(valid)==1 and valid[0].CurrentIsEnabled,"menu_action_unavailable")
        if self.active_menu is not None:
            check(self.same(menu,self.active_menu) and self.same(valid[0],self.active_item),"unbound_context_menu")
        self.active_menu,self.active_item=menu,valid[0]
        return valid[0]

    def prepare_invoke(self, item):
        check(self.same(item,self.active_item) and self.within(item,self.active_menu)
              and self.menu_target(self.active_menu) and item.CurrentIsEnabled,"unbound_context_menu")
        action=item.GetCurrentPattern(INVOKE)
        check(action,"menu_action_unavailable")
        cmd = action.QueryInterface(self.ty.IUIAutomationInvokePattern)
        # Capture a second baseline immediately before Invoke. A dialog appearing between
        # ShowContextMenu and Invoke cannot qualify, even if its caption matches exactly.
        current=self.o.handles()
        for h in current-self.before:
            if self.o.owned(h,self.main):
                check(self.o.visible(h) and self.within(self.active_menu,self.ui.ElementFromHandle(h)),
                      "preexisting_surface")
        self.before |= current
        self.check_menu_focus(self.active_menu)
        self.budget()
        return cmd.Invoke  # Targeted UIA operation, never a global mouse click.

    def result_controls(self, dialog):
        """Only live controls inside this exact dialog. Prune hidden/disabled/foreign
        subtrees and nested windows. Do not inspect editor values or terminal text."""
        queue = deque([(dialog, 0)])
        seen = 1
        while queue:
            self.budget()
            el, depth = queue.popleft()
            check(depth <= 25, "provider_limits")
            if (el.CurrentProcessId != self.o.pid or el.CurrentIsOffscreen or
                    not el.CurrentIsEnabled or (depth and el.CurrentControlType == WINDOW)):
                continue
            yield el
            if (el.CurrentControlType in {EDIT, DOCUMENT} or
                    normal(el.CurrentClassName) in TERMINAL_CLASSES):
                continue
            child = self.walker.GetFirstChildElement(el)
            while child:
                self.budget()
                seen += 1
                check(seen <= 1500, "provider_limits")
                queue.append((child, depth + 1))
                child = self.walker.GetNextSiblingElement(child)

    def property_structure(self, controls):
        # H3C User Guide figs. 60 and 69. These are positive structure checks;
        # a localized failure prompt has no path to success based on its caption.
        def key(s):
            return normal(s).rstrip(":：").strip().replace("（", "(").replace("）", ")")

        def name(c):
            return key(c.CurrentName)

        def field_names(c):
            # No ValuePattern, editor text, keyboard actions, or control values.
            # UIA Name on unlabeled edit/combo widgets can be supplied from
            # the current contents. Use only an in-dialog static label for those.
            names = {name(c)} if c.CurrentControlType == SLIDER else set()
            label = c.CurrentLabeledBy
            if label and label.CurrentControlType in {TEXT, GROUP}:
                for candidate in labels:
                    self.budget()
                    if self.same(label, candidate):
                        names.add(name(candidate))
                        break
            return names

        if len(controls) > 256:
            return False
        labels = [c for c in controls if c.CurrentControlType in {TEXT, GROUP}]
        buttons = {name(c) for c in controls if c.CurrentControlType == BUTTON}
        if self.t.model != "VPCS":
            sliders = [c for c in controls if c.CurrentControlType == SLIDER]
            if len(sliders) != 1 or not (buttons & OK_NAMES):
                return False
            if field_names(sliders[0]) & MEMORY_NAMES:
                return True
            # Some Qt exports leave the slider unnamed. Disambiguate with *both*
            # the visible Memory caption and the device-info affordance on this form.
            return (any(name(c) in MEMORY_NAMES for c in labels) and
                    any(c.CurrentControlType in {BUTTON, LINK} and name(c) in DEVICE_INFO_NAMES
                        for c in controls))
        if not (buttons & APPLY_NAMES):
            return False
        fields = [c for c in controls if c.CurrentControlType in {EDIT, COMBO}]
        if len(fields) > 32:
            return False
        keys = [field_names(c) for c in fields]
        if any(i != j and a & IP_ADDR_NAMES and b & IP_ROUTE_NAMES
               for i, a in enumerate(keys) for j, b in enumerate(keys)):
            return True
        # DHCP may disable the address editors. Independently usable IPv4 and
        # IPv6 configuration groups are an alternate positive shape; two text
        # headings or a lone radio/OK prompt are not.
        groups = {4: [], 6: []}
        options = [c for c in controls if c.CurrentControlType in {RADIO, CHECKBOX, EDIT, COMBO}]
        for g in labels:
            self.budget()
            if g.CurrentControlType != GROUP:
                continue
            label = name(g)
            family = 4 if label in V4_GROUPS else 6 if label in V6_GROUPS else 0
            if family and any(self.within(child, g) for child in options):
                groups[family].append(g)
        return (len(groups[4]) == len(groups[6]) == 1 and
                not self.within(groups[4][0], groups[6][0]) and
                not self.within(groups[6][0], groups[4][0]))

    def result_window(self):
        h=self.o.fg()
        if h==self.main:
            return None
        # Never inspect unrelated apps/terminals. No stale/pre-existing/hidden window is evidence.
        check(h not in self.before and self.o.visible(h) and self.o.owned(h,self.main),
              "result_window_not_verified")
        self.app_project()
        e=self.ui.ElementFromHandle(h)
        check(e.CurrentProcessId==self.o.pid and e.CurrentNativeWindowHandle==h,
              "result_window_not_verified")
        if (not self.o.enabled(h) or self.o.minimized(h) or e.CurrentIsOffscreen or
                not e.CurrentIsEnabled):
            return None
        title=e.CurrentName or ""
        exact=target_caption(title,self.t,KINDS[self.t.kind])
        if self.t.kind==CLI:
            if not (exact or title.strip()==self.t.name):
                return None
            # All caption variants require a live terminal surface. Stop walking
            # as soon as one is identified; never inspect its children or buffer.
            if not any(child.CurrentControlType in TERMINAL_ROLES and
                       normal(child.CurrentClassName) in TERMINAL_CLASSES
                       for child in self.result_controls(e)):
                return None
        else:
            if not exact and normal(title) not in KINDS["properties"]:
                return None
            controls=list(self.result_controls(e))
            ids=set()
            for child in controls:
                if child.CurrentControlType not in {TEXT,GROUP}:
                    continue
                device, model=node_label(child.CurrentName)
                if model and looks_model(model,self.t):
                    ids.add((device,model))
            composite=self.composite_node is not None  # never downgrade an initially file-bound node during its dialog
            if (ids and ids != {(self.t.name,self.t.model)}) or ((not exact or composite) and not ids):
                return None
            if not self.property_structure(controls):
                return None
        check(self.o.fg()==h and self.o.owned(h,self.main),"result_window_not_verified")
        if self.t.kind=="properties" and composite:
            self.properties_proven_node=self.node
            self.model_source="uia_properties_device_model"
        return h


def uia_provider(win):
    try:
        import comtypes.client as com
    except ImportError:
        raise Stop("optional_dependency_missing") from None
    buf=ctypes.create_unicode_buffer(32768)
    length=win.api(win.k,"GetSystemDirectoryW",w.UINT,w.LPWSTR,w.UINT)(buf,len(buf))
    check(0<length<len(buf),"provider_failed")
    com.gen_dir=None
    uia=com.GetModule(ntpath.join(buf.value,"UIAutomationCore.dll"))
    ui=com.CreateObject(uia.CUIAutomation8,interface=uia.IUIAutomation2)
    ui.ConnectionTimeout=1800
    ui.TransactionTimeout=2200
    return ui,uia


def is_workspace(e,h,pid):
    return bool(e and e.CurrentProcessId==pid and e.CurrentNativeWindowHandle==h
                and e.CurrentControlType==WINDOW and not e.CurrentIsOffscreen
                and e.CurrentIsEnabled and normal(e.CurrentClassName)=="workspace")


def workspace_pids(win,pids):
    # No desktop-wide UI dump, window captions or unrelated project data.
    try:
        windows=win.visible_windows(pids)
        if not windows:return set()
        ui,_=uia_provider(win)
        return {pid for h,pid in windows.items() if is_workspace(ui.ElementFromHandle(h),h,pid)}
    except Exception:
        return set()


@contextmanager
def native_session(local, target):
    check(sys.platform=="win32","unsupported_platform")
    win = local.backend or Windows()
    check(win.interactive_unprivileged(),"noninteractive_or_elevated_host")
    with ExitStack() as stack:
        exe=stack.enter_context(local.bound_exe(win))
        known,other,children=local.inventory(win,exe)
        check(not other,"hcl_not_visible_or_ambiguous")
        if local.profile=="noadmin":
            check(len(children)==1,"noadmin_gui_lineage_unverified")
            pid,birth=next(iter(children.items()))
            image=stack.enter_context(win.trusted_gui(local.install,local.gui_pin))
        else:
            check(len(known)==1,"hcl_not_visible_or_ambiguous")
            pid=next(iter(known));birth=None;image=exe
        v=OSView(win,pid)
        stack.callback(v.close)
        check(win.selected_process(v.proc,v.pid,image),"hcl_not_visible_or_ambiguous")
        if birth is not None:
            # Compare the birth time on the very same HANDLE retained until this request ends.
            check(win.live_image(v.proc,pid,image,birth),"noadmin_gui_lineage_unverified")
        check(v.same_pid(v.fg()),"not_hcl_foreground")
        ui,uia=uia_provider(win)
        session=SemanticSession(target,v,ui,uia)
        if birth is not None:
            check(is_workspace(session.root,session.main,pid) and win.live_image(v.proc,pid,image,birth),"noadmin_gui_lineage_unverified")
        yield session
