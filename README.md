# ontoslice

Reads free text and returns the parts of standard ontologies that the text uses. For each ontology you get
the terms the text mentions, their ancestors, and the branches they fall in, as tables, triples and a report.

```
text → sentences → mentions → context → links → subsets → files
                   GLiNER /   negated,  exact,  ancestors, CSV, Turtle,
                   dictionary family…   fuzzy…  branches   report, ROBOT
```

Everything runs on your machine. Ontologies and models are downloaded; your text is not sent anywhere unless
you configure a remote re-ranker and set `allow_remote: true`.

## Install

Not on PyPI yet. Needs Python 3.11 or later.

```bash
pip install "ontoslice[gliner,shacl] @ git+https://github.com/moghbaie/ontoslice.git"
```

| Extra | Adds |
|---|---|
| none | dictionary extraction, linking, all exports |
| `gliner` | zero-shot entity extraction (installs PyTorch) |
| `embed` | embedding match with SapBERT (installs PyTorch) |
| `shacl` | validation of the output |

On Linux, PyTorch's default build also installs NVIDIA CUDA packages. For a smaller CPU-only install, install
`torch` from `https://download.pytorch.org/whl/cpu` first, or leave out `gliner` and `embed`.

## Use

```bash
ontoslice fetch -c clinical                                   # download the ontologies once (~330 MB)
ontoslice run note.txt -c clinical -o results/                # GLiNER + dictionary
ontoslice run note.txt -c clinical --mode dictionary          # no model needed
ontoslice run notes/ -c clinical --merge                      # many texts, one result
ontoslice run note.txt -c clinical --branch-parents 1 --shacl # more context above branches; validate
ontoslice subset ids.txt -c clinical                          # start from term IDs instead of text
ontoslice validate results/ --shapes core,clinical            # check existing or edited output
ontoslice explain results/ --term HP:0002094                  # why is this term here?
ontoslice list-ontologies --domain health                     # browse the OBO Foundry
```

```python
from ontoslice import Pipeline, load_config

pipeline = Pipeline(load_config("clinical"))  # loads ontologies and models once
result = pipeline.run(text, branch_parents=1)
result.mentions  # DataFrame: span, context, term, match method, score
result.branches  # list of Branch(root_id, root_name, terms, seeds, …)
result.triples  # DataFrame: one row per edge per branch
result.to_dir("results/")
```

## Output

| File | Contents |
|---|---|
| `REPORT.md` | branch table, trees, links to check, unmapped mentions |
| `mentions.csv`, `mentions.ttl` | every mention with its context, link, method and score |
| `branches.csv` | branch roots with seed and term counts |
| `triples.csv`, `triples.ttl` | the edges, with each term's role: `seed`, `branch` or `parent` |
| `<ontology>_seeds.txt`, `_subset.txt`, `robot_commands.sh` | input for [ROBOT](http://robot.obolibrary.org) |
| `branch_usage.csv`, `term_usage.csv` | with several texts: how many use each branch and term |
| `run.json` | config, ontology versions and checksums, timings |

The output quotes the mentions found in your text, so treat it as you would the text itself.

## How it decides

**Context.** Each mention is `affirmed`, `negated`, `hypothetical`, `planned`, `historical` or `other_person`,
from trigger phrases and section headers. Only affirmed, historical and planned mentions build the subsets.

**Links.** A mention is only searched for in the ontology branch of its entity type. Matches are tried in order:
abbreviation, label, synonym, fuzzy, embedding (optional), then a broader term. `match_type` says what a link
claims: `exact`, `close` (check it) or `broader` (a more general concept). Scores of rule-based matches rank them
by trust; they are not probabilities. With no good match, the mention is reported as unmapped.

**Branches.** A branch starts at a child of a split node, such as "Abnormality of the cardiovascular system" in
HPO. A term with several parents is in every branch it belongs to. `branch_parents` adds levels above the root.

## Configure

Built-in configs: `clinical`, `biomedical_literature`, `environmental`. To adapt one, copy its YAML from
[`src/ontoslice/configs`](src/ontoslice/configs) and pass the path to `-c`. It sets the ontologies and versions,
entity types, split nodes, context rules, abbreviations, and `blocks`: links to refuse in some sentences, such as
*hypokinesis* of a heart wall to the movement disorder. Term IDs are checked against the loaded ontologies.

## Accuracy

On five short synthetic notes (62 mentions), with the `clinical` config, F1 and bootstrap 95% interval:

| Stage | dictionary | GLiNER + dictionary |
|---|---|---|
| Mention span | 0.88 (0.80–0.95) | 0.89 (0.82–0.95) |
| Context, on found spans | 1.00 | 1.00 |
| Linking, on gold spans | 0.93 (0.88–0.99) | 0.93 (0.88–0.99) |
| End to end: span and term | 0.82 (0.64–0.97) | 0.84 (0.71–0.97) |

**Do not read these as real-world accuracy.** The notes were written and annotated by an AI model, not reviewed
by a clinician, and errors found on them were used to improve the rules. Annotate your own texts in
[`evals/gold`](evals/gold) and run `python evals/run_evals.py`. Known weak spots are lay wording ("belly pain")
and phrases that name two things ("nausea and vomiting").

Not a medical device, and not for clinical decisions.

## Develop

```bash
uv sync
uv run pytest               # offline
uv run pytest -m network    # against the real ontologies
uv run ruff check . && uv run mypy
```

Apache-2.0. The ontologies have their own licences; see each one's page at the [OBO Foundry](https://obofoundry.org).
