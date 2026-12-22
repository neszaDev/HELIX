from typing import TYPE_CHECKING, Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.modules.agent import nodes
from app.modules.agent.state import AgentState

if TYPE_CHECKING:
    from app.modules.agent.service import AgentDeps


def build_graph(
    checkpointer: BaseCheckpointSaver[Any] | None = None,
) -> "CompiledStateGraph[AgentState, AgentDeps, AgentState, AgentState]":
    """agent → (tools → [approval] → agent)* → finalize. Limits are checked in the agent node.

    A write call goes through approval, which interrupts until a person decides; a rejection
    goes straight to finalize.
    """
    from app.modules.agent.service import AgentDeps

    g = StateGraph(AgentState, context_schema=AgentDeps)
    g.add_node("agent", nodes.agent)
    g.add_node("tools", nodes.tools)
    g.add_node("approval", nodes.approval)
    g.add_node("finalize", nodes.finalize)
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", nodes.route, {"tools": "tools", "finalize": "finalize"})
    g.add_conditional_edges("tools", nodes.after_tools, {"approval": "approval", "agent": "agent"})
    g.add_conditional_edges(
        "approval", nodes.after_approval, {"agent": "agent", "finalize": "finalize"}
    )
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer)
