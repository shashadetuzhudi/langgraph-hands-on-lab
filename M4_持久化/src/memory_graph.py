"""M4 公共小图：一个纯函数假聊天 Agent，用来观察 checkpointer 的线程记忆。

不调用真实 LLM / 网络：reply 节点根据 State 里的历史消息生成确定性回答，
这样可以把注意力集中在「checkpointer 如何保存/恢复 State」上。
"""

from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages


class ChatState(TypedDict, total=False):
    # add_messages：消息列表专用 reducer（按消息 id 合并/追加）
    messages: Annotated[list, add_messages]
    turns: int                  # 这个 thread 已完成的轮数（普通字段，覆盖为最新值）


def reply(state: ChatState) -> dict:
    """假 Agent：所有收到的用户消息都应出现在 state['messages'] 里（说明历史被恢复）。"""
    users = [m.content for m in state["messages"] if isinstance(m, HumanMessage)]
    turns = state.get("turns", 0) + 1
    previous = users[:-1]
    if previous:
        text = f"第 {turns} 轮收到「{users[-1]}」。我记得这个线程之前说过：{previous}"
    else:
        text = f"第 {turns} 轮收到「{users[-1]}」。这是本线程的第一句话。"
    return {"messages": [AIMessage(content=text)], "turns": turns}


def build_chat_graph(checkpointer=None):
    """编译带/不带 checkpointer 的小图。"""
    builder = StateGraph(ChatState)
    builder.add_node("reply", reply)
    builder.add_edge(START, "reply")
    builder.add_edge("reply", END)
    return builder.compile(checkpointer=checkpointer)


def summarize_messages(messages: list) -> list[str]:
    """把消息列表变成便于打印的 ['HumanMessage: ...', 'AIMessage: ...']。"""
    return [f"{type(m).__name__}: {m.content}" for m in messages]
