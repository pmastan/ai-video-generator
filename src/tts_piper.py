"""Local Piper TTS voice-over synthesis wrapper.

Supports:
1. Standalone Piper executable (`PIPER_EXE`, `assets/piper/piper.exe`, or `piper` in PATH).
2. Python `piper-tts` package (`python -m piper` or `piper.PiperVoice`).
3. Offline synthetic silence/tone fallback strictly when `--offline-demo` is passed
   so the FFmpeg composition pipeline can be smoke-tested before downloading a voice model.
"""

from __future__ import annotations

import math
import re
import shutil
import struct
import subprocess
import sys
import wave
from pathlib import Path
from typing import List, Optional, Tuple

from .config import AppConfig
from .models import VideoScript, VoiceSegment


class PiperTTSError(RuntimeError):
    """Raised when Piper TTS is unavailable or fails to synthesize audio."""


def split_into_sentences(text: str, max_words_per_chunk: int = 18) -> List[str]:
    """Split narration text into natural spoken chunks for clean timing and subtitles."""
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return []

    raw_sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", cleaned) if s.strip()]
    chunks: List[str] = []

    for sentence in raw_sentences:
        words = sentence.split()
        if len(words) <= max_words_per_chunk:
            chunks.append(sentence)
            continue
        # Split long sentences on commas/semicolons first.
        parts = [p.strip() for p in re.split(r"(?<=[,;:])\s+", sentence) if p.strip()]
        buffer: List[str] = []
        for part in parts:
            part_words = part.split()
            if buffer and len(buffer) + len(part_words) > max_words_per_chunk:
                chunks.append(" ".join(buffer))
                buffer = list(part_words)
            else:
                buffer.extend(part_words)
        if buffer:
            # Final hard wrap safeguard if a single clause is still very long.
            while len(buffer) > max_words_per_chunk:
                chunks.append(" ".join(buffer[:max_words_per_chunk]))
                buffer = buffer[max_words_per_chunk:]
            if buffer:
                chunks.append(" ".join(buffer))

    return chunks


def find_piper_backend(cfg: AppConfig) -> Tuple[Optional[str], Optional[str]]:
    """Detect how to invoke Piper TTS.

    Returns (backend_kind, location):
      - ("exe", "/path/to/piper.exe")
      - ("python_api", "piper.PiperVoice")
      - ("python_cli", "<python> -m piper")
      - (None, None)
    """
    if cfg.piper_exe:
        exe_path = Path(cfg.piper_exe)
        if exe_path.exists():
            return "exe", str(exe_path)
        found = shutil.which(cfg.piper_exe)
        if found:
            return "exe", found

    local_candidates = [
        cfg.root / "assets" / "piper" / "piper.exe",
        cfg.root / "assets" / "piper" / "piper" / "piper.exe",
    ]
    for candidate in local_candidates:
        if candidate.exists():
            return "exe", str(candidate)

    path_exe = shutil.which("piper")
    if path_exe:
        return "exe", path_exe

    try:
        import piper  # noqa: F401
        from piper import PiperVoice  # noqa: F401

        return "python_api", "piper.PiperVoice"
    except Exception:
        pass

    try:
        import importlib.util

        if importlib.util.find_spec("piper") is not None:
            return "python_cli", f"{sys.executable} -m piper"
    except Exception:
        pass

    return None, None


def get_wav_duration(wav_path: Path) -> float:
    """Measure exact duration of a PCM WAV file using stdlib wave."""
    with wave.open(str(wav_path), "rb") as wf:
        frames = wf.getnframes()
        rate = wf.getframerate()
        return frames / float(rate) if rate else 0.0


