"""M8 离线 pytest：流式 custom/updates/values 与本地结构化日志脱敏。

运行：cmd /c "run.cmd M8 -m pytest test_m8_stream_and_observability.py -q"
（或 .venv\\Scripts\\python.exe -m pytest M8_流式测试与可观测\\src\\test_m8_stream_and_observability.py -q）
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from observability import JsonlLogger, redact_obj, redact_text
from stream_pipeline import build_stream_graph


def test_custom_progress_events_order_and_progress():
    graph = build_stream_graph()
    events = [chunk for chunk in graph.stream({"city": "上海"}, stream_mode="custom")]
    assert [e["stage"] for e in events] == ["retrieving", "retrieving", "judging", "judging", "awaiting_approval", "sent"]
    progress = [e["progress"] for e in events]
    assert progress == sorted(progress)
    assert progress[0] == 0.1 and progress[-1] == 1.0
    assert "上海" in events[0]["message"]


def test_updates_stream_contains_each_node_partial_update():
    graph = build_stream_graph()
    updates = list(graph.stream({"city": "上海"}, stream_mode="updates"))
    node_names = [next(iter(chunk.keys())) for chunk in updates]
    assert node_names == ["retrieving", "judging", "awaiting_approval", "sent"]
    merged = {}
    for chunk in updates:
        for _node, partial in chunk.items():
            merged.update(partial)
    assert merged["weather"].startswith("上海：阵雨")
    assert "不适合户外跑步" in merged["verdict"]
    assert merged["status"] == "sent"
    assert "晨报已发送" in merged["result"]


def test_values_stream_returns_full_state_snapshots_and_final_state():
    graph = build_stream_graph()
    snapshots = list(graph.stream({"city": "上海"}, stream_mode="values"))
    assert len(snapshots) == 5
    assert snapshots[0] == {"city": "上海"}
    assert "weather" not in snapshots[0]
    assert snapshots[3]["status"] == "awaiting_approval"
    assert snapshots[4]["status"] == "sent"
    assert snapshots[4] == graph.invoke({"city": "上海"})


def test_redact_text_masks_email_and_secrets():
    text = "联系人 alice@example.test 使用 sk-abcdefghijklmnop password=my-secret Bearer abcdefgh12345678"
    red = redact_text(text)
    assert "alice@example.test" not in red
    assert "al***@example.test" in red
    assert "sk-abcdefghijklmnop" not in red
    assert "my-secret" not in red
    assert "abcdefgh12345678" not in red
    assert "<REDACTED>" in red


def test_jsonl_logger_redacts_nested_fields(tmp_path):
    log_path = tmp_path / "events.jsonl"
    logger = JsonlLogger(log_path)
    rec = logger.log("approval", user="alice@example.test", api_key="sk-1234567890abcdef",
                     nested={"city": "上海", "auth_code": "real-code", "contact": "bob@example.test"})
    raw = log_path.read_text(encoding="utf-8")
    assert "alice@example.test" not in raw and "bob@example.test" not in raw
    assert "sk-1234567890abcdef" not in raw and "real-code" not in raw
    saved = json.loads(raw.splitlines()[0])
    assert saved == rec
    assert saved["api_key"] == "<REDACTED>"
    assert saved["nested"]["auth_code"] == "<REDACTED>"
    assert saved["nested"]["city"] == "上海"


def test_redact_obj_keeps_non_sensitive_values():
    obj = {"city": "北京", "temp_c": 8, "note": "联系 test@example.test", "password": "pw"}
    out = redact_obj(obj)
    assert out["city"] == "北京" and out["temp_c"] == 8
    assert out["password"] == "<REDACTED>"
    assert "test@example.test" not in out["note"]
