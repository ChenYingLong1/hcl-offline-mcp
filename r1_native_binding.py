"""Strict one-router native save review. No UI, process launch, permission change or file writes."""
from __future__ import annotations

import argparse
from dataclasses import replace
import json
import os
from pathlib import Path
import re

from bounded import folder, fixed_directory, require
from catalog import DEFAULT_CATALOG
from handoff import read_draft
from topology import LIMIT,decode,digest,dump,loads,parse

PROJECT="MCPFlowR1"
DEVICE="R1"
MODEL="MSR36-20"
ARCHIVE="4e9d9dd8ad6b17989a7640f4fa3096fac0fa4cf578e6d0338e8aa2507b79ae59"
MAC=re.compile(r"(?:[0-9a-fA-F]{2}-){5}[0-9a-fA-F]{2}")
PIN=re.compile(r"[0-9a-f]{64}")
def pin(s): return isinstance(s,str) and bool(PIN.fullmatch(s))

def core(net):
    """Only the native metadata actually observed in 5.10.3 may differ.
    Nonvolatile fields/values/order are preserved. The full native bytes, including
    volatile values and whitespace, are independently pinned for each side effect.
    """
    rows=[]; zoom={}
    for line in net.decode("utf8").splitlines():
        line=line.strip()
        if not line:continue
        key,eq,value=line.partition("="); key,value=key.strip(),value.strip()
        if eq and key=="workingdir" and value=="None":continue
        if eq and key=="bridge_mac" and MAC.fullmatch(value):continue
        if eq and key in ("m11","m22"):
            require(value in ("1","1.0","1.7") and key not in zoom,"未核验的原生缩放或重复字段。")
            zoom[key]=float(value);continue
        rows.append(line)
    require("m11" in zoom and ((zoom["m11"]==1.0 and "m22" not in zoom) or zoom.get("m22")==zoom["m11"]),"原模板默认单轴 1.0，非默认原生缩放要求两个轴均存在且相等。")
    return rows

# The case below is a single machine-observed HCL 5.10.3 save schema. Never
# read/execute arbitrary configPath, follow arbitrary workingdir, or admit arbitrary keys.
SAVED_JSON={"projectInfo":{"name":PROJECT,"path":PROJECT,"visibility":"2","introduction":"","label":[]},
            "deviceInfoList":[{"resourceName":DEVICE,"resourceCategory":"路由器","resourceModel":MODEL,
                               "resourceVersion":"CMW7.1.064-R0821P11","configPath":r"DeviceConfig\R1.cfg"}]}

def normalized_native_net(net,project_dir):
    """Construct an in-memory parser view only. Raw native bytes remain pinned."""
    from windows_bridge import safe_local_win_path
    workdir=None
    lines=[]
    for row in decode(net).splitlines():
        field,eq,value=row.strip().partition("=")
        if eq and field.strip()=="workingdir":
            require(workdir is None,"不接受重复 workingdir。")
            value=value.strip()
            if value=="None":workdir="none"
            else:
                wanted=str(project_dir)
                require(safe_local_win_path(wanted) and safe_local_win_path(value)
                        and value.casefold()==wanted.casefold(),"workingdir 必须逐段等于当前已核准的 Windows 工程绝对目录。")
                workdir="here"
            row="    workingdir = None"
        lines.append(row)
    return ("\n".join(lines)+"\n").encode("utf8"),workdir

def check_native_shape(net,meta,oldnet,oldmeta,project_dir,catalog=DEFAULT_CATALOG):
    parsed,workdir=normalized_native_net(net,project_dir)
    if meta==oldmeta:phase="opened_draft_json"
    else:
        require(loads(meta)==SAVED_JSON and workdir=="here",
                "project.json 不是此单 R1 的已知正式保存：配置路径、名称、型号、系统版本、项目字段必须逐一匹配。")
        phase="hcl_5_10_3_explicit_save"
    # Only after the exact original or complete approved shape is proven, use
    # the original same-identity JSON in the existing restricted graph reader.
    graph=parse(parsed,oldmeta,catalog)
    require(graph.project==PROJECT and list(graph.nodes)==[DEVICE] and graph.nodes[DEVICE]["model"]==MODEL
            and graph.nodes[DEVICE].get("device_id")==1 and graph.nodes[DEVICE].get("slot0")=="MSR36 384"
            and graph.edges==[] and core(parsed)==core(oldnet),
            "原生工程的名称、设备、型号、编号、板卡、位置、零链路或非预期字段与固定单 R1 基线不符。")
    return phase

