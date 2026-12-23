"""FFmpeg video composition pipeline.

Combines normalized stock video clips, Piper TTS narration, optional ducked
background music, optional opening title overlay, and burned-in ASS subtitles
into an H.264/AAC MP4 ready for local playback or future YouTube upload.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import List, Optional

from .config import AppConfig
from .ffmpeg_utils import (
    escape_drawtext,
    escape_ffconcat_path,
    escape_filter_path,
    get_duration,
    run_command,
)
from .models import ClipAsset, VideoProfile

AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".ogg", ".flac", ".aac"}


def select_background_music(cfg: AppConfig, explicit_file: Optional[Path] = None) -> Optional[Path]:
    """Return explicitly requested music file or the first audio track in assets/music/."""
    if explicit_file is not None:
        resolved = explicit_file if explicit_file.is_absolute() else (cfg.root / explicit_file).resolve()
        if resolved.exists():
            return resolved
        raise FileNotFoundError(f"Requested background music file not found: {resolved}")

    if not cfg.music_dir.exists():
        return None
    for candidate in sorted(cfg.music_dir.iterdir()):
        if candidate.is_file() and candidate.suffix.lower() in AUDIO_EXTENSIONS:
            return candidate
    return None


def _pick_font_file(cfg: AppConfig) -> Optional[Path]:
    """Pick a local .ttf font in assets/fonts/ or standard Windows Arial Bold."""
    if cfg.fonts_dir.exists():
        for font in sorted(cfg.fonts_dir.glob("*.ttf")):
            return font
    for candidate in (
        Path(r"C:\Windows\Fonts\arialbd.ttf"),
        Path(r"C:\Windows\Fonts\arial.ttf"),
        Path(r"C:\Windows\Fonts\seguisb.ttf"),
    ):
        if candidate.exists():
            return candidate
    return None


def _normalize_clip(
    clip: ClipAsset,
    target_duration: float,
    output_path: Path,
    profile: VideoProfile,
    cfg: AppConfig,
    ffmpeg_bin: str,
) -> Path:
    """Scale, center-crop, set FPS, strip audio, and trim/loop a clip to exact duration."""
    vf = (
        f"scale={profile.width}:{profile.height}:force_original_aspect_ratio=increase,"
        f"crop={profile.width}:{profile.height},"
        f"fps={cfg.fps},"
        f"setsar=1"
    )
    cmd = [
        ffmpeg_bin,
        "-y",
        "-stream_loop",
        "-1",
        "-i",
        str(clip.path),
        "-t",
        f"{target_duration:.3f}",
        "-vf",
        vf,
        "-an",
        "-c:v",
        cfg.video_codec,
        "-preset",
        "veryfast",
        "-crf",
        str(min(28, cfg.crf + 1)),
        "-pix_fmt",
        cfg.pixel_format,
        str(output_path),
    ]
    run_command(cmd)
    return output_path


def _concat_video_clips(
    clip_paths: List[Path],
    output_path: Path,
    work_dir: Path,
    ffmpeg_bin: str,
) -> Path:
    """Concatenate normalized clips seamlessly using FFmpeg's concat demuxer."""
    concat_file = work_dir / "clips_concat.txt"
    lines = [f"file '{escape_ffconcat_path(p)}'" for p in clip_paths]
    concat_file.write_text("\n".join(lines) + "\n", encoding="utf-8")

    cmd = [
        ffmpeg_bin,
        "-y",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_file),
        "-c",
        "copy",
        str(output_path),
    ]
    run_command(cmd)
    return output_path


def _build_title_filter(title: str, profile: VideoProfile, cfg: AppConfig) -> Optional[str]:
    """Optional subtle top/center opening title overlay."""
    if cfg.title_overlay_seconds <= 0 or not title.strip():
        return None
    font_path = _pick_font_file(cfg)
    if not font_path:
        return None

    short_title = title.strip()
    if len(short_title) > 58:
        short_title = short_title[:55].rstrip() + "..."
    escaped_text = escape_drawtext(short_title)
    escaped_font = escape_filter_path(font_path)
    font_size = 52 if profile.name == "short" else 44
    y_pos = 210 if profile.name == "short" else 76
    end_t = cfg.title_overlay_seconds
    return (
        f"drawtext=fontfile='{escaped_font}':text='{escaped_text}':"
        f"fontsize={font_size}:fontcolor=white:borderw=4:bordercolor=black@0.75:"
        f"box=1:boxcolor=black@0.42:boxborderw=18:"
        f"x=(w-text_w)/2:y={y_pos}:"
        f"enable='between(t,0,{end_t:.2f})'"
    )


