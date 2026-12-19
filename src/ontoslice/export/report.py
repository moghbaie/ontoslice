"""REPORT.md: what was found, as tables and indented trees."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING

from ..subset.build import Branch
from ..validate.shacl import ValidationReport

if TYPE_CHECKING:
    from ..result import Result

VALIDATION_HEADING = "## SHACL validation"


def _cell(value: object) -> str:
    return " ".join(str(value).replace("|", "\\|").split())


def _table(header: list[str], rows: Iterable[Iterable[object]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    return lines + ["| " + " | ".join(map(_cell, row)) + " |" for row in rows] + [""]


def tree(branch: Branch, names: dict[str, str]) -> list[str]:
    """The branch as nested bullets. A term with several parents is expanded once only."""
    children: dict[str, list[tuple[str, str]]] = {}
    for s, relation, o in branch.edges:
        children.setdefault(o, []).append((relation, s))
    parents = sorted(branch.parents, key=lambda t: names[t])
    lines = [f"- _{names[t]}_ `{t}` (parent)" for t in parents]
    done: set[str] = set()

    def show(term: str, relation: str, depth: int, above: str = "") -> None:
        mark = "**" if branch.roles[term] == "seed" else ""
        line = f"{'  ' * depth}- {mark}{names[term]}{mark} `{term}`"
        if mark:
            line += " ●"
        if relation not in ("", "is_a"):
            line += f" ({relation})"
        if paths := branch.inferred.get((term, relation, above)):
            skipped = len({t for path in paths for t in path})
            line += f" (inferred, skips {skipped} term{'s' if skipped > 1 else ''})"
        below = [c for c in children.get(term, ()) if branch.roles[c[1]] != "parent"]
        if term in done and below:
            lines.append(line + " (shown above)")
            return
        done.add(term)
        lines.append(line)
        for rel, child in sorted(below, key=lambda c: (names[c[1]], c[0])):
            show(child, rel, depth + 1, term)

    show(branch.root_id, "", 0)
    return lines


ARROWS = {"up": "↑", "down": "↓", "sideways": "→"}


def linked_to(branch: Branch, result: Result) -> list[str]:
    """The sideways links of a branch, kept apart from its tree."""
    if not branch.lateral:
        return []
    lines = ["Linked to:", ""]
    for e in branch.lateral:
        relation = (
            result.ontologies[e.ontology].relation_names.get(e.predicate, e.predicate).replace("_", " ")
        )
        obj = f"{e.object_label} `{e.object}`" if e.object_label else f"`{e.object}`"
        line = f"- {e.subject_label} `{e.subject}` — {relation} {ARROWS[e.direction]} {obj}"
        if e.status not in ("complete", "object_outside_subset"):
            line += f" ({e.status.removeprefix('object_').replace('_', ' ')}"
            line += f"; now `{e.replacement}`)" if e.replacement else ")"
        lines.append(line)
    return [*lines, ""]


def validation_section(report: ValidationReport) -> str:
    state = "conforms" if report.conforms else "does not conform"
    counts = f"{len(report.violations)} violations, {len(report.warnings)} warnings"
    lines = [VALIDATION_HEADING, "", f"Output {state} ({counts}). Shapes: {', '.join(report.shapes)}.", ""]
    lines += [f"- **{level}:** {m}" for level, found in report.by_level() for m in found]
    return "\n".join(lines).rstrip() + "\n"


def build_report(result: Result) -> str:
    table = result.mentions
    linked = table[table.term_id != ""]
    lines = [f"# Ontology subsets: {result.config.name}", ""]
    if result.docs:
        lines += [
            f"{len(result.docs)} text(s), {len(table)} mentions, {len(linked)} linked, "
            f"{int(table.used_as_seed.sum())} used to build the subsets.",
            "",
        ]
    lines += ["## Ontologies", ""]
    sizes = result.subsets
    rows = [
        [k, o.version, len(sizes[k].seeds) if k in sizes else 0, len(sizes[k].terms) if k in sizes else 0]
        for k, o in result.ontologies.items()
    ]
    lines += _table(["ontology", "version", "seeds", "subset size"], rows)
    lines += ["## Branches", ""]
    shown = [[b.ontology, b.root_id, b.root_name, len(b.seeds), len(b.terms)] for b in result.branches]
    lines += _table(["ontology", "root", "name", "seeds", "terms"], shown) if shown else ["None.", ""]
    if len(result.docs) > 1:
        lines += ["## Use across texts", ""]
        lines += _table(["ontology", "root", "name", "texts"], result.usage[0].itertuples(index=False))
    lines += ["## Trees", "", "Terms found in the text are bold and marked ●.", ""]
    if pruned := sum(len(s.pruned) for s in result.subsets.values()):
        lines += [f"Pruning left out {pruned} in-between terms; links that skip any are marked inferred.", ""]
    for b in result.branches:
        onto = result.ontologies[b.ontology]
        lines += [f"### {b.ontology}: {b.root_name} (`{b.root_id}`)", ""]
        lines += [*tree(b, {t: onto.name(t) for t in b.roles}), "", *linked_to(b, result)]

    check = linked[(linked.match_type != "exact") | linked.note.str.contains("ambiguous")]
    if len(check):
        lines += ["## Links to check", "", "Broader, approximate or ambiguous matches.", ""]
        columns = ["text", "context", "term_id", "term_name", "match_method", "score", "note"]
        lines += _table(columns, check[columns].drop_duplicates().itertuples(index=False))
    excluded = linked[~linked.used_as_seed.astype(bool)]
    if len(excluded):
        lines += [
            "## Linked but left out of the subsets",
            "",
            "Their context is not in `subset_contexts`.",
            "",
        ]
        columns = ["text", "context", "term_id", "term_name"]
        lines += _table(columns, excluded[columns].drop_duplicates().itertuples(index=False))
    unmapped = table[table.term_id == ""]
    if len(unmapped):
        lines += ["## Unmapped mentions", ""]
        columns = ["text", "entity_type", "context"]
        lines += _table(columns, unmapped[columns].drop_duplicates().itertuples(index=False))
    if result.validation:
        lines += [validation_section(result.validation)]
    return "\n".join(lines).rstrip() + "\n"
