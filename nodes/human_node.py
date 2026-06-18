from graph.state import AgentState

def human_approval_node(state: AgentState):
    print ("\n 👤 🟡 HUMAN NODE 🟡\n")
    
    upf_vm_ip = state["grounding"].upf_target_vm.get("ip")
    mec_ip = state["grounding"].mec_target_vm.get("ip")

    if state["last_verification_result"]["n6_failed_count"] != 0:
        n6_status = state["last_verification_result"]["n6_route_status"]
        suggestion = f"Curl failed between {upf_vm_ip} and {mec_ip}\n\n Below is the traceroute between UPF and MEC:\n\n{n6_status}"
    else:
        suggestion = state["last_issue_resolve"]["suggest_for_human"]

    request_for_human = f"\nPlease fix the issues. \n\nSuggestion:\n{suggestion}\n\nType 'confirm' to re-verify deployment result:"
    while True:
        response = input(request_for_human).strip().lower()

        if response == "confirm":
            return {"approved": True}

        print("Invalid input. Please type 'confirm'")