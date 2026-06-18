import json
from typing import Optional
from pydantic import BaseModel, Field
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain.agents import create_agent
from data_schema.grounding_context import GroundingContext
from data_schema.network_path import NetworkPathInfo
from graph.state import AgentState
from llm.llm import llm
from prompts.prompt_discovery import prompt_discovery

MCP_URL_5G = "http://127.0.0.1:8000/mcp"

class NetworkHop(BaseModel):
    src_ip: str
    l3_network: str
    next_hop: dict

class GroundingContextPydantic(BaseModel):
    plmn_id: dict = Field(description="PLMN identifier {mcc, mnc}")
    slice_definition: dict = Field(description="Network slice {sst, sd}")
    dnn_definition: dict = Field(description="Data network {name, ue_cidr} — ue_cidr is the UE IP allocation block")
    mesh_registrar: dict = Field(description="5G Network function registration gateway IP")
    upf_target_vm: dict = Field(description="Target VM for UPF deployment {ip, k8s_node_name}")
    mec_target_vm: dict = Field(description="Target VM for MEC deployment {ip} ")
    mec_service_cidr: str = Field(description="the Kubernetes Service CIDR of the target MEC node")
    upf_to_mec_path: list[NetworkHop] = Field(description="Network path from upf_target_vm to mec_target_vm, as a list of hops with src_ip, l3_network, and next_hop info")
    upf_to_registrar_path: list[NetworkHop] = Field(description="Network path from upf_target_vm to 5G network function registration gateway IP, as a list of hops with src_ip, l3_network, and next_hop info")
    deployment_name: str = Field(description="Name for the UPF deployment, format as \"upf-<sd>-<upf_vm_ip>\"")
    is_anchor: str = Field(description="Whether the UPF to be deployed is an anchor UPF")
    upfgtp_ip: str = Field(description="the IP address that the UPF will use for its GTP-U interface")
    cpu_request: str = Field(description="CPU requested for the UPF deployment")
    cpu_limit: str = Field(description="CPU limit for the UPF deployment")
    mem_request: str = Field(description="Memory requested for the UPF deployment")
    mem_limit: str = Field(description="Memory limit for the UPF deployment")
    tran_interface: str = Field(description="Network interface name for the transport network, provided in intent as \"tran_interface\"")

class DiscoveryAnswer(BaseModel):
    is_lacking_grounding_info: bool = Field(
        description="True if any required GroundingContext field cannot be determined."
    )
    lacking_grounding_fields: Optional[list[str]] = Field(
        default=None,
        description="Field names that could not be determined. None if all fields are found."
    )
    grounding_context: Optional[GroundingContextPydantic] = Field(
        default=None,
        description="Fully populated GroundingContext. None if is_lacking_grounding_info is True."
    )

async def discovery_node(state: AgentState) -> dict:
    """Single agent: calls MCP tools to gather all GroundingContext fields,
    then answers with a nested DiscoveryAnswer containing the full GroundingContext."""

    print("\n🔍 🟢 DISCOVERY NODE 🟢")

    mcp_client = MultiServerMCPClient({
        "5g_mcp": {"url": MCP_URL_5G, "transport": "streamable_http"}
    })
    
    tools = await mcp_client.get_tools()

    agent = create_agent(llm, tools, system_prompt=prompt_discovery, response_format=DiscoveryAnswer)
    result = await agent.ainvoke({"messages": [("human", "Intent: " + json.dumps(state["intent"]))]})

    replied_grounding = GroundingContext(**result["structured_response"].grounding_context.model_dump())
    replied_grounding.upf_to_mec_path = [NetworkPathInfo(**hop.model_dump()) for hop in result["structured_response"].grounding_context.upf_to_mec_path]
    replied_grounding.upf_to_registrar_path = [NetworkPathInfo(**hop.model_dump()) for hop in result["structured_response"].grounding_context.upf_to_registrar_path]
    

    g = replied_grounding
    print("\n**********************************************")
    print("GROUNDING INFO")
    print(f"  is_complete()    : {g.is_complete()}")
    print(f"  missing_fields() : {g.missing_fields()}")
    print(f"  deployment_name  : {g.deployment_name}")
    print(f"  plmn_id          : {g.plmn_id}")
    print(f"  slice_definition : {g.slice_definition}")
    print(f"  dnn_definition   : {g.dnn_definition}")
    print(f"  mesh_registrar   : {g.mesh_registrar}")
    print(f"  upf_target_vm    : {g.upf_target_vm}")
    print(f"  mec_target_vm    : {g.mec_target_vm}")
    print(f"  mec_service_cidr : {g.mec_service_cidr}")
    print(f"  upf_to_mec_path  : {g.upf_to_mec_path}")
    print(f"  upf_to_registrar : {g.upf_to_registrar_path}")
    print(f"  is_anchor        : {g.is_anchor}")
    print(f"  upfgtp_ip        : {g.upfgtp_ip}")
    print(f"  cpu_request      : {g.cpu_request}")
    print(f"  cpu_limit        : {g.cpu_limit}")
    print(f"  mem_request      : {g.mem_request}")
    print(f"  mem_limit        : {g.mem_limit}")
    print(f"  tran_interface   : {g.tran_interface}")
    print(f"  route_next_hop   : {g.route_next_hop}")
    print("**********************************************\n")

    return {
        "messages":                  result["messages"],
        "is_lacking_grounding_info": result["structured_response"].is_lacking_grounding_info,
        "lacking_grounding_fields":  result["structured_response"].lacking_grounding_fields,
        "grounding":                 replied_grounding,
    }