def config_reference(stage,phase):
    prefix="" if phase=="hcl_5_10_3_explicit_save" else "unreferenced_"
    # Even an undeclared default R1.cfg could be picked up by the simulator.
    # Only the observed relative path may ever be declared. A boot config
    # containing commands has not been reviewed in this exercise; refuse it.
    ds=[n for n in stage.names() if n.casefold()=="deviceconfig"]
    if not ds:return prefix+"file_absent"
    require(ds==["DeviceConfig"],"配置子目录名字不符。")
    with fixed_directory(stage.path/"DeviceConfig") as d:
        fs=[n for n in d.names() if n.casefold()=="r1.cfg"]
        if not fs:return prefix+"file_absent"
        require(fs==["R1.cfg"],"配置文件名不符。")
        # No reason to load somebody's configuration just to prove it is empty.
        from bounded import plain
        here=d.loc("R1.cfg")
        st=os.stat(here,dir_fd=d.fd,follow_symlinks=False);plain(st)
        require(st.st_size==0, "被引用的启动配置非空，当前最小闭环未核准其内容。")
        flags=os.O_RDONLY|getattr(os,"O_NOFOLLOW",0)|getattr(os,"O_NONBLOCK",0)
        fd=os.open(here,flags,dir_fd=d.fd)
        try:
            held=os.fstat(fd);plain(held)
            require(os.path.samestat(st,held) and held.st_size==0,"核对空配置时发生变化。")
        finally:os.close(fd)
        return prefix+"empty_file"

def only_net(stage,filename):
    names=stage.names()
    return len(names)<=256 and [n for n in names if n.casefold().endswith(".net") or ".net." in n.casefold()]==[filename]

def snapshot(root,catalog=DEFAULT_CATALOG):
    name=PROJECT+".net"
    with folder(root,"staged") as dest:
        orig,manifest=read_draft(dest,PROJECT,ARCHIVE,catalog)
    with folder(root,"staged",PROJECT) as stage:
        require(only_net(stage,name),"此工程目录必须只含指定的一个 .net。")
        net=stage.read(name,LIMIT)[0];meta=stage.read("project.json",LIMIT)[0]
        require(stage.read("manifest.json",LIMIT)[0]==orig["manifest.json"],"原归档清单已变动。")
        require(net!=orig[name] or meta!=orig["project.json"],"文件未变化时直接使用原版绑定，无需新指纹。")
        phase=check_native_shape(net,meta,orig[name],orig["project.json"],stage.path,catalog)
        cfg=config_reference(stage,phase)
        require(only_net(stage,name) and cfg==config_reference(stage,phase)
                and net==stage.read(name,LIMIT)[0] and meta==stage.read("project.json",LIMIT)[0]
                and orig["manifest.json"]==stage.read("manifest.json",LIMIT)[0],"复核过程中原生文件变动。")
        exact=str(stage.path/name)
    payload={"v":"hcl-native-single-r1-v2","native_shape":phase,"referenced_config":cfg,"project":PROJECT,"device":DEVICE,"model":MODEL,
             "original_archive_sha256":ARCHIVE,"original_draft_sha256":manifest["draft_sha256"],
             "absolute_net_path":os.path.normcase(exact),"net_sha256":digest(net),
             "project_json_sha256":digest(meta),"manifest_sha256":digest(orig["manifest.json"])}
    return exact,payload,digest(dump(payload))

