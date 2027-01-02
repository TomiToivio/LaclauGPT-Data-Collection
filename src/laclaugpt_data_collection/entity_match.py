"""Fuzzy entity matching for normalisation — a suggestion with an abstention (#691).

Entity resolution in this corpus cannot be automatic. "Kokoomus", "Kansallinen
Kokoomus" and "kok" are one party; "Perussuomalaiset" and "perusuomalaiset" are
one typo apart; "Vasemmistoliitto" and "Vasemmistonuoret" are *not* the same
organisation and must never collapse. A matcher that always answers turns the
third case into silent corruption of a research record.

So this module does exactly three things and refuses a fourth:

1. **Normalises** a name (Unicode NFC, case folding, punctuation, Finnish
   compounding hyphens, optional diacritic folding for search).
2. **Scores** candidate pairs with two independent signals — character
   similarity and token overlap — and takes the stronger one, because a typo
   hides in characters while a reordering hides in tokens.
3. **Abstains** when the best score is below the threshold *or* when a second
   candidate is within a margin of the best. A near-tie is a question for the
   researcher, not a coin flip.
4. It never writes. Callers get candidates plus a decision; merging is a human
   act recorded in a codebook.

Nothing here needs a model, a network or a package: ``difflib`` is in the
standard library, which keeps the matcher usable inside a collector where only
stdlib is available.

Usage::

    index = AliasIndex.from_records([
        {"id": "party:kok", "label": "Kansallinen Kokoomus", "aliases": ["Kokoomus", "KOK"]},
    ])
    result = index.match("kokoomuksen")
    result.decision        # 'match'
    result.best.canonical_id, result.best.score
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from collections.abc import Iterable, Sequence

#: Below this the answer is "no suggestion" rather than a weak guess.
DEFAULT_THRESHOLD = 0.82
#: If the runner-up is this close to the winner, the answer is "ambiguous".
DEFAULT_MARGIN = 0.04
#: How many candidates to return; a researcher reads a short list, not a ranking of everything.
DEFAULT_LIMIT = 3

_PUNCTUATION = re.compile(r"[^\w\s-]+", re.UNICODE)
_WHITESPACE = re.compile(r"\s+", re.UNICODE)
#: Finnish case endings that carry no identity: kokoomuksen ~ kokoomus, vaalien ~ vaalit.
#: Stripped only for *comparison*; the stored label is never rewritten.
_CASE_SUFFIXES = (
    "ssa", "ssä", "sta", "stä", "lla", "llä", "lta", "ltä", "lle", "ksi",
    "tta", "ttä", "ine", "en", "n", "a", "ä",
)


def fold_diacritics(text: str) -> str:
    """ä→a, ö→o, å→a for comparison only (never for a stored label)."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_name(name: str, *, fold: bool = False) -> str:
    """Return the orthographic comparison key for a name.

    NFC, casefolded, punctuation dropped, whitespace collapsed, hyphens treated as
    spaces. Purely orthographic on purpose: stripping Finnish case endings here
    would make the result depend on token order (``Mari Rantanen`` → ``mari
    rantane`` but ``Rantanen Mari`` unchanged), which is exactly the asymmetry that
    makes matching look broken on person names. Stemming lives in :func:`stem_key`.
    """
    text = unicodedata.normalize("NFC", str(name or "")).casefold().strip()
    if fold:
        text = fold_diacritics(text)
    text = _PUNCTUATION.sub(" ", text).replace("-", " ").strip()
    return _WHITESPACE.sub(" ", text)


def stem_key(name: str) -> str:
    """Normalised name with one Finnish case ending removed from the final token.

    ``kokoomuksen`` ~ ``kokoomus``; ``vaalien`` ~ ``vaalit`` is approximate, which is
    why this is one signal among several and never the sole basis for a match.
    """
    text = normalize_name(name)
    if not text:
        return ""
    tokens = text.split()
    last = tokens[-1]
    for suffix in _CASE_SUFFIXES:
        if last.endswith(suffix) and len(last) - len(suffix) >= 4:
            tokens[-1] = last[: -len(suffix)]
            break
    return " ".join(tokens)


def token_key(name: str) -> str:
    """Order-independent key: ``Rantanen Mari`` and ``Mari Rantanen`` agree."""
    return " ".join(sorted(normalize_name(name).split()))


def similarity(left: str, right: str) -> float:
    """Score two names in [0, 1] using the strongest of several independent signals.

    Character similarity catches a typo, token overlap catches a reordering, stem
    equality catches a Finnish case ending, and prefix containment catches the
    compounding that Finnish names use (``kokoomus`` ~ ``kokoomuspuolue``). Each is
    blind to something the others see.
    """
    a, b = normalize_name(left), normalize_name(right)
    if not a or not b:
        return 0.0
    if a == b or token_key(left) == token_key(right):
        return 1.0
    if stem_key(left) == stem_key(right):
        return 0.97
    char = difflib.SequenceMatcher(None, a, b).ratio()
    a_tokens, b_tokens = set(a.split()), set(b.split())
    token = len(a_tokens & b_tokens) / len(a_tokens | b_tokens)
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    prefix = len(shorter) / len(longer) if longer.startswith(shorter) else 0.0
    return max(char, token, prefix)


