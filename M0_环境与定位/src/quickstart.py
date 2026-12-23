# ============================================================================
# 官方 LangGraph Quickstart：计算器 Agent（Graph API 手写版）
#
#   来源：https://docs.langchain.com/oss/python/langgraph/quickstart.md
#   说明：本人手写的官方示例；唯一与官方不同的是“模型初始化”换成了自己的
#         OpenAI 兼容服务（qwen4-max），其余代码逻辑与官方一致。
#   运行：在项目根目录执行  cmd /c "run.cmd M0 quickstart.py"
#   预期：打印 4 条消息（Human → 带 tool_calls 的 AI → Tool → 最终 AI），
#         其中 ToolMessage 的内容为 7，最终 llm_calls 为 2。
#
#   阅读顺序就是代码从上到下的顺序：
#     0 读配置 → 1 连模型 → 2 定义工具 → 3 绑定工具 → 4 定义 State
#     → 5 模型节点 → 6 工具节点 → 7 路由函数 → 8 拼图并编译 → 9 调用打印
#   更详细的运行逻辑见同章《Quickstart运行逻辑说明.md》。
# ============================================================================


# ============================================================================
# 0. 准备：读本地配置
#    - 把项目根目录临时加入 sys.path，这样才能 import 到根目录的 common 包
#    - load_config() 从根目录 config.toml 读出 base_url / api_key / model / timeout
#    - 真实 key 只存在 config.toml（已 gitignore），不写进本文件
# ============================================================================
from langchain.chat_models import init_chat_model

import sys
from pathlib import Path

# 项目根目录 = 本文件所在 src 的上两级（换电脑/换目录也能用，不含任何本地绝对路径）
PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
from common.labconfig import load_config

cfg = load_config()


# ============================================================================
# 1. 连接自己的模型服务
#    官方原版这里是用 Anthropic（claude-sonnet-4-6 + ANTHROPIC_API_KEY），
#    我们换成自己的 OpenAI 兼容端点，所以必须显式指定 model_provider="openai"。
#
#    参数逐个看：
#      cfg.llm.model           模型名，例如 qwen4-max
#      model_provider="openai" 选用 langchain-openai 适配器（不是 anthropic！）
#      base_url=...            兼容端点地址，必须以 /v1 结尾（labconfig 会自动补齐）
#      api_key=...             从 config.toml 读取，不硬编码
#      timeout=...             单次请求超时秒数，来自 config.toml
#      temperature=0           尽量降低随机性（只是尽量，不保证逐字相同）
#
#    返回值 model 是一个 ChatOpenAI 实例；此时还没有发任何网络请求。
# ============================================================================
model = init_chat_model(
    cfg.llm.model,
    model_provider="openai",
    base_url=cfg.llm.base_url,
    api_key=cfg.llm.api_key,
    timeout=cfg.llm.timeout,
    temperature=0,
)


# ============================================================================
# 2. 定义工具（3 个纯函数：乘、加、除）
#
#    @tool 把普通 Python 函数包装成 LangChain 的 Tool 对象：
#      - 函数名        → 工具名（模型返回的 tool_call["name"] 就是它）
#      - 类型注解      → 参数 Schema（a: int, b: int 会被转成 JSON Schema）
#      - 文档字符串    → 工具描述（模型靠它判断什么时候该调用哪个工具）
#      - 函数体        → 真正的执行逻辑，只在 Host 调用 tool.invoke(...) 时才跑
#
#    注意 1：下面的英文 docstring 是官方原文，它不只是注释，而是“给模型看的说明书”，
#            改动它可能影响模型行为，所以保持原样。
#    注意 2：这里只是“定义”工具，模型此时还看不到它们，要等下一步 bind_tools。
# ============================================================================
from langchain.tools import tool

@tool
def multiply(a: int, b: int) -> int:
    """Multiply `a` and `b`.

    Args:
        a: First int
        b: Second int
    """
    return a * b

@tool
def add(a: int, b: int) -> int:
    """Adds `a` and `b`.

    Args:
        a: First int
        b: Second int
    """
    return a + b

