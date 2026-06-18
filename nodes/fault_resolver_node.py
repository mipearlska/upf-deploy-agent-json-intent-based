import json
import yaml
from typing import Optional
from pydantic import BaseModel, Field
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain.agents import create_agent
from graph.state import AgentState
from llm.llm import llm
from prompts.prompt_resolve import prompt_resolve

MCP_URL_FIX = "http://127.0.0.1:8002/mcp"

from pydantic import BaseModel, Field
from typing import Literal


class Resolver_Decision(BaseModel):
    is_tool_resolve_issue: Literal["yes", "no"] = Field(
        ..., description="If you call a tool from the provided tools to resolve the deployment issue, answer 'yes'. If no tool is suitable for solving the issue, answer 'no'"
    )
    called_tool_name: str = Field(..., description="If is_tool_resolve_issue = no, answer this field as an empty string . If is_tool_resolve_issue = yes, answer the name of the tool you call and the input parameters for that tool if required")
    human_suggestion: str = Field(..., description="If is_tool_resolve_issue = no, provide the issue summary and your suggestion to fix the deployment fault here. If is_tool_resolve_issue = yes, just answer this field as 'No human support required'")




async def resolve_node(state: AgentState) -> dict:
    """Single agent: explore and call possible MCP tools to resolve the UPF deployment issues. Asking for human support if no tools can resolve the problem."""
    print ("\n 🔧 🔴 ISSUE RESOLVER NODE 🔴\n")

    upf_yaml_path = f"output/{state["plan"]["upf_yaml_path"].split("/")[-1]}"

    with open(upf_yaml_path, "r", encoding="utf-8") as f:
        upf_yaml_content = f.read()

    upf_vm_ip = state["grounding"].upf_target_vm.get("ip")
    pod_status = "\n".join(state["last_verification_result"]["pod_running_status"])
    pod_log = state["last_verification_result"]["pod_error_log"]
    upf_registration_log = state["last_verification_result"]["upf_log_register_smf"]
    upf_warning_log = '\n'.join(state["last_verification_result"]["upf_log_warning"])

    if 'upf => {"running"' not in state["last_verification_result"]["pod_running_status"][0]:
        upf_registration_log = "There is no UPF log because UPF pod failed to initialize. Please fix the UPF pod initialization problem first"
        upf_warning_log = "There is no UPF log because UPF pod failed to initialize. Please fix the UPF pod initialization problem first"

    if "Fail to send registration request" in upf_warning_log:
        upf_registration_log = "UPF cannot reach the ETRI 5G Gateway Registration Function to register the UPF"

    if upf_registration_log == "":
        upf_registration_log = "UPF registered at the ETRI 5G Gateway Registration Function sucessfuly. However, UPF failed to reach the 5G SMF"

    print("✨ DEBUG RESOLVER NODE INPUT PROMPT:")
    print("***SMF registration:")
    print(upf_registration_log)
    print("***warning log:")
    print(upf_warning_log)

    prompt = prompt_resolve.format(
        upf_vm_ip=upf_vm_ip,
        upf_yaml_file=upf_yaml_content, 
        pod_status=pod_status, 
        pod_log=pod_log, 
        upf_registration_log=upf_registration_log, 
        upf_warning_log=upf_warning_log)
    

    mcp_client = MultiServerMCPClient({
        "fix_deployment_mcp": {"url": MCP_URL_FIX, "transport": "http"}
    })
    
    tools = await mcp_client.get_tools()
    
    agent = create_agent(llm, tools, response_format=Resolver_Decision)
    result = await agent.ainvoke({"messages": [("human", prompt)]})
    
    print("\n**********************************************")
    print("RESOVING UPF DEPLOYMENT ISSUE DECISION:")
    print(f"  is_tool_resolve_issue   : {result["structured_response"].is_tool_resolve_issue}")
    print(f"  Tool Called : {result["structured_response"].called_tool_name}")
    print(f"  Human Suggestion : {result["structured_response"].human_suggestion}")
    print("**********************************************\n")

    return {
        "last_issue_resolve": {
                    "is_tool_resolve_issue": result["structured_response"].is_tool_resolve_issue,
                    "suggest_for_human": result["structured_response"].human_suggestion,

                },
    }