def compose_video(
    clips: List[ClipAsset],
    voice_wav: Path,
    ass_path: Path,
    output_mp4: Path,
    title: str,
    profile: VideoProfile,
    cfg: AppConfig,
    work_dir: Path,
    ffmpeg_bin: str,
    ffprobe_bin: str,
    music_file: Optional[Path] = None,
    burn_subtitles: bool = True,
    show_title_overlay: bool = True,
) -> float:
    """Assemble final MP4 and return its verified duration in seconds."""
    if not clips:
        raise ValueError("Cannot compose video without at least one video clip.")

    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    voice_duration = get_duration(voice_wav, ffprobe_bin)
    # Add brief breathing tail at the end of narration.
    target_total = max(1.0, voice_duration + 0.5)

    # 1) Normalize clips to exact target resolution, FPS, and total duration.
    norm_dir = work_dir / "normalized_clips"
    norm_dir.mkdir(parents=True, exist_ok=True)

    per_clip_target = (
        cfg.short_clip_duration if profile.name == "short" else cfg.long_clip_duration
    )
    segment_count = max(1, math.ceil(target_total / max(2.0, per_clip_target)))
    base_slice = target_total / segment_count

    normalized_paths: List[Path] = []
    for idx in range(segment_count):
        clip = clips[idx % len(clips)]
        slice_dur = base_slice if idx < segment_count - 1 else (target_total - base_slice * (segment_count - 1))
        norm_path = norm_dir / f"norm_{idx:04d}.mp4"
        _normalize_clip(clip, max(0.5, slice_dur), norm_path, profile, cfg, ffmpeg_bin)
        normalized_paths.append(norm_path)

    visual_track = work_dir / "visual_track.mp4"
    _concat_video_clips(normalized_paths, visual_track, work_dir, ffmpeg_bin)

    # 2) Build video filter chain (optional opening title + burned-in ASS subtitles + fade out).
    vf_filters: List[str] = []
    if show_title_overlay:
        title_filter = _build_title_filter(title, profile, cfg)
        if title_filter:
            vf_filters.append(title_filter)

    if burn_subtitles and ass_path.exists():
        escaped_ass = escape_filter_path(ass_path)
        vf_filters.append(f"ass='{escaped_ass}'")

    fade_start = max(0.0, target_total - cfg.fade_out_seconds)
    if cfg.fade_out_seconds > 0 and target_total > cfg.fade_out_seconds + 0.5:
        vf_filters.append(f"fade=t=out:st={fade_start:.2f}:d={cfg.fade_out_seconds:.2f}")

    # 3) Build final FFmpeg command with voice-over + optional looped/ducked music.
    music_path = select_background_music(cfg, music_file)
    cmd = [ffmpeg_bin, "-y", "-i", str(visual_track), "-i", str(voice_wav)]

    if music_path:
        cmd.extend(["-stream_loop", "-1", "-i", str(music_path)])
        af = (
            f"[1:a]volume={cfg.voice_volume:.2f},apad[voice];"
            f"[2:a]volume={cfg.music_volume:.2f},"
            f"afade=t=out:st={fade_start:.2f}:d={cfg.fade_out_seconds:.2f}[bgm];"
            f"[voice][bgm]amix=inputs=2:duration=first:dropout_transition=2[aout]"
        )
        filter_complex = af
        if vf_filters:
            filter_complex = f"[0:v]{','.join(vf_filters)}[vout];{af}"
            cmd.extend(["-filter_complex", filter_complex, "-map", "[vout]", "-map", "[aout]"])
        else:
            cmd.extend(["-filter_complex", filter_complex, "-map", "0:v", "-map", "[aout]"])
    else:
        af_simple = f"volume={cfg.voice_volume:.2f},apad"
        if cfg.fade_out_seconds > 0 and target_total > cfg.fade_out_seconds + 0.5:
            af_simple += f",afade=t=out:st={fade_start:.2f}:d={cfg.fade_out_seconds:.2f}"
        if vf_filters:
            cmd.extend(["-vf", ",".join(vf_filters)])
        cmd.extend(["-af", af_simple, "-map", "0:v:0", "-map", "1:a:0"])

    cmd.extend(
        [
            "-t",
            f"{target_total:.3f}",
            "-c:v",
            cfg.video_codec,
            "-preset",
            cfg.preset,
            "-crf",
            str(cfg.crf),
            "-pix_fmt",
            cfg.pixel_format,
            "-c:a",
            cfg.audio_codec,
            "-b:a",
            cfg.audio_bitrate,
            "-movflags",
            "+faststart",
            str(output_mp4),
        ]
    )
    run_command(cmd)
    return get_duration(output_mp4, ffprobe_bin)