@tool
def divide(a: int, b: int) -> float:
    """Divide `a` and `b`.

    Args:
        a: First int
        b: Second int
    """
    return a / b


# ============================================================================
# 3. 把工具“介绍”给模型，并准备执行时的查表字典
#
#    tools           传给 bind_tools 的工具列表（这里是 3 个）
#    tools_by_name   名字 → 真实 Tool 对象的字典；工具节点执行时按名字查表用
#    model_with_tools  绑定了工具 Schema 之后的模型；后面调模型都用它，而不是 model
#
#    关键认识：bind_tools 只是把工具 Schema 附带在请求里告诉模型“你有这些工具”，
#    并不会执行工具，也不会自动进入循环。循环和真正的执行都在后面自己写的图里。
# ============================================================================
tools = [add, multiply, divide]
tools_by_name = {tool.name: tool for tool in tools}
model_with_tools = model.bind_tools(tools)


# ============================================================================
# 4. 定义 State（整个图共享的状态 schema）
#
#    MessagesState 是一个 TypedDict 类型声明，描述 state 里有哪些字段：
#      messages:   消息列表。Annotated[..., operator.add] 表示带 reducer：
#                  节点返回的新 list 不会覆盖旧列表，而是“追加”到末尾。
#      llm_calls:  模型节点被调用的次数。没有 reducer，返回的值直接覆盖旧值。
#
#    AnyMessage 只是类型提示（HumanMessage / AIMessage / ToolMessage / SystemMessage
#    的联合类型），运行时不强制校验。
# ============================================================================
from langchain.messages import AnyMessage
from typing_extensions import TypedDict, Annotated
import operator

class MessagesState(TypedDict):
    messages: Annotated[list[AnyMessage], operator.add]
    llm_calls: int


# ============================================================================
# 5. 模型节点：调用一次模型，把返回的消息写回状态
#
#    - 节点函数的入参 state 是当前共享状态（一个 dict）。
#    - 节点只返回“要更新的字段”，不需要返回完整 state；框架负责合并。
#    - 这里返回 {"messages": [新AIMessage], "llm_calls": 旧值+1}：
#          messages 由 reducer 追加到历史末尾；
#          llm_calls 直接覆盖成新值。
#    - state.get('llm_calls', 0)：第一次进入时 state 里还没有这个键，用 0 兜底，
#      否则直接写 state['llm_calls'] + 1 会 KeyError。
#    - [SystemMessage(...)] + state["messages"]：临时拼出“系统提示 + 完整历史”
#      发给模型；SystemMessage 只是本次请求的一部分，不会被存进 state。
#    - model_with_tools.invoke(...) 同步调用模型，返回一条 AIMessage：
#          可能带 tool_calls（模型想调工具），也可能是最终自然语言回答。
# ============================================================================
from langchain.messages import SystemMessage

def llm_call(state: dict):
    """LLM decides whether to call a tool or not"""

    return {
        "messages": [
            model_with_tools.invoke(
                [
                    SystemMessage(
                        content="You are a helpful assistant tasked with performing arithmetic on a set of inputs."
                    )
                ]
                + state["messages"]
            )
        ],
        "llm_calls": state.get('llm_calls', 0) + 1
    }


# ============================================================================
# 6. 工具节点：真正执行模型“提议”的工具调用
#
#    - 模型节点刚执行完，所以 state["messages"][-1] 一定是那条 AIMessage；
#      它提议的调用在 .tool_calls 里，每项形如：
#          {"name": "add", "args": {"a": 3, "b": 4}, "id": "call_xxx", "type": "tool_call"}
#    - 按 name 在 tools_by_name 里查表 → 得到真实 Tool 对象 → tool.invoke(args) 执行
#      → 得到 observation（这里是数字 7）。
#    - 把结果包成 ToolMessage 回灌：tool_call_id 必须填模型给的那个 id，
#      模型下次看到这条 ToolMessage 时，才知道这是对哪一次调用的答复。
#    - 用 for 循环是因为一条 AIMessage 里可能同时有多个 tool_calls（并行提议）。
#    - 返回 {"messages": result}：由 reducer 追加进历史。
# ============================================================================
from langchain.messages import ToolMessage

