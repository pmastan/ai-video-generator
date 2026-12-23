"""Unit tests for script generation, sentence chunking, and subtitle export."""

from pathlib import Path
import tempfile
import unittest

from src.config import load_config
from src.models import VideoRequest, VoiceSegment
from src.script_generator import extract_keywords, generate_script
from src.subtitles import build_subtitle_cues, format_ass_timestamp, format_srt_timestamp, write_ass, write_srt
from src.tts_piper import split_into_sentences


class ScriptAndSubtitleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.cfg = load_config()

    def test_extract_keywords_includes_custom(self) -> None:
        kws = extract_keywords("How Solar Panels Work", extra=["rooftop solar", "clean energy"])
        self.assertIn("rooftop solar", kws)
        self.assertIn("clean energy", kws)
        self.assertGreaterEqual(len(kws), 3)

    def test_short_script_length_and_metadata(self) -> None:
        req = VideoRequest(
            topic="5 Morning Habits for Focus",
            mode="short",
            duration_seconds=45,
            title="My Custom Short Title",
            description="Custom description here.",
            tags=["focus", "habits"],
        )
        script = generate_script(req, self.cfg)
        self.assertEqual(script.title, "My Custom Short Title")
        self.assertIn("Custom description here.", script.description)
        self.assertGreaterEqual(script.word_count, 80)
        self.assertLessEqual(script.word_count, 160)
        self.assertGreaterEqual(len(script.sections), 3)

    def test_long_script_length(self) -> None:
        req = VideoRequest(topic="Deep Ocean Exploration", mode="long", duration_seconds=360)
        script = generate_script(req, self.cfg)
        self.assertGreaterEqual(script.word_count, 750)
        self.assertGreaterEqual(len(script.sections), 6)

    def test_split_into_sentences(self) -> None:
        text = "First short sentence. Second sentence is actually quite a bit longer, with multiple commas, clauses, and extra details to force wrapping safely."
        chunks = split_into_sentences(text, max_words_per_chunk=10)
        self.assertGreaterEqual(len(chunks), 3)
        for chunk in chunks:
            self.assertLessEqual(len(chunk.split()), 10)

    def test_timestamps_and_subtitle_files(self) -> None:
        self.assertEqual(format_srt_timestamp(65.432), "00:01:05,432")
        self.assertEqual(format_ass_timestamp(65.43), "0:01:05.43")

        segments = [
            VoiceSegment(1, 0, "Hello world this is a subtitle test.", Path("a.wav"), 3.0, 0.0, 3.0),
            VoiceSegment(2, 0, "Second line appears right after the first.", Path("b.wav"), 3.5, 3.0, 6.5),
        ]
        profile = self.cfg.profiles["short"]
        cues = build_subtitle_cues(segments, profile)
        self.assertGreaterEqual(len(cues), 2)

        with tempfile.TemporaryDirectory() as tmp:
            srt_path = Path(tmp) / "out.srt"
            ass_path = Path(tmp) / "out.ass"
            write_srt(cues, srt_path, profile)
            write_ass(cues, ass_path, profile)
            self.assertIn("-->", srt_path.read_text(encoding="utf-8"))
            self.assertIn("PlayResX: 1080", ass_path.read_text(encoding="utf-8"))
            self.assertIn("PlayResY: 1920", ass_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
