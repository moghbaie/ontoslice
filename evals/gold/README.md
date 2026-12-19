# Gold annotations

One text per file, with mentions marked in place as `[[text|entity type|context|term ID]]`. The ID is
`-` when the ontology has no term for the mention. `run_evals.py` removes the markup before running.

**Status:** the texts in `clinical/` are short synthetic notes written and annotated by Claude, an AI
model, while the package was being built. No clinician or curator has reviewed them. They are enough to
catch regressions, not to claim accuracy. Replace or extend them with expert-annotated texts.