def tool_node(state: dict):
    """Performs the tool call"""

    result = []
    for tool_call in state["messages"][-1].tool_calls:
        tool = tools_by_name[tool_call["name"]]
        observation = tool.invoke(tool_call["args"])
        result.append(ToolMessage(content=observation, tool_call_id=tool_call["id"]))
    return {"messages": result}


# ============================================================================
# 7. 路由函数：只看最后一条消息，决定下一步去哪个节点
#
#    - 这是一个普通函数，不是节点；它只做判断，不做模型调用、不执行工具。
#    - 最后一条消息有 tool_calls → 返回 "tool_node"（去执行工具）
#    - 最后一条消息没有 tool_calls → 返回 END（模型已给出最终回答，结束）
#    - 返回的字符串必须和后面 add_node 注册的节点名 / END 常量一致。
# ============================================================================
from typing import Literal
from langgraph.graph import StateGraph, START, END

def should_continue(state: MessagesState) -> Literal["tool_node", END]:
    """Decide if we should continue the loop or stop based upon whether the LLM made a tool call"""

    messages = state["messages"]
    last_message = messages[-1]

    # If the LLM makes a tool call, then perform an action
    if last_message.tool_calls:
        return "tool_node"

    # Otherwise, we stop (reply to the user)
    return END


# ============================================================================
# 8. 拼图并编译
#
#    - StateGraph(MessagesState)：创建一个以 MessagesState 为状态 schema 的构建器
#    - add_node("名字", 函数)：注册节点；名字就是边/路由里引用的字符串
#    - add_edge(START, "llm_call")：每次 invoke 都从模型节点开始
#    - add_conditional_edges("llm_call", should_continue, ["tool_node", END])：
#          模型节点执行完后调用 should_continue，按它的返回值去 tool_node 或 END；
#          第三个参数是允许的目标列表（帮助框架校验/画图）
#    - add_edge("tool_node", "llm_call")：工具节点执行完回到模型节点 → 形成循环
#    - compile()：校验图结构并生成可执行对象 agent；之后可以反复 invoke
#
#    整个图其实只有 2 个节点、3 条边（含 1 条条件边）；
#    “循环”不是 while 语句，而是 tool_node → llm_call 这条回边 + 条件出口 END。
# ============================================================================
# Build workflow
agent_builder = StateGraph(MessagesState)

# Add nodes
agent_builder.add_node("llm_call", llm_call)
agent_builder.add_node("tool_node", tool_node)

# Add edges to connect nodes
agent_builder.add_edge(START, "llm_call")
agent_builder.add_conditional_edges(
    "llm_call",
    should_continue,
    ["tool_node", END]
)
agent_builder.add_edge("tool_node", "llm_call")

# Compile the agent
agent = agent_builder.compile()


# ============================================================================
# 9. 调用并打印
#
#    - HumanMessage 是用户输入；invoke 的入参是“初始状态”，至少给 messages。
#      初始状态不用给 llm_calls，第一次进 llm_call 时 .get(..., 0) 会兜底成 1。
#    - agent.invoke(...) 是同步调用：从 START 一直执行到 END 才返回；
#      返回值是最终完整状态 dict（不再是最初传进去的那个 list）。
#    - 最终 messages 按时间顺序应有 4 条：
#        HumanMessage("Add 3 and 4.")
#        AIMessage(tool_calls=[add(a=3, b=4)])
#        ToolMessage("7", tool_call_id=...)
#        AIMessage(最终回答)
#      最终 llm_calls 应为 2（模型节点进了两次：一次提议工具，一次总结回答）。
#    - pretty_print() 逐条打印消息类型、正文和工具调用信息。
# ============================================================================
from langchain.messages import HumanMessage

messages = [HumanMessage(content="Add 3 and 4.")]
messages = agent.invoke({"messages": messages})
for m in messages["messages"]:
    m.pretty_print()
