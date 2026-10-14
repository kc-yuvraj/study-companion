"""
eval/make_testset.py
Synthesizes candidate evaluation items from indexed chunks using the verifier LLM.
Drafts in-scope (factual, conceptual, figure, formula) and off-scope questions for human review.
"""
from __future__ import annotations

import json
import logging
import random
import sys
from pathlib import Path

from pydantic import BaseModel

# Add backend to PYTHONPATH
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.config import settings
from app.ingestion.common import load_chunks
from app.llm import chat_json
from app.schemas import Chunk

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("make_testset")


class _DraftItem(BaseModel):
    question: str
    reference_answer: str
    category: str  # factual, conceptual, numerical


def main():
    if not settings.CHUNKS_PATH.exists():
        logger.error("chunks.jsonl not found! Run ingestion first.")
        return

    chunks = load_chunks(settings.CHUNKS_PATH)
    logger.info("Generating candidate test items from %d chunks...", len(chunks))

    test_items = []
    # Sample 15 distinct chunks across modalities
    sampled = random.sample(chunks, min(15, len(chunks)))

    for idx, c in enumerate(sampled, start=1):
        prompt = (
            f"Source ({c.type}, {c.source_title}, {c.location}):\n{c.text[:800]}\n\n"
            "Generate one high-quality exam/benchmark question whose answer is strictly found in this text, "
            "along with a concise reference answer (<=40 words).\n"
            'Return JSON: {"question": "...", "reference_answer": "...", "category": "factual"|"conceptual"|"numerical"}'
        )
        try:
            res: _DraftItem = chat_json(prompt, _DraftItem, role="verify", temperature=0.3)
            test_items.append({
                "id": f"t{idx:03d}",
                "question": res.question,
                "reference_answer": res.reference_answer,
                "category": res.category,
                "type": "in_scope",
                "topic": c.topic or "general",
                "gold": [{"source": c.source, "location": c.location}],
            })
        except Exception as exc:
            logger.warning("Draft failed for chunk %s: %s", c.id, exc)

    # Add standard off-scope templates
    off_scope = [
        {"id": f"t{len(test_items)+1:03d}", "question": "What is the capital of Japan?", "type": "off_scope", "sub_type": "unrelated"},
        {"id": f"t{len(test_items)+2:03d}", "question": "How do you install PyTorch with CUDA support?", "type": "off_scope", "sub_type": "unrelated"},
        {"id": f"t{len(test_items)+3:03d}", "question": "What is the biological role of ribosomes in protein translation?", "type": "off_scope", "sub_type": "related_domain"},
        {"id": f"t{len(test_items)+4:03d}", "question": "How do quantum key distribution protocols detect eavesdropping in fiber optics?", "type": "off_scope", "sub_type": "related_domain"},
    ]
    test_items.extend(off_scope)

    out_file = Path(__file__).parent / "test_set_draft.json"
    out_file.write_text(json.dumps(test_items, indent=2), encoding="utf-8")
    print(f"\nDrafted {len(test_items)} test items saved to {out_file}.")
    print("Review items and merge into test_set.json.\n")


if __name__ == "__main__":
    main()
