import asyncio
from graph.graph import graph
from graph.state import AgentState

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
    initial_state: AgentState = {
        "intent":                    intent,
        "messages":                  [],
        "grounding":                 None,
        "is_lacking_grounding_info": False,
        "lacking_grounding_fields":  None,
        "plan":                      None,
        "execution_attempts":        0,
        "last_failure":              None,
        "final_result":              None,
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