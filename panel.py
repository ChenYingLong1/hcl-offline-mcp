"""User-operated local HCL panel; neither a network service nor the HCL canvas."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

from bounded import Refused, local_root
from catalog import DEFAULT_CATALOG, add_catalog_argument, catalog_from_startup
from hcl_stdio import dispatch
from local_hcl import add_launch_arguments, configured

OPERATIONS = (
    ("inspect", "检查拓扑"),
    ("stage", "生成草稿"),
    ("open", "准备手动打开"),
    ("status", "查看 HCL 状态"),
    ("launch", "尝试启动 HCL"),
    ("report", "核对实验报告"),
)
TOOL_NAMES = dict(inspect="hcl_inspect", stage="hcl_stage", open="hcl_open_project",
                  status="hcl_status", launch="hcl_launch", report="hcl_report_checklist")


class Panel:
    def __init__(self, workspace, local, catalog=DEFAULT_CATALOG):
        self.workspace, self.local, self.catalog = workspace, local, catalog
        self.generated = {}

    def execute(self, action, template="demo", project="", report="lab12"):
        name = TOOL_NAMES[action]
        parameters = {}
        if action in {"inspect", "stage", "report"}:
            parameters["template"] = template
        if action == "stage":
            inspect = dispatch(self.workspace, self.local, "hcl_inspect", {"template": template}, self.catalog)
            parameters.update(project=project, source_sha256=inspect["source_sha256"])
        if action == "open":
            if project not in self.generated:
                raise Refused("先在此面板生成这个名字的草稿，再准备手工打开。"
                              "已有草稿可由 MCP 工具按 ZIP 指纹准备交接。")
            parameters.update(project=project, archive_sha256=self.generated[project])
        if action == "report":
            parameters["report"] = report
        response = dispatch(self.workspace, self.local, name, parameters, self.catalog)
        if action == "stage":
            self.generated[project] = response["archive_sha256"]
        return response


def summarize(value):
    status = value.get("status")
    if status == "manual_open_required":
        return "准备好了 .net 草稿；还没打开 HCL 项目。"
    if "hint" in value:
        return value["hint"]
    if "template_placeholders" in value:
        return f"{value['placeholder_count']} 处原始贴图，{value['manual_observation_required']} 项需人工核对。"
    if "device_count" in value:
        return f"{value['device_count']} 台设备、{value['link_count']} 条双向链路。仅为离线核对。"
    return "操作完成。"


def terminal(panel):
    print("HCL MCP 本机操作面板｜不控制 HCL 窗口，不填写实测结果")
    tpl, project, report = "lab12", "Lab12-Draft", "lab12"
    while True:
        print("\n" + "　".join(f"{i}. {label}" for i, (_, label) in enumerate(OPERATIONS, 1)) + "　0. 退出")
        choice = input("> ").strip()
        if choice == "0":
            return
        if choice not in set(map(str, range(1, len(OPERATIONS) + 1))):
            print("请选择菜单编号。")
            continue
        action = OPERATIONS[int(choice) - 1][0]
        if action in {"inspect", "stage", "report"}:
            tpl = input(f"模板 [{tpl}]：").strip() or tpl
        if action in {"stage", "open"}:
            project = input(f"草稿名 [{project}]：").strip() or project
        if action == "report":
            report = input(f"报告 lab12 或 lab13 [{report}]：").strip() or report
        try:
            result = panel.execute(action, tpl, project, report)
            print(summarize(result))
            print(json.dumps(result, indent=2, ensure_ascii=False))
        except (Refused, OSError) as error:
            print("操作未成功：", str(error))


def graphical(panel):
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("HCL MCP · 本机实验助手")
    root.minsize(718, 515)
    root.geometry("800x610")
    wrapper = ttk.Frame(root, padding=18)
    wrapper.pack(fill="both", expand=True)
    ttk.Label(wrapper, text="HCL MCP 本机实验助手", font=("Microsoft YaHei UI", 16, "bold")).pack(anchor="w")
    ttk.Label(wrapper, text="准备拓扑和证据清单；不控制 HCL 窗口，也不把草稿当实测。").pack(anchor="w", pady=(4, 12))
    fields = ttk.Frame(wrapper)
    fields.pack(fill="x")
    tpl = tk.StringVar(value="lab12")
    project = tk.StringVar(value="Lab12-Draft")
    report = tk.StringVar(value="lab12")
    for index, (label, variable, selection) in enumerate((
        ("模板", tpl, ("demo", "lab12", "lab13")),
        ("草稿名", project, None),
        ("报告", report, ("lab12", "lab13")),
    )):
        ttk.Label(fields, text=label).grid(row=0, column=2 * index, padx=(0, 5), sticky="w")
        widget = (ttk.Combobox(fields, textvariable=variable, values=selection, width=13,
                               state="readonly" if label == "报告" else "normal")
                  if selection else ttk.Entry(fields, textvariable=variable, width=18))
        widget.grid(row=0, column=2 * index + 1, padx=(0, 12), sticky="ew")
        fields.columnconfigure(2 * index + 1, weight=1)

    controls = ttk.Frame(wrapper)
    controls.pack(fill="x", pady=(12, 9))
    state = tk.StringVar(value="从「检查拓扑」开始。")
    ttk.Label(wrapper, textvariable=state, wraplength=680).pack(fill="x", pady=(0, 8))
    output = tk.Text(wrapper, height=17, wrap="word", padx=10, pady=8, font=("Consolas", 11))
    scroll = ttk.Scrollbar(wrapper, orient="vertical", command=output.yview)
    output.configure(yscrollcommand=scroll.set, state="disabled")
    scroll.pack(side="right", fill="y")
    output.pack(side="left", fill="both", expand=True)

    pool = ThreadPoolExecutor(max_workers=1)
    buttons = []

    def show(text):
        output.configure(state="normal")
        output.delete("1.0", "end")
        output.insert("1.0", text)
        output.configure(state="disabled")

    def invoke(action):
        for button in buttons:
            button.configure(state="disabled")
        state.set("处理中…")
        future = pool.submit(panel.execute, action, tpl.get(), project.get(), report.get())

        def collect():
            if not future.done():
                root.after(80, collect)
                return
            try:
                response = future.result()
                state.set(summarize(response))
                path = response.get("project_file")
                lead = f"在 HCL 的「工程 → 打开 → 浏览」中选择：\n{path}\n\n" if path else ""
                show(lead + json.dumps(response, ensure_ascii=False, indent=2))
            except (Refused, OSError) as error:
                state.set("操作未成功")
                show(str(error))
            finally:
                for button in buttons:
                    button.configure(state="normal")

        root.after(80, collect)

    for index, (action, label) in enumerate(OPERATIONS):
        button = ttk.Button(controls, text=label, command=lambda a=action: invoke(a))
        button.grid(row=index // 3, column=index % 3, padx=3, pady=3, sticky="ew")
        controls.columnconfigure(index % 3, weight=1)
        buttons.append(button)

    def close():
        pool.shutdown(wait=False, cancel_futures=True)
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", close)
    root.mainloop()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="本机 HCL MCP 操作面板。无网络服务，不需要 Computer Use。")
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--menu", action="store_true", help="不用图形界面，显示交互式命令行菜单。")
    add_launch_arguments(parser)
    add_catalog_argument(parser)
    options = parser.parse_args()
    try:
        workspace = local_root(options.workspace)
        model = Panel(workspace, configured(options), catalog_from_startup(workspace, options.catalog_sha256))
        if options.menu:
            terminal(model)
        else:
            try:
                import tkinter
                graphical(model)
            except ImportError:
                parser.error("此 Python 未安装 Tkinter。可加 --menu 使用同样的操作。")
            except tkinter.TclError:
                parser.error("当前没有可用的本机图形桌面。可加 --menu。")
    except Refused as error:
        parser.error(str(error))
    except (EOFError, KeyboardInterrupt):
        pass
