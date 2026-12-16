"""The API contract between the extension and the backend.

Keep in sync with docs/api-contract.md, extension/lib/types.ts and shared/*.json.
JSON uses camelCase (aiProbability); Python uses snake_case (ai_probability).

The prose meant for the user (trust messages and notices, the photo summary, the legal
report) is in PageData.language: "ro" when it is missing, and any other value is rejected
with 422 (issue #81). Image signals are canonical English codes that the extension
translates (extension/lib/signals.ts).
"""

from datetime import datetime
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, field_validator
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
    # Canonical English codes in every language (the image cache, the photo summary and
    # the tests rely on them); the extension translates them for display.
    signals: list[str] = Field(default_factory=list)


class TrustCheck(ApiModel):
    id: str
    passed: bool
    message: str  # in the request language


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
# policyText; check-unavailable: the check failed and nothing was found; checked:
# clauses is the result. A failed check is never "checked" with no clauses.
TermsStatus = Literal["unknown", "unreadable", "check-unavailable", "checked"]


class TermsAssessment(ApiModel):
    status: TermsStatus = "unknown"
    clauses: list[FlaggedClause] = Field(default_factory=list)
    # Part of the check couldn't be trusted (a flag dropped, only the fixed patterns
    # ran, or the terms try to instruct the AI); the clauses shown are still valid.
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


SAVED_PAGE_DEFAULT = 20
SAVED_PAGE_MAX = 50


class SaveAnalysisRequest(ApiModel):
    analysis_id: str = Field(min_length=1, max_length=128)


class SavedAnalysisScores(ApiModel):
    image_probability: float | None = Field(default=None, ge=0, le=1)
    seller_score: int | None = Field(default=None, ge=0, le=100)
    legal_sources: int | None = Field(default=None, ge=0)


class SavedAnalysisSummary(ApiModel):
    id: UUID
    analysis_id: str
    url: str
    title: str | None = None
    site: str | None = None
    saved_at: datetime
    scores: SavedAnalysisScores


class SavedAnalysisList(ApiModel):
    items: list[SavedAnalysisSummary]
    next_cursor: str | None = None


class SavedAnalysis(ApiModel):
    entry: SavedAnalysisSummary
    analysis: AnalysisResponse


# --- Accounts (docs/accounts.md) ---

PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128


class Credentials(ApiModel):
    """Body of POST /auth/signup and POST /auth/login.

    The password is a SecretStr so it never shows up in a repr, a log line or an error.
    """

    email: EmailStr
    password: SecretStr = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)

    @field_validator("email", mode="before")
    @classmethod
    def _normalize_email(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value


class AuthUser(ApiModel):
    id: UUID
    email: str


class User(AuthUser):
    created_at: datetime


class AuthResponse(ApiModel):
    token: str
    expires_at: datetime
    user: AuthUser


class ExportedSavedAnalysis(ApiModel):
    id: UUID
    analysis_id: str
    url: str
    title: str | None = None
    site: str | None = None
    saved_at: datetime
    result: AnalysisResponse


class AccountExport(ApiModel):
    exported_at: datetime
    user: User
    saved_analyses: list[ExportedSavedAnalysis]
