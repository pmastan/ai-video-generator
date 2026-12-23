"""FFmpeg and FFprobe discovery, probing, and safe subprocess execution."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple


class FFmpegError(RuntimeError):
    """Raised when FFmpeg or FFprobe is missing or returns a non-zero exit code."""


def find_binary(name: str, override: str = "") -> Optional[str]:
    """Locate a binary using explicit override or PATH lookup."""
    if override:
        override_path = Path(override)
        if override_path.exists():
            return str(override_path)
        found = shutil.which(override)
        if found:
            return found
    return shutil.which(name)


def require_ffmpeg_tools(ffmpeg_override: str = "", ffprobe_override: str = "") -> Tuple[str, str]:
    """Return resolved (ffmpeg, ffprobe) executable paths or raise FFmpegError."""
    ffmpeg = find_binary("ffmpeg", ffmpeg_override)
    ffprobe = find_binary("ffprobe", ffprobe_override)
    if not ffmpeg:
        raise FFmpegError(
            "FFmpeg was not found in PATH. Install it on Windows with:\n"
            "  winget install Gyan.FFmpeg\n"
            "Then open a new terminal (or set FFMPEG_BIN in .env)."
        )
    if not ffprobe:
        raise FFmpegError(
            "FFprobe was not found in PATH. Install Gyan.FFmpeg or set FFPROBE_BIN in .env."
        )
    return ffmpeg, ffprobe


def run_command(cmd: List[str], cwd: Optional[Path] = None) -> subprocess.CompletedProcess:
    """Execute an FFmpeg/FFprobe command with clean error reporting."""
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        tail = "\n".join(proc.stderr.splitlines()[-25:])
        raise FFmpegError(
            f"Command failed (exit {proc.returncode}): {' '.join(cmd)}\n{tail}"
        )
    return proc


def probe_media(path: Path, ffprobe_bin: str) -> Dict:
    """Return parsed ffprobe JSON metadata for a media file."""
    cmd = [
        ffprobe_bin,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    proc = run_command(cmd)
    return json.loads(proc.stdout)


def get_duration(path: Path, ffprobe_bin: str) -> float:
    """Return media duration in seconds."""
    info = probe_media(path, ffprobe_bin)
    raw = info.get("format", {}).get("duration")
    if raw is not None:
        return float(raw)
    for stream in info.get("streams", []):
        if stream.get("duration") is not None:
            return float(stream["duration"])
    return 0.0


def get_video_dimensions(path: Path, ffprobe_bin: str) -> Tuple[int, int]:
    """Return (width, height) for the first video stream."""
    info = probe_media(path, ffprobe_bin)
    for stream in info.get("streams", []):
        if stream.get("codec_type") == "video":
            return int(stream.get("width", 0)), int(stream.get("height", 0))
    return 0, 0


def escape_ffconcat_path(path: Path) -> str:
    """Escape a file path for FFmpeg's concat demuxer list file on Windows."""
    posix = path.resolve().as_posix()
    return posix.replace("'", "'\\''")


def escape_filter_path(path: Path) -> str:
    """Escape a file path for FFmpeg filter arguments (subtitles/fontfile) on Windows."""
    posix = path.resolve().as_posix()
    posix = posix.replace("\\", "/")
    posix = posix.replace(":", "\\:")
    posix = posix.replace("'", "\\'")
    posix = posix.replace("[", "\\[").replace("]", "\\]")
    posix = posix.replace(",", "\\,")
    return posix


def escape_drawtext(text: str) -> str:
    """Escape arbitrary text for FFmpeg drawtext filter."""
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\u2019")
        .replace("%", "\\%")
        .replace(",", "\\,")
        .replace(";", "\\;")
    )
