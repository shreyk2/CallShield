"""Offline voice-match eval: how often is the real caller flagged, and how
often does someone else get through? Local model only, no API calls.

Usage (from backend/):
    .venv/bin/python -m evals.run_voice_eval evals/data/manifest.json
        [--compare-old] [--step 0.5] [--json report.json]

The manifest (see manifest.example.json) lists enrollment clips and trials.
A trial is genuine when its speaker is the enrolled person, an impostor
otherwise. Each test clip is scored like the live backend: every --step
seconds (after the first 3 s), the last 5 s are compared to the enrollment.
"""
import argparse
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
import torch

from app.config import get_settings
from app.services.risk_engine import _VOICE_ALERT_BELOW
from app.services.voice_embedding import NotEnoughSpeech, VoiceEmbedding
from evals.audio_io import SAMPLE_RATE, load_clip
from evals.metrics import (
    HIGH_RISK,
    REVIEW,
    VERIFIED,
    dashboard_levels,
    equal_error_rate,
    false_accept_rate,
    false_reject_rate,
)

KINDS = ("human", "synthetic", "clone")
WINDOW_S = 5.0  # same as the live backend
START_S = 3.0   # live scoring starts after 3 s of caller audio


@dataclass
class TrialResult:
    clip: str
    enrolled: str
    speaker: str
    kind: str  # "human", "synthetic" (generic TTS voice) or "clone" (AI copy of the enrolled voice)
    genuine: bool
    scores: list = field(default_factory=list)      # None = skipped (too little speech)
    old_scores: list = field(default_factory=list)  # raw audio, pre speech filter

    @property
    def scored(self):
        return [s for s in self.scores if s is not None]

    @property
    def skipped(self):
        return sum(s is None for s in self.scores)


class Scorer:
    def __init__(self):
        self.ve = VoiceEmbedding()
        self.ve._load_model()

    def raw_embedding(self, audio: torch.Tensor) -> np.ndarray:
        """The old behaviour: no speech filter, whatever is in the window."""
        with torch.no_grad():
            return self.ve.model.encode_batch(audio.unsqueeze(0)).squeeze().cpu().numpy()

    def windows(self, clip: torch.Tensor, step: float):
        t = START_S
        while t <= len(clip) / SAMPLE_RATE + 1e-9:
            yield clip[max(0, int((t - WINDOW_S) * SAMPLE_RATE)): int(t * SAMPLE_RATE)]
            t += step

    def score_clip(self, clip, enrolled_new, enrolled_old, step, compare_old):
        new, old = [], []
        for window in self.windows(clip, step):
            try:
                new.append(self.ve.cosine_similarity(enrolled_new, self.ve.compute_embedding(window)))
            except NotEnoughSpeech:
                new.append(None)
            if compare_old:
                old.append(self.ve.cosine_similarity(enrolled_old, self.raw_embedding(window)))
        return new, old


def run(manifest_path: Path, step: float, compare_old: bool) -> list[TrialResult]:
    manifest = json.loads(manifest_path.read_text())
    base = manifest_path.parent
    # Check the manifest before the (slow) model load
    for trial in manifest["trials"]:
        kind = trial.get("kind", "human")
        if kind not in KINDS:
            raise ValueError(f"{trial['clip']}: kind must be one of {KINDS}, got {kind!r}")
    scorer = Scorer()

    enrolled = {}
    for name, rel in manifest["enrollments"].items():
        audio = load_clip(base / rel)
        enrolled[name] = (
            scorer.ve.compute_embedding(audio),
            scorer.raw_embedding(audio) if compare_old else None,
        )

    results = []
    for trial in manifest["trials"]:
        kind = trial.get("kind", "human")
        clip = load_clip(base / trial["clip"])
        new_emb, old_emb = enrolled[trial["enrolled"]]
        scores, old = scorer.score_clip(clip, new_emb, old_emb, step, compare_old)
        results.append(TrialResult(
            clip=trial["clip"], enrolled=trial["enrolled"], speaker=trial["speaker"],
            kind=kind, genuine=trial["speaker"] == trial["enrolled"],
            scores=scores, old_scores=old,
        ))
    return results


