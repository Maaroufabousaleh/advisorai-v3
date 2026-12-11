"""I4 size-blocked sentiment benchmark: one model per process, CPU only.

Runs a single candidate (finsentiment-deberta-v3, ModernFinBERT, or the
finbert-minilm baseline) on the labeled SYNTHETIC headline fixture and emits
one JSON evidence line. Run each candidate as its own process so peak RSS is
attributable to that model alone. No promotion, no orders, no network calls
beyond the already-cached weights (local_files_only=True).
"""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import resource
import sys
import time
from pathlib import Path

# Same fixture for every candidate. The first three are verbatim the PR #240
# finbert-minilm headlines, so the original 3/3 subset stays comparable; the
# remaining nine widen the smoke set from 3 to 12 labeled synthetic items.
SYNTHETIC_HEADLINES: tuple[tuple[str, str], ...] = (
    (
        "positive",
        "Synthetic fixture headline: Acme Corp reports record quarterly profit and raises guidance.",
    ),
    (
        "negative",
        "Synthetic fixture headline: Acme Corp plunges after warning of severe losses and liquidity crisis.",
    ),
    (
        "neutral",
        "Synthetic fixture headline: Acme Corp holds its annual meeting next Tuesday, company says.",
    ),
    (
        "positive",
        "Synthetic fixture headline: Acme beats earnings forecasts and lifts its full-year outlook.",
    ),
    (
        "positive",
        "Synthetic fixture headline: Acme wins a landmark contract and shares jump on strong orders.",
    ),
    (
        "positive",
        "Synthetic fixture headline: Acme cuts debt, boosts dividend and posts double-digit revenue growth.",
    ),
    (
        "negative",
        "Synthetic fixture headline: Acme slides as profits miss forecasts and guidance is slashed.",
    ),
    (
        "negative",
        "Synthetic fixture headline: Acme faces a regulatory probe amid falling sales and cash burn.",
    ),
    (
        "negative",
        "Synthetic fixture headline: Acme warns of defaults after a downgrade triggers a selloff.",
    ),
    (
        "neutral",
        "Synthetic fixture headline: Acme confirms its chief executive will present at a conference.",
    ),
    (
        "neutral",
        "Synthetic fixture headline: Acme schedules its investor day for next month, filing shows.",
    ),
    (
        "neutral",
        "Synthetic fixture headline: Acme names a new board member following the annual meeting vote.",
    ),
)

CANDIDATES: dict[str, dict[str, str]] = {
    "finsentiment-deberta-v3": {
        "repository_id": "anabdd/finsentiment-deberta-v3-base",
        "revision": "f2312de96d6cfe6251da37afb0e99b8e29885bdd",
        "cache_dir": "models--anabdd--finsentiment-deberta-v3-base",
        "license": "apache-2.0",
    },
    "modern-finbert": {
        "repository_id": "tabularisai/ModernFinBERT",
        "revision": "6c6de8332ea7f6824c0f8917358dce1e669c1710",
        "cache_dir": "models--tabularisai--ModernFinBERT",
        "license": "apache-2.0",
    },
    "finbert-minilm": {
        "repository_id": "9mark9/finbert-minilm-sentiment",
        "revision": "fdbfec0cd09610bd5af26da8998507fe7838e838",
        "cache_dir": "models--9mark9--finbert-minilm-sentiment",
        "license": "mit",
    },
}


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(8 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


# Upstream label vocabularies differ (ModernFinBERT: bearish/bullish).
# Normalization is explicit and recorded; raw labels are kept per headline.
LABEL_NORMALIZATION: dict[str, str] = {
    "bullish": "positive",
    "bearish": "negative",
    "positive": "positive",
    "negative": "negative",
    "neutral": "neutral",
}


def _snapshot(candidate: dict[str, str], hf_cache_root: Path) -> Path:
    snapshot = hf_cache_root / candidate["cache_dir"] / "snapshots" / candidate["revision"]
    if not (snapshot / "model.safetensors").is_file():
        raise FileNotFoundError(f"weights absent from HF cache: {snapshot}")
    return snapshot


def run_candidate(name: str, hf_cache_root: Path) -> dict:
    candidate = CANDIDATES[name]
    snapshot = _snapshot(candidate, hf_cache_root)
    import torch
    import transformers

    started = time.perf_counter()
    tokenizer = transformers.AutoTokenizer.from_pretrained(
        str(snapshot), local_files_only=True
    )
    model = transformers.AutoModelForSequenceClassification.from_pretrained(
        str(snapshot), local_files_only=True
    )
    model.eval()
    load_seconds = round(time.perf_counter() - started, 3)
    id2label = {int(k): str(v) for k, v in model.config.id2label.items()}

    results: list[dict] = []
    inference_seconds = 0.0
    with torch.no_grad():
        for expected, text in SYNTHETIC_HEADLINES:
            inputs = tokenizer([text], return_tensors="pt", truncation=True)
            t0 = time.perf_counter()
            logits = model(**inputs).logits[0]
            probs = torch.softmax(logits, dim=-1).tolist()
            inference_seconds += time.perf_counter() - t0
            best = max(range(len(probs)), key=lambda i: probs[i])
            predicted_raw = id2label[best]
            predicted = LABEL_NORMALIZATION.get(
                predicted_raw.strip().lower(), predicted_raw.strip().lower()
            )
            results.append(
                {
                    "text": text,
                    "expected_label": expected,
                    "predicted_label_raw": predicted_raw,
                    "predicted_label": predicted,
                    "agreement": predicted == expected,
                    "probabilities": {
                        id2label[i]: round(float(probs[i]), 6) for i in range(len(probs))
                    },
                }
            )
    weights = snapshot / "model.safetensors"
    evidence = {
        "schema_version": "advisorai.research.i4-size-blocked-sentiment.v1",
        "phase": "I4",
        "candidate": name,
        "repository_id": candidate["repository_id"],
        "revision": candidate["revision"],
        "license": candidate["license"],
        "data_class": "SYNTHETIC_TEXT_FIXTURE",
        "device": "cpu",
        "transformers_version": transformers.__version__,
        "torch_version": torch.__version__,
        "weights_bytes": weights.stat().st_size,
        "weights_sha256": _sha256_file(weights),
        "id2label": id2label,
        "label_normalization": LABEL_NORMALIZATION,
        "headlines": results,
        "agreement_count": sum(1 for r in results if r["agreement"]),
        "agreement_original_3": sum(1 for r in results[:3] if r["agreement"]),
        "n_headlines": len(results),
        "load_seconds": load_seconds,
        "inference_seconds_total": round(inference_seconds, 4),
        "inference_ms_per_headline": round(inference_seconds / len(results) * 1000, 2),
        "latency_seconds_total": round(time.perf_counter() - started, 3),
        "peak_rss_mib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024,
        "peak_vram_mib": 0,
        "promotion": "NONE — shadow evidence only; no promotion or silent replacement",
    }
    del model, tokenizer
    gc.collect()
    canonical = json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False)
    evidence["evidence_hash"] = hashlib.sha256(canonical.encode()).hexdigest()
    return evidence


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", required=True, choices=sorted(CANDIDATES))
    parser.add_argument(
        "--hf-cache-root",
        type=Path,
        default=Path.home() / ".cache" / "huggingface" / "hub",
    )
    args = parser.parse_args()
    evidence = run_candidate(args.candidate, args.hf_cache_root)
    print(json.dumps(evidence, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