def _write_demo_tone_wav(output_path: Path, text: str, sample_rate: int = 22050, wpm: int = 155) -> float:
    """Create a soft, deterministic WAV placeholder strictly for offline smoke tests."""
    words = max(1, len(text.split()))
    duration = max(1.0, (words / float(wpm)) * 60.0)
    total_frames = int(duration * sample_rate)
    amp = 0.06  # quiet pleasant chime bed
    freq = 220.0

    with wave.open(str(output_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(total_frames):
            t = i / sample_rate
            env = 1.0
            if t < 0.05:
                env = t / 0.05
            elif t > duration - 0.08:
                env = max(0.0, (duration - t) / 0.08)
            sample = int(32767 * amp * env * math.sin(2.0 * math.pi * freq * t))
            frames.extend(struct.pack("<h", sample))
        wf.writeframes(bytes(frames))
    return duration


def _synthesize_with_exe(
    piper_exe: str,
    model_path: Path,
    text: str,
    output_path: Path,
    cfg: AppConfig,
) -> None:
    cmd = [
        piper_exe,
        "--model",
        str(model_path),
        "--output_file",
        str(output_path),
        "--length_scale",
        str(cfg.tts_length_scale),
        "--noise_scale",
        str(cfg.tts_noise_scale),
        "--noise_w",
        str(cfg.tts_noise_w),
        "--sentence_silence",
        str(cfg.tts_sentence_silence),
    ]
    proc = subprocess.run(
        cmd,
        input=text,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0 or not output_path.exists():
        raise PiperTTSError(
            f"Piper CLI failed (exit {proc.returncode}):\n{proc.stderr.strip()}"
        )


def _synthesize_with_python_cli(
    model_path: Path,
    text: str,
    output_path: Path,
    cfg: AppConfig,
) -> None:
    cmd = [
        sys.executable,
        "-m",
        "piper",
        "--model",
        str(model_path),
        "--output_file",
        str(output_path),
        "--length_scale",
        str(cfg.tts_length_scale),
        "--noise_scale",
        str(cfg.tts_noise_scale),
        "--noise_w",
        str(cfg.tts_noise_w),
        "--sentence_silence",
        str(cfg.tts_sentence_silence),
    ]
    proc = subprocess.run(
        cmd,
        input=text,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0 or not output_path.exists():
        raise PiperTTSError(
            f"python -m piper failed (exit {proc.returncode}):\n{proc.stderr.strip()}"
        )


def _synthesize_with_python_api(
    voice_obj,
    text: str,
    output_path: Path,
    cfg: AppConfig,
) -> None:
    """Support both piper-tts 1.2.x (synthesize) and 1.3.x+ (synthesize_wav) APIs."""
    with wave.open(str(output_path), "wb") as wf:
        if hasattr(voice_obj, "synthesize_wav"):
            try:
                from piper.config import SynthesisConfig

                syn_cfg = SynthesisConfig(
                    length_scale=cfg.tts_length_scale,
                    noise_scale=cfg.tts_noise_scale,
                    noise_w_scale=cfg.tts_noise_w,
                )
                voice_obj.synthesize_wav(text, wf, syn_config=syn_cfg)
            except ImportError:
                voice_obj.synthesize_wav(text, wf)
        else:
            voice_obj.synthesize(
                text,
                wf,
                length_scale=cfg.tts_length_scale,
                noise_scale=cfg.tts_noise_scale,
                noise_w=cfg.tts_noise_w,
                sentence_silence=cfg.tts_sentence_silence,
            )


def synthesize_script(
    script: VideoScript,
    work_dir: Path,
    cfg: AppConfig,
    voice_model: Optional[Path] = None,
    offline_demo: bool = False,
) -> Tuple[List[VoiceSegment], Path]:
    """Synthesize every script chunk to WAV and concatenate them into voice.wav.

    Returns (segments_with_exact_timings, combined_voice_wav_path).
    """
    audio_dir = work_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    model_path = (voice_model or cfg.tts_model_path).resolve()

    backend_kind, backend_loc = find_piper_backend(cfg)
    model_config_path = Path(f"{model_path}.json")

    use_demo_audio = False
    if offline_demo:
        use_demo_audio = True
    else:
        if not backend_kind:
            raise PiperTTSError(
                "Piper TTS is not installed. Install it via:\n"
                "  pip install piper-tts\n"
                "Or place the standalone Windows piper.exe inside assets/piper/."
            )
        if not model_path.exists() or not model_config_path.exists():
            raise PiperTTSError(
                f"Piper voice model files are missing.\n"
                f"Expected both:\n"
                f"  - {model_path}\n"
                f"  - {model_config_path}\n"
                f"Download a free voice from https://huggingface.co/rhasspy/piper-voices/tree/main"
            )

    voice_obj = None
    if not use_demo_audio and backend_kind == "python_api":
        from piper import PiperVoice

        voice_obj = PiperVoice.load(str(model_path))

    segments: List[VoiceSegment] = []
    timeline = 0.0
    seg_idx = 1

    for sec_idx, section in enumerate(script.sections):
        chunks = split_into_sentences(section.narration, max_words_per_chunk=16)
        for chunk in chunks:
            seg_path = audio_dir / f"seg_{seg_idx:04d}.wav"
            if use_demo_audio:
                duration = _write_demo_tone_wav(seg_path, chunk, sample_rate=cfg.tts_sample_rate)
            elif backend_kind == "exe":
                _synthesize_with_exe(backend_loc, model_path, chunk, seg_path, cfg)
                duration = get_wav_duration(seg_path)
            elif backend_kind == "python_api":
                _synthesize_with_python_api(voice_obj, chunk, seg_path, cfg)
                duration = get_wav_duration(seg_path)
            else:
                _synthesize_with_python_cli(model_path, chunk, seg_path, cfg)
                duration = get_wav_duration(seg_path)

            segments.append(
                VoiceSegment(
                    index=seg_idx,
                    section_index=sec_idx,
                    text=chunk,
                    audio_path=seg_path,
                    duration=duration,
                    start_time=timeline,
                    end_time=timeline + duration,
                )
            )
            timeline += duration
            seg_idx += 1

    if not segments:
        raise PiperTTSError("Script contained no narration text to synthesize.")

    combined_wav = work_dir / "voice_full.wav"
    _concatenate_wavs([s.audio_path for s in segments], combined_wav)
    return segments, combined_wav


def _concatenate_wavs(wav_paths: List[Path], output_path: Path) -> None:
    """Concatenate PCM WAV files with matching parameters into one file."""
    with wave.open(str(wav_paths[0]), "rb") as first:
        params = first.getparams()
        data = [first.readframes(first.getnframes())]

    for path in wav_paths[1:]:
        with wave.open(str(path), "rb") as wf:
            if (wf.getnchannels(), wf.getsampwidth(), wf.getframerate()) != (
                params.nchannels,
                params.sampwidth,
                params.framerate,
            ):
                raise PiperTTSError(
                    f"WAV format mismatch while joining {path.name}; "
                    "ensure all segments use the same Piper voice model."
                )
            data.append(wf.readframes(wf.getnframes()))

    with wave.open(str(output_path), "wb") as out:
        out.setparams(params)
        for chunk in data:
            out.writeframes(chunk)