def summarize(results: list[TrialResult], threshold: float, use_old: bool = False) -> dict:
    pick = (lambda r: r.old_scores) if use_old else (lambda r: r.scored)
    genuine = [s for r in results if r.genuine for s in pick(r)]
    def impostors(kind):
        return [s for r in results if not r.genuine and r.kind == kind for s in pick(r)]

    human, synthetic, clone = impostors("human"), impostors("synthetic"), impostors("clone")
    # EER is measured against other people. Clones are reported but left out:
    # they are meant to sound like the customer, and are the deepfake
    # detector's job, not the voice match's.
    impostor_for_eer = human or synthetic
    summary = {
        "threshold": threshold,
        "genuine_windows": len(genuine),
        "frr": false_reject_rate(genuine, threshold),
        "far_human": false_accept_rate(human, threshold),
        "far_synthetic": false_accept_rate(synthetic, threshold),
        "far_clone": false_accept_rate(clone, threshold),
        "human_impostor_windows": len(human),
        "synthetic_impostor_windows": len(synthetic),
        "clone_windows": len(clone),
    }
    if genuine and impostor_for_eer:
        eer = equal_error_rate(genuine, impostor_for_eer)
        summary["eer"] = eer.frr
        summary["eer_threshold"] = eer.threshold
        summary["eer_against"] = "human" if human else "synthetic"
    return summary


def pct(x):
    return "  n/a" if x != x else f"{x:5.0%}"  # NaN-safe


def print_report(results, threshold, alert_below, compare_old):
    print(f"\nPer clip (verified at >= {threshold}, high risk below {alert_below}; "
          f"dashboard columns use the 5-score rolling average)")
    print(f"{'clip':28} {'speaker':10} {'kind':9} {'type':8} {'mean':>5} {'min':>5} {'max':>5} "
          f"{'skip':>5} {'verified':>9} {'review':>7} {'high':>6}")
    for r in results:
        s = np.array(r.scored)
        lv = dashboard_levels(r.scored, threshold, alert_below)
        stats = (f"{s.mean():5.2f} {s.min():5.2f} {s.max():5.2f}" if s.size else "  -     -     -  ")
        print(f"{r.clip[:28]:28} {r.speaker[:10]:10} {r.kind:9} {'genuine' if r.genuine else 'impostor':8} "
              f"{stats} {r.skipped:3}/{len(r.scores):<3} {pct(lv[VERIFIED]):>9} {pct(lv[REVIEW]):>7} {pct(lv[HIGH_RISK]):>6}")

    rows = [("new (speech only)", summarize(results, threshold))]
    if compare_old:
        rows.append(("old (raw audio)", summarize(results, threshold, use_old=True)))
    print(f"\nAt threshold {threshold}:")
    for label, sm in rows:
        line = (f"  {label:18} false reject {pct(sm['frr'])}   false accept: human {pct(sm['far_human'])}, "
                f"synthetic {pct(sm['far_synthetic'])}, clone {pct(sm['far_clone'])}")
        if "eer" in sm:
            line += f"   EER {pct(sm['eer'])} at {sm['eer_threshold']:.3f} (vs {sm['eer_against']})"
        print(line)
    skipped_impostor = sum(r.skipped for r in results if not r.genuine)
    if skipped_impostor:
        print(f"  note: {skipped_impostor} impostor windows were skipped (too little speech), "
              "so they could not be falsely accepted; see the skip column.")
    if any(r.kind == "clone" for r in results):
        print("  note: clones copy the customer's voice, so voice match is expected to accept them;")
        print("        the deepfake check is what catches them. They are excluded from the EER.")
    if not any(not r.genuine and r.kind == "human" for r in results):
        print("  note: no human impostor clips, so false accept is only measured against synthetic voices.")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--step", type=float, default=0.5, help="seconds between scored windows (live: ~0.1)")
    parser.add_argument("--compare-old", action="store_true", help="also score without the speech filter")
    parser.add_argument("--json", type=Path, help="write the full report here")
    args = parser.parse_args()

    threshold = get_settings().match_threshold
    results = run(args.manifest, args.step, args.compare_old)
    print_report(results, threshold, _VOICE_ALERT_BELOW, args.compare_old)

    if args.json:
        report = {
            "summary": summarize(results, threshold),
            "summary_old": summarize(results, threshold, use_old=True) if args.compare_old else None,
            "trials": [asdict(r) for r in results],
        }
        args.json.write_text(json.dumps(report, indent=2))
        print(f"\nWrote {args.json}")


if __name__ == "__main__":
    main()
