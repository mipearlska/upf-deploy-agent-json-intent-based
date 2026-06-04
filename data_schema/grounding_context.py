from dataclasses import dataclass, field
from typing import Optional

from data_schema.network_path import NetworkPathInfo

@dataclass
class GroundingContext:
    # ── Phase 1: Discovery fields (filled by ReAct loop) ─────────────────────
    plmn_id: dict               = field(default_factory=dict)          # from intent <mcc, mnc>
    slice_definition: dict      = field(default_factory=dict)          # from intent <sst, sd>
    dnn_definition: dict        = field(default_factory=dict)          # from intent + nsm_info() <name, ue_cidr>
    mesh_registrar: dict        = field(default_factory=dict)          # from tool_gateway_info() <mesh_registration_gateway_ip>
    upf_target_vm: dict         = field(default_factory=dict)          # from intent <upf_node_name>, from tool_upf_vm_info(upf_node_name) <upf_vm_ip>
    mec_target_vm: dict         = field(default_factory=dict)          # from intent <mec_node_name>, from tool_mec_vm_info(mec_node_name) <mec_vm_ip>
    mec_service_cidr: str       = ""                                   # from tool_mec_vm_info(mec_node_name) <mec_service_cidr>
    upf_to_mec_path: Optional[list[NetworkPathInfo]]        = None     # from tool_topology_info(upf_vm_ip, mec_vm_ip)
    upf_to_registrar_path: Optional[list[NetworkPathInfo]]  = None     # from tool_topology_info(upf_vm_ip, mesh_registration_gateway_ip)
    deployment_name: str        = ""                                   # concat "upf-<slice_sd>-<slice_sst>-<upf_vm_ip>"

    # ── Phase 2: Planning fields (filled by LLM structured-output call) ──────
    is_anchor: bool         = False                                    # from intent <is_anchor>
    upfgtp_ip: str          = ""                                       # from tool_get_usable_upfgtp_ip(ue_cidr) <upfgtp_ip>  ue_cidr from tool_nsm_info()
    cpu_request: str        = ""                                   # from intent <cpu_request>
    cpu_limit: str          = ""                                   # from intent <cpu_limit>
    mem_request: str        = ""                                    # from intent <mem_request>
    mem_limit: str          = ""                                    # from intent <mem_limit>
    tran_interface: str     = ""                                  # from intent <tran_interface>

    @property
    def route_next_hop(self) -> str:
        """Next-hop IP for the MEC Service CIDR route — derived from topology."""
        if len(self.upf_to_mec_path) == 1:
            return self.mec_target_vm["ip"]
        return self.upf_to_mec_path[0].next_hop["ip_list"]  # host_routed: host PC gateway IP

    def is_complete(self) -> bool:
        return all([
            self.plmn_id, self.slice_definition, self.dnn_definition, self.mesh_registrar,
            self.upf_target_vm is not None,
            self.mec_target_vm is not None,
            self.upf_to_mec_path is not None,
            self.upf_to_registrar_path is not None,
        ])

    def missing_fields(self) -> list:
        missing = []
        if not self.plmn_id:              missing.append("plmn_id")
        if not self.slice_definition:     missing.append("slice_definition")
        if not self.dnn_definition:       missing.append("dnn_definition")
        if not self.mesh_registrar:       missing.append("mesh_registrar")
        if not self.upf_target_vm:        missing.append("upf_target_vm")
        if not self.mec_target_vm:        missing.append("mec_target_vm")
        if self.upf_to_mec_path is None:  missing.append("upf_to_mec_path")
        if self.upf_to_registrar_path is None: missing.append("upf_to_registrar_path")
        return missing