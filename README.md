# HCL Offline MCP｜H3C Cloud Lab 离线拓扑助手

在启动 H3C Cloud Lab（HCL）之前，检查设备、接口和连线，再从模板生成一份不会覆盖原文件的拓扑草稿。工具以本地 MCP 标准输入输出（stdio）运行，不监听网络端口，也不需要启动 HCL 来完成检查。

## 现在能做什么

| 工具 | 用途 |
| --- | --- |
| `hcl_inspect` | 检查设备、接口占用和双向连线，返回源模板指纹。 |
| `hcl_stage` | 根据模板生成草稿 ZIP，支持改设备名和重排布局，不改变连线。 |
| `hcl_evidence_headers` | 检查手工提供的 PNG、PCAP、PCAPNG 文件头及大小，不解码图片或读取报文。 |
| `hcl_report_checklist` | 列出实验 12、13 需要人工核对的取证项，不代填实测结果。 |

默认分支 `main`（v0.1.1）支持 HCL 5.10.3 的部分拓扑格式。**草稿不等于已验证可在 HCL 打开的工程；场景端口也不等于设备 CLI 接口。** 默认分支不操作窗口，不启动设备，不执行配置命令，不截图或抓包。

[实验分支 `windows-mcp-coordination`](../../tree/windows-mcp-coordination) 另有显式连线、设备配置文本草稿和 Windows 交接诊断，未合并到 `main`。启动 HCL 应用与启动设备是两回事；设备启停、配置执行和截图抓包尚未在实机验收。

## 快速开始

在 Windows PowerShell 中进入仓库根目录。推荐 Python 3.11 或更新版本。首次安装依赖通常需要联网；随后检查合成拓扑可以离线进行。

```powershell
python -m venv .venv
$py = '.\.venv\Scripts\python.exe'
& $py -m pip install -r .\requirements.txt
& $py -X utf8 -B .\exercise.py
$ws = (Get-Item .\example).FullName
& $py -X utf8 -B .\exercise.py --workspace "$ws" --template demo --project Demo-01
```

`PASS` 只代表本地 MCP 自测通过。草稿输出为 `example/staged/Demo-01.zip`，重复生成请换项目名。接入支持 stdio 的客户端时，将启动入口设为 `hcl_stdio.py`，不是 `exercise.py`。下文提供具体参数与格式说明。

请只在有权使用的隔离模拟环境中操作，不将真实工程、账户、配置、截图或抓包放进此仓库。本项目独立于 H3C，不附带 H3C 软件或设备镜像；目前未声明开源许可证。

## 先看两个实验

| 模板 | 草稿中的物理连接 | 需在 HCL 内另行确认 |
| --- | --- | --- |
| lab12 | HostA — DeviceA — R3 — DeviceB — HostB | 两台 F1090、一台 MSR36-20、两台 VPCS。场景 GE_0/1、GE_0/2 暂按报告两侧 G1/0/1、G1/0/2 排列，未验证实际映射。 |
| lab13 | PC3 — LAC — LNS — PC4 | 两台设备 G0/0 互联、G0/1 各接本侧终端。LAC、LNS 的型号用 MSR36-20 举例，不是报告指定型号。 |
| demo | PC1 — R1 — R2 — PC2 | 完全合成的回归样例，端口分配与 lab13 不同。 |

两个实验模板只提取了报告中的角色与拓扑关系，用独立样例重写。它们没有配置、口令、身份证明、学号、专有镜像或真实实验数据。**场景端口标签并不等于设备命令行接口名。** 先核对实际机型和端口，再使用草稿。不能据此判断隧道是否建立、流量是否加密、Ping 是否成功。

## Windows 上试一次

把整个包解压至本机受信任的普通目录，目录不能是 OneDrive 占位目录、共享盘、软链接或联接点。在含 README.md 的目录打开 PowerShell。不要把真实 HCL 工作区直接当作此助手的工作区。

1. 选择已有 MCP Python SDK 的 Python 3.11+ 解释器。下列命令不会安装软件；若 Python 命令名不同，请换成那个解释器的完整路径。实际云端验收使用 Python 3.12.16 和 mcp 1.29.0；requirements.txt 记录这一组合。0.1.0 已用 Windows Python 3.14.4 和 SDK 1.27.2 通过自测，先试已有环境，不必为了此工具强行升级。

       python -X utf8 -B -c "from importlib.metadata import version;print(version('mcp'))"
       python -X utf8 -B exercise.py

   末行出现 PASS 代表官方 SDK 客户端通过 stdio 调用了四个工具（证据清单不存在时按预期拒绝），测试结束后自动清理临时目录。若只想做核心自测，可运行 python -X utf8 -B -m unittest -v，不需要 SDK。

