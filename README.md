# HCL 本机实验助手 · MCP 0.4.7 · Windows 单路由器实验候选

这是一个通过标准输入输出运行的本地 MCP 服务。默认只做离线工作：校验拓扑、生成 **HCL 格式草稿**，交给操作者从 HCL 打开。生成文件不等于实际导入。Windows 实测已确认指定的普通权限 HCL 主窗、单 R1 工程及其拓扑树；这不代表其他拓扑均兼容。可选的受限实验工具能尝试打开设备属性，并可针对唯一的隔离 R1 请求启停、观察操作者输入的只读查询。**本候选的回环查询、通过 HCL 停机及完整闭环尚未通过 Windows 实机验收**。不提供任意命令、在线写配置或主机网络控制。

仓库保存源码、合成样例、自测及单 R1 隔离测试的脱敏保存格式对照；按下文步骤可重新生成实验 12、13 的草稿。请在仓库外单独保存真实实验数据；不要用真实工程覆盖示例，也不要提交配置、密钥、截图或抓包。

## 0.4.7：单 R1 启停对账与本地诊断（实验，默认关闭）

只适用于独立的 `MCPFlowR1`：一台 `MSR36-20`（R1）、0 条连线、384 MiB。在 HCL 中**打开交接工程仍是人工步骤**。384 MiB 是离线预置；回环流程从本轮绑定且确认已关机的 Oracle VM 读回实际内存，不打开属性窗或在线改配置。单独的属性窗工具仍沿用原有严格校验。

要尝试自动查询，须在启动本次普通权限 Windows 服务时，同时使用已核对的 NoAdmin 与 GUI 启动参数，以及 `--enable-device-windows --enable-r1-smoke --allow-r1-session-workspace <与工作区相同的短绝对路径> --enable-r1-loopback`。不要写入长期自动启动配置。保持 HCL 在前台；只使用本次由服务启动的实例，在 HCL 手动打开新生成的隔离工程。启动目录、应用、工程或文件代不符均拒绝。既有的超时、撤回文件 `STOP-R1-SESSION` 和失效条件不变。

进程归属核验额外使用 psutil（可选依赖 `requirements-windows-loopback.txt`）。缺依赖时回环模式不会启用；程序本身不会下载或安装软件。

调用既有的 `hcl_r1_smoke_run`，与单 R1 草稿相同的三个标识之外，明确指定 `cli_mode:"loopback"` 和一条命令：`display version` 或 `display interface brief`。默认模式不会自动改用回环。不能传端口、地址、进程号、路径或所谓“现场证明”来放行请求。

用仓库的 `example/single-r1-plan.json` 调 `hcl_validate_plan` → `hcl_build` → `hcl_open_project`。使用同一条 stdio 会话调 `hcl_launch`，在 HCL 打开刚交接的 .net，切回 HCL 且不要打开共享 CLI。核对这是新开的单 R1 演练后，再调以下命令。这里的指纹仅对应这一个示例；如果实际构建值不同，不要替换成示例值继续。

```json
{"project":"MCPFlowR1","archive_sha256":"4e9d9dd8ad6b17989a7640f4fa3096fac0fa4cf578e6d0338e8aa2507b79ae59","device":"R1","cli_mode":"loopback","command":"display version"}
```

- **启停**：仅当工程、当前可见的唯一 R1 和按钮均受本次会话约束时，才尝试厂商工具栏按钮。“全部”于此只包含这台隔离的 R1；正常多设备工程一律不用。请求前若界面明示状态与绑定 Oracle VM 不一致，或明示状态互相冲突，拒绝请求；缺少界面状态不能代替 VM 读回。Invoke 返回超时或异常时不重发，也不关闭 HCL。无论调用是否正常返回，都必须在限时内取得两次一致的本轮 HCL 日志及同一 Oracle VM 的状态证据。不会通过 VBoxManage 强启/强停，不改系统设置。
- **执行**：必须先证明本轮启动与模拟器自身的独占本机回环控制台属于同一台 R1，才能发指定的诊断命令。不能向外网发送、不接收任意命令、不操作共享 Qt 输入框。以本次新回显、与所选命令相符的结果以及该连接已关闭为证据，不回传完整终端历史。
- **读报告**：`requests` 只表示发出过请求；`power_evidence`、`console`、`cli_response`、`cleanup` 分别记录什么有实际证据。任何不确定项都不判成功。若设备有可能仍在运行，请先核对同一 R1，不要重发；工具不会为收尾强行停机。各动作的 `power_evidence` 内 `invoke_outcome` 记录按钮调用结果，不能代替启停证据。`configuration.observed_source: bound_oracle_vm` 不是属性窗证据。`console.connection_close_verified` 只证明本次客户端连接已关闭，不证明 HCL 监听端口已消失。即使打开工程后的动作通过，`fully_automated` 仍为 false。普通接手和 `observe_operator` 不会自动切换成本模式。 `source_gate` 只给当前阶段及固定的原因标签（例如 COM 指向另一套软件、没有本次 R1 停机证据），不包含日志、其他工程路径或密码。

实测界线：固定 NoAdmin 窗口和原生单 R1 工程已有 Windows 证据。另一次隔离测试确认 HCL 启动按钮返回超时而 VM 实际已启动，这不是 MCP 回环闭环通过。0.4.7 的属性窗、TCP 新回显和 HCL 正常停机仍待实机验证。离线回归和 SDK 握手不能代替它们。细分步骤见[单 R1 验收说明](R1-闭环验收说明.md)。

## 通用工程

