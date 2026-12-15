"""A machine-readable boundary between file validation and native operation."""
from catalog import VERSION


def matrix(catalog):
    return {
        "api_version": "0.3.3", "hcl_format_subset": VERSION,
        "local_registry_enabled": catalog.registry_sha256 is not None,
        "states": {
            "implemented_offline": "可用 MCP，验证的是声明、文件与输出边界，不是运行状态。",
            "validated_hcl_gui": "仅记录这项已观察到的原生 HCL GUI 证据，不推广到其他型号或版本。",
            "verified_platform_behavior": "真实系统行为，不是设备启动或工程导入证明。",
            "manual_required": "必须由人操作或确认；MCP 不替你完成。",
            "unsupported": "本版本不提供这个操作，也不使用替代控制或规避手段。",
        },
        "groups": {
            "project": [
                {"id": "workspace_templates", "status": "implemented_offline", "tools": ["hcl_inspect", "hcl_stage"]},
                {"id": "safe_handoff", "status": "implemented_offline", "tools": ["hcl_open_project"],
                 "scope": "原子交接一个独立 .net 文件夹；不打开工程。"},
                {"id": "native_lab12_topology_render_and_save", "status": "validated_hcl_gui",
                 "evidence": "本机 HCL 5.10.3：ASCII 工程使用两台 F1090 的 slot0=F1060 768、MSR36-20 与两台 VPCS，显示 5 节点 4 条线，原生保存保留 8 条互反声明。",
                 "not_verified": ["F1090 CLI-to-scene port mapping", "device boot", "IPsec", "traffic"]},
                {"id": "open_and_check_native", "status": "manual_required",
                 "scope": "在 HCL 工程 → 打开 → 浏览。验证设备、拓扑线条及接口，不以文件结构代替原生显示。"},
                {"id": "edit_active_project", "status": "unsupported"},
            ],
            "design": [
                {"id": "device_catalog", "status": "implemented_offline", "tools": ["hcl_catalog"],
                 "scope": "本地校验的声明，不枚举实时设备，不推出 CLI 和场景口映射。"},
                {"id": "new_topology", "status": "implemented_offline", "tools": ["hcl_validate_plan", "hcl_build"]},
                {"id": "explicit_wires", "status": "implemented_offline", "tools": ["hcl_connect"],
                 "scope": "只写显式对端双向声明；不把空口当正确口，不证明已显示。"},
                {"id": "isolated_device_configuration_drafts", "status": "implemented_offline",
                 "tools": ["hcl_config_preview", "hcl_config_export"],
                 "scope": "VPCS 私网 IPv4/网关填写表；MSR36-20 明确的接口私网 IPv4/直连下一跳的静态路由提议。不支持 F1090、运行或应用。"},
                {"id": "confirm_scene_cli_mapping", "status": "manual_required"},
            ],
            "simulator": [
                {"id": "standard_windows_application", "status": "verified_platform_behavior",
                 "tools": ["hcl_status", "hcl_launch"],
                 "evidence": "固定的标准 Windows EXE 已测得错误 740，并正确返回人工启动；不自动提权，不切换 NoAdmin。"},
                {"id": "native_device_boot_stop_and_configuration_surfaces", "status": "manual_required",
                 "tools":["hcl_device_handoff"],
                 "scope": "只定位隔离草稿内的模拟设备并提供步骤。没有已核验的语义控件；不能开始/停止模拟设备、打开配置/CLI、确认实际设备状态。"},
                {"id": "host_windows_mcp_bridge", "status": "unsupported",
                 "tools": ["hcl_windows_bridge_status"],
                 "scope": "仅本地主机协调契约和合成测试；可信原生像素观察、目标绑定点击尚未接入。"},
                {"id": "device_cli_and_network_endpoints", "status": "unsupported"},
            ],
            "evidence": [
                {"id": "metadata_only", "status": "implemented_offline", "tools": ["hcl_evidence_headers"]},
                {"id": "optional_report_profiles", "status": "implemented_offline",
                 "tools": ["hcl_report_profiles", "hcl_report_checklist"],
                 "scope": "可选实验报告核对，不是通用拓扑的依赖。"},
                {"id": "real_workspace_snapshot", "status": "manual_required",
                 "scope": "若 HCL 版本提供，用户自行使用 Snapshot workspace 导出画布；或提交真实窗口图。"},
                {"id": "screenshots_packets_and_results", "status": "unsupported",
                 "scope": "不会自动截屏、抓包、伪造实测，文件头不是实验成功。"},
            ],
        },
    }
