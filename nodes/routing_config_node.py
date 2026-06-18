import json
from typing import Optional
from pydantic import BaseModel, Field
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain.agents import create_agent
from data_schema.grounding_context import GroundingContext
from data_schema.network_path import NetworkPathInfo
from graph.state import AgentState
from llm.llm import llm
from prompts.prompt_routing_config import prompt_routing

MCP_URL_ROUTING = "http://127.0.0.1:8001/mcp"

from pydantic import BaseModel, Field
from typing import Literal


class Forward_Block_Params(BaseModel):
    upf_interface: str  # router interface connected to the UPF VM subnet
    mec_interface: str  # router interface connected to the MEC VM subnet
    upf_subnet: str     # UPF VM subnet CIDR


class RequiredNetworkConfiguration(BaseModel):
    nat_block: Literal["none", "nat_block_standard"] = Field(
        ..., description="Decides if NAT configuration at UPF is needed for helping returned packets from MEC service to reach the UE network"
    )
    route_block: Literal["route_block_same_l3", "route_block_different_l3_via_intermediate_router"] = Field(
        ..., description="Selects how to route MEC Service CIDR traffic from the UPF: 'route_block_same_l3' adds an explicit route via the MEC VM IP when both are on the same L3 subnet; 'route_block_different_l3_via_intermediate_router' only removes the upfgtp dev route and relies on the default route when an intermediate router separates the two subnets"
    )
    intermediate_router_block: Literal["none", "intermediate_router_forward_block"] = Field(
        ..., description="Selects whether the intermediate router needs iptables FORWARD rules to pass traffic between the UPF network and the MEC network; use 'intermediate_router_forward_block' only when route_block is 'route_block_different_l3_via_intermediate_router', otherwise 'none'"
    )
    forward_block_params: Forward_Block_Params
    nat_reason: str = Field(..., description="reason for nat_block decision. Limit 1 reason sentence")
    route_reason: str = Field(..., description="reason for route_block decision. Limit 1 reason sentence")
    intermediate_router_reason: str = Field(..., description="reason for intermediate_router_block decision. Limit 1 reason sentence")



async def routing_config_node(state: AgentState) -> dict:
    """Single agent: calls MCP tools to determine necessary routing configuration at UPF and possible intermediate routers."""

    print("\n🔗 🟢 ROUTING CONFIGURATION NODE 🟢")

    grounding = state["grounding"]
    mcp_client = MultiServerMCPClient({
        "routing_info_mcp": {"url": MCP_URL_ROUTING, "transport": "http"}
    })
    
    tools = await mcp_client.get_tools()

    from pathlib import Path
    TEMPLATES_DIR = Path("jinja_templates")
    SNIPPET_DIR   = TEMPLATES_DIR / "snippet"

    route_same_l3_tmpl  = (SNIPPET_DIR / "route_block_same_l3.sh.j2").read_text()
    route_diff_l3_tmpl  = (SNIPPET_DIR / "route_block_different_l3_via_intermediate_router.sh.j2").read_text()
    nat_block_tmpl      = (SNIPPET_DIR / "nat_block_standard.sh.j2").read_text()
    forward_block_tmpl  = (SNIPPET_DIR / "intermediate_router_forward_block.sh.j2").read_text()

    ue_cidr = grounding.dnn_definition.get("ue_cidr")
    upf_vm_ip = grounding.upf_target_vm.get("ip")
    mec_vm_ip = grounding.mec_target_vm.get("ip")
    mec_service_cidr = grounding.mec_service_cidr
    upf_to_mec_path = grounding.upf_to_mec_path

    path_to_string = "\n".join([f"- From {hop.src_ip} to {hop.l3_network} via node that has {len(hop.next_hop['ip_list'])} network interface(s)/IP(s): {', '.join(hop.next_hop['ip_list'])} (router: {hop.next_hop['is_router']})" for hop in upf_to_mec_path])
    path_info_input = """
UE, UPF and MEC service IP information: 
- UPF VM IP is {upf_vm_ip}, UPF is deployed as a pod in this machine. It uses the host network, so it has the same IP as the host machine. 
- UE packet arrived at upfgtp interface of the UPF, UE and the upfgtp interface are in a different network {ue_cidr}.
- The MEC VM IP is {mec_vm_ip}. The service is deployed as a Kubernetes pod in this machine. It subnet is {mec_service_cidr}.
(Note: 
* If the service MEC IP is inside the service subnet, it means that the service is exposed via NodePort. 
* If the service MEC IP is outside the service subnet, it means that the service is exposed via ClusterIP. ClusterIP subnet is internal network of MEC node only.
)

The network path from UPF to MEC VM is as follows:
{path_to_string}
"""
    network_path_input = path_info_input.format(upf_vm_ip=upf_vm_ip, mec_vm_ip=mec_vm_ip, mec_service_cidr=mec_service_cidr, path_to_string=path_to_string, ue_cidr=ue_cidr)
    prompt = prompt_routing.format(
        route_same_l3_tmpl=route_same_l3_tmpl, 
        route_diff_l3_tmpl=route_diff_l3_tmpl, 
        nat_block_tmpl=nat_block_tmpl, 
        forward_block_tmpl=forward_block_tmpl, 
        input=network_path_input)
    
    agent = create_agent(llm, tools, response_format=RequiredNetworkConfiguration)
    result = await agent.ainvoke({"messages": [("human", prompt)]})
    
    print("\n**********************************************")
    print("ROUTING CONFIGURATION DECISION FOR UPF:")
    print(f"  upf_nat_block   : {result["structured_response"].nat_block}")
    print(f"  upf_route_block : {result["structured_response"].route_block}")
    print(f"  intermediate_router_block : {result["structured_response"].intermediate_router_block}")
    print(f"  forward_block_params : {result["structured_response"].forward_block_params}")
    print(f"  nat_reason : {result["structured_response"].nat_reason}")
    print(f"  route_reason : {result["structured_response"].route_reason}")
    print(f"  intermediate_router_reason : {result["structured_response"].intermediate_router_reason}")
    print("**********************************************\n")

    return {
        "plan": {
                    **state["plan"],
                    "upf_nat_block": result["structured_response"].nat_block,
                    "upf_route_block": result["structured_response"].route_block,
                    "intermediate_router_block": result["structured_response"].intermediate_router_block,
                    "forward_block_params": result["structured_response"].forward_block_params,
                    "nat_reason": result["structured_response"].nat_reason,
                    "route_reason": result["structured_response"].route_reason,
                    "intermediate_router_reason": result["structured_response"].intermediate_router_reason,
                },
    }