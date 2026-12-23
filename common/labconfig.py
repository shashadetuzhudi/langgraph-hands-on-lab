"""读取本地实验配置（云端 LLM、真实和风天气 API），并保证 key 不出现在任何输出里。

配置文件查找顺序：
    1. 显式传入的 path
    2. 环境变量 LANGGRAPH_LAB_CONFIG
    3. 项目根目录 config.toml

设计要点（对应路线图 M0「不要把真实 key 写进代码/日志/Git」）：
    - key 只存在内存对象里；__repr__ / to_safe_dict() / describe() 一律脱敏。
    - 章节脚本打印配置时只能用 describe() 或 to_safe_dict()。
"""
from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


class ConfigError(RuntimeError):
    """配置缺失或格式错误。"""


def _mask(value: str) -> str:
    """对外展示时完全隐藏：不透露前缀、后缀或长度（公开日志/笔记更安全）。"""
    return "<REDACTED>" if value else "<empty>"


def _mask_endpoint(value: str) -> str:
    """端点地址（模型 base_url、和风天气专属 api_host）同样视为敏感配置，展示时隐藏。"""
    return "<REDACTED>" if value else "<empty>"


@dataclass(frozen=True)
class LlmSettings:
    base_url: str
    api_key: str
    model: str
    timeout: float = 60.0

    def to_safe_dict(self) -> dict:
        """可安全写进日志/文档的形状。"""
        return {
            "base_url": _mask_endpoint(self.base_url),
            "api_key": _mask(self.api_key),
            "model": self.model,
            "timeout": self.timeout,
        }

    def describe(self) -> str:
        return (
            f"base_url = {_mask_endpoint(self.base_url)}\n"
            f"model    = {self.model}\n"
            f"api_key  = {_mask(self.api_key)}\n"
            f"timeout  = {self.timeout}s"
        )


@dataclass(frozen=True)
class WeatherSettings:
    """真实和风天气 API 配置（[qweather] 段）。"""

    api_key: str
    api_host: str
    timeout: float = 15.0
    trust_env: bool = False

    def to_safe_dict(self) -> dict:
        return {
            "api_host": _mask_endpoint(self.api_host),
            "api_key": _mask(self.api_key),
            "timeout": self.timeout,
            "trust_env": self.trust_env,
        }

    def describe(self) -> str:
        return (
            f"api_host  = {_mask_endpoint(self.api_host)}\n"
            f"api_key   = {_mask(self.api_key)}\n"
            f"timeout   = {self.timeout}s\n"
            f"trust_env = {self.trust_env}"
        )


@dataclass(frozen=True)
class LabConfig:
    llm: LlmSettings
    weather: WeatherSettings | None = None
    config_path: Path = field(default_factory=lambda: PROJECT_ROOT / "config.toml")

    def require_weather(self) -> WeatherSettings:
        """返回天气配置；没有 [qweather] 段时给出中文提示。"""
        if self.weather is None:
            raise ConfigError("config.toml 缺少 [qweather] 段（api_key、api_host），请参考 config.example.toml")
        return self.weather

    @classmethod
    def load(cls, path: str | Path | None = None) -> "LabConfig":
        raw = path or os.environ.get("LANGGRAPH_LAB_CONFIG") or (PROJECT_ROOT / "config.toml")
        cfg_path = Path(raw).expanduser().resolve()
        if not cfg_path.exists():
            example = PROJECT_ROOT / "config.example.toml"
            raise ConfigError(
                f"未找到配置文件：{cfg_path}\n"
                f"请先复制模板再填写：Copy-Item '{example}' '{cfg_path}'"
            )
        try:
            with cfg_path.open("rb") as fh:
                doc = tomllib.load(fh)
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"config.toml 解析失败：{exc}") from exc

        sec = doc.get("llm")
        if not isinstance(sec, dict):
            raise ConfigError("config.toml 缺少 [llm] 段")
        missing = [k for k in ("base_url", "api_key", "model") if not str(sec.get(k, "")).strip()]
        if missing:
            raise ConfigError("[llm] 缺少字段：" + "、".join(missing))

        base = str(sec["base_url"]).strip().rstrip("/")
        # LangChain 的 OpenAI 兼容层需要带 /v1 的 base_url，缺了自动补，省得踩坑
        if not base.endswith("/v1"):
            base = base + "/v1"
        try:
            timeout = float(sec.get("timeout", 60))
        except (TypeError, ValueError) as exc:
            raise ConfigError("llm.timeout 必须是数字") from exc
        if timeout <= 0:
            raise ConfigError("llm.timeout 必须大于 0")

        # [qweather] 是可选段：M0/M1 等纯函数章节不需要真实天气，老配置仍可加载
        weather: WeatherSettings | None = None
        qsec = doc.get("qweather")
        if qsec is not None:
            if not isinstance(qsec, dict):
                raise ConfigError("config.toml 的 [qweather] 必须是表")
            qmissing = [k for k in ("api_key", "api_host") if not str(qsec.get(k, "")).strip()]
            if qmissing:
                raise ConfigError("[qweather] 缺少字段：" + "、".join(qmissing))
            host = str(qsec["api_host"]).strip().rstrip("/")
            if not host.startswith("https://"):
                raise ConfigError("qweather.api_host 必须是 https:// 地址")
            try:
                wtimeout = float(qsec.get("timeout", 15.0))
            except (TypeError, ValueError) as exc:
                raise ConfigError("qweather.timeout 必须是数字") from exc
            if wtimeout <= 0:
                raise ConfigError("qweather.timeout 必须大于 0")
            trust_env = qsec.get("trust_env", False)
            if not isinstance(trust_env, bool):
                raise ConfigError("qweather.trust_env 必须是 true 或 false")
            weather = WeatherSettings(str(qsec["api_key"]).strip(), host, wtimeout, trust_env)

        return cls(
            llm=LlmSettings(base, str(sec["api_key"]).strip(), str(sec["model"]).strip(), timeout),
            weather=weather,
            config_path=cfg_path,
        )


def load_config(path: str | Path | None = None) -> LabConfig:
    return LabConfig.load(path)


def ensure_utf8_console() -> None:
    """Windows 控制台默认 GBK，中文输出会乱码。每个实验脚本开头调用一次。"""
    for stream in ("stdout", "stderr"):
        try:
            getattr(__import__("sys"), stream).reconfigure(encoding="utf-8")
        except Exception:
            pass
