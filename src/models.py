"""Data models shared across the video generation pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Literal, Optional

VideoMode = Literal["short", "long"]


@dataclass
class VideoProfile:
    """Resolution, timing, and subtitle styling preset for a video format."""

    name: VideoMode
    width: int
    height: int
    orientation: Literal["portrait", "landscape"]
    min_duration: int
    max_duration: int
    default_duration: int
    words_per_minute: int
    subtitle_font_size: int
    subtitle_margin_v: int
    subtitle_max_chars: int
    subtitle_max_lines: int
    subtitle_font_name: str
    subtitle_outline: int


@dataclass
class VideoRequest:
    """User-configurable request describing one video to generate."""

    topic: str
    mode: VideoMode = "short"
    duration_seconds: Optional[int] = None
    title: Optional[str] = None
    description: Optional[str] = None
    tags: List[str] = field(default_factory=list)
    keywords: List[str] = field(default_factory=list)
    music_file: Optional[Path] = None
    voice_model: Optional[Path] = None
    burn_subtitles: bool = True
    show_title_overlay: bool = True
    offline_demo: bool = False
    slug: Optional[str] = None


@dataclass
class ScriptSection:
    """A logical section of the generated video script."""

    heading: str
    narration: str
    visual_queries: List[str] = field(default_factory=list)


@dataclass
class VideoScript:
    """Complete generated script along with metadata hints."""

    topic: str
    mode: VideoMode
    title: str
    description: str
    sections: List[ScriptSection]
    tags: List[str] = field(default_factory=list)
    source: str = "builtin"

    @property
    def full_narration(self) -> str:
        return " ".join(s.narration.strip() for s in self.sections if s.narration.strip())

    @property
    def word_count(self) -> int:
        return len(self.full_narration.split())

    def to_dict(self) -> dict:
        return {
            "topic": self.topic,
            "mode": self.mode,
            "title": self.title,
            "description": self.description,
            "tags": self.tags,
            "source": self.source,
            "word_count": self.word_count,
            "sections": [
                {
                    "heading": s.heading,
                    "narration": s.narration,
                    "visual_queries": s.visual_queries,
                }
                for s in self.sections
            ],
        }


@dataclass
class VoiceSegment:
    """Synthesized narration audio for one sentence/chunk and its exact timeline."""

    index: int
    section_index: int
    text: str
    audio_path: Path
    duration: float
    start_time: float
    end_time: float


@dataclass
class SubtitleCue:
    """Single subtitle cue aligned to narration timing."""

    index: int
    start_time: float
    end_time: float
    text: str


@dataclass
class ClipAsset:
    """Stock video clip downloaded or generated for assembly."""

    path: Path
    query: str
    duration: float
    width: int
    height: int
    source: str = "pexels"
    source_id: Optional[str] = None
    attribution_url: Optional[str] = None


@dataclass
class RenderResult:
    """Final artifacts produced by a single video generation job."""

    video_path: Path
    srt_path: Path
    ass_path: Path
    metadata_path: Path
    script_path: Path
    duration_seconds: float
    width: int
    height: int
    mode: VideoMode
    title: str
    clip_count: int
    segment_count: int
