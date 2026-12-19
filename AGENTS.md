# Working on ontoslice

- Check with `uv run pytest`, `uv run ruff check .`, `uv run ruff format --check .` and `uv run mypy`.
- Flow: `pipeline.py` → `text/` → `extract/` → `link/` → `subset/build.py` → `result.py` → `export/`.
- Domain knowledge belongs in `src/ontoslice/configs/` (YAML, TSV), not in Python.
- Never force a link: an unmapped mention is better than a wrong one. Keep the hypokinesis and
  look-alike tests passing.
- Offline tests use the hand-made ontologies in `tests/fixtures/`. Anything that downloads is marked `network`.
- Text must never leave the machine by default.
- After changing rules or linking, run `uv run python evals/run_evals.py --errors`. Do not tune to the gold set.
- `skills/ontoslice/SKILL.md` is for agents that use the package.
