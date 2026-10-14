"""
eval/run_retrieval_eval.py
Retrieval benchmark evaluating dense, BM25, hybrid (RRF), and hybrid_rerank against gold test set.
Computes Hit@1, Hit@3, Hit@5, and Mean Reciprocal Rank (MRR). Outputs results to docs/results/retrieval.md.
"""
from __future__ import annotations

import csv
import json
import logging
import sys
from pathlib import Path

# Add backend to PYTHONPATH
sys.path.insert(0, str(Path(__file__).parent.parent))

from app.config import settings
from app.retrieval.index import get_index
from app.retrieval.search import retrieve
from app.schemas import Chunk

logging.basicConfig(level=logging.WARNING)


def _is_match(retrieved_chunk: Chunk, gold_item: dict) -> bool:
    """Check if retrieved chunk matches gold source and location (+-1 page/slide or +-45s)."""
    if retrieved_chunk.source != gold_item.get("source"):
        return False

    r_loc = retrieved_chunk.location
    g_loc = gold_item.get("location", {})

    if "page" in r_loc and "page" in g_loc:
        return abs(r_loc["page"] - g_loc["page"]) <= 1

    if "slide" in r_loc and "slide" in g_loc:
        return abs(r_loc["slide"] - g_loc["slide"]) <= 1

    if "start" in r_loc and "start" in g_loc:
        return abs(r_loc["start"] - g_loc["start"]) <= 45

    return True


def evaluate_mode(test_items: list[dict], mode: str) -> dict[str, float]:
    """Compute Hit@1, Hit@3, Hit@5, MRR for a specific retrieval mode."""
    hit_1 = 0
    hit_3 = 0
    hit_5 = 0
    reciprocal_ranks = []

    for item in test_items:
        q = item["question"]
        golds = item.get("gold", [])
        if not golds:
            continue

        hits = retrieve(q, top_n=5, mode=mode)
        matched_rank = None

        for rank, h in enumerate(hits, start=1):
            if any(_is_match(h.chunk, g) for g in golds):
                matched_rank = rank
                break

        if matched_rank == 1:
            hit_1 += 1
        if matched_rank is not None and matched_rank <= 3:
            hit_3 += 1
        if matched_rank is not None and matched_rank <= 5:
            hit_5 += 1

        reciprocal_ranks.append(1.0 / matched_rank if matched_rank else 0.0)

    total = len(test_items) or 1
    return {
        "Hit@1": hit_1 / total,
        "Hit@3": hit_3 / total,
        "Hit@5": hit_5 / total,
        "MRR": sum(reciprocal_ranks) / total,
    }


def main():
    test_set_path = Path(__file__).parent / "test_set.json"
    if not test_set_path.exists():
        print(f"Test set not found at {test_set_path}")
        return

    data = json.loads(test_set_path.read_text(encoding="utf-8"))
    in_scope = [d for d in data if d.get("type") == "in_scope"]
    print(f"Running retrieval evaluation on {len(in_scope)} in-scope test questions...\n")

    modes = ["dense", "bm25", "hybrid", "hybrid_rerank"]
    results: dict[str, dict[str, float]] = {}

    for m in modes:
        print(f"Evaluating mode: {m}...")
        results[m] = evaluate_mode(in_scope, m)

    # Print markdown table
    md_lines = [
        "# Retrieval Pipeline Evaluation & Ablation Results",
        "",
        "| Mode | Hit@1 | Hit@3 | Hit@5 | MRR |",
        "|---|---|---|---|---|",
    ]
    for m in modes:
        r = results[m]
        md_lines.append(f"| `{m}` | {r['Hit@1']:.3f} | {r['Hit@3']:.3f} | {r['Hit@5']:.3f} | {r['MRR']:.3f} |")

    out_md = "\n".join(md_lines)
    print("\n" + out_md)

    docs_results_dir = Path(__file__).parent.parent.parent / "docs" / "results"
    docs_results_dir.mkdir(parents=True, exist_ok=True)
    (docs_results_dir / "retrieval.md").write_text(out_md, encoding="utf-8")
    print(f"\nResults saved to {docs_results_dir / 'retrieval.md'}")


if __name__ == "__main__":
    main()
