import asyncio
from graph.graph import graph
from graph.state import AgentState
from data_schema.grounding_context import GroundingContext

async def main():
    intent = {
    "plmn": {"mcc": "001", "mnc": "01"},
    "slices": [{"sst": 1, "sd": "010203"}],
    "data_network_name": "kubernetes",
    "is_anchor_upf": "yes",
    "target_vm_node": "upf1",
    "target_mec_node": "mec1",
    "transport_network": "tran1",
    "upf_pod_spec": {
        "replica": 1,
        "cpu_request": "500m",
        "cpu_limit": "500m",
        "mem_request": "2Gi",
        "mem_limit": "2Gi",
    },
}
    
    intent_dif = {
    "plmn": {"mcc": "001", "mnc": "01"},
    "slices": [{"sst": 1, "sd": "010203"}],
    "data_network_name": "kubernetes",
    "is_anchor_upf": "yes",
    "target_vm_node": "upf1",
    "target_mec_node": "mec2",
    "transport_network": "tran1",
    "upf_pod_spec": {
        "replica": 1,
        "cpu_request": "500m",
        "cpu_limit": "500m",
        "mem_request": "2Gi",
        "mem_limit": "2Gi",
    },
}
    
    initial_verification = {
            "pod_running_status": "",
            "pod_error_log": "",
            "upf_log_warning": [],
            "upf_log_register_smf": "",
            "n6_route_status": "",
            "n6_failed_count": 0
        }
    
    initial_plan = {
            "upf_nat_block": "",
            "upf_route_block": "",
            "intermediate_router_block": "",
            "forward_block_params": None,
            "nat_reason": "",
            "route_reason": "",
            "intermediate_router_reason": "",
            "upf_yaml_path": ""
        }
    
    initial_plan = {
            "upf_nat_block": "",
            "upf_route_block": "",
            "intermediate_router_block": "",
            "forward_block_params": None,
            "nat_reason": "",
            "route_reason": "",
            "intermediate_router_reason": "",
            "upf_yaml_path": ""
            #"upf_yaml_path": "output/upf-010203-192.168.122.50.yaml"
        }
    
    initial_resolve = {
            "is_tool_resolve_issue": "no",
            "suggest_for_human": ""
    }
    
    test_grounding = GroundingContext(
        slice_definition={
            "sd": "010203",
        },
        upf_target_vm={
            "ip": "192.168.122.50",
            "k8s_node_name": "upf1",
        },
        mec_target_vm={
            "ip": "192.168.122.110",
        },
        mec_service_cidr="10.96.0.0/12"

)

    # initial_state: AgentState = {
    #     "intent":                    intent,
    #     "messages":                  [],
    #     "grounding":                 test_grounding,
    #     "is_lacking_grounding_info": False,
    #     "lacking_grounding_fields":  None,
    #     "plan":                      initial_plan,
    #     "last_verification_result":  initial_verification,
    #     "last_issue_resolve":        initial_resolve,
    #     "reasoning_trace":           [],
    # }

    initial_state: AgentState = {
        "intent":                    intent_dif,
        "messages":                  [],
        "grounding":                 None,
        "is_lacking_grounding_info": False,
        "lacking_grounding_fields":  None,
        "plan":                      initial_plan,
        "last_verification_result":  initial_verification,
        "last_issue_resolve":        initial_resolve,
        "reasoning_trace":           [],
    }

    async for event in graph.astream_events(
        initial_state,
        version="v2",
    ):
        event_type = event["event"]

        if event_type not in {"on_tool_start", "on_tool_end"}:
            continue

        if event_type == "on_tool_start":
            print("\n=== TOOL CALL ===")
            print("Tool name:", event["name"])
            print("Args:", event["data"]["input"])

        elif event_type == "on_tool_end":
            output = str(event["data"]["output"])

            print("\n>>> TOOL RESULT <<<")
            print("Tool name:", event["name"])
            print("Output:", output[:100])


if __name__ == "__main__":
    asyncio.run(main())    