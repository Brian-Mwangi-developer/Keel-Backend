"""
The trust model's constants

    "Your hygiene score, gated by whether your own checks pass, and then
     capped by your least trustworthy input -- because nothing can be more
     trustworthy than what it is made of. The cap loosens by 14 points per
     hop, so damage fades with distance instead of painting the whole
     pipeline red."

    trust = min( own_health * validity_gate, min(upstream trust) + hop_recovery )
"""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Weights:
    freshness: float = 25
    stability: float = 25
    ownership: float = 25
    docs: float = 25


@dataclass(frozen=True)
class Bands:
    good: int = 80
    warn: int = 50


@dataclass(frozen=True)
class TrustModel:
    weights: Weights = field(default_factory=Weights)
    validity_floor: float = 0.2  # an asset failing every check keeps 20% of its hygiene
    hop_recovery: int = 14  # how much the upstream cap loosens per hop downstream
    bands: Bands = field(default_factory=Bands)


MODEL = TrustModel()


def band_of(score: float) -> str:
    """Internal classification -- 'good' | 'warn' | 'bad'. See verdict_for()
    in engine.py for the user-facing string IDEA.md requires alongside it."""
    if score >= MODEL.bands.good:
        return "good"
    if score >= MODEL.bands.warn:
        return "warn"
    return "bad"


BAND_LABELS = {"good": "Healthy", "warn": "At risk", "bad": "Failing"}


def band_label(score: float) -> str:
    return BAND_LABELS[band_of(score)]
