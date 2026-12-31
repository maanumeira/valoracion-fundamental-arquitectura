"""Grounded qualitative synthesis contracts and deterministic validation filter (ADR-003)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

MAX_LONG_TEXT = 600
MAX_SHORT_TEXT = 200
SECTION_LIMITS: dict[str, int] = {
    "business": 4,
    "sector": 4,
    "moat": 4,
    "risks": 6,
}

_WHITESPACE_RE = re.compile(r"\s+")
_ISO_YEAR_RE = re.compile(r"^\d{4}$")
_ISO_MONTH_RE = re.compile(r"^\d{4}-\d{2}$")
_ISO_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class InsufficientGroundedDataError(ValueError):
    """Raised when deterministic filtering leaves missing core sections (business or risks)."""


@dataclass(frozen=True, slots=True)
class SourceClaim:
    """Single qualitative claim anchored to a verified source URL."""

    summary: str
    published_date: str
    source_name: str
    source_url: str
    is_opinion: bool = False


@dataclass(frozen=True, slots=True)
class RiskClaim:
    """Structured long-term risk anchored to a verified source URL."""

    risk_name: str
    impact: str
    horizon: str
    published_date: str
    source_name: str
    source_url: str


@dataclass(frozen=True, slots=True)
class QualitativeBrief:
    """Validated qualitative synthesis ready for append-only persistence."""

    isin: str
    generated_at: date
    reference_fiscal_year: int | None
    business: tuple[SourceClaim, ...]
    sector: tuple[SourceClaim, ...]
    moat: tuple[SourceClaim, ...]
    risks: tuple[RiskClaim, ...]
    discarded_count: int


def _clean_text(value: Any, max_length: int) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = _WHITESPACE_RE.sub(" ", value).strip()
    if not normalized or len(normalized) > max_length:
        return None
    return normalized


def _is_valid_iso_date_not_future(raw: Any, today: date) -> bool:
    if not isinstance(raw, str):
        return False
    value = raw.strip()
    try:
        if _ISO_DAY_RE.match(value):
            parsed = date.fromisoformat(value)
        elif _ISO_MONTH_RE.match(value):
            year, month = (int(part) for part in value.split("-"))
            parsed = date(year, month, 1)
        elif _ISO_YEAR_RE.match(value):
            parsed = date(int(value), 1, 1)
        else:
            return False
    except ValueError:
        return False
    return parsed <= today


def _is_allowed_url(raw: Any, allowed_urls: frozenset[str]) -> bool:
    if not isinstance(raw, str):
        return False
    url = raw.strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        return False
    return url in allowed_urls


def _filter_source_claims(
    items: Iterable[Mapping[str, Any]],
    *,
    allowed_urls: frozenset[str],
    today: date,
    limit: int,
    require_opinion_flag: bool,
) -> tuple[tuple[SourceClaim, ...], int]:
    accepted: list[SourceClaim] = []
    seen_summaries: set[str] = set()
    discarded = 0

    for item in items:
        if not isinstance(item, Mapping):
            discarded += 1
            continue

        summary = _clean_text(item.get("summary"), MAX_LONG_TEXT)
        source_name = _clean_text(item.get("source_name"), MAX_SHORT_TEXT)
        published_date = item.get("published_date")
        source_url = item.get("source_url")

        if require_opinion_flag:
            opinion_raw = item.get("is_opinion")
            if not isinstance(opinion_raw, bool):
                discarded += 1
                continue
            is_opinion = opinion_raw
        else:
            is_opinion = False

        if (
            summary is None
            or source_name is None
            or not _is_valid_iso_date_not_future(published_date, today)
            or not _is_allowed_url(source_url, allowed_urls)
        ):
            discarded += 1
            continue

        if summary in seen_summaries or len(accepted) >= limit:
            continue

        seen_summaries.add(summary)
        accepted.append(
            SourceClaim(
                summary=summary,
                published_date=published_date.strip(),
                source_name=source_name,
                source_url=source_url.strip(),
                is_opinion=is_opinion,
            )
        )

    return tuple(accepted), discarded


def _filter_risk_claims(
    items: Iterable[Mapping[str, Any]],
    *,
    allowed_urls: frozenset[str],
    today: date,
    limit: int,
) -> tuple[tuple[RiskClaim, ...], int]:
    accepted: list[RiskClaim] = []
    seen_names: set[str] = set()
    discarded = 0

    for item in items:
        if not isinstance(item, Mapping):
            discarded += 1
            continue

        risk_name = _clean_text(item.get("risk_name"), MAX_SHORT_TEXT)
        impact = _clean_text(item.get("impact"), MAX_LONG_TEXT)
        horizon = _clean_text(item.get("horizon"), MAX_SHORT_TEXT)
        source_name = _clean_text(item.get("source_name"), MAX_SHORT_TEXT)
        published_date = item.get("published_date")
        source_url = item.get("source_url")

        if (
            risk_name is None
            or impact is None
            or horizon is None
            or source_name is None
            or not _is_valid_iso_date_not_future(published_date, today)
            or not _is_allowed_url(source_url, allowed_urls)
        ):
            discarded += 1
            continue

        if risk_name in seen_names or len(accepted) >= limit:
            continue

        seen_names.add(risk_name)
        accepted.append(
            RiskClaim(
                risk_name=risk_name,
                impact=impact,
                horizon=horizon,
                published_date=published_date.strip(),
                source_name=source_name,
                source_url=source_url.strip(),
            )
        )

    return tuple(accepted), discarded


def validate_and_filter_brief(
    raw_payload: Mapping[str, Any],
    *,
    allowed_urls: Iterable[str],
    isin: str,
    reference_fiscal_year: int | None,
    today: date,
) -> QualitativeBrief:
    """Apply deterministic grounding, date, length, and deduplication checks to LLM output."""
    url_allowlist = frozenset(url.strip() for url in allowed_urls if isinstance(url, str))

    business, d_business = _filter_source_claims(
        raw_payload.get("business", ()),
        allowed_urls=url_allowlist,
        today=today,
        limit=SECTION_LIMITS["business"],
        require_opinion_flag=False,
    )
    sector, d_sector = _filter_source_claims(
        raw_payload.get("sector", ()),
        allowed_urls=url_allowlist,
        today=today,
        limit=SECTION_LIMITS["sector"],
        require_opinion_flag=False,
    )
    moat, d_moat = _filter_source_claims(
        raw_payload.get("moat", ()),
        allowed_urls=url_allowlist,
        today=today,
        limit=SECTION_LIMITS["moat"],
        require_opinion_flag=True,
    )
    risks, d_risks = _filter_risk_claims(
        raw_payload.get("risks", ()),
        allowed_urls=url_allowlist,
        today=today,
        limit=SECTION_LIMITS["risks"],
    )

    if not business or not risks:
        raise InsufficientGroundedDataError(
            "Grounded synthesis requires at least one valid business claim and one valid risk."
        )

    return QualitativeBrief(
        isin=isin,
        generated_at=today,
        reference_fiscal_year=reference_fiscal_year,
        business=business,
        sector=sector,
        moat=moat,
        risks=risks,
        discarded_count=d_business + d_sector + d_moat + d_risks,
    )
