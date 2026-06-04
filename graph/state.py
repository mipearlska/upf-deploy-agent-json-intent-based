from typing import TypedDict, Optional, Annotated
from langgraph.graph import StateGraph, END
from langgraph.graph.message import add_messages
from langchain_core.messages import BaseMessage
from data_schema.grounding_context import GroundingContext

class AgentState(TypedDict):
    intent: dict                                              # DeploymentIntent input
    messages: Annotated[list[BaseMessage], add_messages]      # cumulative agent conversation
    grounding: Optional[GroundingContext]                     # filled by grounding_builder node
    is_lacking_grounding_info: bool                           # True if any field cannot be found
    lacking_grounding_fields: Optional[list[str]]             # which fields are missing, or None
    plan: Optional[dict]
    execution_attempts: int
    last_failure: Optional[dict]            # {"phase": "wait_pod_ready", "signature": "...", "logs": "..."}
    final_result: Optional[dict]
    reasoning_trace: list[str]