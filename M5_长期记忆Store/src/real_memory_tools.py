"""M5 真实 LLM 实战的长期记忆工具：模型只能读取偏好 / 提交「未确认候选」，不能直接写长期偏好。

安全设计：
  - 工具按当前受信 user_id 构造（闭包），模型无法指定别人 user_id 越权读取/写入；
  - `read_my_preferences` 只读 (user_id, "preferences")/profile（已确认的长期偏好）；
  - `propose_preference_candidate` 只写 (user_id, "candidates")/<新id>，状态 unconfirmed_candidate；
    即使模型被外部文本诱导，也不能直接修改 preferences；
  - 只有受信的宿主代码/用户确认（确认动作不在模型工具列表里）才调用 confirm_candidate_as_trusted_user，
    将其升级为 confirmed_by_user 并保留来源链、删除候选。
Store 由 InjectedStore 注入，不出现在给模型看的工具参数 schema 中。
"""
import json
import uuid
from typing import Annotated, Any

from langchain.tools import InjectedStore, tool

from store_lab import CANDIDATES_NAMESPACE, PREF_FIELDS, PREFS_NAMESPACE, PROFILE_KEY, now_iso


def build_memory_tools(user_id: str):
    """为受信 user_id 生成记忆工具；store 由 create_agent(store=...) 自动注入。"""

    @tool
    def read_my_preferences(store: Annotated[Any, InjectedStore()]) -> str:
        """读取当前已登录用户的长期偏好（默认城市、可接受温度范围、是否喜欢户外跑步）。

        只返回已确认的长期偏好；没有则 found=false。回答涉及用户长期偏好/默认城市时必须先调用本工具。
        """
        item = store.get((user_id, PREFS_NAMESPACE), PROFILE_KEY)
        if item is None:
            return json.dumps({"found": False, "profile": None}, ensure_ascii=False)
        return json.dumps({"found": True, "profile": dict(item.value)}, ensure_ascii=False)

    @tool
    def propose_preference_candidate(
        store: Annotated[Any, InjectedStore()],
        default_city: str | None = None,
        acceptable_temp_min_c: float | None = None,
        acceptable_temp_max_c: float | None = None,
        likes_outdoor_running: bool | None = None,
        reason: str = "",
    ) -> str:
        """把用户的长期偏好提议登记为【未确认候选】，不会修改已确认的长期偏好。

        用户明确要求记住或以后默认时使用；也可记录你从对话中提取的偏好提议。
        可提供：default_city（中文城市名）、acceptable_temp_min_c/acceptable_temp_max_c（℃）、
        likes_outdoor_running（bool）；reason 填依据/用户原话摘要。需等待用户在受信界面明确确认后才生效。
        """
        proposed: dict[str, Any] = {}
        if default_city is not None and default_city.strip():
            proposed["default_city"] = default_city.strip()
        if acceptable_temp_min_c is not None or acceptable_temp_max_c is not None:
            if acceptable_temp_min_c is None or acceptable_temp_max_c is None:
                return json.dumps({"ok": False, "error": "温度范围需同时提供最低和最高温"}, ensure_ascii=False)
            if acceptable_temp_min_c > acceptable_temp_max_c:
                return json.dumps({"ok": False, "error": "最低温不能高于最高温"}, ensure_ascii=False)
            proposed["acceptable_temp_c"] = [acceptable_temp_min_c, acceptable_temp_max_c]
        if likes_outdoor_running is not None:
            proposed["likes_outdoor_running"] = bool(likes_outdoor_running)
        if not proposed:
            return json.dumps({"ok": False, "error": "没有提供任何可登记的偏好字段"}, ensure_ascii=False)

        candidate_id = f"cand-{uuid.uuid4().hex[:8]}"
        candidate = {
            "proposed": proposed,
            "source": "model_proposed_from_user_message",
            "received_at": now_iso(),
            "confirmation_status": "unconfirmed_candidate",
            "raw_claim": reason or "",
        }
        store.put((user_id, CANDIDATES_NAMESPACE), candidate_id, candidate)
        return json.dumps({
            "ok": True,
            "candidate_id": candidate_id,
            "status": "unconfirmed_candidate",
            "proposed": proposed,
            "note": "仅登记为未确认候选，未修改长期偏好；需要用户在受信界面明确确认后才生效。",
        }, ensure_ascii=False)

    return [read_my_preferences, propose_preference_candidate]


def list_candidates(store, user_id: str) -> list[tuple[str, dict]]:
    """列出该用户待确认候选（宿主/ CLI 用，不交给模型工具）。"""
    items = store.search((user_id, CANDIDATES_NAMESPACE))
    return [(item.key, dict(item.value)) for item in items]


def confirm_candidate_as_trusted_user(store, user_id: str, candidate_id: str) -> dict | None:
    """受信宿主/用户界面确认动作（不在模型工具列表里）：候选升级为长期偏好并删除候选。

    真实产品应由受保护的用户确认界面/审批节点（M6 interrupt）调用；演示脚本在宿主代码里调用。
    部分字段候选会与已有偏好合并；来源链保留 candidate id 与 origin。
    """
    item = store.get((user_id, CANDIDATES_NAMESPACE), candidate_id)
    if item is None:
        return None
    candidate = dict(item.value)
    proposed = dict(candidate.get("proposed") or {})

    existing_item = store.get((user_id, PREFS_NAMESPACE), PROFILE_KEY)
    existing = dict(existing_item.value) if existing_item is not None else {}
    merged = {k: existing.get(k) for k in PREF_FIELDS}
    merged.update({k: v for k, v in proposed.items() if k in PREF_FIELDS})

    profile = {
        "default_city": merged.get("default_city"),
        "acceptable_temp_c": merged.get("acceptable_temp_c"),
        "likes_outdoor_running": merged.get("likes_outdoor_running"),
        "source": f"user_confirmed_candidate:{candidate_id} (origin={candidate.get('source')})",
        "updated_at": now_iso(),
        "confirmation_status": "confirmed_by_user",
    }
    store.put((user_id, PREFS_NAMESPACE), PROFILE_KEY, profile)
    store.delete((user_id, CANDIDATES_NAMESPACE), candidate_id)
    return profile
