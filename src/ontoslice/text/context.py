"""ConText-style rules: is a mention affirmed, negated, planned, historical, or someone else's?

A trigger acts on the mentions after it ("denies ..."), before it ("... was ruled out") or both,
up to the end of the sentence or a terminator ("but"). Section headers set the starting point.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from ..config import Context, ContextConfig, Trigger, builtin
from ..errors import ConfigError
from .split import Sentence

# When several apply, the first wins: "no family history of X" is about other people.
PRIORITY: tuple[Context, ...] = ("other_person", "negated", "hypothetical", "planned", "historical")


class RuleSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    triggers: dict[Context, dict[str, list[str]]] = {}  # context -> direction -> phrases
    pseudo: list[str] = []  # phrases that look like triggers but are not ("no increase")
    terminators: list[str] = []
    sections: dict[str, list[str]] = {}  # context -> section names


def _pattern(phrase: str) -> str:
    words = r"\s+".join(re.escape(w) for w in phrase.split())
    return (r"\b" if phrase[0].isalnum() else "") + words + (r"\b" if phrase[-1].isalnum() else "")


class ContextTagger:
    def __init__(self, config: ContextConfig) -> None:
        path = Path(config.rules)
        if path.suffix not in (".yaml", ".yml"):
            path = builtin("context", f"{config.rules}.yaml")
        if not path.is_file():
            names = ", ".join(sorted(p.stem for p in builtin("context").glob("*.yaml")))
            raise ConfigError(f"unknown context rules {config.rules!r} (built in: {names})")
        try:
            rules = RuleSet.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
        except (ValidationError, yaml.YAMLError) as e:
            raise ConfigError(f"{path}: not a valid context rule set: {e}") from e

        triggers = [
            Trigger.model_validate({"text": text, "category": category, "direction": direction})
            for category, directions in rules.triggers.items()
            for direction, texts in directions.items()
            for text in texts
        ]
        self._actions: dict[str, Trigger | None] = {}
        for phrase in (*rules.pseudo, *rules.terminators):
            self._actions[phrase.lower()] = None
        for trigger in (*triggers, *config.triggers):  # the user's own triggers win
            self._actions[" ".join(trigger.text.lower().split())] = trigger
        self._terminators = {t.lower() for t in rules.terminators}
        # Longest first, so "no evidence of" is not read as "no".
        phrases = sorted(self._actions, key=len, reverse=True)
        self._regex = re.compile("|".join(map(_pattern, phrases)) or r"(?!)", re.I)
        self._sections: dict[str, Context] = {}
        for context, titles in rules.sections.items():
            for name in titles:
                self._sections[name.lower()] = context  # type: ignore[assignment]

    def known_section(self, name: str) -> bool:
        return name.lower() in self._sections

    def tag(self, sentence: Sentence, start: int, end: int) -> Context:
        """Context of the mention at [start, end) in the full text."""
        start, end = start - sentence.start, end - sentence.start
        found: set[Context] = set()
        section = self._sections.get(sentence.section.lower(), "affirmed")
        if section != "affirmed":
            found.add(section)
        before: list[Trigger] = []
        after: list[Trigger] = []
        closed = False
        for match in self._regex.finditer(sentence.text):
            phrase = " ".join(match[0].lower().split())
            if match.start() < end and match.end() > start:
                continue  # part of the mention itself
            if match.end() <= start:
                if phrase in self._terminators:
                    before.clear()
                elif trigger := self._actions[phrase]:
                    before.append(trigger)
            elif not closed:
                if phrase in self._terminators:
                    closed = True
                elif trigger := self._actions[phrase]:
                    after.append(trigger)
        found |= {t.category for t in before if t.direction in ("forward", "both")}
        found |= {t.category for t in after if t.direction in ("backward", "both")}
        return next((c for c in PRIORITY if c in found), "affirmed")
