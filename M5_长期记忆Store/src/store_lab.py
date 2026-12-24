"""M5 长期记忆 Store 实验核心：跨 thread 的用户偏好、来源与确认、候选不可信、可删除。

角色分工（对应 M4 学的区别）：
  - Checkpointer：按 thread_id 保存当前会话的图状态（短期记忆）；
  - Store：按命名空间 (user_id, "preferences") 保存跨 thread / 跨会话的长期偏好；
           又用 (user_id, "candidates") 暂存不可信的外部候选，未经用户确认绝不升级为长期偏好。

记忆记录（preferences / profile）字段：
  default_city            默认查询城市
  acceptable_temp_c       可接受温度范围，如 [10, 28]
  likes_outdoor_running   是否喜欢户外跑步
  source                  来源（user_explicit_message / user_confirmed_candidate:...）
  updated_at              更新时间（ISO 时间）
  confirmation_status     confirmed_by_user / unconfirmed_candidate

图（通过 State 的 action 路由到对应节点；全部是确定性纯函数，不调用 LLM）：
  START --choose_action--> save_explicit | stage_external | confirm_candidate | read | delete_preferences --> END

节点里通过 langgraph.config.get_store() 取得编译时传入的 Store（compile(store=...)）。
"""

from datetime import datetime
from typing import Any, Literal, TypedDict

from langgraph.config import get_store
from langgraph.graph import END, START, StateGraph

PROFILE_KEY = "profile"
PREFS_NAMESPACE = "preferences"
CANDIDATES_NAMESPACE = "candidates"
PREF_FIELDS = ("default_city", "acceptable_temp_c", "likes_outdoor_running")


