"""End-to-end orchestration pipeline for generating one local MP4 video."""

from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import List

from .config import AppConfig
from .ffmpeg_utils import require_ffmpeg_tools
from .metadata import write_metadata
from .models import RenderResult, VideoRequest
from .pexels_client import PexelsClient, generate_offline_demo_clips
from .script_generator import generate_script
from .subtitles import build_subtitle_cues, write_ass, write_srt
from .tts_piper import synthesize_script
from .video_composer import compose_video


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    return cleaned[:48] or "video"


def run_job(request: VideoRequest, cfg: AppConfig) -> RenderResult:
    """Execute: script -> Piper TTS -> subtitles -> Pexels clips -> FFmpeg MP4 -> metadata."""
    ffmpeg_bin, ffprobe_bin = require_ffmpeg_tools(cfg.ffmpeg_bin, cfg.ffprobe_bin)
    profile = cfg.profiles[request.mode]

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    slug = request.slug or _slugify(request.title or request.topic)
    job_id = f"{request.mode}_{slug}_{timestamp}"

    work_dir = cfg.output_dir / "work" / job_id
    work_dir.mkdir(parents=True, exist_ok=True)
    out_folder = cfg.output_dir / ("shorts" if request.mode == "short" else "long")
    out_folder.mkdir(parents=True, exist_ok=True)

    print(f"[1/6] Generating {request.mode} script for: {request.topic}")
    script = generate_script(request, cfg)
    script_path = work_dir / "script.json"
    script_path.write_text(json.dumps(script.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"      -> Source: {script.source} | Sections: {len(script.sections)} | Words: {script.word_count}")

    print("[2/6] Synthesizing local narration audio (Piper TTS)...")
    segments, voice_wav = synthesize_script(
        script=script,
        work_dir=work_dir,
        cfg=cfg,
        voice_model=request.voice_model,
        offline_demo=request.offline_demo,
    )
    total_voice_duration = segments[-1].end_time
    print(f"      -> Segments: {len(segments)} | Narration duration: {total_voice_duration:.1f}s")

    print("[3/6] Generating SRT and styled ASS subtitles...")
    cues = build_subtitle_cues(segments, profile)
    srt_path = out_folder / f"{job_id}.srt"
    ass_path = work_dir / f"{job_id}.ass"
    write_srt(cues, srt_path, profile)
    write_ass(cues, ass_path, profile)
    print(f"      -> Subtitle cues: {len(cues)} | Saved SRT: {srt_path.name}")

    print("[4/6] Collecting stock video footage...")
    all_queries: List[str] = list(request.keywords)
    for sec in script.sections:
        for q in sec.visual_queries:
            if q not in all_queries:
                all_queries.append(q)

    if request.offline_demo:
        clips = generate_offline_demo_clips(
            work_dir=work_dir,
            profile=profile,
            ffmpeg_bin=ffmpeg_bin,
            fps=cfg.fps,
            count=4,
            clip_duration=5.0,
        )
        print(f"      -> Offline demo clips created: {len(clips)}")
    else:
        client = PexelsClient(cfg)
        clip_target = cfg.short_clip_duration if profile.name == "short" else cfg.long_clip_duration
        clips = client.collect_clips(
            queries=all_queries,
            profile=profile,
            total_duration=total_voice_duration + 1.0,
            clip_duration_target=clip_target,
            ffprobe_bin=ffprobe_bin,
        )
        print(f"      -> Stock clips ready: {len(clips)}")

    output_mp4 = out_folder / f"{job_id}.mp4"
    print(f"[5/6] Rendering {profile.width}x{profile.height} MP4 with FFmpeg...")
    final_duration = compose_video(
        clips=clips,
        voice_wav=voice_wav,
        ass_path=ass_path,
        output_mp4=output_mp4,
        title=script.title,
        profile=profile,
        cfg=cfg,
        work_dir=work_dir,
        ffmpeg_bin=ffmpeg_bin,
        ffprobe_bin=ffprobe_bin,
        music_file=request.music_file,
        burn_subtitles=request.burn_subtitles,
        show_title_overlay=request.show_title_overlay,
    )
    print(f"      -> Render complete: {output_mp4} ({final_duration:.1f}s)")

    metadata_path = out_folder / f"{job_id}.json"
    print("[6/6] Exporting metadata JSON (title, description, tags, chapters)...")
    write_metadata(
        output_path=metadata_path,
        script=script,
        profile=profile,
        segments=segments,
        clips=clips,
        video_path=output_mp4,
        srt_path=srt_path,
        duration_seconds=final_duration,
    )

    return RenderResult(
        video_path=output_mp4,
        srt_path=srt_path,
        ass_path=ass_path,
        metadata_path=metadata_path,
        script_path=script_path,
        duration_seconds=final_duration,
        width=profile.width,
        height=profile.height,
        mode=request.mode,
        title=script.title,
        clip_count=len(clips),
        segment_count=len(segments),
    )
