# HCL Offline MCP

一个为 H3C Cloud Lab（HCL）实验准备拓扑草稿的本地 MCP 服务。给它一份脱敏的拓扑模板，它能检查设备和连线，按需要改名或重排，再写出一份新的 ZIP。整个过程不需要打开 HCL，原模板不会被覆盖。

如果你要的是**在 HCL 窗口中启动设备、下发配置，或者自动截图、抓包**，`main` 不能完成这些操作。离线检查通过，只说明草稿结构符合这个工具支持的格式，不说明真实设备能启动、互通或建立隧道。

## 五分钟跑通合成样例

准备 Python 3.11 或更高版本、Git 和一个普通本地目录。以下是 Windows PowerShell 命令；已经检出仓库的用户从创建虚拟环境开始。首次安装依赖通常需要联网，装好后示例可离线运行。

```powershell
git clone https://github.com/ChenYingLong1/hcl-offline-mcp.git
cd hcl-offline-mcp
python -m venv .venv
$py = (Get-Item .\.venv\Scripts\python.exe).FullName
& $py -m pip install -r .\requirements.txt
& $py -X utf8 -B .\exercise.py
```

自测会在临时目录里启动服务，通过 MCP 的标准输入输出（stdio）完成握手、列工具、校验端口和生成草稿。看到 `PASS: SDK 握手、调用、端口矩阵、拒绝覆盖、模板不变。` 即成功；此步不留下 ZIP。

**想看到自己的第一份草稿？** 在同一窗口继续：

```powershell
$ws = (Get-Item .\example).FullName
& $py -X utf8 -B .\exercise.py --workspace "$ws" --template demo
& $py -X utf8 -B .\exercise.py --workspace "$ws" --template demo --project Demo-01
```

第一条示例调用应列出 4 台设备、3 条双向链路，无孤立设备；第二条在 `example/staged/Demo-01.zip` 生成草稿，内含 `Demo-01.net`、`project.json` 和 `manifest.json`。重复生成时用新项目名，不要删除旧结果来绕过防覆盖检查。

## 接入本地 MCP 客户端

客户端启动 **[hcl_stdio.py](hcl_stdio.py)**；[exercise.py](exercise.py) 是用来验证服务的客户端，不是服务入口。本服务仅支持 stdio，不提供 HTTP 地址，也不开放监听端口。客户端配置界面的名称可能不同，下列是要填写的值：

| 字段 | 值（将路径替换为你的实际绝对路径） |
| --- | --- |
| 启动程序 `command` | `C:\work\hcl-offline-mcp\.venv\Scripts\python.exe` |
| 参数 `args` | 依次填写六项：`-X`、`utf8`、`-B`、`C:\work\hcl-offline-mcp\hcl_stdio.py`、`--workspace`、`C:\work\hcl-offline-mcp\example` |
| 连接检查 | 列出工具时应有下表 4 项；调用 `hcl_inspect` 并传入 `{"template":"demo"}`，应得到和自测相同的设备与连线数量。 |

## 主分支实际提供的四个工具

| 工具 | 用在什么时候 | 结果与边界 |
| --- | --- | --- |
| `hcl_inspect` | 生成前，先检查 `template` | 返回设备、场景端口的双向连线、孤立节点和 `source_sha256`。不查询运行中的设备。 |
| `hcl_stage` | 审过模板后生成新草稿 | 传 `template`、刚取得的 `source_sha256` 和新的 `project`；可指定 `rename` 及 `layout`（`preserve`、`horizontal`、`vertical`）。保留连线关系，不能新增或删除连线。 |
| `hcl_evidence_headers` | 已有真实截图或抓包时 | 按 `evidence/<template>/index.json` 检查文件名、大小和 PNG、PCAP、PCAPNG 首部。它不截图、不解码像素、不读取报文内容。 |
| `hcl_report_checklist` | 对照实验 12 或 13 的贴图位置 | 传 `template` 和 `report`（`lab12` 或 `lab13`）。区分拓扑草稿、文件头记录和待实测项；不代填成功结果。没有证据清单也可先生成待办。 |

## 换成自己的模板或实测资料

工作区在服务启动时固定。请使用独立、脱敏的实验目录，而不是 HCL 当前正在使用的工程。可仿照 [example](example/) 准备：

