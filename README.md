# ontoslice

Reads free text and returns the parts of standard ontologies that the text uses: the terms it mentions, the
branches they sit in, and how they connect to each other and to terms beyond the text, as triples.

Everything runs on your machine. Ontologies are downloaded; your text is not sent anywhere.

## Install

Needs Python 3.11 or later.

```bash
pip install ontoslice
```

## Quick start

Save this as `sample.py` and run `python sample.py`. The first run downloads about 330 MB of ontologies.

```python
from ontoslice import Pipeline, load_config

text = """
History of present illness:
The patient has heart failure, T2DM and cystic fibrosis, and presents with fever and shortness of breath.
The patient denies chest pain.

Family history:
Father had lung cancer.

Plan:
Start furosemide. Return if you develop confusion.
"""

config = load_config("clinical")
config.extraction.mode = "dictionary"  # find terms by name; needs no model
pipeline = Pipeline(config)  # load once, then run on as many texts as you like

result = pipeline.run(text, prune="chains")  # leave out in-between terms; drop `prune` to keep them

# 1. The terms found in the text
print(result.mentions[["text", "context", "term_id", "term_name"]].to_string(index=False))

# 2. The triples
triples = result.triples
columns = ["subject_label", "predicate_label", "object", "object_label", "status"]
hierarchy = triples[triples.scope == "branch"]
incomplete = triples[triples.status != "complete"]  # links that lead out of the text's own terms
print(hierarchy[columns].drop_duplicates().to_string(index=False))
print(incomplete[columns].drop_duplicates().to_string(index=False))

# 3. Everything as files: open results/REPORT.md first
result.to_dir("results")
```

The first table:

```
               text      context       term_id                term_name
      heart failure     affirmed MONDO:0005252            heart failure
               T2DM     affirmed MONDO:0005148 type 2 diabetes mellitus
    cystic fibrosis     affirmed MONDO:0009061          cystic fibrosis
              fever     affirmed    HP:0001945                    Fever
shortness of breath     affirmed    HP:0002094                  Dyspnea
         chest pain      negated    HP:0100749               Chest pain
        lung cancer other_person MONDO:0008903              lung cancer
         furosemide      planned     NCIT:C515               Furosemide
          confusion hypothetical    HP:0001289                Confusion
```

The incomplete triples, shortened:

```
           subject_label                            predicate_label                                   object_label                status
           heart failure                       disease has location                                          heart object_outside_subset
type 2 diabetes mellitus                           disease disrupts                              insulin secretion     object_not_loaded
type 2 diabetes mellitus                           disease disrupts glucose import in response to insulin stimulus     object_not_loaded
type 2 diabetes mellitus                        disease has feature                             Insulin resistance object_outside_subset
         cystic fibrosis has material basis in germline mutation in                                           CFTR       object_external
```

Or from the command line, with the text in a file:

```bash
ontoslice run note.txt -c clinical --mode dictionary -o results/
```

## Choose ontologies

189 of the OBO Foundry's 193 active ontologies can be used. Three configs are ready-made:

| Config | For | Ontologies |
|---|---|---|
| `clinical` | medical notes | MONDO, HPO, UBERON, NCIT, MAxO |
| `biomedical_literature` | papers | MONDO, HPO, GO, UBERON |
| `environmental` | ecology | ENVO |

Add more by category, or one at a time:

```python
config = load_config("clinical", add=["cl", "vo"])  # cell types and vaccines
config = load_config("clinical", categories=["environment"])  # every ontology of a category
config = load_config(categories=["phenotype"])  # only a category
```

Or let ontoslice ask you which categories and ontologies you want:

```bash
ontoslice configure my.yaml         # asks, then writes the config
ontoslice run note.txt -c my.yaml
```

In Python, `load_config(ontoslice.ask())` asks the same questions. The categories:

| Category | Ontologies | Examples |
|---|---|---|
| health | 38 | `mondo`, `doid`, `ncit`, `symp`, `vo`, `oae` |
| anatomy and development | 34 | `uberon`, `cl`, `bto`, `fbbt`, `zfa` |
| phenotype | 22 | `hp`, `mp`, `pato`, `upheno` |
| chemistry and biochemistry | 18 | `chebi`, `pr`, `so`, `mod` |
| investigations | 16 | `obi`, `eco`, `ms` |
| organisms | 14 | `hancestro`, `vto`, `rs` |
| information | 12 | `iao`, `duo` |
| environment | 7 | `envo`, `ecto` |
| biological systems | 6 | `go`, `pw`, `nbo` |
| diet, metabolomics, and nutrition | 6 | `foodon`, `cdno` |
| information technology | 4 | `swo`, `stato` |
| upper | 3 | `bfo`, `ro`, `cob` |
| agriculture | 2 | `agro`, `pso` |
| microbiology | 2 | `aro`, `iceo` |
| simulation | 2 | `kisao` |

`ontoslice list-ontologies --category health` shows what is in one. Large ontologies are left out of categories
and only loaded when named in `add`. More ontologies mean slower loading and more wrong matches, since many share
everyday words, so add the ones your text needs. Only the ready-made configs have been tuned.

In a YAML config:

```yaml
extends: clinical
categories: [environment]
add: [cl, vo]
```

SNOMED CT, RxNorm, MedDRA and LOINC are licensed separately and are not supported.

## Triples

Each row of `result.triples` is one edge.

