"""Pexels Videos API client with orientation filtering, local caching, and offline demo clips."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

import requests

from .config import AppConfig
from .ffmpeg_utils import get_duration, get_video_dimensions, run_command
from .models import ClipAsset, VideoProfile

PEXELS_SEARCH_URL = "https://api.pexels.com/videos/search"


class PexelsError(RuntimeError):
    """Raised when Pexels API configuration or download fails."""


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", value.strip().lower()).strip("_")
    return cleaned[:40] or "clip"


def _pick_best_video_file(video: dict, profile: VideoProfile) -> Optional[dict]:
    """Select the highest-quality MP4 stream matching the target resolution/orientation."""
    files = [f for f in video.get("video_files", []) if f.get("file_type") == "video/mp4" and f.get("link")]
    if not files:
        return None

    target_w, target_h = profile.width, profile.height
    want_portrait = profile.orientation == "portrait"

    def score(f: dict) -> Tuple[int, int, int]:
        w = int(f.get("width") or 0)
        h = int(f.get("height") or 0)
        is_portrait = h >= w
        orientation_match = 1 if (is_portrait == want_portrait) else 0
        # Prefer clips at or above target size, otherwise closest lower HD clip.
        meets_target = 1 if (w >= target_w * 0.7 and h >= target_h * 0.7) else 0
        pixel_diff = -abs((w * h) - (target_w * target_h))
        return (orientation_match, meets_target, pixel_diff)

    return max(files, key=score)


class PexelsClient:
    """Downloads and caches stock video clips from Pexels."""

    def __init__(self, cfg: AppConfig):
        self.cfg = cfg
        self.index_path = cfg.cache_dir / "index.json"
        self.cache_index: Dict[str, List[dict]] = self._load_index()

    def _load_index(self) -> Dict[str, List[dict]]:
        if self.index_path.exists():
            try:
                return json.loads(self.index_path.read_text(encoding="utf-8"))
            except Exception:
                return {}
        return {}

    def _save_index(self) -> None:
        self.cfg.cache_dir.mkdir(parents=True, exist_ok=True)
        self.index_path.write_text(json.dumps(self.cache_index, indent=2), encoding="utf-8")

    def _headers(self) -> Dict[str, str]:
        if not self.cfg.pexels_api_key or self.cfg.pexels_api_key == "your_pexels_api_key_here":
            raise PexelsError(
                "PEXELS_API_KEY is not configured.\n"
                "Get a free API key at https://www.pexels.com/api/ and add it to your .env file:\n"
                "  PEXELS_API_KEY=your_real_key"
            )
        return {"Authorization": self.cfg.pexels_api_key}

    def search_videos(self, query: str, profile: VideoProfile, page: int = 1) -> List[dict]:
        """Query Pexels video search endpoint for a specific query and orientation."""
        params = {
            "query": query,
            "orientation": profile.orientation,
            "size": "large",
            "per_page": self.cfg.pexels_per_page,
            "page": page,
        }
        try:
            resp = requests.get(
                PEXELS_SEARCH_URL,
                headers=self._headers(),
                params=params,
                timeout=self.cfg.pexels_request_timeout,
            )
        except requests.RequestException as exc:
            raise PexelsError(f"Network error contacting Pexels API for '{query}': {exc}") from exc

        if resp.status_code == 401:
            raise PexelsError("Pexels API rejected the key (HTTP 401). Double-check PEXELS_API_KEY in .env.")
        if resp.status_code == 429:
            raise PexelsError("Pexels API rate limit reached (HTTP 429). Wait a moment and retry.")
        if resp.status_code >= 400:
            raise PexelsError(f"Pexels API error {resp.status_code} for '{query}': {resp.text[:250]}")

        data = resp.json()
        return list(data.get("videos", []))

    def _download_file(self, url: str, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        with requests.get(url, stream=True, timeout=self.cfg.pexels_download_timeout) as resp:
            resp.raise_for_status()
            with tmp.open("wb") as handle:
                for chunk in resp.iter_content(chunk_size=1024 * 128):
                    if chunk:
                        handle.write(chunk)
        tmp.replace(dest)

    def fetch_clips_for_query(
        self,
        query: str,
        profile: VideoProfile,
        needed: int,
        used_ids: Set[str],
    ) -> List[ClipAsset]:
        """Return up to `needed` cached or freshly downloaded clips for `query`."""
        cache_key = f"{profile.orientation}:{_slugify(query)}"
        results: List[ClipAsset] = []

        # 1) Reuse valid cached clips first.
        cached_entries = self.cache_index.get(cache_key, [])
        for entry in cached_entries:
            cid = str(entry.get("source_id", ""))
            cpath = Path(entry.get("path", ""))
            if not cpath.exists() or cid in used_ids:
                continue
            results.append(
                ClipAsset(
                    path=cpath,
                    query=query,
                    duration=float(entry.get("duration", 0.0)),
                    width=int(entry.get("width", profile.width)),
                    height=int(entry.get("height", profile.height)),
                    source="pexels_cache",
                    source_id=cid,
                    attribution_url=entry.get("attribution_url"),
                )
            )
            used_ids.add(cid)
            if len(results) >= needed:
                return results

        # 2) Fetch fresh candidates from Pexels API.
        videos = self.search_videos(query, profile)
        new_entries = list(cached_entries)

        for video in videos:
            vid_id = str(video.get("id", ""))
            if not vid_id or vid_id in used_ids:
                continue
            dur = float(video.get("duration") or 0.0)
            if dur < self.cfg.pexels_min_clip_duration or dur > self.cfg.pexels_max_clip_duration:
                continue

            best_file = _pick_best_video_file(video, profile)
            if not best_file:
                continue

            digest = hashlib.sha1(f"{profile.orientation}:{vid_id}".encode("utf-8")).hexdigest()[:8]
            filename = f"{profile.orientation}_{_slugify(query)}_{vid_id}_{digest}.mp4"
            dest = self.cfg.cache_dir / filename
            if not dest.exists():
                self._download_file(best_file["link"], dest)

            asset = ClipAsset(
                path=dest,
                query=query,
                duration=dur,
                width=int(best_file.get("width") or profile.width),
                height=int(best_file.get("height") or profile.height),
                source="pexels",
                source_id=vid_id,
                attribution_url=video.get("url"),
            )
            results.append(asset)
            used_ids.add(vid_id)
            new_entries.append(
                {
                    "source_id": vid_id,
                    "path": str(dest),
                    "duration": dur,
                    "width": asset.width,
                    "height": asset.height,
                    "attribution_url": asset.attribution_url,
                }
            )
            if len(results) >= needed:
                break

        if new_entries != cached_entries:
            self.cache_index[cache_key] = new_entries
            self._save_index()

        return results

    def collect_clips(
        self,
        queries: Sequence[str],
        profile: VideoProfile,
        total_duration: float,
        clip_duration_target: float,
        ffprobe_bin: Optional[str] = None,
    ) -> List[ClipAsset]:
        """Collect enough Pexels clips to visually cover `total_duration` seconds."""
        cleaned_queries = [q.strip() for q in queries if q and q.strip()]
        if not cleaned_queries:
            cleaned_queries = ["nature landscape", "abstract light", "city timelapse"]

        desired_clips = max(3, int((total_duration / max(2.0, clip_duration_target)) + 0.999))
        # Cap distinct downloads to keep long videos fast & respectful of API quotas.
        max_unique = min(desired_clips, 20 if profile.name == "long" else 12)
        per_query = max(1, (max_unique + len(cleaned_queries) - 1) // len(cleaned_queries))

        pool: List[ClipAsset] = []
        used_ids: Set[str] = set()

        for query in cleaned_queries:
            if len(pool) >= max_unique:
                break
            try:
                found = self.fetch_clips_for_query(query, profile, per_query, used_ids)
                pool.extend(found)
            except PexelsError:
                if not pool:
                    raise

        # Broad fallback search if topic-specific queries returned too few clips.
        if len(pool) < 2:
            for fallback in ("abstract background", "city skyline", "nature landscape"):
                if len(pool) >= 4:
                    break
                found = self.fetch_clips_for_query(fallback, profile, 3, used_ids)
                pool.extend(found)

        if not pool:
            raise PexelsError(f"No Pexels video clips found for queries: {cleaned_queries}")

        # Verify actual duration/dimensions with ffprobe if available.
        if ffprobe_bin:
            for clip in pool:
                if clip.duration <= 0:
                    clip.duration = get_duration(clip.path, ffprobe_bin)
                if clip.width <= 0 or clip.height <= 0:
                    clip.width, clip.height = get_video_dimensions(clip.path, ffprobe_bin)

        # Build sequence covering desired_clips without repeating the same clip back-to-back.
        if not self.cfg.pexels_allow_clip_reuse or len(pool) >= desired_clips:
            return pool[:desired_clips]

        sequence: List[ClipAsset] = []
        for idx in range(desired_clips):
            sequence.append(pool[idx % len(pool)])
        return sequence


def generate_offline_demo_clips(
    work_dir: Path,
    profile: VideoProfile,
    ffmpeg_bin: str,
    fps: int,
    count: int = 4,
    clip_duration: float = 5.0,
) -> List[ClipAsset]:
    """Generate clean gradient/color stock clip placeholders with FFmpeg for offline testing."""
    demo_dir = work_dir / "demo_clips"
    demo_dir.mkdir(parents=True, exist_ok=True)
    palettes = [
        ("0x0f172a", "0x2563eb"),
        ("0x1e1b4b", "0x7c3aed"),
        ("0x064e3b", "0x059669"),
        ("0x3b0764", "0xdb2777"),
    ]
    clips: List[ClipAsset] = []
    for i in range(count):
        c1, _c2 = palettes[i % len(palettes)]
        out_path = demo_dir / f"demo_{i + 1:02d}.mp4"
        if not out_path.exists():
            vf = (
                f"color=c={c1}:s={profile.width}x{profile.height}:d={clip_duration:.2f}:r={fps},"
                f"drawbox=x=iw*0.1:y=ih*0.1:w=iw*0.8:h=ih*0.8:color=white@0.06:t=6,"
                f"drawbox=x='mod(t*140,iw)':y=0:w=18:h=ih:color=white@0.08:t=fill"
            )
            cmd = [
                ffmpeg_bin,
                "-y",
                "-f",
                "lavfi",
                "-i",
                vf,
                "-t",
                f"{clip_duration:.2f}",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-preset",
                "veryfast",
                str(out_path),
            ]
            run_command(cmd)
        clips.append(
            ClipAsset(
                path=out_path,
                query="offline_demo",
                duration=clip_duration,
                width=profile.width,
                height=profile.height,
                source="offline_demo",
                source_id=f"demo_{i + 1}",
            )
        )
    return clips
