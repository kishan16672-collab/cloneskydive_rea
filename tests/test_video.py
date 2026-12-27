"""Unit tests for the local video-editing engine."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from deskagent.cli import main
from deskagent.config import VideoConfig, load_config
from deskagent.video import (
    Caption,
    EditPlan,
    TimeRange,
    VideoInfo,
    VideoToolError,
    build_captions,
    build_render_command,
    compute_keep_ranges,
    desktop_goal_for_video_editor,
    find_retake_ranges,
    get_skill,
    invert_ranges,
    merge_ranges,
    parse_silencedetect,
    write_srt,
)
from deskagent.video.base import TranscriptSegment
from deskagent.video.editor import filter_escape


class TestRanges(unittest.TestCase):
    def test_merge_and_invert(self) -> None:
        merged = merge_ranges([TimeRange(2, 4), TimeRange(0, 1), TimeRange(0.9, 2.1)])
        self.assertEqual([(r.start, r.end) for r in merged], [(0, 4)])
        gaps = invert_ranges(merged, 10.0, min_length=1.0)
        self.assertEqual([(r.start, r.end) for r in gaps], [(4, 10)])

    def test_shrink_and_invalid_range(self) -> None:
        self.assertEqual((TimeRange(1, 5).shrink(0.2)), TimeRange(1.2, 4.8))
        with self.assertRaises(ValueError):
            TimeRange(5, 1)

    def test_compute_keep_ranges(self) -> None:
        keep = compute_keep_ranges(
            10.0,
            [TimeRange(3.0, 5.0), TimeRange(8.0, 9.0)],
            keep_silence_s=0.1,
            min_clip_s=0.2,
        )
        self.assertEqual(
            [(round(r.start, 2), round(r.end, 2)) for r in keep],
            [(0, 3.1), (4.9, 8.1), (8.9, 10)],
        )


class TestAudioAndTranscript(unittest.TestCase):
    def test_parse_silencedetect(self) -> None:
        stderr = (
            "[silencedetect @ 0x1] silence_start: 1.25\n"
            "[silencedetect @ 0x1] silence_end: 3.50 | silence_duration: 2.25\n"
            "[silencedetect @ 0x1] silence_start: 7.00\n"
        )
        silences = parse_silencedetect(stderr)
        self.assertEqual(len(silences), 1)
        self.assertAlmostEqual(silences[0].start, 1.25)
        self.assertAlmostEqual(silences[0].end, 3.50)

    def test_retake_detection_and_caption_retiming(self) -> None:
        segments = [
            TranscriptSegment(0.0, 1.0, "Sorry, let me start over."),
            TranscriptSegment(1.2, 3.2, "Hello world this is a test video."),
        ]
        retakes = find_retake_ranges(segments, [r"(?i)\b(sorry|start over)\b"], 0.1, 0.2)
        self.assertGreaterEqual(len(retakes), 1)
        self.assertLess(retakes[-1].end, 1.2)

        caps = build_captions([segments[1]], max_chars=12)
        self.assertGreater(len(caps), 2)
        self.assertEqual(caps[0].index, 1)
        retimed = build_captions([segments[1]], max_chars=60, keep_ranges=[TimeRange(1.2, 3.2)])
        self.assertTrue(all(c.start >= 0 and c.end <= 2.001 for c in retimed))

    def test_word_level_retake_detection_is_narrow(self) -> None:
        words = (
            (0.0, 0.25, "Hello"), (0.25, 0.5, "world."),
            (0.5, 0.7, "Sorry,"), (0.7, 0.9, "let"), (0.9, 1.1, "me"), (1.1, 1.4, "start"), (1.4, 1.6, "over."),
            (1.7, 2.0, "This"), (2.0, 2.4, "is"), (2.4, 2.8, "good."),
        )
        segment = TranscriptSegment(0.0, 2.8, "Hello world. Sorry, let me start over. This is good.", words)
        retakes = find_retake_ranges([segment], [r"(?i)\b(sorry|start over)\b"], 0.1, 0.2)
        self.assertEqual(len(retakes), 1)
        self.assertAlmostEqual(retakes[0].start, 0.4)
        self.assertAlmostEqual(retakes[0].end, 1.8)

    def test_srt_writing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = write_srt([Caption(0, 1.5, "Hello"), Caption(1.5, 3, "World")], Path(tmp) / "sub.srt")
            text = path.read_text(encoding="utf-8")
        self.assertIn("00:00:00,000 --> 00:00:01,500", text)
        self.assertIn("00:00:01,500 --> 00:00:03,000", text)
        self.assertIn("Hello", text)


class TestRenderCommand(unittest.TestCase):
    def test_filter_escape(self) -> None:
        self.assertEqual(filter_escape(r"C:\Users\a:b\srt.srt"), r"C\:/Users/a\:b/srt.srt")

    def test_build_command_with_cuts_captions_and_title(self) -> None:
        cfg = VideoConfig()
        info = VideoInfo(Path("video.mp4"), 20.0, 1920, 1080, 30.0, True)
        plan = EditPlan(
            source=Path("video.mp4"),
            output=Path("out.mp4"),
            keep_ranges=[TimeRange(0, 5), TimeRange(8, 12)],
            captions=[Caption(0, 1, "Hello")],
            title="My Title",
        )
        with tempfile.TemporaryDirectory() as tmp:
            srt = Path(tmp) / "cap.srt"
            write_srt(plan.captions, srt)
            with patch("deskagent.video.editor.find_tool", return_value="ffmpeg"), patch(
                "deskagent.video.editor.probe_video", return_value=info
            ):
                cmd = build_render_command(plan, cfg, srt_path=srt, title_file_dir=Path(tmp))
        joined = " ".join(cmd)
        self.assertIn("concat=n=2:v=1:a=1", joined)
        self.assertIn("drawtext=", joined)
        self.assertIn("textfile=", joined)
        self.assertIn("subtitles=", joined)
        self.assertIn("-c:v", cmd)
        self.assertIn("-c:a", cmd)
        self.assertIn("aac", cmd)

    def test_silent_video_has_no_audio_filter(self) -> None:
        cfg = VideoConfig()
        info = VideoInfo(Path("silent.mp4"), 10.0, 640, 480, 25.0, False)
        plan = EditPlan(source=Path("silent.mp4"), output=Path("out.mp4"), keep_ranges=[TimeRange(0, 3)])
        with patch("deskagent.video.editor.find_tool", return_value="ffmpeg"), patch(
            "deskagent.video.editor.probe_video", return_value=info
        ):
            cmd = build_render_command(plan, cfg)
        self.assertNotIn("atrim", " ".join(cmd))
        self.assertNotIn("-c:a", cmd)


class TestSkillsAndCLI(unittest.TestCase):
    def test_skill_registry(self) -> None:
        self.assertEqual(set(get_skill(n).name for n in ("polish", "captions", "cut_silence", "remove_retakes")),
                         {"polish", "captions", "cut_silence", "remove_retakes"})
        with self.assertRaises(VideoToolError):
            get_skill("nonexistent")

    def test_desktop_goal_helper(self) -> None:
        goal = desktop_goal_for_video_editor("C:/out/polished.mp4", title="Intro")
        self.assertIn("polished.mp4", goal)
        self.assertIn("Intro", goal)

    def test_partial_video_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "config.yaml"
            path.write_text("video:\n  whisper_model: small\n", encoding="utf-8")
            cfg = load_config(path, load_env=False)
        self.assertEqual(cfg.video.whisper_model, "small")
        self.assertEqual(cfg.video.crf, 20)
        self.assertEqual(cfg.video.output_dir, Path("./output"))

    def test_cli_video_skills_and_dry_run(self) -> None:
        import io
        from contextlib import redirect_stdout

        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.yaml"
            cfg_path.write_text("video:\n  ffmpeg: ffmpeg\n  ffprobe: ffprobe\n", encoding="utf-8")
            source = Path(tmp) / "input.mp4"
            source.touch()

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main(["video", "skills", "--config", str(cfg_path)])
            self.assertEqual(rc, 0)
            self.assertIn("polish", buf.getvalue())

            info = VideoInfo(source, 10.0, 640, 480, 30.0, True)
            with patch("deskagent.video.skills.probe_video", return_value=info), patch(
                "deskagent.video.skills.detect_silences", return_value=[TimeRange(2, 3)]
            ), patch("deskagent.video.skills.transcribe_video", return_value=[]):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = main(["video", "edit", "cut_silence", str(source), "--dry-run", "--config", str(cfg_path)])
            self.assertEqual(rc, 0)
            self.assertIn("kept_ranges", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
