"""Video metadata builder (titles, descriptions, chapters, tags) saved as JSON."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import List

from .models import ClipAsset, VideoProfile, VideoScript, VoiceSegment


def _format_chapter_time(seconds: float) -> str:
    total = max(0, int(seconds))
    mins, secs = divmod(total, 60)
    hours, mins = divmod(mins, 60)
    if hours:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def build_chapters(script: VideoScript, segments: List[VoiceSegment]) -> List[dict]:
    """Compute chapter timestamps from the first VoiceSegment of each script section."""
    first_start_by_section = {}
    for seg in segments:
        first_start_by_section.setdefault(seg.section_index, seg.start_time)

    chapters: List[dict] = []
    for idx, section in enumerate(script.sections):
        if idx not in first_start_by_section:
            continue
        ts = 0.0 if idx == 0 else first_start_by_section[idx]
        chapters.append(
            {
                "timestamp": _format_chapter_time(ts),
                "seconds": round(ts, 2),
                "title": section.heading,
            }
        )
    return chapters


def write_metadata(
    output_path: Path,
    script: VideoScript,
    profile: VideoProfile,
    segments: List[VoiceSegment],
    clips: List[ClipAsset],
    video_path: Path,
    srt_path: Path,
    duration_seconds: float,
) -> Path:
    """Save ready-to-use title, description, tags, and chapter metadata beside the MP4."""
    chapters = build_chapters(script, segments) if profile.name == "long" else []

    description = script.description
    if chapters:
        chapter_lines = "\n".join(f"{c['timestamp']} {c['title']}" for c in chapters)
        description = f"{description}\n\nChapters:\n{chapter_lines}"

    attributions = sorted(
        {c.attribution_url for c in clips if c.attribution_url}
    )

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "uploaded_to_youtube": False,
        "mode": profile.name,
        "resolution": f"{profile.width}x{profile.height}",
        "duration_seconds": round(duration_seconds, 2),
        "title": script.title,
        "description": description,
        "tags": script.tags,
        "chapters": chapters,
        "script_source": script.source,
        "video_file": str(video_path),
        "subtitle_file": str(srt_path),
        "pexels_attributions": attributions,
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return output_path