2. 只读检查实验 12。输出中会列出设备、双向连线、孤立设备和模板指纹。

       $ws = (Get-Item .\example).FullName
       python -X utf8 -B exercise.py --workspace "$ws" --template lab12

3. 生成自己的新草稿。两条命令都从已检查的样例开始，运行时重新校验。

       python -X utf8 -B exercise.py --workspace "$ws" --template lab12 --project Lab12-New
       python -X utf8 -B exercise.py --workspace "$ws" --template lab13 --project Lab13-New

   在 example\staged 下查看两个 ZIP。每个 ZIP 仅含一个同名 .net、project.json、manifest.json。生成时校验 CRC 和指纹，拒绝覆盖；第二次运行请换项目名。故障时检查权限和文件名，不要移除安全检查。

## 对接方式

入口是 hcl_stdio.py；exercise.py 是配套客户端，不要把客户端当作服务注册。服务需要由本地 MCP 客户端启动；手动启动后等待输入是正常的。仅支持 stdio，不开放 HTTP、SSE 或任何监听端口。下面是参数示意，不会改写 ChatGPT、Codex 或其他应用的设置：

    command: 本机已有 MCP SDK 的 python.exe 绝对路径
    args: ["-X", "utf8", "-B", "解压目录的绝对路径\\hcl_stdio.py", "--workspace", "解压目录的绝对路径\\example"]

工作区在启动时固定。工具参数只接受标识，不能传入路径。使用时：

- hcl_inspect：传 {"template":"lab13"}。先检查 vbox 和 Non-vBox-DATA 两个分区、设备清单、名称、ID、端口占用和连线双方声明。VPCS 即便不在 deviceInfoList 内也会列出。不检查协议或命令语义。
- hcl_stage：复制前一步返回的 source_sha256，再传入下面的参数。源文件发生变化时应重新审查。rename 可省略，支持同时更改多台设备的名字和双向引用；layout 可选 preserve、horizontal、vertical。preserve 只保留设备坐标，不逐字复制元数据或其他隐含状态。横排和竖排按链路走向重新排布，不改变连线。
- hcl_evidence_headers：传 {"template":"lab13"}。只从同名证据目录读取操作者指定的清单和文件头。
- hcl_report_checklist：传 {"report":"lab13","template":"lab13"}。按报告原本的贴图位置列出分项及页码；若一处要求两端回显，不会算成两个原始贴图位置。目录或清单缺失时直接列待实测项；有清单但指纹、文件头或文件缺失时报告错误。

    示例：hcl_stage
    {
      "template": "lab13",
      "source_sha256": "用刚才返回的64位小写十六进制指纹替换",
      "project": "Lab13-Vertical",
      "layout": "vertical",
      "rename": {"PC3":"分支终端","PC4":"总部终端"}
    }

**本地数据边界：** 服务不联网，但 MCP 客户端可能会把工具返回的设备名、连接、哈希、槽位等元数据发给模型。请只用脱敏标识，不要把口令、密钥、姓名或个人信息写进这些字段。不会在任何工具结果或草稿里附带证据原文件。

## 用自己的模板或证据

- 自己的模板目录为 templates\标识。只放一个 UTF-8 的 .net 和一个 project.json，各不超过 512 KiB。标识、设备名、工程名、文件名主干限 1–48 个常用汉字、英文字母、数字、下划线或连字符；不能以连字符开头，不能使用 Windows 保留名。
- 支持的是 5.10.3 拓扑**子集**，不是所有原始文件。请对照样例另备干净文本，不要清空原工程。只支持 MSR36-20、F1090 和 VPCS；场景口暂限 MSR36-20 的 GE_0/0–2，F1090 的 GE_0/0–3、13–15，VPCS 的 GE_0/1。最多 64 台设备，实际链路数受各型号可用端口限制。孤立设备会列出。输入出现绝对路径、配置引用、陌生设备和字段时拒绝。模板中的固定 vbox 地址只是格式字符串，不会连接。
- 证据目录为 evidence\标识。将自己实际采集的 PNG、PCAP 或 PCAPNG 放入此目录，再编写 UTF-8 的 index.json（上限 16 KiB）。下例的文件名仅为示意，没有随包提供截图或报文：

       {
         "source_sha256": "对应源模板的64位小写指纹",
         "files": [
           {"slot":"topology","name":"topology.png"},
           {"slots":["pc3-ip","pc4-ip"],"name":"hosts.png"},
           {"slot":"esp","name":"link.pcapng"}
         ]
       }

       python -X utf8 -B exercise.py --workspace "$ws" --template lab13 --headers

