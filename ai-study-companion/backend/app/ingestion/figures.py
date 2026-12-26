"""
app/ingestion/figures.py
Captions single image files using the vision LLM.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from app.ingestion.common import new_chunk
from app.llm import vision
from app.schemas import Chunk

logger = logging.getLogger(__name__)

FIGURE_PROMPT = """You are describing one image from a university course so that it can be searched by text.
1. Copy ALL visible text, labels, axis names, and equations exactly as written.
2. Explain what the figure shows and how its parts relate (flow, cause/effect, trend).
3. State what concept it teaches, if clear.
4. Do NOT add anything that is not visible. If the image has no educational content
   (blank, only a person's face, title card without information), reply exactly: NO_CONTENT
Context hint: {hint}"""


def caption_image(
    image_path: str,
    source: str,
    source_title: str,
    location: dict,
    hint: str = "",
    subject_id: str = "general",
) -> Optional[Chunk]:
    """Caption an image with the vision LLM.
    Returns a Chunk of type='figure', or None if the image has no educational content.
    Calls llm.vision() with role='vision', temperature=0.1.
    If the response is exactly 'NO_CONTENT' (case-insensitive strip), returns None.
    """
    img_path = Path(image_path)
    if not img_path.exists():
        logger.warning("Image path does not exist: %s", image_path)
        return None

    prompt = FIGURE_PROMPT.format(hint=hint)
    try:
        caption = vision(prompt, str(img_path), role="vision").strip()
    except Exception as exc:
        logger.warning("Vision captioning failed for %s: %s", image_path, exc)
        return None

    if not caption or caption.upper() == "NO_CONTENT":
        logger.debug("Image %s flagged as NO_CONTENT or empty", image_path)
        return None

    # Construct figure chunk
    chunk = new_chunk(
        text=caption,
        type="figure",
        source=source,
        source_title=source_title,
        location=location,
        image_path=str(img_path.name),
        lang="en",
        subject_id=subject_id,
    )
    return chunk


if __name__ == "__main__":
    print("figures.py syntax & imports: PASS")
