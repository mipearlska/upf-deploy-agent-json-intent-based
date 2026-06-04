from langgraph.graph import StateGraph, START, END
from graph.state import AgentState
from nodes.discovery_node import discovery_node
from nodes.routing_config_node import routing_config_node
from nodes.final_node import final_node
from nodes.apply_node import apply_node

builder = StateGraph(AgentState)
builder.add_node("discovery", discovery_node)
builder.add_node("routing_config", routing_config_node)
builder.add_node("apply", apply_node)
builder.add_node("final",     final_node)

builder.add_edge(START,       "discovery")
builder.add_edge("discovery", "routing_config")
builder.add_edge("routing_config", "apply")
builder.add_edge("apply", "final")
builder.add_edge("final",     END)

graph = builder.compile()