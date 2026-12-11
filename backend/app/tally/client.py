"""HTTP client for Tally Prime's XML server (port 9000 by default).

Ported from ``langhar-old/backend/src/tally/client.py`` but built on the
standard library (:mod:`urllib.request`) instead of ``requests`` so the
backend gains no new dependency. Behaviour preserved:

- fast TCP availability probe before any XML round-trip,
- loaded-company discovery via the native Company collection export,
- an unambiguous-company rule: with several companies loaded and no
  expected company configured, the active company is never guessed,
- ``STATUS 0`` envelope errors surface the Tally LINEERROR text.
"""

import html
import logging
import re
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence
from urllib.parse import urlparse

from app.tally import parser as tally_parser
from app.tally.company import company_matches, normalize_company_name
from app.tally.queries import (
    build_collection_query,
    build_company_info_query,
    build_trial_balance_query,
    build_vouchers_query,
)


class TallyError(Exception):
    """Base class for Tally client failures."""


class TallyConnectionError(TallyError):
    pass


class TallyTimeoutError(TallyError):
    pass


class TallyResponseError(TallyError):
    """Tally answered but rejected the request (STATUS 0 / LINEERROR)."""


# A transport posts XML bytes to a URL and returns the response bytes.
Transport = Callable[[str, bytes, float], bytes]


_HEADER_RE = re.compile(r"<HEADER>(.*?)</HEADER>", re.IGNORECASE | re.DOTALL)
logger = logging.getLogger("langhar.tally.client")
_STATUS_ZERO_RE = re.compile(r"<STATUS>\s*0\s*</STATUS>", re.IGNORECASE)
_DETAIL_ERROR_RE = re.compile(r"<(?:LINEERROR|DESC)>(.*?)</(?:LINEERROR|DESC)>", re.IGNORECASE | re.DOTALL)
_COMPANY_TAG_RE = re.compile(r"<(?:COMPANYNAME|NAME)[^>]*>(.*?)</(?:COMPANYNAME|NAME)>", re.IGNORECASE)
_COMPANY_ATTR_RE = re.compile(r'<COMPANY\s+NAME=["\']([^"\']+)["\']', re.IGNORECASE)


