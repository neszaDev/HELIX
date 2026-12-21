from typing import TYPE_CHECKING

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.modules.agent import nodes
from app.modules.agent.state import AgentState

if TYPE_CHECKING:
    from app.modules.agent.service import AgentDeps


def build_graph() -> "CompiledStateGraph[AgentState, AgentDeps, AgentState, AgentState]":
    """agent → (tools → agent)* → finalize. Limits are checked in the agent node."""
    from app.modules.agent.service import AgentDeps

    g = StateGraph(AgentState, context_schema=AgentDeps)
    g.add_node("agent", nodes.agent)
    g.add_node("tools", nodes.tools)
    g.add_node("finalize", nodes.finalize)
    g.add_edge(START, "agent")
    g.add_conditional_edges("agent", nodes.route, {"tools": "tools", "finalize": "finalize"})
    g.add_edge("tools", "agent")
    g.add_edge("finalize", END)
    return g.compile()
