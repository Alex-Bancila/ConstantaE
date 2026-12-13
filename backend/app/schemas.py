"""The API contract between the extension and the backend.

Keep in sync with docs/api-contract.md, extension/lib/types.ts and shared/*.json.
JSON uses camelCase (aiProbability); Python uses snake_case (ai_probability).
"""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

# Languages the backend writes user-facing text in (the photo summary and the legal
# report). "ro" is the team's default UI language.
Language = Literal["ro", "en"]


class ApiModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class Seller(ApiModel):
    name: str | None = None
    cui: str | None = None


class LegalLinks(ApiModel):
    anpc: bool = False
    sol: bool = False


class PageData(ApiModel):
    """What the content script extracts from a product page."""

    url: str
    site: str | None = None
    seller_type: Literal["shop", "business", "private"] | None = None
    title: str | None = None
    price: float | None = None
    currency: str | None = None
    images: list[str] = Field(default_factory=list)
    seller: Seller = Field(default_factory=Seller)
    legal_links: LegalLinks = Field(default_factory=LegalLinks)
    has_return_policy: bool = False
    # Text of the shop's return policy and terms pages, read by the extension. Keep the limit
    # in sync with MAX_POLICY_TEXT in extension/lib/extract.ts.
    policy_text: str | None = Field(default=None, max_length=20000)
    # Language for user-facing text the backend writes back (photoSummary, legal claims).
    language: Language = "ro"


class ImageResult(ApiModel):
    url: str
    ai_probability: float = Field(ge=0, le=1)
    signals: list[str] = Field(default_factory=list)


class TrustCheck(ApiModel):
    id: str
    passed: bool
    message: str


class TrustReport(ApiModel):
    score: int | None = Field(ge=0, le=100)
    checks: list[TrustCheck]
    notices: list[str] = Field(default_factory=list)


class Citation(ApiModel):
    law: str
    article: str
    text: str
    link: str


# Who the seller is, as far as the law is concerned: a trader (shop or business), a
# private person, or not known. Consumer law only applies to traders.
SellerKind = Literal["trader", "private", "unknown"]
AppliesTo = Literal["trader", "private", "all"]


class CitedClaim(ApiModel):
    """One plain-language statement and the law articles it is based on (never empty)."""

    text: str
    applies_to: AppliesTo
    citations: list[Citation] = Field(min_length=1)


class LegalWarning(CitedClaim):
    """What the law says about one failed trust check."""

    check_id: str


class LegalRights(ApiModel):
    withdrawal: list[CitedClaim] = Field(default_factory=list)
    guarantee: list[CitedClaim] = Field(default_factory=list)
    complaints: list[CitedClaim] = Field(default_factory=list)


class FlaggedClause(ApiModel):
    """A clause of the shop's terms that breaks consumer law."""

    # The clause as it appears in policyText.
    quote: str
    # Why it breaks the law, in the request language.
    explanation: str
    applies_to: AppliesTo
    citations: list[Citation] = Field(min_length=1)


# unknown: not checked (private seller, consumer law doesn't apply); unreadable: no
# policyText; check-unavailable: the check failed; checked: clauses is the result.
TermsStatus = Literal["unknown", "unreadable", "check-unavailable", "checked"]


class TermsAssessment(ApiModel):
    status: TermsStatus = "unknown"
    clauses: list[FlaggedClause] = Field(default_factory=list)
    incomplete: bool = False


class LegalReport(ApiModel):
    # A short text with the citations inline, e.g. "... (OUG 34/2014, art. 9)".
    summary: str
    # Every article cited anywhere in the report.
    citations: list[Citation]
    seller_kind: SellerKind = "unknown"
    rights: LegalRights = Field(default_factory=LegalRights)
    warnings: list[LegalWarning] = Field(default_factory=list)
    # The shop's return policy and terms checked against the law.
    terms: TermsAssessment = Field(default_factory=TermsAssessment)
    # True when part of the report could not be generated (e.g. the LLM failed).
    incomplete: bool = False


class AnalysisStatus(StrEnum):
    PENDING = "pending"
    DONE = "done"
    FAILED = "failed"


class AnalysisResponse(ApiModel):
    analysis_id: str
    status: AnalysisStatus
    images: list[ImageResult] = Field(default_factory=list)
    trust: TrustReport | None = None
    legal: LegalReport | None = None
    # One to three sentences explaining the photo verdict for the whole listing,
    # built only from the image signals. None when there are no images to summarise.
    photo_summary: str | None = None