- `scope` is `branch` for the hierarchy (`is_a`, and `part_of` for body systems) or `lateral` for a sideways link
  from a term in the text, such as *heart failure — disease has location → heart*.
- `status` says how complete the triple is:

| `status` | The object is |
|---|---|
| `complete` | in the subsets built from the text |
| `object_outside_subset` | a term of a loaded ontology that the text does not use |
| `object_not_loaded` | a term of an OBO ontology that is not loaded; add it to complete the triple |
| `object_external` | not an OBO term, such as a gene |
| `object_obsolete` | obsolete; `object_replacement` has the current ID if there is one |
| `object_missing` | absent from the ontology that should define it |

- `subject_role` and `object_role` are `seed` (in the text), `branch`, `parent` or `outside`.
- `hop` counts the steps from the nearest term in the text.

Incomplete triples are included by default. To change that:

```python
pipeline.run(text, keep_incomplete=False)  # drop those whose object is not available
pipeline.run(text, lateral_relations=[])  # only the hierarchy
pipeline.run(text, lateral_relations=["disease_has_location"])  # only these relations, by ID or name
pipeline.run(text, lateral_depth=2)  # follow links two steps
pipeline.run(text, complete_lateral="ancestors")  # add the is_a path of each linked object
```

Bookkeeping relations are skipped unless you name them. One of them, `excluded_subClassOf`, means "is *not* a kind of".

### Shorter branches

`prune="chains"` (`--prune chains`, or `prune: chains` in a config) leaves out the in-between terms of each branch,
so *type 2 diabetes mellitus → diabetes mellitus → … → digestive system disorder* becomes one link:

```python
pipeline.run(text, prune="chains")
```

Terms found in the text, branch roots, added parents and forks always stay. A link that skips terms follows from
the ontology but is not stated in it, so it has `inferred` set to true and the skipped terms in `via`. `hop` still
counts every step. Pruning is off by default, and does not change what the ROBOT commands extract.

## Output files

| File | Contents |
|---|---|
| `REPORT.md` | branches as trees, their sideways links, links to check, unmapped mentions |
| `mentions.csv`, `mentions.ttl` | every mention with its context, link, method and score |
| `triples.csv`, `triples.ttl` | every triple |
| `branches.csv` | branch roots with seed and term counts |
| `<ontology>_seeds.txt`, `_subset.txt`, `robot_commands.sh` | input for [ROBOT](http://robot.obolibrary.org) |
| `branch_usage.csv`, `term_usage.csv` | with several texts: how many use each branch and term |
| `run.json` | options, ontology versions and checksums |

The files quote your text, so treat them with the same care.

## How it decides

**Context.** Each mention is `affirmed`, `negated`, `hypothetical`, `planned`, `historical` or `other_person`,
from trigger phrases and section headers. Only affirmed, historical and planned mentions produce triples.

**Links.** Each entity type is searched for in its own ontology, by abbreviation, name, synonym, similar spelling,
and last a broader term. `match_type` is `exact`, `close` (check it) or `broader`. Scores of these matches rank them
by trust; they are not probabilities. With no good match, a mention stays unmapped.

**Branches.** A term with several parents is in every branch it belongs to. `branch_parents=1` (or more, or
`"root"`) adds levels above each branch.

## More commands and options

```bash
ontoslice run notes/ -c clinical --merge             # a folder of texts, one combined result
ontoslice run note.txt -c clinical --lateral none    # only the hierarchy
ontoslice subset ids.txt -c clinical                 # start from term IDs instead of text
ontoslice explain results/ --term HP:0002094         # why is this term here?
ontoslice validate results/ --shapes core,clinical   # check existing or edited output
```

| Extra: `pip install "ontoslice[…]"` | Adds |
|---|---|
| `gliner` | a model that also finds wording the ontologies do not have; leave out the `mode` line above |
| `embed` | matching by meaning with SapBERT (`linking: {embedding: true}`) |
| `shacl` | validation of the output (`shacl=True`, `--shacl`) |

`gliner` and `embed` install PyTorch, which on Linux also brings NVIDIA CUDA packages. An optional step lets a
language model choose between candidate terms; it must run on your machine unless you set `allow_remote: true`.
For everything a config can hold, see [`clinical.yaml`](https://github.com/moghbaie/ontoslice/blob/main/src/ontoslice/configs/clinical.yaml).

## Accuracy

On five short synthetic notes (62 mentions) with the `clinical` config, the F1 score for finding a mention and
linking it to the right term was 0.82 (95% interval 0.64–0.97), and 0.84 (0.71–0.97) with GLiNER.

**Do not read these as real-world accuracy.** The notes were written and annotated by an AI model, not reviewed by a
clinician, and errors found on them were used to improve the rules. Annotate your own texts in
[`evals/gold`](https://github.com/moghbaie/ontoslice/tree/main/evals/gold) and run `python evals/run_evals.py`.
Known weak spots are lay wording ("belly pain") and phrases that name two things ("nausea and vomiting"). Other
configs and categories have not been measured.

Not a medical device, and not for clinical decisions.

## Develop

```bash
uv sync
uv run pytest               # offline
uv run pytest -m network    # against the real ontologies
uv run ruff check . && uv run mypy
```

Developed with substantial assistance from Claude, an AI model.

Apache-2.0. The ontologies have their own licences; see each one's page at the [OBO Foundry](https://obofoundry.org).
