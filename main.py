"""CLI entry point for the Automated AI Video Generator."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import List

import yaml

from src.config import load_config
from src.ffmpeg_utils import find_binary
from src.models import VideoRequest
from src.pipeline import run_job
from src.tts_piper import find_piper_backend
from src.video_composer import select_background_music


def cmd_check_env(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config) if args.config else None)
    print("=== Automated AI Video Generator - Environment Check ===")
    print(f"Project root : {cfg.root}")
    print(f"Python       : {sys.version.split()[0]}")

    ffmpeg = find_binary("ffmpeg", cfg.ffmpeg_bin)
    ffprobe = find_binary("ffprobe", cfg.ffprobe_bin)
    print(f"FFmpeg       : {ffmpeg or 'MISSING (install: winget install Gyan.FFmpeg)'}")
    print(f"FFprobe      : {ffprobe or 'MISSING (install: winget install Gyan.FFmpeg)'}")

    backend, loc = find_piper_backend(cfg)
    print(f"Piper TTS    : {f'{backend} ({loc})' if backend else 'MISSING (install: pip install piper-tts)'}")

    model_ok = cfg.tts_model_path.exists() and Path(f"{cfg.tts_model_path}.json").exists()
    print(
        f"Voice model  : {cfg.tts_model_path} "
        f"[{'OK' if model_ok else 'MISSING .onnx and/or .onnx.json'}]"
    )

    key_set = bool(cfg.pexels_api_key and cfg.pexels_api_key != "your_pexels_api_key_here")
    print(f"Pexels key   : {'CONFIGURED' if key_set else 'NOT SET (add PEXELS_API_KEY to .env)'}")

    music = select_background_music(cfg)
    print(f"Music track  : {music if music else 'None found in assets/music/ (optional)'}")
    print(f"Ollama LLM   : {'ENABLED -> ' + cfg.ollama_host if cfg.use_ollama else 'DISABLED (using built-in script generator)'}")
    print("=========================================================")
    return 0


def cmd_generate(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.config) if args.config else None)
    keywords = [k.strip() for k in (args.keywords or "").split(",") if k.strip()]
    tags = [t.strip() for t in (args.tags or "").split(",") if t.strip()]

    request = VideoRequest(
        topic=args.topic,
        mode=args.mode,
        duration_seconds=args.duration,
        title=args.title,
        description=args.description,
        tags=tags,
        keywords=keywords,
        music_file=Path(args.music) if args.music else None,
        voice_model=Path(args.voice) if args.voice else None,
        burn_subtitles=not args.no_subtitles,
        show_title_overlay=not args.no_title_overlay,
        offline_demo=args.offline_demo,
    )
    result = run_job(request, cfg)
    print("\n=== DONE ===")
    print(f"Title    : {result.title}")
    print(f"Format   : {result.mode} ({result.width}x{result.height}, {result.duration_seconds:.1f}s)")
    print(f"MP4      : {result.video_path}")
    print(f"SRT      : {result.srt_path}")
    print(f"Metadata : {result.metadata_path}")
    return 0


def cmd_batch(args: argparse.Namespace) -> int:
    cfg = load_config(Path(args.default_config) if args.default_config else None)
    batch_path = Path(args.topics)
    with batch_path.open("r", encoding="utf-8") as handle:
        data = yaml.safe_load(handle) or {}
    jobs = data.get("jobs", [])
    if not jobs:
        print(f"No jobs found in {batch_path}")
        return 1

    print(f"Running batch of {len(jobs)} video job(s) from {batch_path}...")
    results = []
    for idx, item in enumerate(jobs, start=1):
        print(f"\n--- Job {idx}/{len(jobs)}: {item.get('topic')} ---")
        music_raw = str(item.get("music_file", "") or "").strip()
        req = VideoRequest(
            topic=str(item["topic"]),
            mode=str(item.get("mode", "short")),  # type: ignore[arg-type]
            duration_seconds=int(item["duration"]) if item.get("duration") else None,
            title=item.get("title"),
            description=item.get("description"),
            tags=list(item.get("tags", [])),
            keywords=list(item.get("keywords", [])),
            music_file=Path(music_raw) if music_raw else None,
            offline_demo=args.offline_demo,
        )
        results.append(run_job(req, cfg))

    print(f"\nBatch completed: {len(results)} video(s) saved.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Automated local AI video generator (Piper TTS + Pexels + FFmpeg)."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_check = sub.add_parser("check-env", help="Verify FFmpeg, Piper TTS, voice model, and API key.")
    p_check.add_argument("--config", default="", help="Optional path to custom YAML config.")
    p_check.set_defaults(func=cmd_check_env)

    p_gen = sub.add_parser("generate", help="Generate a single Short (1080x1920) or Long (1920x1080) MP4.")
    p_gen.add_argument("--topic", required=True, help="Video topic prompt.")
    p_gen.add_argument("--mode", choices=["short", "long"], default="short", help="Video format.")
    p_gen.add_argument("--duration", type=int, default=None, help="Target duration in seconds.")
    p_gen.add_argument("--title", default=None, help="Custom video title.")
    p_gen.add_argument("--description", default=None, help="Custom video description.")
    p_gen.add_argument("--tags", default="", help="Comma-separated tags.")
    p_gen.add_argument("--keywords", default="", help="Comma-separated Pexels video search keywords.")
    p_gen.add_argument("--music", default=None, help="Path to background music track.")
    p_gen.add_argument("--voice", default=None, help="Path to Piper .onnx voice model.")
    p_gen.add_argument("--no-subtitles", action="store_true", help="Do not burn subtitles into the MP4 (SRT is still saved).")
    p_gen.add_argument("--no-title-overlay", action="store_true", help="Disable opening title text overlay.")
    p_gen.add_argument("--offline-demo", action="store_true", help="Smoke-test FFmpeg pipeline using synthetic clips & tone audio.")
    p_gen.add_argument("--config", default="", help="Optional path to custom YAML config.")
    p_gen.set_defaults(func=cmd_generate)

    p_batch = sub.add_parser("batch", help="Generate multiple videos from a YAML topics file.")
    p_batch.add_argument("--topics", required=True, help="Path to topics YAML file.")
    p_batch.add_argument("--default-config", default="", help="Optional path to default YAML config.")
    p_batch.add_argument("--offline-demo", action="store_true", help="Run batch in offline demo mode.")
    p_batch.set_defaults(func=cmd_batch)

    return parser


def main(argv: List[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except Exception as exc:
        print(f"\n[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
