"""M8 本地可观测性小工具：敏感信息脱敏 + 结构化 JSONL 日志（不依赖外部 tracing 服务）。"""
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
SECRET_RE = re.compile(r"(?i)(sk-[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._-]{8,}|(?:api[_-]?key|password|auth_code|token)\s*[:=]\s*[^\s,;]+)")


def redact_text(text: Any) -> str:
    """把文本里的邮箱/SK key/Bearer/字段.password=... 替换为占位符。"""
    s = str(text)
    s = EMAIL_RE.sub(lambda m: m.group(0)[:2] + "***@" + m.group(0).split("@", 1)[1], s)
    s = SECRET_RE.sub(lambda m: (m.group(1).split("=")[0].split(":")[0].strip() if any(x in m.group(1) for x in ("=", ":")) else "secret") + "=<REDACTED>", s)
    return s


def redact_obj(obj: Any) -> Any:
    """递归脱敏 dict/list/str。"""
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if any(x in str(k).lower() for x in ("api_key", "password", "auth_code", "token", "secret")):
                out[k] = "<REDACTED>"
            else:
                out[k] = redact_obj(v)
        return out
    if isinstance(obj, list):
        return [redact_obj(x) for x in obj]
    if isinstance(obj, str):
        return redact_text(obj)
    return obj


class JsonlLogger:
    """极简本地结构化日志：每行 JSON，带时间戳/事件名/脱敏后的字段；不打印到外部服务。"""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def log(self, event: str, **fields: Any) -> dict:
        record = {"ts": datetime.now().astimezone().isoformat(timespec="seconds"), "event": event, **redact_obj(fields)}
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        return record
