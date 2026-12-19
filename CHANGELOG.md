# Changelog

## 0.2.0 (2026-12-18)

- `prune="chains"` (`--prune chains`) leaves out the in-between terms of each branch. Off by default.
- `triples.csv` has two new last columns, `inferred` and `via`, for the links that pruning makes.

## 0.1.0 (2026-12-18)

First version: text splitting, dictionary and GLiNER extraction, context rules, linking, ontology subsets
with branches and optional parents, CSV/RDF/Markdown/ROBOT export, sideways links
between terms with incomplete triples labelled, and optional SHACL validation. OBO Foundry ontologies can be added
by category or by name.
