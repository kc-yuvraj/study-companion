"""
app/ingestion/video.py
Video lecture ingestion using faster-whisper ASR and OpenCV keyframe extraction with vision captioning.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import cv2
import numpy as np

from app.config import settings
from app.ingestion.common import new_chunk, title_from_filename
from app.ingestion.figures import caption_image
from app.schemas import Chunk

logger = logging.getLogger(__name__)

SENTENCE_ENDINGS = (".", "?", "!", "\u0964")  # Includes Devanagari danda for Hindi/multilingual


def _transcribe_or_load_cache(video_path: Path) -> tuple[list[dict], str]:
    """Transcribe video using faster-whisper or load from ASR cache."""
    stem = video_path.stem
    cache_file = settings.ASR_CACHE_DIR / f"{stem}.json"

    if cache_file.exists():
        logger.info("Loading cached ASR transcript from %s", cache_file)
        try:
            data = json.loads(cache_file.read_text(encoding="utf-8"))
            return data.get("segments", []), data.get("language", "en")
        except Exception as exc:
            logger.warning("Corrupted ASR cache %s, re-transcribing: %s", cache_file, exc)

    logger.info("Starting Whisper transcription for %s", video_path)
    from faster_whisper import WhisperModel

    device = settings.resolve_device()
    compute_type = "float16" if device == "cuda" else "int8"
    model = WhisperModel("large-v3", device=device, compute_type=compute_type)

    segments_gen, info = model.transcribe(str(video_path), vad_filter=True, beam_size=5)
    segments = []
    for s in segments_gen:
        segments.append({
            "start": round(s.start, 2),
            "end": round(s.end, 2),
            "text": s.text.strip(),
        })

    lang = info.language or "en"
    cache_file.parent.mkdir(parents=True, exist_ok=True)
    cache_file.write_text(json.dumps({"language": lang, "segments": segments}, indent=2), encoding="utf-8")
    return segments, lang


def _window_transcript_segments(
    segments: list[dict], min_s: int, max_s: int
) -> list[dict]:
    """Merge transcript segments into chunks of min_s..max_s seconds at sentence boundaries."""
    if not segments:
        return []

    windows = []
    curr_texts = []
    curr_start = segments[0]["start"]
    curr_end = segments[0]["end"]

    for seg in segments:
        text = seg["text"].strip()
        if not text:
            continue
        curr_texts.append(text)
        curr_end = seg["end"]
        duration = curr_end - curr_start

        is_sentence_end = any(text.rstrip().endswith(punct) for punct in SENTENCE_ENDINGS)
        if (duration >= min_s and is_sentence_end) or (duration >= max_s):
            windows.append({
                "start": int(curr_start),
                "end": int(curr_end),
                "text": " ".join(curr_texts),
            })
            curr_texts = []
            curr_start = curr_end

    if curr_texts:
        windows.append({
            "start": int(curr_start),
            "end": int(curr_end),
            "text": " ".join(curr_texts),
        })

    return windows


def _extract_keyframes(
    video_path: Path,
    step_s: int = 2,
    diff_thresh: float = 12.0,
    max_frames: int = 60,
) -> list[tuple[int, Path]]:
    """Sample video frames, keeping distinct visual frames (slides, blackboard diagrams)."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        logger.warning("Could not open video file: %s", video_path)
        return []

    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    stem = video_path.stem
    settings.FRAMES_DIR.mkdir(parents=True, exist_ok=True)

    kept_frames: list[tuple[int, Path]] = []
    last_gray_small = None
    frame_interval = int(fps * step_s)

    current_frame_idx = 0
    while True:
        cap.set(cv2.CAP_PROP_POS_FRAMES, current_frame_idx)
        ret, frame = cap.read()
        if not ret:
            break

        timestamp_s = int(current_frame_idx / fps)
        small = cv2.resize(frame, (320, 180))
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)

        is_keyframe = False
        if last_gray_small is None:
            is_keyframe = True
        else:
            diff = cv2.absdiff(gray, last_gray_small)
            mean_diff = float(np.mean(diff))
            if mean_diff > diff_thresh:
                is_keyframe = True

        if is_keyframe:
            last_gray_small = gray
            out_img_path = settings.FRAMES_DIR / f"{stem}_t{timestamp_s}.jpg"
            if not out_img_path.exists():
                cv2.imwrite(str(out_img_path), frame)
            kept_frames.append((timestamp_s, out_img_path))

            if len(kept_frames) >= max_frames:
                logger.info("Reached maximum keyframes limit (%d) for %s", max_frames, video_path)
                break

        current_frame_idx += frame_interval

    cap.release()
    return kept_frames


def ingest_video(path: str, subject_id: str = "general") -> list[Chunk]:
    """Ingest a video file into transcript chunks + figure chunks."""
    video_path = Path(path)
    if not video_path.exists():
        raise FileNotFoundError(f"Video file not found: {path}")

    source_name = video_path.name
    source_title = title_from_filename(source_name)

    # 1. Transcribe with Whisper
    segments, lang = _transcribe_or_load_cache(video_path)

    # 2. Window transcript
    windows = _window_transcript_segments(
        segments, settings.VIDEO_WINDOW_MIN_S, settings.VIDEO_WINDOW_MAX_S
    )

    chunks: list[Chunk] = []
    for w in windows:
        c = new_chunk(
            text=w["text"],
            type="video",
            source=source_name,
            source_title=source_title,
            location={"start": w["start"], "end": w["end"]},
            lang=lang,
            subject_id=subject_id,
        )
        chunks.append(c)

    # 3. Keyframes & frame captions
    keyframes = _extract_keyframes(
        video_path,
        step_s=settings.FRAME_STEP_S,
        diff_thresh=settings.FRAME_DIFF_THRESH,
        max_frames=settings.MAX_FRAMES_PER_VIDEO,
    )

    for timestamp_s, frame_path in keyframes:
        hint = f"Video lecture slide or board at timestamp {timestamp_s}s from {source_title}."
        fig_chunk = caption_image(
            image_path=str(frame_path),
            source=source_name,
            source_title=source_title,
            location={"start": timestamp_s},
            hint=hint,
            subject_id=subject_id,
        )
        if fig_chunk is not None:
            fig_chunk.image_path = frame_path.name
            chunks.append(fig_chunk)

    logger.info("Video %s ingested: %d total chunks (transcript + figures)", source_name, len(chunks))
    return chunks


if __name__ == "__main__":
    print("video.py imports & syntax: PASS")