def now_iso() -> str:
    """带本地时区的 ISO 时间字符串（用于来源/更新时间审计）。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


class MemoryState(TypedDict, total=False):
    action: Literal["save_explicit", "stage_external", "confirm_candidate", "read", "delete_preferences"]
    user_id: str                              # Store 命名空间第一段：哪个用户
    preference: dict[str, Any]                # 用户明确给出的偏好字段（结构化输入）
    report: dict[str, Any]                    # 外部不可信报告的提议字段（含 raw_claim 原文）
    candidate_id: str                         # 候选记忆 id，确认/查看时用
    retrieved: dict[str, Any] | None          # 读/写/确认后的偏好记录
    candidate: dict[str, Any] | None          # stage_external 后的候选记录
    reply: str                                # 给用户/调用方的中文说明


def _profile_from(preference: dict[str, Any], *, source: str, status: str) -> dict[str, Any]:
    """把偏好字段补全为带来源、更新时间、确认状态的长期记录。"""
    return {
        "default_city": preference.get("default_city"),
        "acceptable_temp_c": preference.get("acceptable_temp_c"),
        "likes_outdoor_running": preference.get("likes_outdoor_running"),
        "source": source,
        "updated_at": now_iso(),
        "confirmation_status": status,
    }


def save_explicit(state: MemoryState) -> dict[str, Any]:
    """用户明确说出偏好（受信来源）→ 直接写入长期偏好，状态 confirmed_by_user。

    本例用结构化 preference 模拟“可信解析后的用户陈述”；真实应用可从表单/用户显式操作/可信抽取得到。
    """
    store = get_store()
    user_id = state["user_id"]
    preference = dict(state.get("preference") or {})
    missing = [k for k in PREF_FIELDS if k not in preference]
    if missing:
        raise ValueError("用户显式偏好缺少字段：" + "、".join(missing))
    profile = _profile_from(preference, source="user_explicit_message", status="confirmed_by_user")
    store.put((user_id, PREFS_NAMESPACE), PROFILE_KEY, profile)
    return {"retrieved": profile, "reply": f"已记住 {user_id} 的长期偏好（来源：用户明确陈述）。"}


def stage_external(state: MemoryState) -> dict[str, Any]:
    """外部报告/模型推断等不可信来源 → 只写入 candidates 命名空间，绝不自动改 preferences。"""
    store = get_store()
    user_id = state["user_id"]
    report = dict(state.get("report") or {})
    candidate_id = state.get("candidate_id") or report.get("candidate_id") or "report-001"
    proposed = {k: report[k] for k in PREF_FIELDS if k in report}
    candidate = {
        "proposed": proposed,
        "source": "external_report_untrusted",
        "received_at": now_iso(),
        "confirmation_status": "unconfirmed_candidate",
        "raw_claim": str(report.get("raw_claim", "")),
    }
    store.put((user_id, CANDIDATES_NAMESPACE), candidate_id, candidate)
    return {
        "candidate": candidate,
        "reply": f"外部报告已登记为候选 {candidate_id}（unconfirmed）；未修改 {user_id} 的长期偏好，需用户明确确认。",
    }


def confirm_candidate(state: MemoryState) -> dict[str, Any]:
    """用户明确确认某个候选 → 才写入长期偏好并移除候选，记录来源链。

    真实应用中这一动作应来自受信的用户确认界面/审批节点（M6），不能由不可信文本或模型自行触发。
    """
    store = get_store()
    user_id = state["user_id"]
    candidate_id = state.get("candidate_id") or ""
    item = store.get((user_id, CANDIDATES_NAMESPACE), candidate_id)
    if item is None:
        return {"retrieved": None, "reply": f"未找到候选 {candidate_id}，长期偏好未改变。"}
    candidate = dict(item.value)
    profile = _profile_from(
        dict(candidate.get("proposed") or {}),
        source=f"user_confirmed_candidate:{candidate_id} (origin={candidate.get('source')})",
        status="confirmed_by_user",
    )
    store.put((user_id, PREFS_NAMESPACE), PROFILE_KEY, profile)
    store.delete((user_id, CANDIDATES_NAMESPACE), candidate_id)
    return {"retrieved": profile, "reply": f"用户已明确确认候选 {candidate_id}，已写入长期偏好并移除候选。"}


def read_preferences(state: MemoryState) -> dict[str, Any]:
    """按命名空间 (user_id, 'preferences') 精确读取长期偏好；读不到就是没有，不猜。"""
    store = get_store()
    user_id = state["user_id"]
    item = store.get((user_id, PREFS_NAMESPACE), PROFILE_KEY)
    value = dict(item.value) if item is not None else None
    if value is None:
        reply = f"{user_id} 暂无已确认的长期偏好。"
    else:
        reply = f"{user_id} 的长期偏好：默认城市 {value.get('default_city')}，可接受温度 {value.get('acceptable_temp_c')}，喜欢户外跑步={value.get('likes_outdoor_running')}。"
    return {"retrieved": value, "reply": reply}


def delete_preferences(state: MemoryState) -> dict[str, Any]:
    """用户要求忘记偏好 → 删除长期记录（可删除权；Store 不会自动管理生命周期）。"""
    store = get_store()
    user_id = state["user_id"]
    store.delete((user_id, PREFS_NAMESPACE), PROFILE_KEY)
    print(store)
    return {"retrieved": None, "reply": f"已删除 {user_id} 的长期偏好。"}


NODE_NAMES = ("save_explicit", "stage_external", "confirm_candidate", "read", "delete_preferences")


def choose_action(state: MemoryState) -> str:
    """条件边路由函数：只读 action 字段，返回对应节点名。"""
    action = state.get("action")
    if action not in NODE_NAMES:
        raise ValueError(f"未知 action：{action!r}，可用：{NODE_NAMES}")
    return action


def build_store_graph(checkpointer=None, store=None):
    """编译图：同时挂 checkpointer（thread 状态）与 store（跨 thread 长期数据）。

    节点内用 get_store() 访问这里传入的 store。两者可同时挂载，各司其职。
    """
    builder = StateGraph(MemoryState)
    builder.add_node("save_explicit", save_explicit)
    builder.add_node("stage_external", stage_external)
    builder.add_node("confirm_candidate", confirm_candidate)
    builder.add_node("read", read_preferences)
    builder.add_node("delete_preferences", delete_preferences)
    builder.add_conditional_edges(START, choose_action, list(NODE_NAMES))
    for name in NODE_NAMES:
        builder.add_edge(name, END)
    return builder.compile(checkpointer=checkpointer, store=store)
