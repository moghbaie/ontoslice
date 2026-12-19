---
name: ontoslice
description: Find which parts of biomedical ontologies (MONDO, HPO, UBERON, NCIT, MAxO, GO, ENVO) a text uses, or build ontology subsets from a list of term IDs. Use for ontology annotation of notes or papers, and for extracting ontology branches.
---

1. Pick a config: `clinical`, `biomedical_literature`, `environmental`, or a YAML file. To widen it, use
   `--add cl,vo` or `--category health`; `ontoslice list-ontologies` shows what there is.
2. Run `ontoslice run TEXT -c CONFIG -o OUT`. Add `--mode dictionary` if GLiNER is not installed.
   For term IDs, one per line, use `ontoslice subset IDS -c CONFIG -o OUT`.
3. Read `OUT/REPORT.md`. Tell the user about "Links to check" and "Unmapped mentions"; do not present `close`
   or `broader` matches as exact.
4. In `OUT/triples.csv`, a `status` other than `complete` means the object lies outside the text's subsets; say so.
   With `--prune chains`, rows with `inferred` true skip the terms in `via`; do not present them as stated in the
   ontology.
5. To justify a term, run `ontoslice explain OUT --term ID`.

Output quotes the source text. Do not upload it if the text is sensitive.