```text
工作区/
  templates/demo/     # 一个 UTF-8 的 .net 和一个 project.json，每个最多 512 KiB
  staged/             # 新草稿 ZIP 写到这里，需要可写
  evidence/demo/      # 可选：手工采集的原文件，以及 index.json
```

- **格式范围：** 只支持 HCL 5.10.3 拓扑的一个子集：MSR36-20、F1090、VPCS。支持的场景接口分别为 `GE_0/0–2`、`GE_0/0–3、13–15` 和 `GE_0/1`。场景端口名不是已经核实的设备 CLI 接口名；尤其不要把 F1090 的端口号直接照抄到设备配置里。
- **模板选择：** [demo](example/templates/demo/) 是四节点入门链；[lab12](example/templates/lab12/) 是两台防火墙经一台路由器互联，两端各接终端；[lab13](example/templates/lab13/) 是两台路由器互联、各接一个终端。这些都是合成样例，不含镜像、设备配置或实验结果。
- **资料核对：** 例如 `index.json` 可以写作 `{"source_sha256":"<此次 hcl_inspect 返回的指纹>","files":[{"slot":"topology","name":"topology.png"}]}`。将真实图片放在同目录，再运行下面的命令。清单绑定的是被检查的模板；换过模板需要重新取指纹。抓包只有首部、没有报文，或截图只有一个正确的 PNG 首部，都不能证明实验通过。

```powershell
& $py -X utf8 -B .\exercise.py --workspace "$ws" --template lab12 --report lab12
# 已在 evidence/lab12 放入匹配的 index.json 和文件后，再运行：
& $py -X utf8 -B .\exercise.py --workspace "$ws" --template lab12 --headers
```

实验 12 的 4 处贴图拆为 6 个核对项，实验 13 的 6 处拆为 9 个。工具区分“一张图里有两个结果”与“需要两张图”；图里显示的内容、隧道状态和连通性，仍要在隔离实验环境里亲自观察。

## 验证与常见问题

只想运行标准库单元测试，不需要安装 MCP SDK：在仓库根目录执行 `python -X utf8 -B -m unittest -v`。要验证真实 stdio 调用，则运行前面的 `exercise.py`。这些测试不启动 HCL，也不能替代真机导入和设备测试。

| 现象 | 怎么处理 |
| --- | --- |
| 找不到 `mcp`，或客户端看不到工具 | 确保启动程序是安装了 [requirements.txt](requirements.txt) 的同一个 Python。手动运行服务时等待输入是正常的，可用 `exercise.py` 检查握手。 |
| 模板指纹不匹配，或项目名已存在 | 重新检查模板内容，取得新的 `source_sha256`；给新草稿一个没用过的项目名。两项检查的目的不同。 |
| 工作区、路径或文件被拒绝 | Windows 请选本机固定磁盘的普通绝对路径，避免共享盘、符号链接及联接点；检查目录结构、文件大小、设备型号和端口，不要关闭防护。 |
| 生成成功，为什么没有 HCL 画面或实测截图？ | `hcl_stage` 只产出 ZIP。自行在 HCL 里核对工程、端口和实验结果，把实测资料放在仓库外，不把草稿或首部检查当成实验结论。 |

## 实验分支与隐私

本文描述的是 `main`（服务自报 v0.1.1）。[windows-mcp-coordination 实验分支的说明](https://github.com/ChenYingLong1/hcl-offline-mcp/blob/windows-mcp-coordination/README.md) 另含显式连线、配置文本预览与导出、Windows 交接诊断。它没有合并进主分支；生成配置文本不等于已执行配置，启动应用也不等于已启动设备。不要把模拟点击回归当成设备启停、CLI 或抓包的实机验证。

服务本身不联网，但你的 MCP 客户端可能会把工具结果（例如设备名、连线和指纹）交给模型。请只使用有权处理的脱敏资料，不提交真实配置、口令、截图、抓包或设备镜像。本项目独立于 H3C，不附带 HCL 软件或镜像；当前仓库没有单独的开源许可证。

依赖：[MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) · 拓扑格式参考：[HCL 5.10.3 示例](https://github.com/yzd098776/dsh-HCL-mcp/blob/c9a1185c987279260035fb8165319dd66fe9b042/tests/test_project.py)
