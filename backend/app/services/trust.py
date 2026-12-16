"""Rule-based checks of whether the seller and the offer look legitimate (owner: David).

Each check takes the page data and returns a TrustCheck, or None to skip the check. To add a
check, write a function and add it to CHECKS. Messages are written in page.language; their
texts are in app/i18n.py.
"""

import re
from collections.abc import Callable

from app.config import get_settings
from app.i18n import text
from app.schemas import PageData, TrustCheck, TrustReport
from app.services import anaf, price

# Weights for the Romanian CUI/CIF check digit, applied to the digits before it.
_CUI_KEY = "753217532"
# Optional "RO" (VAT) prefix, then 2-10 digits; the last digit is the check digit.
_CUI_PATTERN = re.compile(r"(?:RO)?([0-9]{2,10})")


def normalize_cui(raw: str) -> str | None:
    """Return the CUI digits without the "RO" prefix, or None if the format is wrong."""
    cleaned = re.sub(r"\s+", "", raw).upper()
    match = _CUI_PATTERN.fullmatch(cleaned)
    return match.group(1) if match else None


def _cui_check_digit(base: str) -> int:
    padded = base.zfill(len(_CUI_KEY))
    total = sum(int(digit) * int(weight) for digit, weight in zip(padded, _CUI_KEY, strict=True))
    control = total * 10 % 11
    return 0 if control == 10 else control


def is_valid_cui(raw: str) -> bool:
    """True if the CUI is well formed and its check digit matches."""
    digits = normalize_cui(raw)
    return digits is not None and _cui_check_digit(digits[:-1]) == int(digits[-1])


def check_https(page: PageData) -> TrustCheck:
    passed = page.url.startswith("https://")
    message = text("trust.https.passed" if passed else "trust.https.failed", page.language)
    return TrustCheck(id="https", passed=passed, message=message)


def check_cui_valid(page: PageData) -> TrustCheck:
    cui = (page.seller.cui or "").strip()
    if not cui:
        passed, key = False, "trust.cui.missing"
    elif normalize_cui(cui) is None:
        passed, key = False, "trust.cui.bad_format"
    elif not is_valid_cui(cui):
        passed, key = False, "trust.cui.bad_check_digit"
    else:
        passed, key = True, "trust.cui.valid"
    message = text(key, page.language, cui=cui)
    return TrustCheck(id="cui_valid", passed=passed, message=message)


def check_cui_anaf(page: PageData) -> TrustCheck | None:
    """Confirm with ANAF that the company exists and is active. Skipped if ANAF can't answer."""
    if not get_settings().anaf_check:
        return None
    digits = normalize_cui(page.seller.cui or "")
    if digits is None or not is_valid_cui(digits):
        return None  # cui_valid already reports this
    try:
        company = anaf.lookup_company(digits)
    except anaf.CompanyNotFound:
        return TrustCheck(
            id="cui_anaf",
            passed=False,
            message=text("trust.anaf.not_found", page.language, cui=digits),
        )
    except anaf.AnafUnavailable:
        return None
    if not company.active:
        return TrustCheck(
            id="cui_anaf",
            passed=False,
            message=text("trust.anaf.inactive", page.language, name=company.name, cui=digits),
        )
    return TrustCheck(
        id="cui_anaf",
        passed=True,
        message=text("trust.anaf.active", page.language, name=company.name, cui=digits),
    )


def check_suspicious_price(page: PageData) -> TrustCheck | None:
    """Flag a price far below the typical one. Skipped if the product or price is unknown."""
    if page.price is None or page.price <= 0 or page.currency != price.CURRENCY:
        return None
    reference = price.find_reference(page.title)
    if reference is None:
        return None
    typical = _amount(reference.price)
    if price.is_suspicious(page.price, reference):
        percent = round(100 * price.discount(page.price, reference))
        return TrustCheck(
            id="suspicious_price",
            passed=False,
            message=text(
                "trust.price.suspicious",
                page.language,
                price=_amount(page.price),
                percent=percent,
                typical=typical,
                product=reference.name,
            ),
        )
    return TrustCheck(
        id="suspicious_price",
        passed=True,
        message=text("trust.price.normal", page.language, product=reference.name, typical=typical),
    )


def _amount(value: float) -> str:
    """A whole amount with a space between thousands, the same in both languages: 6 500 RON."""
    return f"{value:,.0f} {price.CURRENCY}".replace(",", " ")


def check_anpc_link(page: PageData) -> TrustCheck:
    passed = page.legal_links.anpc
    message = text("trust.anpc.present" if passed else "trust.anpc.missing", page.language)
    return TrustCheck(id="anpc_link", passed=passed, message=message)


def check_sol_link(page: PageData) -> TrustCheck:
    passed = page.legal_links.sol
    message = text("trust.sol.present" if passed else "trust.sol.missing", page.language)
    return TrustCheck(id="sol_link", passed=passed, message=message)


def check_return_policy(page: PageData) -> TrustCheck:
    passed = page.has_return_policy
    key = "trust.return_policy.found" if passed else "trust.return_policy.missing"
    message = text(key, page.language)
    return TrustCheck(id="return_policy", passed=passed, message=message)


CHECKS: list[Callable[[PageData], TrustCheck | None]] = [
    check_https,
    check_cui_valid,
    check_cui_anaf,
    check_suspicious_price,
    check_anpc_link,
    check_sol_link,
    check_return_policy,
]

_PRIVATE_INAPPLICABLE_CHECKS = {
    check_cui_valid,
    check_cui_anaf,
    check_anpc_link,
    check_sol_link,
    check_return_policy,
}


def run_trust_checks(page: PageData) -> TrustReport:
    applicable_checks = (
        check
        for check in CHECKS
        if page.seller_type != "private" or check not in _PRIVATE_INAPPLICABLE_CHECKS
    )
    results = (check(page) for check in applicable_checks)
    checks = [result for result in results if result is not None]
    score = (
        None
        if page.seller_type == "private"
        else round(100 * sum(check.passed for check in checks) / len(checks))
    )
    notices = []
    if page.seller_type == "private":
        notices.append(text("trust.notice.private_seller", page.language))
    return TrustReport(score=score, checks=checks, notices=notices)
