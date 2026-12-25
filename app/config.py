"""Runtime configuration read from environment variables (see .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

VERSION = "0.5.0"


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _loopback(url: str) -> str:
    """Windows tries IPv6 first for "localhost" and waits two seconds before IPv4; local model servers listen on 127.0.0.1."""
    return url.replace("://localhost:", "://127.0.0.1:", 1) if os.name == "nt" else url


def _float(name: str, default: float) -> float:
    raw = os.getenv(name)
    try:
        return float(raw) if raw not in (None, "") else default
    except ValueError:
        return default


def _int(name: str, default: int) -> int:
    raw = os.getenv(name)
    try:
        return int(raw) if raw not in (None, "") else default
    except ValueError:
        return default


CHANNELS = ("TELEGRAM_ONLY", "WEB_ONLY", "TELEGRAM_OR_WEB")


def _channel(raw: str) -> str:
    v = (raw or "").strip().upper()
    return v if v in CHANNELS else "TELEGRAM_OR_WEB"


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"
    ollama_model_km: str = (
        "gemma3:4b"  # used for Khmer scripts when installed (benchmarked 2026-12-04)
    )
    ollama_model_fixed: bool = False  # set by providers/ollama.py on a per-task model, so the saved default does not replace it
    # Second Ollama that has a GPU (native Ollama for Windows when the Docker engine has no GPU passthrough).
    # "auto" = http://host.docker.internal:11434 inside Docker, nothing natively; "off" = never; or a URL.
    # Used only for a model the main Ollama does not have (e.g. the Khmer model), see providers/ollama.py.
    ollama_gpu_url: str = "auto"
    ollama_km_constrained: bool = (
        True  # Khmer-only JSON pattern for narration (see script.py)
    )
    # VoxCPM2 (optional local TTS service, see services/voxcpm). Empty URL = disabled.
    voxcpm_url: str = ""
    voxcpm_gpu_url: str = "auto"  # the same service on Windows with the GPU; used while it runs (providers/native.py)
    voxcpm_timeout: int = 1200  # seconds per sentence request (CPU inference is slow)
    dub_whole_turns: bool = False  # a film character speaks the neighbouring lines of a scene in one go (assistant/turns.py)
    voxcpm_cfg: float = 2.0
    voxcpm_steps: int = 10
    voxcpm_unload_ollama: bool = True  # free Ollama's RAM before VoxCPM loads
    heavy_wait: int = 1800  # seconds a click in the browser waits for another AI task; worker jobs wait longer (next two lines)
    heavy_max_hold: int = 7200  # a job stops waiting when one AI task has been running for this long
    heavy_wait_max: int = 21600  # longest time a job waits in the AI queue altogether
    # Hardware (see app/hardware.py and HARDWARE_OPTIMIZATION_STATUS.md)
    hardware_profile: str = "AUTO"  # AUTO | CPU_ONLY | NVIDIA_LOW_VRAM (GPU_LOW_VRAM) | NVIDIA_STANDARD | NVIDIA_HIGH_VRAM | GPU_ADVANCED
    gpu_enabled: str = "AUTO"  # AUTO | true | false
    nvenc_enabled: str = "AUTO"  # AUTO (use only after a real test encode) | true | false
    cpu_fallback: bool = True
    min_free_disk_gb: int = 30  # new heavy work pauses below this much free disk space
    ollama_timeout: int = 240
    # Upload limits
    max_upload_mb: int = 500
    max_images: int = 20
    max_job_mb: int = 2000
    max_image_pixels: int = 50_000_000
    max_video_seconds: int = 4 * 3600
    max_audio_seconds: int = 3600
    disk_quota_gb: int = 50
    # Jobs
    job_timeout_s: int = 3600
    max_attempts: int = 2
    heartbeat_stale_s: int = 45
    worker_mode: str = "embedded"  # embedded | external | off
    worker_text_lane: bool = True  # film texts are written while another job renders
    ffmpeg_threads: int = 2
    render_parallel: int = 2  # scene clips rendered at the same time (each ffmpeg uses ffmpeg_threads)
    retention_days: int = (
        0  # 0 disables automatic cleanup of failed/cancelled work dirs
    )
    # Providers
    edge_tts_enabled: bool = True
    caption_font: str = "Noto Sans Khmer"
    fonts_dir: str = ""
    whisper_model: str = ""  # e.g. "base" / "small"; empty disables transcription
    whisper_model_km: str = (
        ""  # optional Khmer fine-tuned CTranslate2 model (folder or HF repo id)
    )
    whisper_km_chunk: int = (
        6  # seconds per decoding window for the Khmer model (see transcribe.py)
    )
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    whisper_allow_download: bool = False
    comfyui_url: str = ""
    comfyui_checkpoint: str = ""  # empty = first checkpoint reported by the server
    comfyui_workflow: str = (
        ""  # optional path to an API-format workflow JSON with {{placeholders}}
    )
    comfyui_timeout: int = 600
    imagegen_url: str = ""  # optional local image service (services/imagegen), e.g. http://imagegen:8110
    imagegen_gpu_url: str = "auto"  # the same service on Windows with the GPU; used while it runs (see providers/imagegen.py)
    imagegen_timeout: int = 900  # seconds per image (first call includes the model load)
    # AI Voice Cleaner (services/voiceclean: Demucs, Silero VAD, DeepFilterNet; optional, local, free)
    voiceclean_url: str = ""
    voiceclean_timeout: int = 1800
    separate_gpu_url: str = "auto"  # sound separation on Windows with the GPU (services/separate); used while it runs
    voice_cleaner_enabled: bool = True
    voice_auto_clean_enabled: bool = True  # clean automatically when interference is measured
    voice_remove_background_music: bool = True
    voice_remove_background_noise: bool = True
    voice_reduce_echo: str = "AUTO"  # AUTO | true | false (no dedicated dereverberation model: see guide)
    voice_trim_silence: bool = True
    voice_normalize_audio: bool = True
    voice_speaker_selection_enabled: bool = True
    voice_clone_use_clean_reference: bool = True
    voice_preserve_original: bool = True  # the uploaded file is never changed (always true in practice)
    voice_cleaner_device: str = "AUTO"  # AUTO | CPU | CUDA (passed to the service)
    voice_ref_max_seconds: float = 30.0  # studio limit for a reference clip (VoxCPM2 itself sets no fixed length)
    voice_ref_min_seconds: float = 5.0
    local_only: bool = True
    voice_auto_clone_enabled: bool = True
    voice_auto_emotion_detection: bool = True
    voice_auto_style_detection: bool = True
    voice_auto_language_detection: bool = True
    voice_auto_transcribe: bool = True
    voice_auto_reference_selection: bool = True
    voice_preserve_identity: bool = True
    voice_preserve_emotion: bool = True  # new profiles default to "preserve" delivery (reference continuation)
    voice_preserve_style: bool = True
    voice_require_speaker_consent: bool = True  # cannot be turned off for cloning: consent is always required
    voice_engine: str = "VOXCPM2"
    voice_device: str = "AUTO"
    voice_emotion_model: str = "speechbrain-iemocap"
    # Stock media (optional, user-supplied free API keys)
    pexels_api_key: str = ""
    pixabay_api_key: str = ""
    openverse_enabled: bool = True  # keyless Creative Commons image search (online)
    wikimedia_enabled: bool = True  # keyless Wikimedia Commons video search (free licences, online)
    wikimedia_contact: str = ""  # your email or website for the User-Agent (Wikimedia robot policy)
    stock_max_download_mb: int = 80
    # Video link import (Long Video to Reels): limits for user-pasted links
    url_import_enabled: bool = True
    import_max_mb: int = 2048
    import_max_seconds: int = 3 * 3600
    import_timeout_s: int = 1800
    import_max_height: int = 1080
    stock_safe_search: bool = True  # provider safe-search + local explicit-content filter on results
    # Generative AI video (cloud APIs; see PROVIDERS.md). FREE_ONLY blocks anything not verified free.
    free_only: bool = True
    # Realistic video engine: REALISTIC_VIDEO | ANIMATED_VIDEO | HYBRID_VIDEO | IMAGE_MOTION (animated stills)
    default_movie_mode: str = "REALISTIC_VIDEO"
    require_generative_video: bool = True  # generative modes never fall back to stills or slideshows
    allow_static_image_fallback: bool = False
    allow_slideshow_fallback: bool = False
    video_repair_attempts: int = 3  # bounded regenerations per shot when quality control fails
    video_subject_check: bool = True  # reject full-body action shots in which no person is ever detected
    video_generation_enabled: bool = True
    video_provider: str = "auto"  # auto | comfyui
    daily_ai_budget_usd: float = 0.0
    video_daily_limit: int = 20  # AI video generations per provider per day (protects free quotas)
    # Text AI (scripts, topics, post text): auto = Gemini when a key is saved, else Ollama
    text_provider: str = "auto"  # auto | gemini | ollama
    gemini_api_key: str = ""
    translation_model: str = ""
    gemini_model: str = ""  # empty = providers/gemini.py DEFAULT_MODEL
    gemini_timeout: int = 120
    khmer_local_fallback: bool = False  # true: Ollama may write Khmer when Gemini fails (its Khmer is poor)
    visual_review: str = "auto"  # auto: a vision model (Gemini) looks at frames of generated shots | off
    text_judge: bool = False  # set for one request that checks a text: another Gemini model than the usual writer answers first
    text_khmer: bool = False  # set by providers/ollama.km_settings for one request, never from the environment
    comfyui_video_workflow: str = ""  # API-format ComfyUI video workflow JSON (external server)
    comfyui_video_cost: str = "unknown"  # free | paid | unknown; only "free" is used under FREE_ONLY
    comfyui_video_timeout_s: int = 3000  # longest wait for one clip; a 5 s clip took 27 min on an RTX 2050
    comfyui_video_steps: int = 0  # 0 = each built-in template's official step count; fewer = faster drafts
    comfyui_video_free_after: bool = True  # unload ComfyUI models after each clip (small GPUs / 16 GB RAM)
    # Hugging Face Spaces (public Gradio APIs on free ZeroGPU). Off until the user enables it: prompts/images go to HF.
    hf_spaces_enabled: str = ""  # "true" to allow; also settable on the AI Providers page
    hf_token: str = ""  # optional free account token: 5 min/day ZeroGPU instead of 2 (read-only token is enough)
    hf_daily_gpu_s: int = 0  # 0 = documented default (300 s with a token, 120 s without)
    # Kaggle notebooks (official CLI, free GPU weekly allowance; experimental)
    kaggle_api_token: str = ""
    kaggle_username: str = ""
    kaggle_weekly_gpu_h: float = 0.0  # 0 = Kaggle provider off; set to your own weekly GPU allowance to enable
    # Social publishing (official APIs, user's own developer apps). Off unless configured.
    public_base_url: str = "http://localhost:8090"
    auto_publish_enabled: bool = False
    require_publish_approval: bool = True
    require_khmer_review: bool = True  # Khmer videos need a person to check narration/captions before publishing
    # The person's publish approval (Telegram/web) counts as that check when the approval message showed the whole
    # Khmer narration/caption text; false = a separate check on Language check → Review & captions is required first.
    khmer_review_in_approval: bool = True
    organic_boost_enabled: bool = True
    paid_boost_enabled: bool = False  # paid promotion prep; never spends without per-campaign budget approval
    app_timezone: str = "Asia/Phnom_Penh"
    daily_video_limit: int = 3  # scheduler: videos generated per day
    agent_enabled: bool = False  # Master Agent default (the setup wizard / control center can turn it on)
    daily_video_target: int = 3  # Master Agent: original videos planned per day
    # Telegram bot (official Bot API, long polling; off by default). The token is a secret (vault / .env only).
    telegram_bot_enabled: bool = False
    telegram_bot_token: str = ""
    telegram_admin_user_ids: str = ""  # comma-separated numeric Telegram user IDs
    telegram_admin_chat_id: str = ""
    telegram_polling_enabled: bool = True
    telegram_require_approval: bool = True  # every post needs a person's approval (web or Telegram); no auto-approval
    telegram_approval_timeout_hours: int = 24
    telegram_daily_report_enabled: bool = True
    telegram_daily_report_time: str = "22:00"
    telegram_language: str = "en"
    telegram_timezone: str = "Asia/Phnom_Penh"
    # who may approve publishing: TELEGRAM_ONLY | WEB_ONLY | TELEGRAM_OR_WEB (a saved choice on the Telegram page wins)
    approval_channel: str = "TELEGRAM_OR_WEB"
    telegram_outage_blocks_s: int = 600  # TELEGRAM_ONLY: no upload while the bot has not reached Telegram for this long
    auto_repair_enabled: bool = True  # Master Agent: try safe automatic repairs when a video fails quality control
    max_auto_repair_attempts: int = 3
    loudness_target_lufs: float = -14.0  # narrated social video; accepted window is target ± loudness_tolerance
    loudness_tolerance: float = 2.0
    true_peak_max_db: float = -1.0
    analytics_refresh_hours: int = 12  # re-fetch official metrics of published posts this often (0 = off)
    weekly_report_enabled: bool = True  # build last week's report automatically every Monday
    weekly_report_hour: int = 8  # local hour (APP_TIMEZONE) on Monday when the report is built
    youtube_api_key: str = ""  # optional; Trend Finder otherwise uses the connected YouTube account (youtube.readonly)
    trends_region: str = "KH"
    trends_daily_units: int = 1000  # Trend Finder share of the 10,000-unit YouTube Data API daily quota (uploads use it too)
    trends_cache_hours: int = 6
    comments_refresh_hours: int = 6  # fetch new comments on your published YouTube videos (0 = only on click)
    comments_daily_units: int = 500  # comment reader/replies share of the YouTube API quota (read 1, reply 50 units)
    comment_replies_per_hour: int = 20  # hard cap on approved replies, to never look like spam
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_redirect_uri: str = ""
    meta_graph_version: str = "v27.0"
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""
    tiktok_client_key: str = ""
    tiktok_client_secret: str = ""
    tiktok_redirect_uri: str = ""
    token_encryption_key: str = ""  # Fernet key; empty = generated once in data/secret.key
    extra: dict = field(default_factory=dict)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "studio.db"

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def assets_dir(self) -> Path:
        return self.data_dir / "assets"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    def ensure_dirs(self) -> None:
        for d in (
            self.data_dir,
            self.jobs_dir,
            self.assets_dir,
            self.tmp_dir,
            self.cache_dir,
            self.models_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)


def _auto_url(value: str, port: int) -> str:
    """``auto`` = the service on this PC: Windows' localhost seen from a Docker Desktop container is host.docker.internal
    (the service itself stays bound to 127.0.0.1); natively it is 127.0.0.1. Anything else is used as given."""
    v = value.strip().rstrip("/")
    if v.lower() != "auto":
        return v
    return f"http://{'host.docker.internal' if Path('/.dockerenv').exists() else '127.0.0.1'}:{port}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    s = Settings(
        data_dir=Path(os.getenv("DATA_DIR", "data")).resolve(),
        ollama_url=_loopback(os.getenv("OLLAMA_URL", "http://localhost:11434").rstrip("/")),
        ollama_model=os.getenv("OLLAMA_MODEL", "qwen2.5:3b"),
        ollama_model_km=os.getenv("OLLAMA_MODEL_KM", "gemma3:4b").strip(),
        ollama_gpu_url=os.getenv("OLLAMA_GPU_URL", "auto").strip().rstrip("/") or "auto",
        ollama_km_constrained=os.getenv("OLLAMA_KM_CONSTRAINED", "true").strip().lower()
        in ("1", "true", "yes"),
        voxcpm_url=_loopback(os.getenv("VOXCPM_URL", "").strip().rstrip("/")),
        voxcpm_gpu_url=os.getenv("VOXCPM_GPU_URL", "auto").strip().rstrip("/") or "auto",
        voxcpm_timeout=int(os.getenv("VOXCPM_TIMEOUT", "1200") or 1200),
        dub_whole_turns=_bool("DUB_WHOLE_TURNS", False),
        voxcpm_cfg=float(os.getenv("VOXCPM_CFG", "2.0") or 2.0),
        voxcpm_steps=int(os.getenv("VOXCPM_STEPS", "10") or 10),
        voxcpm_unload_ollama=os.getenv("VOXCPM_UNLOAD_OLLAMA", "true").strip().lower()
        in ("1", "true", "yes"),
        heavy_wait=int(os.getenv("HEAVY_WAIT", "1800") or 1800),
        heavy_max_hold=max(60, _int("HEAVY_MAX_HOLD", 7200)),
        heavy_wait_max=max(60, _int("HEAVY_WAIT_MAX", 21600)),
        hardware_profile=(os.getenv("HARDWARE_PROFILE") or "AUTO").strip().upper(),
        gpu_enabled=(os.getenv("GPU_ENABLED") or "AUTO").strip().upper(),
        nvenc_enabled=(os.getenv("NVENC_ENABLED") or "AUTO").strip().upper(),
        cpu_fallback=_bool("CPU_FALLBACK_ENABLED", True),
        min_free_disk_gb=_int("MIN_FREE_DISK_GB", 30),
        ollama_timeout=_int("OLLAMA_TIMEOUT", 240),
        max_upload_mb=_int("MAX_UPLOAD_MB", 500),
        max_images=_int("MAX_IMAGES", 20),
        max_job_mb=_int("MAX_JOB_MB", 2000),
        max_video_seconds=_int("MAX_VIDEO_SECONDS", 4 * 3600),
        disk_quota_gb=_int("DISK_QUOTA_GB", 50),
        job_timeout_s=_int("JOB_TIMEOUT_S", 3600),
        max_attempts=_int("MAX_ATTEMPTS", 2),
        worker_mode=os.getenv("WORKER_MODE", "embedded"),
        worker_text_lane=_bool("WORKER_TEXT_LANE", True),
        ffmpeg_threads=_int("FFMPEG_THREADS", 2),
        render_parallel=max(1, min(8, _int("RENDER_PARALLEL", 2))),
        retention_days=_int("RETENTION_DAYS", 0),
        edge_tts_enabled=_bool("EDGE_TTS_ENABLED", True),
        caption_font=os.getenv("CAPTION_FONT", "Noto Sans Khmer"),
        fonts_dir=os.getenv("FONTS_DIR", ""),
        whisper_model=os.getenv("WHISPER_MODEL", ""),
        whisper_model_km=os.getenv("WHISPER_MODEL_KM", "").strip(),
        whisper_km_chunk=max(3, min(30, int(os.getenv("WHISPER_KM_CHUNK", "6") or 6))),
        whisper_device=os.getenv("WHISPER_DEVICE", "cpu"),
        whisper_compute_type=os.getenv("WHISPER_COMPUTE_TYPE", "int8"),
        whisper_allow_download=_bool("WHISPER_ALLOW_DOWNLOAD", False),
        comfyui_url=_loopback(_auto_url(os.getenv("COMFYUI_URL", ""), 8188)),
        comfyui_checkpoint=os.getenv("COMFYUI_CHECKPOINT", ""),
        comfyui_workflow=os.getenv("COMFYUI_WORKFLOW", ""),
        comfyui_timeout=_int("COMFYUI_TIMEOUT", 600),
        imagegen_url=_loopback(os.getenv("IMAGEGEN_URL", "").strip().rstrip("/")),
        imagegen_gpu_url=os.getenv("IMAGEGEN_GPU_URL", "auto").strip().rstrip("/") or "auto",
        imagegen_timeout=_int("IMAGEGEN_TIMEOUT", 900),
        voiceclean_url=_loopback(os.getenv("VOICECLEAN_URL", "").strip().rstrip("/")),
        voiceclean_timeout=_int("VOICECLEAN_TIMEOUT", 1800),
        separate_gpu_url=os.getenv("SEPARATE_GPU_URL", "auto").strip().rstrip("/") or "auto",
        voice_cleaner_enabled=_bool("VOICE_CLEANER_ENABLED", True),
        voice_auto_clean_enabled=_bool("VOICE_AUTO_CLEAN_ENABLED", True),
        voice_remove_background_music=_bool("VOICE_REMOVE_BACKGROUND_MUSIC", True),
        voice_remove_background_noise=_bool("VOICE_REMOVE_BACKGROUND_NOISE", True),
        voice_reduce_echo=(os.getenv("VOICE_REDUCE_ECHO", "AUTO").strip().upper() or "AUTO"),
        voice_trim_silence=_bool("VOICE_TRIM_SILENCE", True),
        voice_normalize_audio=_bool("VOICE_NORMALIZE_AUDIO", True),
        voice_speaker_selection_enabled=_bool("VOICE_SPEAKER_SELECTION_ENABLED", True),
        voice_clone_use_clean_reference=_bool("VOICE_CLONE_USE_CLEAN_REFERENCE", True),
        voice_preserve_original=_bool("VOICE_PRESERVE_ORIGINAL", True),
        voice_cleaner_device=(os.getenv("VOICE_CLEANER_DEVICE", "AUTO").strip().upper() or "AUTO"),
        voice_ref_max_seconds=float(os.getenv("VOICE_REF_MAX_SECONDS", "30") or 30),
        voice_ref_min_seconds=float(os.getenv("VOICE_REF_MIN_SECONDS", "5") or 5),
        local_only=_bool("LOCAL_ONLY", True),
        voice_auto_clone_enabled=_bool("VOICE_AUTO_CLONE_ENABLED", True),
        voice_auto_emotion_detection=_bool("VOICE_AUTO_EMOTION_DETECTION", True),
        voice_auto_style_detection=_bool("VOICE_AUTO_STYLE_DETECTION", True),
        voice_auto_language_detection=_bool("VOICE_AUTO_LANGUAGE_DETECTION", True),
        voice_auto_transcribe=_bool("VOICE_AUTO_TRANSCRIBE", True),
        voice_auto_reference_selection=_bool("VOICE_AUTO_REFERENCE_SELECTION", True),
        voice_preserve_identity=_bool("VOICE_PRESERVE_IDENTITY", True),
        voice_preserve_emotion=_bool("VOICE_PRESERVE_EMOTION", True),
        voice_preserve_style=_bool("VOICE_PRESERVE_STYLE", True),
        voice_require_speaker_consent=True,  # VOICE_REQUIRE_SPEAKER_CONSENT=false is ignored on purpose
        voice_engine=(os.getenv("VOICE_ENGINE", "VOXCPM2") or "VOXCPM2").upper(),
        voice_device=(os.getenv("VOICE_DEVICE", "AUTO") or "AUTO").upper(),
        voice_emotion_model=os.getenv("VOICE_EMOTION_MODEL", "speechbrain-iemocap") or "speechbrain-iemocap",
        pexels_api_key=os.getenv("PEXELS_API_KEY", "").strip(),
        pixabay_api_key=os.getenv("PIXABAY_API_KEY", "").strip(),
        openverse_enabled=_bool("OPENVERSE_ENABLED", True),
        wikimedia_enabled=_bool("WIKIMEDIA_ENABLED", True),
        wikimedia_contact=os.getenv("WIKIMEDIA_CONTACT", "").strip()[:120],
        stock_max_download_mb=_int("STOCK_MAX_DOWNLOAD_MB", 80),
        url_import_enabled=_bool("URL_IMPORT_ENABLED", True),
        import_max_mb=max(10, _int("IMPORT_MAX_MB", 2048)),
        import_max_seconds=max(60, _int("IMPORT_MAX_SECONDS", 3 * 3600)),
        import_timeout_s=max(60, _int("IMPORT_TIMEOUT_S", 1800)),
        import_max_height=min(2160, max(360, _int("IMPORT_MAX_HEIGHT", 1080))),
        stock_safe_search=_bool("STOCK_SAFE_SEARCH", True),
        free_only=_bool("FREE_ONLY", True),
        default_movie_mode=(os.getenv("DEFAULT_MOVIE_MODE") or "REALISTIC_VIDEO").strip().upper(),
        require_generative_video=_bool("REQUIRE_GENERATIVE_VIDEO", True),
        allow_static_image_fallback=_bool("ALLOW_STATIC_IMAGE_FALLBACK", False),
        allow_slideshow_fallback=_bool("ALLOW_SLIDESHOW_FALLBACK", False),
        video_repair_attempts=max(0, min(10, _int("VIDEO_REPAIR_ATTEMPTS", 3))),
        video_subject_check=_bool("VIDEO_SUBJECT_CHECK", True),
        video_generation_enabled=_bool("VIDEO_GENERATION_ENABLED", True),
        video_provider=os.getenv("VIDEO_PROVIDER", "auto").strip().lower() or "auto",
        daily_ai_budget_usd=_float("DAILY_AI_BUDGET_USD", 0.0),
        video_daily_limit=max(0, _int("VIDEO_DAILY_LIMIT", 20)),
        text_provider=os.getenv("TEXT_PROVIDER", "").strip().lower(),
        visual_review=os.getenv("VISUAL_REVIEW", "auto").strip().lower() or "auto",
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        translation_model=os.getenv("TRANSLATION_MODEL", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "").strip(),
        gemini_timeout=_int("GEMINI_TIMEOUT", 120),
        khmer_local_fallback=_bool("KHMER_LOCAL_FALLBACK", False),
        comfyui_video_workflow=os.getenv("COMFYUI_VIDEO_WORKFLOW", "").strip(),
        # a ComfyUI found by COMFYUI_URL=auto runs on this PC, so it costs nothing (an explicit COMFYUI_VIDEO_COST wins)
        comfyui_video_cost=(os.getenv("COMFYUI_VIDEO_COST") or ("free" if os.getenv("COMFYUI_URL", "").strip().lower() == "auto"
                                                                else "unknown")).strip().lower(),
        comfyui_video_timeout_s=max(60, _int("COMFYUI_VIDEO_TIMEOUT", 3000)),
        comfyui_video_steps=_int("COMFYUI_VIDEO_STEPS", 0),
        comfyui_video_free_after=_bool("COMFYUI_VIDEO_FREE_AFTER", True),
        hf_spaces_enabled=os.getenv("HF_SPACES_ENABLED", "").strip().lower(),
        hf_token=os.getenv("HF_TOKEN", "").strip(),
        hf_daily_gpu_s=max(0, _int("HF_DAILY_GPU_S", 0)),
        kaggle_api_token=os.getenv("KAGGLE_API_TOKEN", "").strip(),
        kaggle_username=os.getenv("KAGGLE_USERNAME", "").strip(),
        kaggle_weekly_gpu_h=max(0.0, _float("KAGGLE_WEEKLY_GPU_H", 0.0)),
        public_base_url=os.getenv("PUBLIC_BASE_URL", "http://localhost:8090").strip().rstrip("/"),
        auto_publish_enabled=_bool("AUTO_PUBLISH_ENABLED", False),
        require_publish_approval=_bool("REQUIRE_PUBLISH_APPROVAL", True),
        require_khmer_review=_bool("REQUIRE_KHMER_REVIEW", True),
        khmer_review_in_approval=_bool("KHMER_REVIEW_IN_APPROVAL", True),
        organic_boost_enabled=_bool("ORGANIC_BOOST_ENABLED", True),
        paid_boost_enabled=_bool("PAID_BOOST_ENABLED", False),
        app_timezone=(os.getenv("APP_TIMEZONE") or os.getenv("TIMEZONE") or "Asia/Phnom_Penh").strip() or "Asia/Phnom_Penh",
        daily_video_limit=max(0, min(24, _int("DAILY_VIDEO_LIMIT", 3))),
        agent_enabled=_bool("AGENT_ENABLED", False),
        daily_video_target=max(1, min(6, _int("DAILY_VIDEO_TARGET", 3))),
        telegram_bot_enabled=_bool("TELEGRAM_BOT_ENABLED", False),
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        telegram_admin_user_ids=os.getenv("TELEGRAM_ADMIN_USER_IDS", "").strip(),
        telegram_admin_chat_id=os.getenv("TELEGRAM_ADMIN_CHAT_ID", "").strip(),
        telegram_polling_enabled=_bool("TELEGRAM_POLLING_ENABLED", True),
        telegram_require_approval=_bool("TELEGRAM_REQUIRE_APPROVAL", True),
        telegram_approval_timeout_hours=max(1, min(168, _int("TELEGRAM_APPROVAL_TIMEOUT_HOURS", 24))),
        telegram_daily_report_enabled=_bool("TELEGRAM_DAILY_REPORT_ENABLED", True),
        telegram_daily_report_time=os.getenv("TELEGRAM_DAILY_REPORT_TIME", "22:00").strip() or "22:00",
        telegram_language="km" if os.getenv("TELEGRAM_LANGUAGE", "en").strip().lower() == "km" else "en",
        approval_channel=_channel(os.getenv("APPROVAL_CHANNEL", "")),
        telegram_outage_blocks_s=max(60, _int("TELEGRAM_OUTAGE_BLOCKS_S", 600)),
        auto_repair_enabled=_bool("AUTO_REPAIR_ENABLED", True),
        max_auto_repair_attempts=max(0, min(5, _int("MAX_AUTO_REPAIR_ATTEMPTS", 3))),
        loudness_target_lufs=max(-24.0, min(-9.0, _float("LOUDNESS_TARGET_LUFS", -14.0))),
        loudness_tolerance=max(0.5, min(6.0, _float("LOUDNESS_TOLERANCE", 2.0))),
        true_peak_max_db=max(-6.0, min(0.0, _float("TRUE_PEAK_MAX_DB", -1.0))),
        telegram_timezone=(os.getenv("TELEGRAM_TIMEZONE") or os.getenv("APP_TIMEZONE") or "Asia/Phnom_Penh").strip() or "Asia/Phnom_Penh",
        analytics_refresh_hours=max(0, min(168, _int("ANALYTICS_REFRESH_HOURS", 12))),
        weekly_report_enabled=_bool("WEEKLY_REPORT_ENABLED", True),
        weekly_report_hour=max(0, min(23, _int("WEEKLY_REPORT_HOUR", 8))),
        youtube_api_key=os.getenv("YOUTUBE_API_KEY", "").strip(),
        trends_region=(os.getenv("TRENDS_REGION", "KH").strip().upper() or "KH")[:2],
        trends_daily_units=max(0, min(10000, _int("TRENDS_DAILY_UNITS", 1000))),
        trends_cache_hours=max(0, min(72, _int("TRENDS_CACHE_HOURS", 6))),
        comments_refresh_hours=max(0, min(168, _int("COMMENTS_REFRESH_HOURS", 6))),
        comments_daily_units=max(0, min(10000, _int("COMMENTS_DAILY_UNITS", 500))),
        comment_replies_per_hour=max(1, min(60, _int("COMMENT_REPLIES_PER_HOUR", 20))),
        meta_app_id=os.getenv("META_APP_ID", "").strip(),
        meta_app_secret=os.getenv("META_APP_SECRET", "").strip(),
        meta_redirect_uri=os.getenv("META_REDIRECT_URI", "").strip(),
        meta_graph_version=os.getenv("META_GRAPH_VERSION", "v27.0").strip() or "v27.0",
        google_client_id=os.getenv("GOOGLE_CLIENT_ID", "").strip(),
        google_client_secret=os.getenv("GOOGLE_CLIENT_SECRET", "").strip(),
        google_redirect_uri=os.getenv("GOOGLE_REDIRECT_URI", "").strip(),
        tiktok_client_key=os.getenv("TIKTOK_CLIENT_KEY", "").strip(),
        tiktok_client_secret=os.getenv("TIKTOK_CLIENT_SECRET", "").strip(),
        tiktok_redirect_uri=os.getenv("TIKTOK_REDIRECT_URI", "").strip(),
        token_encryption_key=os.getenv("TOKEN_ENCRYPTION_KEY", "").strip(),
    )
    s.ensure_dirs()
    return s