不需要选报告。hcl_catalog 列出离线型号和场景接口；hcl_capabilities 分开标明离线实现、HCL 原生实证、人工操作和不支持的功能。将 example/generic-plan.json 作为 hcl_validate_plan 的 plan 参数，再把同一计划及返回的 plan_sha256 传给 hcl_build。设备标识与坐标可自定，并显式选择每条链路两端的场景接口。VPCS 使用 VPCS_1 等原生标识，人读名称放到可选 label，不写入 .net。生成后仍由 hcl_open_project 校验草稿并准备手动导入，不操作 HCL 窗口。

默认的 MSR36-20、F1090 和 VPCS 是有限子集，不扫描安装列表。若有经核对的真实型号、板卡和端口，可在所选工作区的 catalog/models.json 人工建立扩展，只有启动时显式给出 --catalog-sha256 才读取。禁止覆盖内置型号、传入路径/命令/镜像/凭据、自动推算 CLI 映射。扩展只做声明式离线校验，不能因可解析就声称 HCL 导入成功：

       {
         "schema": 1, "hcl_format": "5.10.3",
         "models": [
           {"model": "VerifiedModelName", "category": "switch",
            "scene_ports": ["GE_0/1", "XGE_0/2"],
            "board": {"family": "BoardFamily", "memory_mib": 256}}
         ]
       }

示例中的型号和板卡只是占位符；不要把 deviceInfo.ini 的家族名当成设备精确型号或场景口对照。扩展只允许 router、firewall、switch，最多 24 个型号、每型号 128 个场景口，board 与 resource_version 可省略。用户自行核对文件后可用 PowerShell Get-FileHash -Algorithm SHA256 计算指纹。目录变化后必须重新核对；它不代替厂商认证或实际 HCL 导入。

## 启停、设备属性与 CLI：核对和人工交接

hcl_device_handoff 接受 project、archive_sha256、device，可选 action 为 status、start、stop、configure 或 open_cli。只认本工具生成、指纹一致且确实含这台设备的隔离拓扑。设备节点找不到或指纹不是当前文件时拒绝。所有请求都返回 manual_required 和 unknown_unobserved，绝不假装已经打开窗口、启动/停止或轮询到设备状态。工具也不调用 hcl_launch。

HCL 5.10.3 实机已找到具名拓扑树及其 R1 项；该项没有暴露型号和运行状态。模型可从严格核准的单设备文件交叉验证；启停与命令响应仍须在受控实机中另验。本版本不使用鼠标/键盘模拟、窗口消息注入、模拟器私有命令、虚拟机管理绕行或真实网络管理。已有的人工交接契约保持不变；新的 Windows UIA 实验不依赖 Windows MCP 的坐标点击，单独启用，见下文。

