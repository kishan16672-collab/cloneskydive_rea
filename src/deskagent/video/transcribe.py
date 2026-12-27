"""Local speech-to-text with faster-whisper, retake detection, and SRT captions."""

from __future__ import annotations

import re
from pathlib import Path

from ..config import VideoConfig
from .base import Caption, TimeRange, TranscriptSegment, merge_ranges

RETAKE_MERGE_TOLERANCE_S = 0.30
from .probe import VideoToolError


def transcribe_video(path: str | Path, config: VideoConfig) -> list[TranscriptSegment]:
    """Transcribe a video entirely locally using faster-whisper (no API calls)."""
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise VideoToolError(
            "faster-whisper is required for transcription/captions: pip install -e '.[video]'"
        ) from exc

    device = config.whisper_device
    if device == "auto":
        try:
            import torch

            device = "cuda" if torch.cuda.is_available() else "cpu"
        except Exception:
            device = "cpu"

    try:
        model = WhisperModel(config.whisper_model, device=device, compute_type=config.whisper_compute_type)
        segments, _info = model.transcribe(
            str(Path(path).expanduser().resolve()),
            language=config.language,
            vad_filter=True,
            beam_size=5,
            word_timestamps=True,
        )
        result: list[TranscriptSegment] = []
        for s in segments:
            text = (s.text or "").strip()
            if not text:
                continue
            words = tuple(
                (float(w.start), float(w.end), (w.word or "").strip())
                for w in (getattr(s, "words", None) or [])
                if (w.word or "").strip()
            )
            result.append(TranscriptSegment(float(s.start), float(s.end), text, words))
        return result
    except Exception as exc:
        raise VideoToolError(f"Local Whisper transcription failed: {exc}") from exc


def find_retake_ranges(
    segments: list[TranscriptSegment],
    patterns: list[str],
    pad_before_s: float = 0.15,
    pad_after_s: float = 0.35,
) -> list[TimeRange]:
    """Locate false starts / retakes (e.g. 'sorry', 'let me start over') in a transcript.

    Prefers Whisper word-level timestamps so only the retries are cut, not the whole
    surrounding segment; falls back to proportional offsets within segment text.
    """
    compiled = [re.compile(p) for p in patterns if p]
    if not compiled:
        return []
    ranges: list[TimeRange] = []

    words = [w for seg in segments for w in seg.words]
    if words:
        for i in range(len(words)):
            for span in range(1, min(6, len(words) - i + 1)):
                phrase = " ".join(w[2] for w in words[i : i + span])
                if any(rx.match(phrase) for rx in compiled):
                    start = max(0.0, words[i][0] - pad_before_s)
                    end = max(start, words[i + span - 1][1] + pad_after_s)
                    ranges.append(TimeRange(start, end))
                    break
        if ranges:
            return merge_ranges(ranges, tolerance=RETAKE_MERGE_TOLERANCE_S)

    for seg in segments:
        duration = max(0.0, seg.end - seg.start)
        denom = max(1, len(seg.text))
        for rx in compiled:
            for match in rx.finditer(seg.text):
                start = max(0.0, seg.start + duration * (match.start() / denom) - pad_before_s)
                end = max(start, seg.start + duration * (match.end() / denom) + pad_after_s)
                ranges.append(TimeRange(start, end))
    return merge_ranges(ranges, tolerance=RETAKE_MERGE_TOLERANCE_S)


def prune_segments(
    segments: list[TranscriptSegment],
    remove_ranges: list[TimeRange],
) -> list[TranscriptSegment]:
    """Drop words inside removed ranges and regroup the remaining words into clean segments."""
    if not remove_ranges:
        return segments
    words = [w for seg in segments for w in seg.words]
    if not words:
        return [
            seg for seg in segments
            if not any(seg.start >= r.start and seg.end <= r.end for r in remove_ranges)
        ]
    kept = [
        w for w in words
        if w[2] and not any(w[0] < r.end and w[1] > r.start for r in remove_ranges)
    ]
    grouped: list[TranscriptSegment] = []
    current: list[tuple[float, float, str]] = []
    for word in kept:
        if current and (word[0] - current[-1][1] > 0.6 or current[-1][2].endswith((".", "!", "?"))):
            grouped.append(
                TranscriptSegment(current[0][0], current[-1][1], " ".join(w[2] for w in current))
            )
            current = []
        current.append(word)
    if current:
        grouped.append(
            TranscriptSegment(current[0][0], current[-1][1], " ".join(w[2] for w in current))
        )
    return grouped


def build_captions(
    segments: list[TranscriptSegment],
    max_chars: int = 60,
    keep_ranges: list[TimeRange] | None = None,
) -> list[Caption]:
    """Split transcript segments into readable caption chunks, optionally re-timed after cuts."""
    captions: list[Caption] = []
    for seg in segments:
        words = seg.text.split()
        chunks: list[str] = []
        current = ""
        for word in words:
            candidate = f"{current} {word}".strip()
            if current and len(candidate) > max_chars:
                chunks.append(current)
                current = word
            else:
                current = candidate
        if current:
            chunks.append(current)
        total = sum(len(c) for c in chunks) or 1
        cursor = seg.start
        for chunk in chunks:
            share = len(chunk) / total
            end = cursor + (seg.end - seg.start) * share
            captions.append(Caption(cursor, end, chunk))
            cursor = end

    if keep_ranges is not None:
        captions = _retime_captions(captions, keep_ranges)
    return [c.with_index(i + 1) for i, c in enumerate(captions)]


def _retime_captions(captions: list[Caption], keep_ranges: list[TimeRange]) -> list[Caption]:
    """Shift caption timestamps into the timeline of the kept clips."""
    offset = 0.0
    result: list[Caption] = []
    for keep in keep_ranges:
        for cap in captions:
            start = max(cap.start, keep.start)
            end = min(cap.end, keep.end)
            if end > start:
                result.append(Caption(offset + (start - keep.start), offset + (end - keep.start), cap.text))
        offset += keep.duration
    return result


# Add a small immutable helper onto Caption without changing its frozen dataclass API.
def _caption_with_index(self: Caption, index: int) -> Caption:
    return Caption(self.start, self.end, self.text, index)


Caption.with_index = _caption_with_index  # type: ignore[attr-defined]


def write_srt(captions: list[Caption], path: str | Path) -> Path:
    """Write captions in SubRip format with UTF-8 encoding."""
    out = Path(path).expanduser().resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n\n".join(c.to_srt(i + 1) for i, c in enumerate(captions)) + "\n", encoding="utf-8")
    return out
