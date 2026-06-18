from langgraph.graph import StateGraph, START, END
from graph.state import AgentState
from nodes.discovery_node import discovery_node
from nodes.routing_config_node import routing_config_node
from nodes.final_node import final_node
from nodes.apply_node import apply_node
from nodes.verification_node import verification_node
from nodes.human_node import human_approval_node
from nodes.fault_resolver_node import resolve_node


def verification_router(state: AgentState) -> str:
    result = state["last_verification_result"]

    if (
        'upf => {"running"' not in result["pod_running_status"][0]
        or result["upf_log_register_smf"] == ""
    ):
        print("📡 NEXT NODE: RESOLVE - Pod not running OR Failed to register to SMF 📡")
        return "resolve"
    else:
        if result["n6_route_status"] == "Success":
            print("📡 NEXT NODE: FINAL - All verifications PASSED 📡")
            return "final"
        else:
            if result["n6_failed_count"] > 1:
                print("📡 NEXT NODE: HUMAN - Multiple times N6 verfication failed - Agent need human support 📡")
                return "human_approval"
            else:
                print("📡 NEXT NODE: ROUTING CONFIG - First N6 verification failed - Agent need to retry configure N6 routing 📡")
                return "routing_config"

def resolver_router(state: AgentState) -> str:
    result = state["last_issue_resolve"]

    if result["is_tool_resolve_issue"] == "yes":
        print("📡 NEXT NODE: APPLY - Available tool resolve the issue, now re-apply and re-verify 📡")
        return "apply"
    else:
        print("📡 NEXT NODE: HUMAN - Available tool CANNOT resolve the issue, provide suggestion for human 📡")
        return "human_approval"

builder = StateGraph(AgentState)
builder.add_node("discovery", discovery_node)
builder.add_node("routing_config", routing_config_node)
builder.add_node("apply", apply_node)
builder.add_node("verification", verification_node)
builder.add_node("resolve", resolve_node)
builder.add_node("human_approval", human_approval_node)
builder.add_node("final",     final_node)

builder.add_edge(START,       "discovery")
builder.add_edge("discovery", "routing_config")
builder.add_edge("routing_config", "apply")
builder.add_edge("apply", "verification")
# builder.add_edge(START, "verification")  # For testing, skip directly to verification step
builder.add_conditional_edges(
    "verification",
    verification_router,
    {
        "resolve": "resolve",
        "human_approval": "human_approval",
        "routing_config": "routing_config",
        "final": "final",
    },
)
builder.add_conditional_edges(
    "resolve",
    resolver_router,
    {
        "apply": "apply",
        "human_approval": "human_approval",
    },
)
builder.add_edge("human_approval", "verification")
builder.add_edge("final",     END)

graph = builder.compile()