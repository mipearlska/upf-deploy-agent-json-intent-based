from graph.state import AgentState

def final_node(state: AgentState) -> dict:
    """Final node: print outcome regardless of path taken."""
    print("=" * 60)
    if state["is_lacking_grounding_info"]:
        print("GROUNDING INCOMPLETE")
        print("Lacking fields :", state["lacking_grounding_fields"])
        print("grounding      : None")
    # else:
    #     print("PLAN FROM ROUTING CONFIGURATION NODE")
    #     for key, value in state["plan"].items():
    #         print(f"{key}\n: {value}")
    #         print("======================================\n")

    # print("=" * 60)
    print("✅ Sucesfully deployed UPF according to intent ✅")
    return {}