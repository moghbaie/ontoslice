"""Score mention finding, context and linking against gold texts, with bootstrap 95% intervals.

uv run python evals/run_evals.py                       # dictionary mode, no model needed
uv run python evals/run_evals.py --mode both --errors  # needs the [gliner] extra
"""

from __future__ import annotations

import argparse
import random
import re
from dataclasses import dataclass
from pathlib import Path

from ontoslice import Pipeline, load_config
from ontoslice.config import CONTEXTS

GOLD = Path(__file__).parent / "gold"
MARK = re.compile(r"\[\[([^|\]]+)\|([^|\]]+)\|([^|\]]+)\|([^|\]]+)\]\]")


@dataclass(frozen=True)
class Gold:
    start: int
    end: int
    text: str
    entity_type: str
    context: str
    term_id: str  # "" when the ontology has no term


def read_gold(path: Path) -> tuple[str, list[Gold]]:
    marked = path.read_text(encoding="utf-8")
    text, gold, position = "", [], 0
    for m in MARK.finditer(marked):
        text += marked[position : m.start()]
        term = "" if m[4] == "-" else m[4]
        gold.append(Gold(len(text), len(text) + len(m[1]), m[1], m[2], m[3], term))
        text += m[1]
        position = m.end()
    return text + marked[position:], gold


Counts = tuple[int, int, int]  # correct, predicted, expected


def f1(counts: list[Counts]) -> tuple[float, float, float]:
    correct, predicted, expected = (sum(c[i] for c in counts) for i in range(3))
    precision = correct / predicted if predicted else 0.0
    recall = correct / expected if expected else 0.0
    return precision, recall, 2 * correct / (predicted + expected) if predicted + expected else 0.0


def interval(counts: list[Counts], rounds: int = 2000) -> tuple[float, float]:
    """95% bootstrap interval of F1, resampling whole texts."""
    rng = random.Random(0)
    scores = sorted(f1(rng.choices(counts, k=len(counts)))[2] for _ in range(rounds))
    return scores[int(0.025 * rounds)], scores[int(0.975 * rounds)]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--config", default="clinical")
    parser.add_argument("--mode", default="dictionary", choices=["dictionary", "gliner", "both"])
    parser.add_argument("--errors", action="store_true", help="list every disagreement")
    args = parser.parse_args()

    config = load_config(args.config)
    config.extraction.mode = args.mode
    pipeline = Pipeline(config)
    stages: dict[str, list[Counts]] = {
        "mention span": [],
        "span + type": [],
        "context (on found spans)": [],
        "linking (on gold spans)": [],
        "end to end (span + term)": [],
    }
    errors = []
    files = sorted((GOLD / config.name).glob("*.txt"))
    for path in files:
        text, gold = read_gold(path)
        for g in gold:  # a typo in the gold file must not look like a system error
            entity = config.entity_types[g.entity_type]
            assert g.context in CONTEXTS, f"{path.name}: {g}"
            if g.term_id:
                pipeline.ontologies[entity.ontology].require(g.term_id, f"{path.name}: {g.text}")
        found = {(m.start, m.end): m for m in pipeline.extract(text)}
        wanted = {(g.start, g.end): g for g in gold}
        both = found.keys() & wanted.keys()

        def term(m) -> str:
            return m.link.term_id if m.link else ""

        stages["mention span"].append((len(both), len(found), len(wanted)))
        typed = sum(found[k].entity_type == wanted[k].entity_type for k in both)
        stages["span + type"].append((typed, len(found), len(wanted)))
        right = sum(found[k].context == wanted[k].context for k in both)
        stages["context (on found spans)"].append((right, len(both), len(both)))

        sentences = {s: m.sentence.text for s, m in found.items()}
        links = {
            k: pipeline.linker.link(g.text, g.entity_type, sentences.get(k, "")) for k, g in wanted.items()
        }
        hits = sum(bool(link) and link.term_id == wanted[k].term_id for k, link in links.items())
        stages["linking (on gold spans)"].append(
            (hits, sum(bool(x) for x in links.values()), sum(bool(g.term_id) for g in gold))
        )
        linked = {(k, term(m)) for k, m in found.items() if term(m)}
        target = {(k, g.term_id) for k, g in wanted.items() if g.term_id}
        stages["end to end (span + term)"].append((len(linked & target), len(linked), len(target)))

        for k in sorted(found.keys() | wanted.keys()):
            m, g = found.get(k), wanted.get(k)
            ours = (m.entity_type, m.context, term(m) or "-") if m else None
            gold_says = (g.entity_type, g.context, g.term_id or "-") if g else None
            if ours != gold_says:
                errors.append(f"{path.name}: {text[slice(*k)]!r}\n    found {ours}\n    gold  {gold_says}")

    total = sum(c[2] for c in stages["mention span"])
    print(f"{config.name}, mode {args.mode}: {len(files)} texts, {total} gold mentions\n")
    print("| stage | precision | recall | F1 | 95% CI of F1 |\n|---|---|---|---|---|")
    for stage, counts in stages.items():
        p, r, f = f1(counts)
        low, high = interval(counts)
        print(f"| {stage} | {p:.2f} | {r:.2f} | {f:.2f} | {low:.2f}–{high:.2f} |")
    if args.errors:
        print("\n" + "\n".join(errors))


if __name__ == "__main__":
    main()