def _urllib_transport(url: str, data: bytes, timeout: float) -> bytes:
    request = urllib.request.Request(
        url,
        data=data,
        headers={"Content-Type": "text/xml; charset=utf-8", "Accept": "text/xml"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def decode_tally_response(raw: bytes) -> str:
    """Tally may answer in UTF-8, UTF-16 or ASCII; decode accordingly."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    if b"\x00" in raw[:200]:
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            pass
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


@dataclass
class TallyTestOutcome:
    ok: bool
    message: str
    companies: list[str] = field(default_factory=list)
    active_company: Optional[str] = None
    latency_ms: Optional[int] = None


class TallyClient:
    """Client for the Tally Prime XML HTTP interface."""

    def __init__(
        self,
        host: str = "localhost",
        port: int = 9000,
        timeout: int = 30,
        company: Optional[str] = None,
        transport: Optional[Transport] = None,
    ):
        self.host = (host or "localhost").strip()
        self.port = port or 9000
        self.timeout = timeout or 30
        self.company = (company or "").strip() or None
        self._transport = transport or _urllib_transport

    @property
    def url(self) -> str:
        base = self.host.rstrip("/")
        if "://" not in base:
            base = f"http://{base}"
        parsed = urlparse(base)
        if parsed.port:  # host already carried an explicit port
            return base
        return f"{base}:{self.port}"

    # -- low level ---------------------------------------------------------

    def is_available(self, timeout: float = 0.6) -> bool:
        parsed = urlparse(self.url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or self.port or 9000
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            return False

    def send_xml_request(self, xml_payload: str) -> str:
        try:
            raw = self._transport(self.url, xml_payload.encode("utf-8"), float(self.timeout))
        except urllib.error.HTTPError as err:
            raise TallyResponseError(
                f"Tally Prime at {self.url} returned HTTP {err.code}."
            ) from err
        except (TimeoutError, socket.timeout) as err:
            raise TallyTimeoutError(
                f"Tally Prime at {self.url} timed out after {self.timeout} seconds."
            ) from err
        except urllib.error.URLError as err:
            reason = str(getattr(err, "reason", err))
            if "timed out" in reason.lower() or "timeout" in reason.lower():
                raise TallyTimeoutError(
                    f"Tally Prime at {self.url} timed out after {self.timeout} seconds."
                ) from err
            raise TallyConnectionError(
                f"Could not connect to Tally Prime at {self.url}. "
                "Ensure Tally Prime is running and Server mode is enabled "
                f"(F1: Help -> Settings -> Connectivity -> Client/Server configuration "
                f"-> Both/Server -> Port: {self.port})."
            ) from err
        except OSError as err:
            raise TallyConnectionError(
                f"Could not connect to Tally Prime at {self.url}. "
                "Ensure Tally Prime is running and Server mode is enabled "
                f"(F1: Help -> Settings -> Connectivity -> Client/Server configuration "
                f"-> Both/Server -> Port: {self.port})."
            ) from err

        text = decode_tally_response(raw)
        header = _HEADER_RE.search(text[:8192]) or _HEADER_RE.search(text)
        if header and _STATUS_ZERO_RE.search(header.group(1)):
            detail = _DETAIL_ERROR_RE.search(text)
            message = (
                html.unescape(detail.group(1).strip())
                if detail
                else "Tally rejected the request."
            )
            raise TallyResponseError(message)
        return text

    # -- companies ----------------------------------------------------------

    def _fetch_loaded_companies(self) -> list[str]:
        resp = self.send_xml_request(build_company_info_query())
        companies: list[str] = []
        for company in tally_parser.parse_companies_xml(resp):
            name = company["name"]
            if name and name not in companies:
                companies.append(name)
        if not companies:  # regex fallback (shape differs across versions)
            matches = _COMPANY_TAG_RE.findall(resp)
            attr_matches = _COMPANY_ATTR_RE.findall(resp)
            for m in matches + attr_matches:
                name = html.unescape(m.strip())
                if name and not name.startswith("$$") and name != "0" and name not in companies:
                    companies.append(name)
        return companies

    def get_loaded_companies(self) -> list[str]:
        if not self.is_available(timeout=0.6):
            return []
        try:
            return self._fetch_loaded_companies()
        except TallyError:
            return []

    def get_active_company(self) -> Optional[str]:
        """The company only when exactly one is loaded unambiguously."""
        companies = self.get_loaded_companies()
        unique = {name.casefold(): name for name in companies if name.strip()}
        if len(unique) != 1:
            return None
        return next(iter(unique.values()))

    def check_connection(self) -> TallyTestOutcome:
        start = time.monotonic()
        if not self.is_available(timeout=0.6):
            return TallyTestOutcome(
                ok=False,
                message=(
                    f"Could not connect to Tally Prime at {self.url}. "
                    "Ensure Tally Prime is running and Server mode is enabled "
                    f"(F1: Help -> Settings -> Connectivity -> Client/Server configuration "
                    f"-> Both/Server -> Port: {self.port})."
                ),
            )
        try:
            companies = self._fetch_loaded_companies()
        except TallyError as err:
            return TallyTestOutcome(ok=False, message=str(err))
        latency_ms = int((time.monotonic() - start) * 1000)

        # Expected company configured: it must be among the loaded ones.
        if self.company:
            matched = next(
                (c for c in companies if company_matches(c, self.company)), None
            )
            if matched is None:
                loaded = ", ".join(companies) if companies else "none reported"
                return TallyTestOutcome(
                    ok=False,
                    message=(
                        f"Company mismatch: Tally reports [{loaded}], but the "
                        f"expected company is '{self.company}'. Open the expected "
                        "company in Tally Prime."
                    ),
                    companies=companies,
                    latency_ms=latency_ms,
                )
            return TallyTestOutcome(
                ok=True,
                message=f"Connected to Tally Prime at {self.url} (company '{matched}').",
                companies=companies,
                active_company=matched,
                latency_ms=latency_ms,
            )

        unique = {name.casefold(): name for name in companies if name.strip()}
        if len(unique) == 1:
            active = next(iter(unique.values()))
            return TallyTestOutcome(
                ok=True,
                message=f"Connected to Tally Prime at {self.url} (company '{active}').",
                companies=companies,
                active_company=active,
                latency_ms=latency_ms,
            )
        if len(unique) > 1:
            return TallyTestOutcome(
                ok=False,
                message=(
                    "Tally is reachable, but multiple companies are loaded "
                    f"({', '.join(companies)}). Set the expected company in the "
                    "Tally setup, or keep only the target company open in Tally."
                ),
                companies=companies,
                latency_ms=latency_ms,
            )
        return TallyTestOutcome(
            ok=False,
            message=(
                "Tally is reachable, but no loaded company could be read. "
                "Open a company in Tally Prime and try again."
            ),
            companies=companies,
            latency_ms=latency_ms,
        )

    # -- exports ------------------------------------------------------------

    def fetch_companies(self) -> list[dict]:
        resp = self.send_xml_request(build_company_info_query())
        return tally_parser.parse_companies_xml(resp)

    def fetch_ledger_groups(self) -> list[dict]:
        resp = self.send_xml_request(build_collection_query("Group"))
        return tally_parser.parse_ledger_groups_xml(resp)

    def fetch_ledgers(self) -> list[dict]:
        resp = self.send_xml_request(build_collection_query("Ledger"))
        return tally_parser.parse_ledgers_xml(resp)

    def fetch_stock_groups(self) -> list[dict]:
        resp = self.send_xml_request(build_collection_query("StockGroup"))
        return tally_parser.parse_stock_groups_xml(resp)

    def fetch_stock_items(self) -> list[dict]:
        resp = self.send_xml_request(build_collection_query("StockItem"))
        return tally_parser.parse_stock_items_xml(resp)

    def fetch_units(self) -> list[dict]:
        resp = self.send_xml_request(build_collection_query("Unit"))
        return tally_parser.parse_units_xml(resp)

    def fetch_godowns(self) -> list[dict]:
        resp = self.send_xml_request(build_collection_query("Godown"))
        return tally_parser.parse_godowns_xml(resp)

    def fetch_voucher_types(self) -> list[dict]:
        resp = self.send_xml_request(build_collection_query("VoucherType"))
        return tally_parser.parse_voucher_types_xml(resp)

    def fetch_cost_categories(self) -> list[dict]:
        resp = self.send_xml_request(build_collection_query("CostCategory"))
        return tally_parser.parse_cost_categories_xml(resp)

    def fetch_cost_centres(self) -> list[dict]:
        resp = self.send_xml_request(build_collection_query("CostCentre"))
        return tally_parser.parse_cost_centres_xml(resp)

    def fetch_stock_categories(self) -> list[dict]:
        resp = self.send_xml_request(build_collection_query("StockCategory"))
        return tally_parser.parse_stock_categories_xml(resp)

    def fetch_currencies(self) -> list[dict]:
        resp = self.send_xml_request(build_collection_query("Currency"))
        return tally_parser.parse_currencies_xml(resp)

    def fetch_vouchers(
        self,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        voucher_types: Optional[Sequence[str]] = None,
    ) -> list[dict]:
        """Vouchers for a ``YYYYMMDD`` window (all types by default)."""
        resp = self.send_xml_request(
            build_vouchers_query(
                from_date=from_date, to_date=to_date, voucher_types=voucher_types
            )
        )
        parsed = tally_parser.parse_tally_vouchers_xml(resp)
        logger.warning(
            "fetch_vouchers(%s..%s): %d chars -> %d vouchers",
            from_date,
            to_date,
            len(resp),
            len(parsed),
        )
        return parsed

    def fetch_trial_balance(
        self, from_date: Optional[str] = None, to_date: Optional[str] = None
    ) -> list[dict]:
        resp = self.send_xml_request(
            build_trial_balance_query(from_date=from_date, to_date=to_date)
        )
        return tally_parser.parse_trial_balance_xml(resp)
