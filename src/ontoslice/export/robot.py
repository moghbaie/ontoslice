"""Term lists and commands for ROBOT (http://robot.obolibrary.org/extract)."""

from __future__ import annotations

import shlex
from typing import TYPE_CHECKING

from ..ontologies.model import Ontology
from ..subset.build import Subset

if TYPE_CHECKING:
    from ..result import Result


def _term_file(onto: Ontology, ids: set[str]) -> str:
    return "".join(f"{i} # {onto.name(i)}\n" for i in sorted(ids))


def upper_terms(subset: Subset) -> set[str]:
    """The topmost added parents of each branch, or its root where nothing was added above it."""
    upper = set()
    for b in subset.branches:
        has_parent = {s for s, _, o in b.edges if b.roles[o] == "parent"}
        upper |= (set(b.parents) - has_parent) or {b.root_id}
    return upper


def robot_files(result: Result) -> dict[str, str]:
    files = {}
    commands = [
        "#!/bin/sh",
        "# Extract each subset from the full ontology with ROBOT, from inside this folder.",
        "set -eu",
    ]
    for key, subset in result.subsets.items():
        onto = subset.ontology
        files[f"{key}_seeds.txt"] = _term_file(onto, subset.seeds)
        files[f"{key}_subset.txt"] = _term_file(onto, subset.terms)
        source = shlex.quote(onto.path)
        if any(b.parents for b in subset.branches):
            files[f"{key}_upper.txt"] = _term_file(onto, upper_terms(subset))
            method = f"--method MIREOT --upper-terms {key}_upper.txt --lower-terms {key}_seeds.txt"
        else:
            method = f"--method BOT --term-file {key}_seeds.txt"
        commands.append(f"\n# {key}, version {onto.version}")
        commands.append(f"robot extract --input {source} {method} --output {key}_subset.owl")
    files["robot_commands.sh"] = "\n".join(commands) + "\n"
    return files