按 [H3C 的设备右键说明](https://knowledge-jp.h3c.com/EnclosureTechDoc/ziliao/16962377876896.pdf#page=60)，在已确认的隔离工程只右键目标节点：停止时可选「启动」，运行时可选「停止」，运行后如支持可选「启动 CLI」。Configure 是设备属性；对 MSR36-20 不等同于配置路由或接口。虚拟 PC 的 IPv4 配置按 [厂商虚拟 PC 配置说明](https://knowledge-jp.h3c.com/EnclosureTechDoc/ziliao/16962377876896.pdf#page=52)需完全启动后打开对应面板。MCP 的文件预览不代替这些操作，也不通过连线颜色判断设备在线。

## 0.4.1：按工程和设备名打开窗口（实验）

**两种窗口不是一回事。** 对路由器，`properties` 是型号、内存等设备属性；`cli` 是已运行设备的命令行。对虚拟 PC，用 `properties` 打开启动后的网卡配置面板。工具只打开窗口，不输入命令、不填写 IP、不启动设备，也不会自动关掉对话框。[H3C 图 60、69、70](https://knowledge-jp.h3c.com/EnclosureTechDoc/ziliao/16962377876896.pdf#page=60)

1. 在 Windows 普通用户会话中，安装基本依赖及可选 UIA 依赖：`python -m pip install -r requirements.txt -r requirements-windows-uia.txt`。离线用户继续使用原有依赖即可。MCP 服务参数在下文的三个受信启动参数之外，显式追加 `--enable-device-windows`。
2. 调用 `hcl_launch({"wait_seconds":8})`；若 Windows 返回 740，默认按正常流程手动打开 HCL。可选：在上述受信启动参数之外增加 `--allow-hcl-uac-prompt`，且在该次调用传 `{"request_uac":true,"wait_seconds":8}`；仅在普通启动遇到 740 时才会请求 Windows 正常启动同一份已核验的 EXE，需要授权时由你决定系统弹窗。安装必须在 Windows 识别的 Program Files 目录内，且完整安装树不能由当前普通用户修改，否则仅返回人工启动，不改动 ACL。比如自定义 E 盘目录即使 EXE 指纹匹配也不会通过这个工具请求提权。拒绝后不重试。8 秒指授权决定后的观察时间，不是 UAC 取消倒计时。不要给 MCP 管理员权限，工具不操作安全桌面。拿到 `window_visible` 也只表示看到了 HCL 应用。
3. `hcl_stage` 或 `hcl_build` 生成独立实验草稿，保留返回的归档指纹。用 `hcl_open_project` 准备交接目录；在 HCL 内手动打开其**确切路径**的 .net。不要选同名项目或原始实验。
4. **先探测，不操作菜单**。向 `hcl_open_device_window` 传入下面的参数，把工程、指纹和设备名替换为实际值：

```json
{"project":"WindowCheck","archive_sha256":"<生成时返回的64位小写十六进制指纹>","device":"R1","kind":"properties","probe_only":true}
```

5. 如返回 `target_observed`，说明本次只读探测识别了**当前工程和节点**，不说明菜单可用。要实际请求打开，将同一调用的 `probe_only` 改为 `false`；打开控制台改 `kind` 为 `cli`。CLI 和虚拟 PC 属性需要看到设备当前可用的“停止”菜单，不能靠线的颜色判定启动状态。

[拓扑汇总（图 83）](https://knowledge-jp.h3c.com/EnclosureTechDoc/ziliao/16962377876896.pdf#page=71)是工程实例；“Devices and links”是左侧型号面板，即使型号与设备同名也不能用它开窗口。

**0.4.1 的窗口判定**：标题正确还不够。CLI 需同时有可见、可用且归属正确的终端控件；路由器属性需有可识别的内存控件和确认按钮，虚拟 PC 属性需有实际地址输入或 IPv4/IPv6 配置分组及应用按钮。只看到错误/加载提示、通用标题、隐藏/禁用控件或外部终端时返回 `unverified`。依据 H3C 手册[图 60：虚拟 PC 网络面板](https://knowledge-jp.h3c.com/EnclosureTechDoc/ziliao/16962377876896.pdf#page=53)与[图 69：MSR 属性](https://knowledge-jp.h3c.com/EnclosureTechDoc/ziliao/16962377876896.pdf#page=60)识别控件类型；不同 Qt 版本如果不公开这些控件，宁可不确认。仅读界面结构，不读取终端输出或地址输入框的值。

| 返回 | 含义与下一步 |
| --- | --- |
| `window_verified` | 仅当新前台窗口的归属、设备身份和类型都核对一致。不是命令执行、设备启动或连通性证明。 |
| `blocked` | 未操作目标菜单；`reason` 与 `hint` 指出权限、完整路径、设备重名、控件缺失等问题。 |
| `unverified` | 已请求菜单或菜单命令，但缺少有效窗口证据。查看当前 HCL，不要自动重试。 |
| `simulated_transition` | 只用于模拟回归，不是实机验收结果。 |

实现只允许系统语义动作 [ShowContextMenu](https://learn.microsoft.com/en-us/windows/win32/api/uiautomationclient/nf-uiautomationclient-iuiautomationelement3-showcontextmenu) 和选定菜单项的 Invoke。系统可能改弹父节点菜单，因此还要确认菜单**确属该设备**。当前适配器会拒绝只有短工程名的窗口、没有设备名和型号的画布、无来源绑定的菜单、以及不能证明归属的外部终端。不会把它们降级成坐标点击。被非管理员应用隔离的高权限窗口也可能无法读取。

验收建议：只用独立工程同时放 R1 和 R10，分别验证 R1 属性窗口、运行中 R1 的 CLI；再验证停止的路由器、虚拟 PC 的 IP 面板、已有弹窗、切换前台、同名但路径不同的工程，以及 100%/125% 缩放。记录目标窗口和真实状态；模拟单元测试与 SDK 握手**不代表上述实机用例已通过**。旧的 Windows MCP 点击桥状态与本 UIA 适配器彼此独立。

## 已安装 Windows MCP 的协作契约（实验性，默认未连接）

hcl_windows_bridge_status 是只读诊断；不会接收坐标、窗口句柄、截图、所谓权限证明，不注册可用的 Start 或 Configure 点击工具。windows_bridge.py 是可交给可信本机宿主的协调器，并不是另一个后台 Windows 控制服务。

验证顺序：独立指纹核对本工具生成的隔离拓扑和设备 → 确认精确 HCL 进程、窗口、原拓扑指纹与前台 → 让独立像素证据确认是同一个工程及唯一目标设备 → 即时校对物理像素和窗口内命中语义 → 单次右键 → 新截图确认正确设备的菜单 → 单次点击唯一的精确 Start 或 Configure → 再观察该设备确实运行或正确的配置窗。途中不切应用，不使用模糊查找、固定坐标、状态猜测、键盘或 Shell；任一项不符就停止且不重试。模拟 path 只调用内部记录器，即使误传真实客户端也不会点击。

[Windows MCP](https://github.com/CursorTouch/Windows-MCP) 4.2.9 的 Click 有 loc 和 button 参数，不提供本协调器要求的原子 HWND/语义目标绑定。该坐标工具的成功回执不证明 HCL 已处理动作。已有单次实机尝试：一份截图显示了另一个程序，即使 HWND 看起来对；另一次确实看到预期工程、右键 RPC 返回回执，但随即丢失 HCL 前台，未确认设备菜单，未继续点 Start/Configure。要接真操作还缺可信画面观察器和可验证的目标绑定转发；不要把模拟回归当作已经接通。

## 设备配置：预览后导出，不在线执行

使用面向隔离模拟器的结构化配置计划，不是 HCL 运行控制。本仓的 example/config-topology-plan.json 建一份双路由器练习拓扑；example/config-plan.json 提供对应的 RFC1918 私网配置。

1. hcl_validate_plan → hcl_build 生成拓扑草稿。用返回的 project、archive_sha256 和配置计划调用 hcl_config_preview。此时不会写文件。
2. 预览显示每台设备的文本和 plan_sha256。核对设备/IP/掩码/网关和下一跳后，用相同参数加新 config_id 与 plan_sha256 调 hcl_config_export，保存到工作区 configs/ 下的新 ZIP。没有该目录时请先建它；示例工作区已带空目录说明。
3. VPCS 输出人工填写表：参考 [H3C HCL 手册的虚拟 PC 配置](https://knowledge-jp.h3c.com/EnclosureTechDoc/ziliao/16962377876896.pdf#page=52)。MSR36-20 输出按设备区分的有限 CLI 提议，预留人工复核后再决定是否粘贴到隔离模拟器；语法参考 [H3C MSR IPv4](https://www.h3c.com/en/Support/Resource_Center/EN/Home/Routers/00-Public/Reference_Guides/Command_References/H3C_MSR_Comware_7_CR-R0615/07/202210/1709600_294551_0.htm) 和 [静态路由](https://www.h3c.com/en/Support/Resource_Center/EN/Home/Routers/00-Public/Reference_Guides/Command_References/H3C_MSR_Comware_7_CR-R0615/08/202210/1709603_294551_0.htm)。不是启动配置，MCP 不写入 startup.cfg/startup.mdb，不保存或应用命令。按 [厂商培训图例](https://knowledge-jp.h3c.com/EnclosureTechDoc/ziliao/16962375879833.pdf#page=27)先在你自己的隔离设备确认已选接口处于三层路由模式；工具不切换接口模式、不自动启口。

仅检查直连拓扑中已明确连线的两个 MSR 场景口（GE_0/0、GE_0/1）和 VPCS GE_0/1；只接受 RFC1918、同线同网段、同计划的指定目标网段和准确的下一跳 IP。拒绝默认路由、公网地址、未声明邻接、重复 IP、重复接口、额外字段。尚不模拟路由收敛或转发，不保证完整前向/回程路径、不检查环路。

F1090 的 F1060 768 板卡已证明可用于这一版的拓扑连线，但它的 CLI 接口对应、区域策略和隧道没有实测，因此此版不输出 F1090 配置、IPsec/L2TP、密码、默认通行策略、NAT 或桥接。用公开 IP 数值举例的原报告不得强行导入此私网配置工具，也不会悄悄改写你的实验地址。实测截图与离线草稿严格区分。

## 可选报告：实验 12 和 13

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

   末行出现 PASS 代表官方 SDK 客户端通过实际 stdio 测试了通用拓扑与报告两条路径（证据清单不存在时按预期拒绝，启动默认关闭），测试结束后自动清理临时目录。若只想做核心自测，可运行 python -X utf8 -B -m unittest -v，不需要 SDK。

2. 只读检查实验 12。输出中会列出设备、双向连线、孤立设备和模板指纹。

       $ws = (Get-Item .\example).FullName
       python -X utf8 -B exercise.py --workspace "$ws" --template lab12

3. 生成自己的新草稿。两条命令都从已检查的样例开始，运行时重新校验。

       python -X utf8 -B exercise.py --workspace "$ws" --template lab12 --project Lab12-New
       python -X utf8 -B exercise.py --workspace "$ws" --template lab13 --project Lab13-New

   在 example\staged 下查看两个 ZIP。每个 ZIP 仅含一个同名 .net、project.json、manifest.json。生成时校验 CRC 和指纹，拒绝覆盖；第二次运行请换项目名。故障时检查权限和文件名，不要移除安全检查。

## 本机操作面板

这是独立的小窗口，不是 HCL 的拓扑画布。无网络服务，不需要 Computer Use。面板与 MCP 使用同一批工具入口和限制。

       $ws = (Get-Item .\example).FullName
       python -X utf8 -B panel.py --workspace "$ws"

如果 Python 没有 Tkinter、或当前没有本机图形桌面，可在同一命令后加 --menu。操作顺序：选模板 → 检查拓扑 → 给草稿取新名字 → 生成草稿 → 准备手动打开。报告核对与生成草稿互不影响。

准备打开的结果会给出具体 .net 路径。此功能只接受自己生成、SHA-256 一致的草稿 ZIP，回读校验后将三个文件原子发布到 **staged/项目名/**（不覆盖已有文件、不会改原项目）。同一个未改动的交接目录可以复用。请在 HCL 手动选择「工程 → 打开 → 浏览」，再选该 .net；[H3C 手册“打开工程”](https://knowledge-jp.h3c.com/EnclosureTechDoc/ziliao/16962377876896.pdf#page=35)支持 UI 浏览 .net/.hcl。这里**没有**经厂商文档确认的 EXE 打开路径参数，也不使用系统文件关联。是否能导入还需在 HCL 核对。

## 可选：启用本机 Windows 启动

启动/状态默认关闭。以下方式仅选择已核对的 **标准 H3C Cloud Lab.exe**；另有独立的 NoAdmin 显式模式，见下节。工具不接受任意 EXE、路径、参数、窗口名或 Shell 命令；必须由你在启动面板或 MCP 服务时手工指定安装目录并提供核对值。标准 EXE 实测无 Authenticode 签名，下面的 SHA 核对只验证已核对二进制的字节一致，不证明发行方，请先确认安装来源。

       # 写成你自己已安装、信任的 HCL 目录。仅查询，不安装。
       $hcl = 'C:\你的HCL安装目录'
       $sha = (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $hcl 'H3C Cloud Lab.exe')).Hash
       python -X utf8 -B panel.py --workspace "$ws" --enable-hcl-launch --hcl-install "$hcl" --hcl-sha256 "$sha"

标准模式只允许已查验的标准启动程序 SHA-256 2cbe6ee66d75a761f94273699256829c07a0249b4d4470f7385370103a295b85；其他版本会拒绝，不会要求替换安装文件。已检查的普通版请求管理员权限，若 Windows 返回 740，会显示「请自行打开正常 HCL 快捷方式」，默认不请求提权；只有显式开启上面的两道 UAC 开关才请求官方 Windows 确认。工具不点击 UAC、改用 NoAdmin 或修改设置。自行打开后可点「查看 HCL 状态」。状态只表示没找到进程、已发出启动请求、有进程无可见窗口、找到可见顶层窗口等，**不表示**工程已打开或设备已启动。若宿主关闭，勿假设其子进程会继续运行；实机常规启动以本机快捷方式为准。MCP 不联网，标准 HCL 应用自己的行为和设置不由它控制。

## 0.4.5：单 R1 先读属性，再判断能否启动

Windows 0.4.4 已在 HCL 5.10.3 真机完成独立单 R1 工程导入和一次本机手动核准；该次烟测在开菜单前以 `model_unverified` 停止，未确认属性、内存、启动、命令或停止。旧结果不能倒推出具体哪一项身份检查失败。在下次只读实机检查中复现了根因：HCL 的 Qt 设备树每次枚举都会为同一个 R1 生成新的虚拟 UIA 行，叶子的运行时 ID 会变，父树的 ID 不变。新版只针对这个已核准的单设备样例，将两次读取绑定到同一活动工程、同一进程/窗口、同一稳定实例树和唯一直接行；检查 Qt 提供程序及边界，但绝不用坐标点击。其它项目、菜单、对话框仍需原有身份验证。失败时 `identity_gate` 细分原因，不输出任意控件文字。

先用 `hcl_open_device_window`（`kind:"properties"`）单独验证真正的新属性窗；它不启动设备、不发送命令、不保存配置。完整烟测也可对未暴露状态的已核准单 R1 先读属性。未从同一设备获得明确的停止状态，绝不会发送 Start。菜单可用、没有已启动的虚拟机，或内存是 384 MB，均不是停机/型号证明。HCL 自身在关窗时生成的非空启动配置仍不纳入该候选；请使用新的隔离工作区，不清理既有配置。

### 同一个专用 R1 会话，只在启动时明确选一次

如果只做这一个实验，可在普通用户桌面用**新建的短绝对工作区**启动 MCP。用下一节给出的已核对 NoAdmin 程序和 GUI 指纹；此例假设 `$ws` 是实际工作区，不是用户正在使用的实验目录：

```powershell
python -X utf8 -B hcl_stdio.py --workspace "$ws" --enable-hcl-launch --hcl-noadmin-exe "$exe" --hcl-sha256 "$pin" --hcl-noadmin-gui-sha256 "$guiPin" --enable-device-windows --allow-r1-session-workspace "$ws" --enable-r1-smoke
```

- `--allow-r1-session-workspace` 是**本地操作者启动服务时选的许可**，并非 MCP 请求替人批准。仅授权本次由服务亲自打开的普通权限 HCL、固定隔离 `MCPFlowR1/R1`，从启动起最多 **10 分钟**。不需要每次输六位码，也不影响 Windows 或平台本身的确认。
- 此开关只用于当次临时启动，不要写入常驻或自动重启的配置。临时切出 HCL 只拒绝当前探测；切回后重新严格校验原会话，不延长时限。
- 同一服务依次用 `hcl_launch`、在 HCL 中打开这份工程；再传原始归档 SHA、工程与设备名，先调用 `hcl_open_device_window(kind="properties", probe_only=true)` 无操作确认树，再以同样参数、`probe_only=false` 单独验证属性窗。探测不点击、不弹码、不授予或延长许可。需要烟测时先正常关闭本次属性窗，使 HCL 主工作区返回前台。
- 服务仍每次核对 .net 与 JSON 的完整字节、精确路径、单设备结构、活动工程及 GUI 身份。如另外传的 `native_pair_sha256` 不一致即拒绝；不猜测新的指纹。任何文件变动、重开工程、换窗口身份或到时均不能自动续用。立即撤回可退出服务，或在工作区根创建名为 `STOP-R1-SESSION` 的文件并保留。不能同时使用旧的逐请求短码模式或静态指纹模式。
- 共享控制台的设备命令仍需要操作者本人输入；一次会话许可并不让工具自动发送任意命令。

## 0.4.4：适配 HCL 5.10.3 中文界面的小修

实测短路径窗口标题为 `HCL - MCPFlowR1 [完整目录]`，工程名和左括号间有一个空格。核对整个目录和唯一工程名，不接受截短的路径。已查验的 Qt 拓扑树虽然没有可访问名称，但有固定控件类别和完整 AutomationId；只把其中的 R1 当作实例候选。仅当用户在服务与工具调用双重选入已复核的单 R1 原生文件指纹、完整工程标题吻合且该精确实例树只有这一个设备时，可先打开此设备的只读属性；探测结果将型号标为来自原生文件，而非树中实际观测。只有新打开的属性表单明确标识 `R1 (MSR36-20)` 和相应控件，才可在同一调用继续后续启停；384 MB 或同名不能单独证明型号。独立 CLI 调用不可沿用此例外。其它授权、指纹和终端规则不变。

## 0.4.3：单 R1 操作流程（实验端点）

在普通权限和独立无外连的测试工程中，另有显式开关 `--enable-r1-smoke` 与工具 `hcl_r1_smoke_run`。请先看[单设备流程和验收边界](R1-闭环验收说明.md)。该端点意在核对**离线写入的** 384 MB、定向启动一台虚拟 R1、核实操作者在共享终端运行的一条固定只读命令及结果、再停止仅本次启动的设备；它不在线写配置，也不操作其他设备。全程尚未通过用户 Windows 的实机验收。

**本次最短验收顺序**：使用仓库自带 [单 R1 计划](example/single-r1-plan.json) 依次调用 `hcl_validate_plan`、`hcl_build`（传上一步计划指纹）、`hcl_open_project`（传本次 ZIP 指纹）；在同一持久 MCP 会话以 `hcl_launch` 正常打开 HCL，**手工从 HCL 打开返回的 .net 路径**。先用 `hcl_open_device_window` 的 `probe_only:true` 确认 R1；如 HCL 改写文件，按下面步骤独立核准，不直接点击设备。最后把同一项目、归档和设备传给 `hcl_r1_smoke_run`，可选 `command:"display version"`。共享终端不支持安全独占输入：启用流程后使用默认 `cli_mode:"auto"` 仍可能已打开属性和启动测试 R1，到共享 CLI 时会拒绝键入，并在安全条件允许时尝试停回本次设备；明确选 `cli_mode:"observe_operator"` 后由人输入该查询，工具只核对此次新增的实际响应。任一环失败即查看原始 reason 与 cleanup，不换目标或盲点。默认不会占用桌面；`python -B exercise.py` 仅复现离线步骤和禁用行为。

## 核对 HCL 实际保存的单 R1 工程（0.4.4）

这份 [单路由器计划](example/single-r1-plan.json) 的原始 ZIP 必须为 `4e9d9dd8ad6b17989a7640f4fa3096fac0fa4cf578e6d0338e8aa2507b79ae59`。它只有一台 `R1 / MSR36-20 / ID 1`、`slot0=MSR36 384`，没有连接。原始位置、名称、板卡、型号及拓扑不随 HCL 保存而改变。[实测脱敏对照](example/hcl5103-single-r1-observed/)记录了三个不同阶段：

| 阶段 | HCL 的实际写入 | 如何判断 |
| --- | --- | --- |
| 第一次打开 | .net 增加 workingdir=None、设备 MAC、变焦；JSON 仍为草稿 | MAC、缩放只接受本版本观察到的形式 |
| 再次打开 | workingdir 改为当前工程绝对目录，原 JSON 暂未变 | 仅接受与当前隔离目录一致的完整路径，不读取它指向的外部文件 |
| 明确保存 | JSON 加入工程显示元数据；路由器类别本地化，版本及相对配置路径出现 | 只接受观察到的字段集、类型与值（如 `路由器`、`CMW7.1.064-R0821P11`、`DeviceConfig\R1.cfg`） |

1. 在本次创建的隔离工程里确认窗口与工程路径，不替换或覆盖 HCL 正在使用的文件。运行 `Get-FileHash -Algorithm SHA256 -LiteralPath ...` 分别核对**当前** .net、project.json 的完整 SHA-256。
2. 只读校验：
   ```powershell
   python -B r1_native_binding.py --workspace "$ws" --net-sha256 <当前NET指纹> --json-sha256 <当前JSON指纹>
   ```
   这不操作桌面、不替人批准。打印的 `native_pair_sha256` 绑定原 ZIP、确切本地绝对路径、两份文件当前的完整字节和清单；它**不是**忽略波动后的拓扑摘要。当前最小例不接受目录外的配置或未经审核的启动配置；文件/路径被替换，新的点击就会被拒绝。旧的 `--reopened-net-sha256` 仅为向后兼容；本版本不要求跨次启动文件相同。
3. 原有启动前固定方式 `--hcl-r1-native-pair-sha256 <当前代>` 仍需本人明确选择；若 HCL 再写入，原核准立即不适用。设备请求还必须传原始 `archive_sha256` 和当前 `native_pair_sha256`。仅批准这个固定项目、路径、设备和字节，不接受旧四节点拓扑改名/丢边。
   如需在不重启服务、不丢失本次 HCL 身份的前提下核准本次打开的字节，须在**启动 HCL 之前**用 `--enable-r1-local-approval` 替代上述静态指纹参数；两者互斥。同一持久 MCP 会话启动 HCL，打开指定的短路径工程，核对当前文件，再把完整 `native_pair_sha256` 随设备请求传入。该参数本身不是批准；还需操作者在独立的本机确认窗口核对工程、文件和本次操作。一次确认只限这项请求，工作区、前台、进程、文件或工程代际变更不能续用。若本版本的日志或 UIA 未能提供足够证据，工具会拒绝；不必为此降低安全设置。旧版一次性确认窗口已在这个 Windows 安装上实测；它不证明设备动作成功。
4. 磁盘正确不等于活动 GUI 正确。程序还要在同一本次启动的普通权限 Workspace 确认完整路径，且原生树与活动页不能发生矛盾。旧版本已在 Windows 观察到单 R1 工程和真实拓扑树，但**没有实测确认此新版本能打开属性、修改在线配置、启停或执行 CLI**。

## 0.4.2：独立选择普通权限 NoAdmin（可选）

默认不会选用 NoAdmin；标准程序遇到 740 也不切换。只有你明确要运行自己已安装的这一份 **H3C Cloud Lab NoAdmin.exe**，才在普通用户桌面启动 MCP 时使用下面的参数。不要先以管理员身份运行终端或 MCP。这里的路径是安装示例，不是让你移动、下载或修改程序。

```powershell
$installDir = Read-Host '输入已核对的 HCL 安装目录（绝对路径）'
$exe = Join-Path $installDir 'H3C Cloud Lab NoAdmin.exe'
$pin = '5cf666587b725471defbbb3f821e30a8b4a85519f942af95ac14d203bf9e5032'
$guiPin = '9184330d3eec10d7039396e17c18f622c6543560c1ee63508b33d90c3d0328da'
$ws = (Get-Item .\example).FullName
python -X utf8 -B hcl_stdio.py --workspace "$ws" --enable-hcl-launch --hcl-noadmin-exe "$exe" --hcl-sha256 "$pin" --hcl-noadmin-gui-sha256 "$guiPin" --enable-device-windows
```

将这些参数配置给本机 MCP 客户端；手动运行服务仅会等待 stdio，不会自动启动 HCL。随后调用 `hcl_launch({"wait_seconds":8})`、`hcl_status({})`。结果中的 `launcher_profile: noadmin` 指明此次选定的程序；`window_visible` 只代表该程序已有可见顶层窗口。设备窗口仍需按上面的独立工程流程核验。**禁止**同时传标准模式的 `--hcl-install`、`--allow-hcl-uac-prompt` 或单次 `request_uac:true`。

本机正常启动时，启动器短暂出现后退出；实际 HCL 主窗属于其直接子进程 `SimwareClient.exe`，`SimwareWrapper.exe` 是更下游的辅助进程，不是 GUI。可选的 `--hcl-noadmin-gui-sha256` 只授权辨认本次由 MCP 正常启动的直接子进程，不直接执行它。固定同目录 GUI 为 51,229,696 字节、`$guiPin` 对应指纹、内嵌 asInvoker/uiAccess=false。选择第二个指纹后，服务先核验并只读锁住 GUI 文件才创建启动器，保持至直接子进程核实（最多 25 秒，未认领则释放）；不验证该程序所有 DLL。服务持有父句柄，从进程快照及创建时间证明直接父子关系，复核用户、会话、普通令牌及原始映像，最后通过 UI Automation 确认该进程的可见 `Workspace` 主窗；不是按 “HCL” 标题猜测。普通启动前请先让其他操作完成，不会接管既有窗口或替你关闭任何实例。只见辅助进程/无法绑定时不认作成功，也不会重复启动。仅在你选择正常关闭已有实例并让该 MCP 服务重新开始一次启动后，才可能有本次父句柄证据；服务重启后不会认领上次的 GUI。

此模式只接受本机实际核验版本：固定文件名、7,626,240 字节、上述固定 SHA-256，并在文件保持只读锁定时核对内嵌进程清单明确为 `asInvoker` 和 `uiAccess=false`；不支持含外加清单或显式兼容层的环境。指纹一致不等于厂商签名，不要获取陌生同名文件或覆盖现有安装。进程身份按完整路径、Windows 会话和实际普通权限令牌重新核对；另一版 HCL、已提升的同名程序或无法归属的辅助进程，均不作为 NoAdmin 的设备窗口。若有另一个版本或实例在运行，本工具不会关闭它，也不会另启。若 Windows 拒绝普通启动，此模式仅报告原因，不请求 UAC、修改系统或降低权限要求。参考：[Windows 应用程序清单](https://learn.microsoft.com/en-us/windows/win32/sbscs/application-manifests)。

## 对接方式

入口是 hcl_stdio.py；exercise.py 是配套客户端，不要把客户端当作服务注册。服务需要由本地 MCP 客户端启动；手动启动后等待输入是正常的。仅支持 stdio，不开放 HTTP、SSE 或任何监听端口。下面是参数示意，不会改写 ChatGPT、Codex 或其他应用的设置：

    command: 本机已有 MCP SDK 的 python.exe 绝对路径
    args: ["-X", "utf8", "-B", "解压目录的绝对路径\\hcl_stdio.py", "--workspace", "解压目录的绝对路径\\example"]

工作区与启动程序模式在服务启动时固定。工具调用不能选择 EXE、改变模式或传入路径。启用标准 HCL 可在服务 args 中追加与面板相同的三个参数；保持默认则不访问本机 HCL。使用时：

- hcl_inspect：传 {"template":"lab13"}。先检查 vbox 和 Non-vBox-DATA 两个分区、设备清单、名称、ID、端口占用和连线双方声明。VPCS 即便不在 deviceInfoList 内也会列出。不检查协议或命令语义。
- hcl_stage：复制前一步返回的 source_sha256，再传入下面的参数。源文件发生变化时应重新审查。rename 可省略，支持同时更改多台设备的名字和双向引用；layout 可选 preserve、horizontal、vertical。preserve 只保留设备坐标，不逐字复制元数据或其他隐含状态。横排和竖排按链路走向重新排布，不改变连线。
- hcl_connect：从已读取的隔离模板，按指定的两端设备和场景接口，在全新工程草稿中写双向链路。不填选端口、不改源文件或活动 HCL 工程、不执行设备命令。
- hcl_evidence_headers：传 {"template":"lab13"}。只从同名证据目录读取操作者指定的清单和文件头。
- hcl_report_checklist：传 {"report":"lab13","template":"lab13"}。按报告原本的贴图位置列出分项及页码；若一处要求两端回显，不会算成两个原始贴图位置。目录或清单缺失时直接列待实测项；有清单但指纹、文件头或文件缺失时报告错误。
- hcl_status：无参数。只报告当前选定的 HCL 进程、可见顶层窗口状态及 launcher_profile，不读取窗口标题或内容。
- hcl_launch：可不传参数。也可传 {"wait_seconds":8} 在一次启动尝试后最多观察 8 秒（0–12）。已有进程则只观察；window_visible 指应用主窗口，不代表工程或设备已启动。
- hcl_open_project：传 {"project":"Lab13-Vertical","archive_sha256":"hcl_stage 返回的64位小写指纹"}。只准备一个校验通过的交接目录，并返回 manual_open_required 和 .net 路径；这不是应用内自动导入。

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

- 自己的模板目录为 templates\标识。只放一个 UTF-8 的 .net 和一个 project.json，各不超过 512 KiB。模板标识、设备名和输入文件名主干限 1–48 个常用汉字、英文字母、数字、下划线或连字符。输出工程标识、.net 主文件名、交接子目录和 projectInfo.name 一律使用 1–48 个 ASCII 英文字母、数字、下划线或短横；不以短横开头，也不使用 Windows 保留名。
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

## 指定两端接口，在隔离副本中连线

1. 先运行 hcl_inspect。它返回模板指纹、各型号允许的场景标签 allowed_scene_ports、已占用标签 occupied_scene_ports。这里列的是工具允许的场景标签，不是实时硬件枚举。
2. 调用 hcl_connect，填 template、检查得到的 source_sha256、新的 ASCII project 和 links。每条链路都要写 a_node、a_port、b_node、b_port。已占用、重复、反向重复、自连、未知设备或未列出的接口都会拒绝，不会挑一个空口替换。要复试，请用新工程名。
3. 返回 offline_connections_staged 表示双向声明已生成并回读，不表示 HCL 画布已经把线显示出来。可把返回的 project 和 archive_sha256 交给 hcl_open_project 获取准备好的 .net 路径；打开后仍需人工核对设备和链路。

example/lab12-connection-plan.json 是显式端点示例，用于随附 **lab12-unwired** 合成底板。在 Lab12 里，设备 CLI 目标如下；F1090 的场景口与 CLI 口对应仍待用真实 HCL 窗口或原生已存连线核实，不能靠编号相似就当作已确认。

| 链路 | 实验期望的设备侧 CLI 口 | 场景草稿所填端口（候选） |
| --- | --- | --- |
| 左端 VPCS ↔ DeviceA | DeviceA 内侧 G1/0/1 | VPCS_1 GE_0/1 ↔ DeviceA GE_0/1 |
| DeviceA ↔ R3 | DeviceA 外侧 G1/0/2 ↔ R3 G0/0 | DeviceA GE_0/2 ↔ R3 GE_0/0 |
| R3 ↔ DeviceB | R3 G0/1 ↔ DeviceB 外侧 G1/0/2 | R3 GE_0/1 ↔ DeviceB GE_0/2 |
| DeviceB ↔ 右端 VPCS | DeviceB 内侧 G1/0/1 | DeviceB GE_0/1 ↔ VPCS_2 GE_0/1 |

若要对照自有 HCL 5.10.3 已保存的拓扑，仅在**新的模板子目录**保留经过脱敏的 .net 和 project.json，对照样例移除 workingdir 外部路径和设备配置引用。VPCS 的已存在整数 device_id 可以保留，和 vbox 节点分别计重；不会复制原 MAC、设备镜像、配置或原生工程附属目录。工具没有向原生 HCL 保存工程里注入连线的接口。存储已经被 HCL 改写的工程时请在 HCL 自己保存，不要让工具覆盖该目录。

## 对照实验报告

       python -X utf8 -B exercise.py --workspace "$ws" --template lab12 --report lab12
       python -X utf8 -B exercise.py --workspace "$ws" --template lab13 --report lab13

hcl_report_profiles 可以查看两份可选模板。实验 12 的 4 个原始贴图位置：组网（第 3 页）、两端 IPsec SA（第 9 页）、双向连通（第 9 页）、ESP（第 10 页）。拆成 6 个检查项。实验 13 的 6 个原始贴图位置：组网（第 4 页）、两主机 IP 与 L2TP 隧道/会话（第 9 页）、IKE/IPsec SA、连通、ESP（第 10 页）。拆成 9 个检查项。页码基于给定的报告模板，填写后可能变化。

- topology_draft：合成草稿的设备角色和连线关系匹配；型号与样例是否一致另列，实验 13 的型号仍是样例假设。草稿不是 HCL 截图，也不证实 CLI 端口映射。
- header_only_metadata：对应文件的首部格式通过。文件完整性、截图真实性和实验指标均未证明。
- awaiting_manual_observation：未提供对应文件、格式不合适，或抓包只有首部。无论状态如何，每项都要人工查看真实结果；只能写实测所见，不能把模板里的预期写成已成功。

## 验证范围和剩余限制

默认的离线和报告工具不会读取设备配置、启动虚拟机、接入桥接、发送设备命令、截屏、改动原工程或填实验结果。另行显式启用的实验接口可启动 HCL 本身或向本次隔离的单 R1 请求启停；MCP 不代输 CLI 命令。若需真实截图，请在 HCL 中自行保存实际窗口原图。如果你使用的 HCL 提供 [Snapshot workspace](https://knowledge-jp.h3c.com/EnclosureTechDoc/ziliao/16962377876896.pdf#page=46)，可手工导出画布；它不代替控制台截图。已观察到 HCL 5.10.3 拒绝中文工程标识；旧版 ASCII 草稿可导入设备，但 HCL 丢弃了其 GE 连线声明。随后仅为两个 F1090 补入原生实证的板型 slot0 = F1060 768，并使用新 ASCII 工程名；本机 HCL 5.10.3 真正显示 5 个节点、4 条连线，原生保存保留 8 条互反声明。这一验证只覆盖已测试拓扑，不包括设备启动、CLI 接口映射、连通性或实验结果。草稿故意不含虚拟磁盘、硬件镜像、真实 MAC、绝对路径和历史配置。

只对本机受信任、由自己独占的工作区使用。运行时不要并发替换目录或文件。拒绝硬链接输入、符号链接、重解析点、上级目录、保留文件名和覆盖操作；先将完整字节写入同目录临时文件并回读，再以不覆盖的方式发布。突然断电或强制结束可能留下 .part，不能把它当成草稿。本机 Windows 的文件标识检查、目录锁与发布动作仍需实机验证；Linux 验收不能替代 Windows。不要为排错而关闭上述检查。

源代码为独立实现。结构参考：[HCL 5.10.3 公开合成工程样例](https://github.com/yzd098776/dsh-HCL-mcp/blob/c9a1185c987279260035fb8165319dd66fe9b042/tests/test_project.py)。依赖：[MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)。未复制第三方代码、设备镜像或原生工程。

PCAPNG 首部结构参考 [IETF PCAPNG 格式文档](https://www.ietf.org/archive/id/draft-ietf-opsawg-pcapng-05.html)。