def review_current(root,net_sha256,json_sha256,catalog=DEFAULT_CATALOG):
    require(pin(net_sha256) and pin(json_sha256),"需要操作者独立核对当前 .net 和 project.json 的完整 SHA-256。")
    _,fields,native_pin=snapshot(root,catalog)
    require(fields["net_sha256"]==net_sha256 and fields["project_json_sha256"]==json_sha256,
            "当前磁盘字节与显式核验值不符。")
    return {**fields,"native_pair_sha256":native_pin,
            "approval_granted":False,"writes":False,
            "note":"仅当前文件代供本人核准，不启动、不授权、不预测下次打开的字节；实际 UI 操作重新校验完整指纹。"}

def review_pair(root,net_sha256,reopened_net_sha256,json_sha256,catalog=DEFAULT_CATALOG):
    # Compatible old option: if the operator supplies two measurements we do not
    # silently discard a mismatch. New approvals only require the current pair.
    require(reopened_net_sha256==net_sha256,"旧的两次测量参数若同时提供必须一致；要核准当次原生快照，请只传当前两份文件的 SHA。")
    return review_current(root,net_sha256,json_sha256,catalog)

def validate_runtime_files(root,local,project,archive_sha256,device,kind,catalog=DEFAULT_CATALOG,
                           *,native_pair_sha256=None):
    # Local import lets the normal file verifier remain untouched.
    from device_window import Target,validate_files,PROPERTIES,CLI
    host=getattr(local,"native_r1_pair_sha256",None)
    if getattr(local,"r1_local_approval_enabled",False) or getattr(local,"r1_session_root",None) is not None:
        require(host is None and pin(native_pair_sha256)
                and (project,archive_sha256,device)==(PROJECT,ARCHIVE,DEVICE)
                and kind in (PROPERTIES,CLI),
                "本次本机单R1核准不与静态指纹混用，设备调用必须明确提供同一当代指纹。")
        # Only the trusted host startup can enable this channel; scoped inside
        # the same in-flight request. There is no caller-facing approve tool.
        try:from r1_local_consent import current_pair
        except ModuleNotFoundError:
            from bounded import Refused
            raise Refused("本机当前代核准组件未安装；拒绝使用旧指纹。") from None
        host=current_pair(local,root)
    if host is None and native_pair_sha256 is None:
        target=validate_files(root,project,archive_sha256,device,kind,catalog)
        if (project,archive_sha256,device)==(PROJECT,ARCHIVE,DEVICE):
            with folder(root,"staged",PROJECT) as stage:
                unique=only_net(stage,PROJECT+".net")
                config_reference(stage,"original_draft")
            require(unique,"单 R1 的工程目录出现重复/近似 .net，不能仅据目录确认。")
            return replace(target,unique_project_directory=True)
        return target
    require(pin(host) and pin(native_pair_sha256) and native_pair_sha256==host,
            "原生绑定须本人明确在服务端固定且本次设备调用提交同一新指纹；不采用旧收据或自动接受修改。")
    require((project,archive_sha256,device)==(PROJECT,ARCHIVE,DEVICE) and kind in (PROPERTIES,CLI),
            "原生批准只覆盖固定单 R1 隔离项目，不适用于其他设备或工程。")
    require(local.profile=="noadmin" and local.gui_pin is not None and local.enable_device_windows,
            "此模式仅适用于已完整选入的普通权限 NoAdmin 和设备窗口核验。")
    exact,_,observed=snapshot(root,catalog)
    require(observed==host,"原生文件指纹、清单或路径已改变。不会沿用批准。")
    return Target(PROJECT,DEVICE,MODEL,exact,kind,unique_project_directory=True,native_pair_sha256=host)

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--workspace",type=Path,required=True)
    for flag in ("--net-sha256","--json-sha256"):p.add_argument(flag,required=True)
    p.add_argument("--reopened-net-sha256",help="旧兼容项；核准当前字节版本不需要重启或此参数。")
    a=p.parse_args()
    result=(review_current(a.workspace,a.net_sha256,a.json_sha256) if a.reopened_net_sha256 is None else
            review_pair(a.workspace,a.net_sha256,a.reopened_net_sha256,a.json_sha256))
    print(json.dumps(result,ensure_ascii=False,indent=2))
