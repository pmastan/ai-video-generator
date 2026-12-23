"""Automatic SRT and styled ASS subtitle generation from exact VoiceSegment timings."""

from __future__ import annotations

import textwrap
from pathlib import Path
from typing import List

from .models import SubtitleCue, VideoProfile, VoiceSegment


def format_srt_timestamp(seconds: float) -> str:
    """Format seconds as HH:MM:SS,mmm for SubRip (.srt)."""
    total_ms = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def format_ass_timestamp(seconds: float) -> str:
    """Format seconds as H:MM:SS.cc for Advanced SubStation Alpha (.ass)."""
    total_cs = max(0, int(round(seconds * 100)))
    hours, rem = divmod(total_cs, 360_000)
    minutes, rem = divmod(rem, 6_000)
    secs, cs = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def _split_text_for_cues(text: str, max_chars_per_cue: int) -> List[str]:
    """Break a longer narration segment into readable subtitle cards."""
    words = text.split()
    if not words:
        return []
    cues: List[str] = []
    current: List[str] = []
    current_len = 0

    for word in words:
        added = len(word) if not current else len(word) + 1
        if current and current_len + added > max_chars_per_cue:
            cues.append(" ".join(current))
            current = [word]
            current_len = len(word)
        else:
            current.append(word)
            current_len += added
    if current:
        cues.append(" ".join(current))
    return cues


def build_subtitle_cues(segments: List[VoiceSegment], profile: VideoProfile) -> List[SubtitleCue]:
    """Convert VoiceSegments into crisp, evenly timed SubtitleCues."""
    max_chars_per_cue = profile.subtitle_max_chars * profile.subtitle_max_lines
    cues: List[SubtitleCue] = []
    cue_idx = 1

    for seg in segments:
        pieces = _split_text_for_cues(seg.text, max_chars_per_cue=max_chars_per_cue)
        if not pieces:
            continue
        total_chars = sum(max(1, len(p)) for p in pieces)
        cursor = seg.start_time
        for idx, piece in enumerate(pieces):
            if idx == len(pieces) - 1:
                end_time = seg.end_time
            else:
                share = max(1, len(piece)) / float(total_chars)
                end_time = cursor + (seg.duration * share)
            cues.append(
                SubtitleCue(
                    index=cue_idx,
                    start_time=cursor,
                    end_time=max(cursor + 0.25, end_time),
                    text=piece,
                )
            )
            cursor = end_time
            cue_idx += 1

    return cues


def _wrap_cue_lines(text: str, width: int, max_lines: int) -> List[str]:
    wrapped = textwrap.wrap(text, width=width, break_long_words=False, break_on_hyphens=False)
    if len(wrapped) <= max_lines:
        return wrapped
    head = wrapped[: max_lines - 1]
    tail = " ".join(wrapped[max_lines - 1 :])
    head.append(tail)
    return head


def write_srt(cues: List[SubtitleCue], output_path: Path, profile: VideoProfile) -> Path:
    """Write standard UTF-8 SubRip (.srt) subtitle file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    blocks: List[str] = []
    for cue in cues:
        lines = _wrap_cue_lines(cue.text, profile.subtitle_max_chars, profile.subtitle_max_lines)
        blocks.append(
            f"{cue.index}\n"
            f"{format_srt_timestamp(cue.start_time)} --> {format_srt_timestamp(cue.end_time)}\n"
            + "\n".join(lines)
        )
    output_path.write_text("\n\n".join(blocks) + "\n", encoding="utf-8")
    return output_path


def write_ass(cues: List[SubtitleCue], output_path: Path, profile: VideoProfile) -> Path:
    """Write styled Advanced SubStation Alpha (.ass) subtitles tuned for 9:16 vs 16:9."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    margin_lr = 70 if profile.name == "short" else 110
    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {profile.width}\n"
        f"PlayResY: {profile.height}\n"
        "WrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{profile.subtitle_font_name},{profile.subtitle_font_size},"
        "&H00FFFFFF,&H0000FFFF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,"
        f"{profile.subtitle_outline},2,2,{margin_lr},{margin_lr},{profile.subtitle_margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )
    events: List[str] = []
    for cue in cues:
        lines = _wrap_cue_lines(cue.text, profile.subtitle_max_chars, profile.subtitle_max_lines)
        ass_text = r"\N".join(line.replace("{", "(").replace("}", ")") for line in lines)
        events.append(
            f"Dialogue: 0,{format_ass_timestamp(cue.start_time)},"
            f"{format_ass_timestamp(cue.end_time)},Default,,0,0,0,,{ass_text}"
        )

    output_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return output_path