@dataclass(frozen=True)
class Alias:
    """One surface form attached to a canonical entity."""

    canonical_id: str
    label: str
    alias: str = ""
    kind: str = ""

    @property
    def surface(self) -> str:
        return self.alias or self.label


@dataclass(frozen=True)
class Candidate:
    canonical_id: str
    label: str
    surface: str
    score: float

    def as_dict(self) -> dict:
        return {
            "canonical_id": self.canonical_id,
            "label": self.label,
            "surface": self.surface,
            "score": round(self.score, 4),
        }


@dataclass
class MatchResult:
    """A suggestion plus why it is one — never an instruction to merge."""

    query: str
    decision: str  # 'match' | 'ambiguous' | 'none'
    candidates: list[Candidate] = field(default_factory=list)
    threshold: float = DEFAULT_THRESHOLD
    margin: float = DEFAULT_MARGIN
    #: Always true. Present so a caller has to write the word "automatic" deliberately.
    suggestion_only: bool = True

    @property
    def best(self) -> Candidate | None:
        return self.candidates[0] if self.candidates else None

    @property
    def runner_up(self) -> Candidate | None:
        return self.candidates[1] if len(self.candidates) > 1 else None

    def as_dict(self) -> dict:
        return {
            "query": self.query,
            "decision": self.decision,
            "suggestion_only": self.suggestion_only,
            "candidates": [c.as_dict() for c in self.candidates],
            "threshold": self.threshold,
            "margin": self.margin,
        }


class AliasIndex:
    """Exact-then-fuzzy lookup over a codebook's entity vocabulary."""

    def __init__(self, aliases: Iterable[Alias] = ()) -> None:
        self._aliases: dict[str, Alias] = {}
        for alias in aliases:
            self.add(alias)

    def add(self, alias: Alias) -> None:
        key = normalize_name(alias.surface)
        if key and key not in self._aliases:
            self._aliases[key] = alias

    def __len__(self) -> int:
        return len(self._aliases)

    @classmethod
    def from_records(cls, records: Sequence[dict]) -> "AliasIndex":
        """Build from codebook-shaped rows: ``{id, label, aliases: [...]}``."""
        index = cls()
        for row in records:
            canonical_id = str(row.get("id") or row.get("canonical_id") or "").strip()
            label = str(row.get("label") or "").strip()
            if not canonical_id or not label:
                continue
            kind = str(row.get("kind") or "")
            index.add(Alias(canonical_id=canonical_id, label=label, kind=kind))
            for alias in row.get("aliases") or []:
                if str(alias).strip():
                    index.add(
                        Alias(
                            canonical_id=canonical_id,
                            label=label,
                            alias=str(alias).strip(),
                            kind=kind,
                        )
                    )
        return index

    def match(
        self,
        query: str,
        *,
        threshold: float = DEFAULT_THRESHOLD,
        margin: float = DEFAULT_MARGIN,
        limit: int = DEFAULT_LIMIT,
    ) -> MatchResult:
        """Suggest the entity ``query`` most likely names, or abstain."""
        cleaned = str(query or "").strip()
        if not cleaned:
            return MatchResult(query=cleaned, decision="none", threshold=threshold, margin=margin)

        exact = self._aliases.get(normalize_name(cleaned))
        if exact is not None:
            return MatchResult(
                query=cleaned,
                decision="match",
                candidates=[
                    Candidate(
                        canonical_id=exact.canonical_id,
                        label=exact.label,
                        surface=exact.surface,
                        score=1.0,
                    )
                ],
                threshold=threshold,
                margin=margin,
            )

        scored: list[Candidate] = []
        for alias in self._aliases.values():
            score = similarity(cleaned, alias.surface)
            if score <= 0:
                continue
            scored.append(
                Candidate(
                    canonical_id=alias.canonical_id,
                    label=alias.label,
                    surface=alias.surface,
                    score=score,
                )
            )
        # One candidate per canonical entity: the best surface form is what the caller needs.
        best_per_entity: dict[str, Candidate] = {}
        for candidate in scored:
            current = best_per_entity.get(candidate.canonical_id)
            if current is None or candidate.score > current.score:
                best_per_entity[candidate.canonical_id] = candidate
        ranked = sorted(best_per_entity.values(), key=lambda c: (-c.score, c.canonical_id))[:limit]

        if not ranked or ranked[0].score < threshold:
            return MatchResult(
                query=cleaned, decision="none", candidates=ranked, threshold=threshold, margin=margin
            )
        if len(ranked) > 1 and ranked[0].score - ranked[1].score <= margin:
            return MatchResult(
                query=cleaned,
                decision="ambiguous",
                candidates=ranked,
                threshold=threshold,
                margin=margin,
            )
        return MatchResult(
            query=cleaned, decision="match", candidates=ranked, threshold=threshold, margin=margin
        )
