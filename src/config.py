"""全局配置加载器：自动读取项目及上级目录的 .env，并管理多模型（DeepSeek / 百炼 / Ollama / OpenAI / Mock）配置。"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
EVAL_DIR = PROJECT_ROOT / "evals"


def _load_dotenv(env_path: Path) -> None:
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        # Handle occasional multi-assignment lines separated by Chinese/English comma
        segments = [seg.strip() for seg in line.split("、") if "=" in seg]
        for seg in segments:
            key, value = seg.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value


# Load project-local .env first, then parent workspace .env as fallback
_load_dotenv(PROJECT_ROOT / ".env")
_load_dotenv(PROJECT_ROOT.parent / ".env")
DB_PATH = Path(os.getenv("PHARMA_DB_PATH", str(DATA_DIR / "pharma.db")))


@dataclass(frozen=True)
class ModelProfile:
    name: str          # deepseek | dashscope | ollama | openai | mock
    label: str         # Human-friendly display label
    base_url: str
    model: str
    api_key: str = ""
    api_format: str = "openai"  # openai | ollama | mock
    available: bool = False


def _normalize_openai_base(url: str) -> str:
    clean = url.strip().rstrip("/")
    if not clean:
        return ""
    if clean.endswith("/chat/completions"):
        return clean
    if clean.endswith("/v1") or clean.endswith("/compatible-mode/v1"):
        return f"{clean}/chat/completions"
    return f"{clean}/v1/chat/completions"


def _build_profiles() -> Dict[str, ModelProfile]:
    deepseek_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    deepseek_base = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com").strip()
    deepseek_model = os.getenv("DEEPSEEK_MODEL", "deepseek-chat").strip()

    dashscope_key = (os.getenv("DASHSCOPE_API_KEY") or os.getenv("VISION_API_KEY") or "").strip()
    dashscope_base = os.getenv(
        "DASHSCOPE_BASE_URL",
        "https://dashscope.aliyuncs.com/compatible-mode/v1",
    ).strip()
    raw_vision_model = os.getenv("VISION_MODEL", "").strip()
    dashscope_model = (
        os.getenv("DASHSCOPE_MODEL", "").strip()
        or (raw_vision_model if (raw_vision_model and ":" not in raw_vision_model) else "qwen3-vl-plus")
    )

    # Local Ollama (translate host.docker.internal -> 127.0.0.1 when running directly on host macOS)
    raw_ollama_base = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434").strip()
    if "host.docker.internal" in raw_ollama_base and not Path("/.dockerenv").exists():
        raw_ollama_base = raw_ollama_base.replace("host.docker.internal", "127.0.0.1")
    ollama_model = os.getenv("OLLAMA_MODEL", "qwen3-vl:8b-instruct-8k").strip()

    openai_key = os.getenv("OPENAI_API_KEY", "").strip()
    openai_base = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").strip()
    openai_model = os.getenv("OPENAI_MODEL", "gpt-4o-mini").strip()

    return {
        "deepseek": ModelProfile(
            name="deepseek",
            label=f"DeepSeek API ({deepseek_model})",
            base_url=_normalize_openai_base(deepseek_base),
            model=deepseek_model,
            api_key=deepseek_key,
            api_format="openai",
            available=bool(deepseek_key),
        ),
        "dashscope": ModelProfile(
            name="dashscope",
            label=f"阿里百炼 DashScope ({dashscope_model})",
            base_url=_normalize_openai_base(dashscope_base),
            model=dashscope_model,
            api_key=dashscope_key,
            api_format="openai",
            available=bool(dashscope_key),
        ),
        "ollama": ModelProfile(
            name="ollama",
            label=f"本地 Ollama ({ollama_model})",
            base_url=raw_ollama_base.rstrip("/") + "/api/chat",
            model=ollama_model,
            api_key="",
            api_format="ollama",
            available=True,
        ),
        "openai": ModelProfile(
            name="openai",
            label=f"OpenAI Compatible ({openai_model})",
            base_url=_normalize_openai_base(openai_base),
            model=openai_model,
            api_key=openai_key,
            api_format="openai",
            available=bool(openai_key),
        ),
        "mock": ModelProfile(
            name="mock",
            label="离线确定性引擎 (Mock Grounded)",
            base_url="",
            model="deterministic-grounded-mock",
            api_key="",
            api_format="mock",
            available=True,
        ),
    }


@dataclass(frozen=True)
class Settings:
    llm_provider: str
    llm_timeout_seconds: int
    llm_max_retries: int
    max_reflection_retries: int
    max_context_chars: int
    enable_checkpointing: bool
    web_host: str
    web_port: int
    db_path: Path
    profiles: Dict[str, ModelProfile] = field(default_factory=dict)

    @classmethod
    def from_env(cls) -> "Settings":
        profiles = _build_profiles()
        provider = os.getenv("LLM_PROVIDER", "mock").strip().lower()
        if provider not in profiles and provider != "auto":
            provider = "mock"
        web_host = os.getenv("WEB_HOST", "127.0.0.1").strip()
        if Path("/.dockerenv").exists() and web_host in ("127.0.0.1", "localhost"):
            web_host = "0.0.0.0"
        return cls(
            llm_provider=provider,
            llm_timeout_seconds=int(os.getenv("LLM_TIMEOUT_SECONDS", "30")),
            llm_max_retries=int(os.getenv("LLM_MAX_RETRIES", "2")),
            max_reflection_retries=int(os.getenv("MAX_REFLECTION_RETRIES", "2")),
            max_context_chars=int(os.getenv("MAX_CONTEXT_CHARS", "6000")),
            enable_checkpointing=os.getenv("ENABLE_CHECKPOINTING", "true").lower() == "true",
            web_host=web_host,
            web_port=int(os.getenv("WEB_PORT", "8080")),
            db_path=Path(os.getenv("PHARMA_DB_PATH", str(DB_PATH))),
            profiles=profiles,
        )

    def get_fallback_chain(self, requested_provider: Optional[str] = None) -> List[ModelProfile]:
        target = (requested_provider or self.llm_provider or "mock").strip().lower()
        if target == "mock":
            return [self.profiles["mock"]]
        if target == "auto":
            order = ["deepseek", "dashscope", "ollama", "openai", "mock"]
            return [self.profiles[k] for k in order if k in self.profiles and self.profiles[k].available]
        chain: List[ModelProfile] = []
        if target in self.profiles and self.profiles[target].available:
            chain.append(self.profiles[target])
        chain.append(self.profiles["mock"])
        return chain
