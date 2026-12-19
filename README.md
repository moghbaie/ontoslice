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

## Try it in Google Colab

Paste each block into its own cell. Install:

```
!pip install -q "ontoslice @ git+https://github.com/moghbaie/ontoslice.git"
```

Load the ontologies. This downloads about 330 MB, once per session:

```python
from ontoslice import Pipeline, load_config

config = load_config("clinical")
config.extraction.mode = "dictionary"  # no GLiNER model needed
pipeline = Pipeline(config)
```

Run a sample text:

```python
text = """
History of present illness:
The patient is a 52-year-old with COPD and T2DM who presents with fever, productive cough
and shortness of breath. The patient denies chest pain and hemoptysis.

Family history:
Father had lung cancer.

Hospital course:
Pulmonary embolism was ruled out. Treated with ceftriaxone and prednisone.

Plan:
Spirometry in six weeks. Return if you develop confusion.
"""

result = pipeline.run(text)
result.to_dir("results")
result.mentions[["text", "context", "term_id", "term_name", "match_type", "used_as_seed"]]
```

Show the report, with the branches as trees:

```python
from IPython.display import Markdown

Markdown(open("results/REPORT.md").read())
```

Choose a Turtle file from the dropdown and run the cell to download it. `triples.ttl` has the ontology branches
and their edges; `mentions.ttl` has the mentions, their contexts and their links.

```python
from google.colab import files

ttl_file = "triples.ttl"  # @param ["triples.ttl", "mentions.ttl"]
files.download(f"results/{ttl_file}")
```

Colab runs on Google's servers, so do not use real patient notes there.

### Extract the incomplete triples

Some links lead out of the subsets: to a term elsewhere, to an ontology that is not loaded, or to a gene. This
finds every relation that the terms in the text have, follows them, and keeps the links that are not complete.
It needs the `pipeline` from above:

```python
text = """
The patient has heart failure, cystic fibrosis and influenza.
The patient denies chest pain.
"""

# Bookkeeping, not relationships. excluded_subClassOf even means "is not a kind of".
skip = {"excluded_subClassOf", "curated_content_resource", "should_conform_to", "seeAlso", "dc-contributor"}

first = pipeline.run(text)
relations = sorted(
    {
        relation
        for subset in first.subsets.values()
        for seed in subset.seeds
        for relation, _ in subset.ontology.terms[seed].relations
        if relation not in skip
    }
)

result = pipeline.run(text, lateral_relations=relations)
triples = result.triples
incomplete = triples[triples.status != "complete"].drop_duplicates(["subject", "predicate", "object"])
incomplete[["subject_label", "predicate", "object", "object_label", "status", "object_replacement"]]
```

Download all the triples, and the incomplete ones:

```python
from google.colab import files

result.to_dir("results")
incomplete.to_csv("incomplete_triples.csv", index=False)
files.download("results/triples.csv")
files.download("incomplete_triples.csv")
```

[Sideways links](#sideways-links) explains each `status`. If `lateral_relations` is an unexpected argument, Colab
has an older copy: run the line below, then choose **Runtime → Restart session**.

```
!pip install -q --force-reinstall --no-deps "ontoslice @ git+https://github.com/moghbaie/ontoslice.git"
```

## Available ontologies

These are ready to use through the built-in configs:

| Ontology | Used for | `clinical` | `biomedical_literature` | `environmental` |
|---|---|---|---|---|
| [MONDO](https://obofoundry.org/ontology/mondo.html) | diseases | ✓ | ✓ | |
| [HPO](https://obofoundry.org/ontology/hp.html) (`hp`) | signs, symptoms, phenotypes | ✓ | ✓ | |
| [UBERON](https://obofoundry.org/ontology/uberon.html) | anatomy | ✓ | ✓ | |
| [NCIT](https://obofoundry.org/ontology/ncit.html) | medications, lab tests, procedures | ✓ | | |
| [MAxO](https://obofoundry.org/ontology/maxo.html) | treatments | ✓ | | |
| [GO](https://obofoundry.org/ontology/go.html) | biological processes, molecular functions, cell components | | ✓ | |
| [ENVO](https://obofoundry.org/ontology/envo.html) | biomes, environmental materials, systems and features | | | ✓ |

You can also use others from the [OBO Foundry](https://obofoundry.org), which lists 193 active ontologies
(December 2026). `ontoslice list-ontologies` prints them; add `--domain health` to filter. Name the ones you want
in your own config, with the root term to search under:

```yaml
name: my_config
ontologies:
  doid: {id: doid}            # Human Disease Ontology, latest version
entity_types:
  disease: {ontology: doid, roots: [DOID:4]}
extraction: {mode: dictionary}
```

Where the list shows `owl` instead of `obo`, give the file name too: `duo: {id: duo, file: duo.owl}`. Large OWL
files load slowly. For a file of your own, use `{path: my_ontology.obo}`. Not every ontology has been tested.
SNOMED CT, RxNorm, MedDRA and LOINC are licensed separately and are not supported.

## Output

| File | Contents |
|---|---|
| `REPORT.md` | branch table, trees, links to check, unmapped mentions |
| `mentions.csv`, `mentions.ttl` | every mention with its context, link, method and score |
| `branches.csv` | branch roots with seed and term counts |
| `triples.csv`, `triples.ttl` | the edges, with each term's role: `seed`, `branch`, `parent` or `outside` |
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

## Sideways links

By default the triples are the hierarchy: `is_a`, and `part_of` for body systems. To also get links such as
*heart failure — disease_has_location → heart*, name the relations to follow from the terms in the text:

```python
result = pipeline.run(
    text,
    lateral_relations=["disease_has_location", "disease_has_feature"],  # IDs or names; [] = off
    lateral_depth=1,  # steps sideways from each term
    complete_lateral="label",  # "none", "label" or "ancestors" (adds the object's own is_a path)
    keep_incomplete=True,  # keep links whose object is not available
)
t = result.triples
t[t.scope == "branch"]  # the hierarchy, unchanged
t[t.scope == "lateral"]  # the sideways links
t[t.status != "complete"]  # links that lead out of the subsets
```

On the command line: `--lateral disease_has_location,disease_has_feature`. In a config: `lateral: {relations: […]}`,
where `directions: {has_part: down}` sets which way a relation reads.

| `status` | The object is |
|---|---|
| `complete` | in a subset of this run |
| `object_outside_subset` | a term of a loaded ontology, outside the subsets |
| `object_not_loaded` | a term of an OBO ontology that is not loaded |
| `object_external` | not an OBO term, such as a gene |
| `object_obsolete` | obsolete; `object_replacement` has the current ID if the file gives one |
| `object_missing` | absent from the ontology that should define it |

`hop` counts the steps from the nearest term in the text. Choose relations with care: some, such as NCIT's
gene-to-process links, add many rows.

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
