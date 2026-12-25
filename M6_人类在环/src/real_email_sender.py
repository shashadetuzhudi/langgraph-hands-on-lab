"""M6 真实邮件发送：SMTP 发件与本地 .eml 发送器（测试/演练用）。

真实凭据只从根目录 config.toml 的 [email] 读取（本模块不打印/不落盘 password）。
config.example.toml 有模板；真实运行前请填：
  [email]
  smtp_host = "smtp.example.com"   # 实际填你的邮箱服务商 SMTP 主机（如 QQ 邮箱的 SMTP 服务器）
  smtp_port = 465
  use_ssl = true
  use_starttls = false
  from_addr = "your-email@example.com"
  to_addr = "your-email@example.com"   # 可省略，省略则默认发给 from_addr（即“发给我自己的邮箱”）
  password = "SMTP授权码（不是登录密码）"
  timeout = 30

注意：这里只实现“真实发送”；失败重试/持久幂等/崩溃恢复的最终 exactly-once 是 M7 的内容。
"""
import smtplib
import ssl
import time
import tomllib
import uuid
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = PROJECT_ROOT / "config.toml"


class EmailConfigError(RuntimeError):
    pass


@dataclass
class EmailSettings:
    smtp_host: str
    smtp_port: int
    from_addr: str
    to_addr: str
    password: str
    use_ssl: bool = True
    use_starttls: bool = False
    timeout: int = 30
    sender_name: str = "LangGraph Weather Mail Bot"


def load_email_settings(config_path: Path | str = CONFIG_PATH) -> EmailSettings:
    """从 config.toml 的 [email] 读取真实 SMTP 设置；缺配置/占位符时给出明确错误（不打印密码）。"""
    p = Path(config_path)
    if not p.exists():
        raise EmailConfigError(f"找不到配置文件：{p}")
    cfg = tomllib.loads(p.read_text(encoding="utf-8"))
    sec = cfg.get("email")
    if not isinstance(sec, dict):
        raise EmailConfigError(
            "config.toml 缺少 [email] 配置；请参考 config.example.toml 的 [email] 模板填写 smtp_host/smtp_port/"
            "from_addr/to_addr/password(授权码)。真实邮件发送需要你提供这些本地配置。"
        )
    def need(key: str) -> str:
        val = str(sec.get(key, "") or "").strip()
        if not val or val.startswith("<") or "<" in val or "你的" in val or "授权码" in val:
            raise EmailConfigError(f"[email].{key} 未配置或仍是占位符")
        return val

    from_addr = need("from_addr")
    password = need("password")
    smtp_host = need("smtp_host")
    to_addr = str(sec.get("to_addr", "") or "").strip() or from_addr
    if "<" in to_addr or "你的" in to_addr:
        raise EmailConfigError("[email].to_addr 仍是占位符")
    try:
        port = int(sec.get("smtp_port", 465))
        timeout = int(sec.get("timeout", 30))
    except (TypeError, ValueError) as exc:
        raise EmailConfigError("[email].smtp_port/timeout 必须是整数") from exc
    return EmailSettings(
        smtp_host=smtp_host,
        smtp_port=port,
        from_addr=from_addr,
        to_addr=to_addr,
        password=password,
        use_ssl=bool(sec.get("use_ssl", True)),
        use_starttls=bool(sec.get("use_starttls", False)),
        timeout=timeout,
        sender_name=str(sec.get("sender_name", "LangGraph Weather Mail Bot")),
    )


def _build_message(settings: EmailSettings, *, subject: str, body: str, draft_hash: str, idempotency_key: str) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = formataddr((settings.sender_name, settings.from_addr))
    msg["To"] = settings.to_addr
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(idstring=idempotency_key[:40], domain=settings.from_addr.split("@")[-1])
    msg["X-Idempotency-Key"] = idempotency_key
    msg["X-Draft-Hash"] = draft_hash
    msg.set_content(body)
    return msg


class SMTPSender:
    """真实 SMTP 发件器：只发给 [email].to_addr（默认等于 from_addr 自己的邮箱）。"""

    transport = "smtp"

    def __init__(self, settings: EmailSettings):
        self.settings = settings
        self.recipient = settings.to_addr

    def send(self, *, subject: str, body: str, draft_hash: str, idempotency_key: str) -> dict:
        msg = _build_message(self.settings, subject=subject, body=body, draft_hash=draft_hash, idempotency_key=idempotency_key)
        s = self.settings
        try:
            if s.use_ssl:
                with smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=s.timeout, context=ssl.create_default_context()) as server:
                    server.login(s.from_addr, s.password)
                    refused = server.send_message(msg)
                return {"ok": True, "transport": "smtp_ssl", "message_id": msg["Message-ID"], "refused": dict(refused or {})}
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=s.timeout) as server:
                server.ehlo()
                if s.use_starttls:
                    server.starttls(context=ssl.create_default_context())
                    server.ehlo()
                server.login(s.from_addr, s.password)
                refused = server.send_message(msg)
            return {"ok": True, "transport": "smtp_starttls" if s.use_starttls else "smtp", "message_id": msg["Message-ID"], "refused": dict(refused or {})}
        except Exception as exc:  # 真实投递错误交给上层如实报告；重试/幂等由 M7 补
            return {"ok": False, "transport": "smtp", "error": f"{type(exc).__name__}: {exc}"}


class LocalFileSender:
    """本地演练发送器：把邮件写成 .eml 文件（不联网、不真发），用于无 SMTP 配置时验证 chat/审批/策略。"""

    transport = "local_eml"

    def __init__(self, outbox_dir: Path | str, recipient: str = "demo-self@example.test", sender: str = "demo-bot@example.test"):
        self.outbox_dir = Path(outbox_dir)
        self.recipient = recipient
        self.from_addr = sender

    def send(self, *, subject: str, body: str, draft_hash: str, idempotency_key: str) -> dict:
        self.outbox_dir.mkdir(parents=True, exist_ok=True)
        msg = EmailMessage()
        msg["From"] = self.from_addr
        msg["To"] = self.recipient
        msg["Subject"] = subject
        msg["Date"] = formatdate(localtime=True)
        msg["Message-ID"] = make_msgid(idstring=idempotency_key[:40], domain="example.test")
        msg["X-Idempotency-Key"] = idempotency_key
        msg["X-Draft-Hash"] = draft_hash
        msg.set_content(body)
        path = self.outbox_dir / f"{idempotency_key}-{int(time.time()*1000)}-{uuid.uuid4().hex[:6]}.eml"
        path.write_bytes(msg.as_bytes())
        return {"ok": True, "transport": "local_eml", "message_id": msg["Message-ID"], "saved_path": str(path.relative_to(self.outbox_dir.parent.parent))}