- 证据清单绑定的是被检查的 **源模板**，不是改名后的草稿。若给草稿建立索引，请另建一个模板目录，只放草稿的 .net 与 project.json 两个文件，重新调用检查并使用新的指纹。指纹为两个文件原始字节各自 SHA-256 的小写十六进制字符串，中间以冒号连接，再算一次 SHA-256。草稿清单中的 draft_sha256 就是这个新指纹。
- 清单最多 32 个文件、32 个映射项，每个文件不超过 128 MiB；同一文件和槽位不能重复。若一张原图上有多个所需结果，可用 slots 列出 1–12 个位点。清单只能绑定文件名，不能证明这些结果实际显示在图里。
- 工具只读 PNG 的前 33 字节、PCAP 前 24 字节、PCAPNG 前 28 字节；分别检查 IHDR、经典 PCAP 2.4 全局头、PCAPNG 1.0 的第一个节首部。不解码像素、不读取报文，也不验证整个 PNG/抓包文件。header_only_file=true 表示抓包文件只含首部；为 false 也不等于存在可用报文。原始报告的抓包截图位置仍需真实 Wireshark 截图；PCAP/PCAPNG 只作补充。

## 对照实验报告

       python -X utf8 -B exercise.py --workspace "$ws" --template lab12 --report lab12
       python -X utf8 -B exercise.py --workspace "$ws" --template lab13 --report lab13

实验 12 的 4 个原始贴图位置：组网（第 3 页）、两端 IPsec SA（第 9 页）、双向连通（第 9 页）、ESP（第 10 页）。拆成 6 个检查项。实验 13 的 6 个原始贴图位置：组网（第 4 页）、两主机 IP 与 L2TP 隧道/会话（第 9 页）、IKE/IPsec SA、连通、ESP（第 10 页）。拆成 9 个检查项。页码基于给定的报告模板，填写后可能变化。

- topology_draft：合成草稿的设备角色和连线关系匹配；型号与样例是否一致另列，实验 13 的型号仍是样例假设。草稿不是 HCL 截图，也不证实 CLI 端口映射。
- header_only_metadata：对应文件的首部格式通过。文件完整性、截图真实性和实验指标均未证明。
- awaiting_manual_observation：未提供对应文件、格式不合适，或抓包只有首部。无论状态如何，每项都要人工查看真实结果；只能写实测所见，不能把模板里的预期写成已成功。

## 验证范围和剩余限制

服务不会读取设备配置、启动虚拟机、接入桥接、执行命令、截屏、改动原工程或填实验结果。若需真实截图，请在 HCL 中自行保存实际窗口原图。未在 Windows HCL 5.10.3 中验证导入、硬件、设备启动、控制台、物理连线或实测结果。草稿故意不含虚拟磁盘、硬件镜像、真实 MAC、绝对路径和历史配置。

只对本机受信任、由自己独占的工作区使用。运行时不要并发替换目录或文件。拒绝硬链接输入、符号链接、重解析点、上级目录、保留文件名和覆盖操作；先将完整字节写入同目录临时文件并回读，再以不覆盖的方式发布。突然断电或强制结束可能留下 .part，不能把它当成草稿。本机 Windows 的文件标识检查、目录锁与发布动作仍需实机验证；Linux 验收不能替代 Windows。不要为排错而关闭上述检查。

源代码为独立实现。结构参考：[HCL 5.10.3 公开合成工程样例](https://github.com/yzd098776/dsh-HCL-mcp/blob/c9a1185c987279260035fb8165319dd66fe9b042/tests/test_project.py)。依赖：[MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)。未复制第三方代码、设备镜像或原生工程。

PCAPNG 首部结构参考 [IETF PCAPNG 格式文档](https://www.ietf.org/archive/id/draft-ietf-opsawg-pcapng-05.html)。
