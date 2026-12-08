"""Term normalizer: raw term string -> level-1 terms -> crew classes. Pure functions only."""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Taxonomy:
    """Plain-data view of conf/data/taxonomy.yaml."""

    aliases: Mapping[str, str]
    mapping: Mapping[str, str]  # level-1 term -> crew class
    weather_terms: frozenset[str]
    crew_classes: tuple[str, ...]
    other: str
    min_term_count: int

    @classmethod
    def from_config(cls, taxonomy: Any) -> "Taxonomy":
        mapping = {term: m.crew_class for term, m in taxonomy.mapping.items()}
        weather = frozenset(t for t, m in taxonomy.mapping.items() if m.weather_related)
        return cls(
            aliases=dict(taxonomy.aliases),
            mapping=mapping,
            weather_terms=weather,
            crew_classes=tuple(taxonomy.crew_classes),
            other=taxonomy.other_term,
            min_term_count=taxonomy.min_term_count,
        )


def clean(term: str) -> str:
    return " ".join(term.strip().lower().split())


def normalize_term(term: str, tax: Taxonomy) -> str:
    """Lowercase, collapse whitespace, then apply the alias table."""
    term = clean(term)
    return clean(tax.aliases.get(term, term))


def split_terms(value: str | None, tax: Taxonomy) -> tuple[str, ...]:
    """Split a comma-separated term string into sorted, unique, normalized level-1 terms."""
    if not value:
        return ()
    return tuple(sorted({normalize_term(t, tax) for t in value.split(",") if t.strip()}))


def crew_class(term: str, tax: Taxonomy) -> str:
    """Map a level-1 term to its crew class; unlisted terms go to the other bucket."""
    return tax.mapping.get(term, tax.other)


def crew_classes(terms: Iterable[str], tax: Taxonomy) -> tuple[str, ...]:
    return tuple(sorted({crew_class(t, tax) for t in terms}))


def weather_related(terms: Iterable[str], tax: Taxonomy) -> bool:
    return any(t in tax.weather_terms for t in terms)


def unmapped_terms(term_lists: Iterable[Iterable[str]], tax: Taxonomy) -> Counter[str]:
    """Count normalized terms that have no configured crew mapping."""
    return Counter(t for terms in term_lists for t in terms if t not in tax.mapping)


def fit_vocabulary(train_terms: Iterable[Iterable[str]], tax: Taxonomy) -> tuple[str, ...]:
    """Level-1 vocabulary from train rows: terms with >= min_term_count, plus other."""
    counts = Counter(t for terms in train_terms for t in terms)
    kept = sorted(t for t, n in counts.items() if n >= tax.min_term_count and t != tax.other)
    return (*kept, tax.other)


def fold_terms(terms: Iterable[str], vocabulary: Iterable[str], tax: Taxonomy) -> tuple[str, ...]:
    """Fold terms outside the fitted vocabulary into the other term."""
    vocab = set(vocabulary)
    return tuple(sorted({t if t in vocab else tax.other for t in terms}))
