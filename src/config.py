"""Configuration loader combining YAML defaults and .env overrides."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List

import yaml
from dotenv import load_dotenv

from .models import VideoMode, VideoProfile

PROJECT_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class AppConfig:
    """Resolved application configuration."""

    root: Path
    output_dir: Path
    cache_dir: Path
    music_dir: Path
    voices_dir: Path
    fonts_dir: Path
    fps: int
    video_codec: str
    audio_codec: str
    audio_bitrate: str
    crf: int
    preset: str
    pixel_format: str
    short_clip_duration: float
    long_clip_duration: float
    music_volume: float
    voice_volume: float
    fade_out_seconds: float
    title_overlay_seconds: float
    profiles: Dict[VideoMode, VideoProfile]
    tts_model_path: Path
    tts_length_scale: float
    tts_noise_scale: float
    tts_noise_w: float
    tts_sentence_silence: float
    tts_sample_rate: int
    pexels_api_key: str
    pexels_per_page: int
    pexels_min_clip_duration: int
    pexels_max_clip_duration: int
    pexels_request_timeout: int
    pexels_download_timeout: int
    pexels_allow_clip_reuse: bool
    piper_exe: str
    ffmpeg_bin: str
    ffprobe_bin: str
    use_ollama: bool
    ollama_host: str
    ollama_model: str
    script_provider: str
    script_tone: str
    short_cta: str
    long_cta: str
    default_description_footer: str
    default_hashtags_short: List[str]
    default_hashtags_long: List[str]

    def resolve_path(self, raw: str | Path) -> Path:
        p = Path(raw)
        return p if p.is_absolute() else (self.root / p).resolve()

    def ensure_directories(self) -> None:
        for path in (
            self.output_dir / "shorts",
            self.output_dir / "long",
            self.output_dir / "work",
            self.cache_dir,
            self.music_dir,
            self.voices_dir,
            self.fonts_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)


def _to_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _build_profile(name: VideoMode, raw: dict) -> VideoProfile:
    return VideoProfile(
        name=name,
        width=int(raw["width"]),
        height=int(raw["height"]),
        orientation=raw["orientation"],
        min_duration=int(raw["min_duration"]),
        max_duration=int(raw["max_duration"]),
        default_duration=int(raw["default_duration"]),
        words_per_minute=int(raw["words_per_minute"]),
        subtitle_font_size=int(raw["subtitle_font_size"]),
        subtitle_margin_v=int(raw["subtitle_margin_v"]),
        subtitle_max_chars=int(raw["subtitle_max_chars"]),
        subtitle_max_lines=int(raw["subtitle_max_lines"]),
        subtitle_font_name=str(raw.get("subtitle_font_name", "Arial")),
        subtitle_outline=int(raw.get("subtitle_outline", 4)),
    )


def load_config(config_path: Path | None = None, root: Path = PROJECT_ROOT) -> AppConfig:
    """Load YAML config and merge .env environment variables."""
    env_file = root / ".env"
    if env_file.exists():
        load_dotenv(env_file, override=False)
    else:
        load_dotenv(override=False)

    yaml_path = config_path or (root / "config" / "default.yaml")
    with yaml_path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}

    paths = data.get("paths", {})
    video = data.get("video", {})
    profiles_raw = data.get("profiles", {})
    tts = data.get("tts", {})
    pexels = data.get("pexels", {})
    script = data.get("script", {})
    metadata = data.get("metadata", {})

    def res(val: str) -> Path:
        p = Path(val)
        return p if p.is_absolute() else (root / p).resolve()

    model_env = os.getenv("PIPER_MODEL", "").strip()
    model_path = res(model_env or tts.get("model_path", "assets/voices/en_US-lessac-medium.onnx"))

    profiles: Dict[VideoMode, VideoProfile] = {
        "short": _build_profile("short", profiles_raw["short"]),
        "long": _build_profile("long", profiles_raw["long"]),
    }

    cfg = AppConfig(
        root=root,
        output_dir=res(paths.get("output_dir", "output")),
        cache_dir=res(paths.get("cache_dir", "cache/pexels")),
        music_dir=res(paths.get("music_dir", "assets/music")),
        voices_dir=res(paths.get("voices_dir", "assets/voices")),
        fonts_dir=res(paths.get("fonts_dir", "assets/fonts")),
        fps=int(video.get("fps", 30)),
        video_codec=str(video.get("video_codec", "libx264")),
        audio_codec=str(video.get("audio_codec", "aac")),
        audio_bitrate=str(video.get("audio_bitrate", "192k")),
        crf=int(video.get("crf", 22)),
        preset=str(video.get("preset", "medium")),
        pixel_format=str(video.get("pixel_format", "yuv420p")),
        short_clip_duration=float(video.get("short_clip_duration", 4.0)),
        long_clip_duration=float(video.get("long_clip_duration", 7.0)),
        music_volume=float(video.get("music_volume", 0.12)),
        voice_volume=float(video.get("voice_volume", 1.0)),
        fade_out_seconds=float(video.get("fade_out_seconds", 1.5)),
        title_overlay_seconds=float(video.get("title_overlay_seconds", 3.0)),
        profiles=profiles,
        tts_model_path=model_path,
        tts_length_scale=float(tts.get("length_scale", 1.0)),
        tts_noise_scale=float(tts.get("noise_scale", 0.667)),
        tts_noise_w=float(tts.get("noise_w", 0.8)),
        tts_sentence_silence=float(tts.get("sentence_silence", 0.25)),
        tts_sample_rate=int(tts.get("sample_rate", 22050)),
        pexels_api_key=os.getenv("PEXELS_API_KEY", "").strip(),
        pexels_per_page=int(pexels.get("per_page", 12)),
        pexels_min_clip_duration=int(pexels.get("min_clip_duration", 4)),
        pexels_max_clip_duration=int(pexels.get("max_clip_duration", 45)),
        pexels_request_timeout=int(pexels.get("request_timeout", 30)),
        pexels_download_timeout=int(pexels.get("download_timeout", 90)),
        pexels_allow_clip_reuse=bool(pexels.get("allow_clip_reuse", True)),
        piper_exe=os.getenv("PIPER_EXE", "").strip(),
        ffmpeg_bin=os.getenv("FFMPEG_BIN", "").strip(),
        ffprobe_bin=os.getenv("FFPROBE_BIN", "").strip(),
        use_ollama=_to_bool(os.getenv("USE_OLLAMA"), default=False),
        ollama_host=os.getenv("OLLAMA_HOST", "http://localhost:11434").strip().rstrip("/"),
        ollama_model=os.getenv("OLLAMA_MODEL", "llama3.2").strip(),
        script_provider=str(script.get("provider", "auto")),
        script_tone=str(script.get("tone", "engaging")),
        short_cta=str(script.get("short_cta", "Follow for more quick insights every day.")),
        long_cta=str(
            script.get(
                "long_cta",
                "If you found this video helpful, consider subscribing and sharing your thoughts in the comments.",
            )
        ),
        default_description_footer=str(metadata.get("default_description_footer", "")),
        default_hashtags_short=list(metadata.get("default_hashtags_short", ["#Shorts"])),
        default_hashtags_long=list(metadata.get("default_hashtags_long", ["#Education"])),
    )
    cfg.ensure_directories()
    return cfg
