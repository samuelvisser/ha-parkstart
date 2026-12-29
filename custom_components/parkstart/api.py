"""Async client for ParkStart parking permit portals (parkstart-<city>.parkpermit.eu).

ParkStart has no public API. This client talks to the JSON endpoints that the
portal's own web pages call, so it follows the portal's rules:

* Logging in sets a cookie session. A failed login turns on a reCAPTCHA, so the
  client never retries a login by itself.
* Loading the login page while logged in logs the user out, so the client never
  loads it to check whether it is logged in.
* An account can be logged in at one place at a time: each login signs out
  every other browser or app. An expired session (a redirect or an HTML page
  instead of JSON) usually means someone else logged in. Calls that change
  something (start, stop, plates) log in again right away and repeat once.
  Reads wait for the sign-in pause first, so that polling does not keep
  pushing a person off the portal while they use it.
* Starting a session costs money. It is repeated only after a redirect, which
  means the portal did not process it.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from html import unescape
from typing import Any
from urllib.parse import urljoin

import aiohttp

from .const import PORTAL_TIMEZONE

_LOGGER = logging.getLogger(__name__)

REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=30)

_TOKEN_RE = re.compile(
    r'<input[^>]*name="__RequestVerificationToken"[^>]*value="([^"]*)"', re.IGNORECASE
)
_FORM_RE = re.compile(r"<form\b[^>]*>.*?</form>", re.IGNORECASE | re.DOTALL)
_ACTION_RE = re.compile(r'\baction="([^"]*)"', re.IGNORECASE)
# The portal's login page always carries the reCAPTCHA script and widget; only
# the hidden ShowCaptcha field says whether it is switched on.
_INPUT_RE = re.compile(r"<input\b[^>]*>", re.IGNORECASE)
_SHOW_CAPTCHA_RE = re.compile(r'name\s*=\s*["\']ShowCaptcha["\']', re.IGNORECASE)
_VALUE_TRUE_RE = re.compile(r'value\s*=\s*["\']true["\']', re.IGNORECASE)


def captcha_required(page: str) -> bool:
    """Whether a login page says the portal wants a captcha."""
    return any(
        _SHOW_CAPTCHA_RE.search(tag) and _VALUE_TRUE_RE.search(tag)
        for tag in _INPUT_RE.findall(page)
    )


_PLAN_SESSION_RE = re.compile(r"planSession\.init\(\s*'(.*?)'\s*\)\s*;", re.DOTALL)
_PLATE_CLEAN_RE = re.compile(r"[^A-Z0-9]")
# The sessions page embeds its filter, with the account's customer id, in a
# JavaScript string: sessionsOverview.init('{\"parkingSessionsFilter\":{...}}').
# The history is read a page at a time.
HISTORY_PAGE_SIZE = 100
HISTORY_MAX_PAGES = 20
_SESSIONS_FILTER_RE = re.compile(r'parkingSessionsFilter\\?"\s*:\s*(\{[^{}]*\})')

AUTH_COOKIE = ".AspNet._SSPAuthCookie"


class ParkStartError(Exception):
    """Base error of the ParkStart client."""


class ParkStartConnectionError(ParkStartError):
    """The portal could not be reached or gave an unexpected answer."""


class ParkStartAuthError(ParkStartError):
    """The portal refused the email address and password."""


class ParkStartCaptchaError(ParkStartAuthError):
    """The portal asks for a captcha, so it can't be logged in to from here."""


class ParkStartRequestError(ParkStartError):
    """The portal refused a request, with its own message."""


class ParkStartBlockedError(ParkStartConnectionError):
    """The portal's web firewall blocks this client's requests."""


class ParkStartSignedOutError(ParkStartError):
    """Someone else logged in to the account; reads wait before logging in again."""

    def __init__(self, retry_at: datetime) -> None:
        """Remember when reads may log in again."""
        super().__init__(
            "Signed out because the account was used elsewhere; "
            f"logging in again after {retry_at:%H:%M} UTC"
        )
        self.retry_at = retry_at


# When each account was last signed out by a login elsewhere. Kept for the whole
# process, so that a reload or a setup retry doesn't log in again at once.
_SIGNED_OUT_AT: dict[tuple[str, str], datetime] = {}

DEFAULT_SIGN_IN_PAUSE = timedelta(minutes=15)


def normalize_plate(plate: str) -> str:
    """Return a licence plate in the portal's form: upper case, letters and digits only."""
    return _PLATE_CLEAN_RE.sub("", plate.upper())


def _to_portal_time(value: datetime) -> str:
    """Format a time as the portal expects it: UTC, whole minutes, ending in Z."""
    return value.astimezone(UTC).replace(second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _from_portal_time(value: str) -> datetime:
    """Parse a portal time. Despite their "Utc" names they are Dutch local times."""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=PORTAL_TIMEZONE)
    return parsed


def _blocked(text: str) -> bool:
    """Whether an answer is the portal's web firewall refusing the request."""
    return "Web Page Blocked" in text[:500] and "attack_ID" in text[:1000]


def _messages(result: dict[str, Any]) -> str:
    """Join the user-facing messages of a refused request."""
    texts: list[str] = []
    for note in result.get("notifications") or []:
        if isinstance(note, dict):
            text = note.get("message") or note.get("text") or note.get("description")
            if text:
                texts.append(str(text))
        elif note:
            texts.append(str(note))
    return "; ".join(texts) or "the portal refused the request"


@dataclass(frozen=True, slots=True)
class Permit:
    """A parking permit of the account, such as a visitor permit."""

    permit_id: int
    customer_id: int
    product: str
    zone_code: str
    zone_name: str
    status: str
    unlimited_balance: bool
    time_balance: int | None
    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    @classmethod
    def from_portal(cls, data: dict[str, Any]) -> Permit:
        return cls(
            permit_id=int(data["id"]),
            customer_id=int(data.get("customerId") or 0),
            product=data.get("permitProduct") or "",
            zone_code=data.get("paidParkingAreaId") or "",
            zone_name=data.get("paidParkingAreaIdDescription")
            or data.get("paidParkingAreaId")
            or "",
            status=data.get("status") or "",
            unlimited_balance=bool(data.get("unlimitedTimeBalance")),
            time_balance=data.get("timeBalance"),
            raw=dict(data),
        )

    @property
    def title(self) -> str:
        """A readable name, such as "Bezoeker bewoner (Sector 1)"."""
        parts = [p for p in (self.product, self.zone_name) if p]
        if len(parts) == 2:
            return f"{parts[0]} ({parts[1]})"
        return parts[0] if parts else f"Permit {self.permit_id}"


@dataclass(frozen=True, slots=True)
class Plate:
    """A licence plate saved on a permit, with the label the user gave it."""

    plate: str
    permit_id: int
    label: str = ""
    plate_id: int | None = None
    vehicle: str = ""
    color: str = ""

    @property
    def name(self) -> str:
        """The label, or the plate when it has none."""
        return self.label or self.plate


@dataclass(frozen=True, slots=True)
class ParkingSession:
    """An active or planned parking session."""

    session_id: int
    permit_id: int
    plate: str
    label: str
    start: datetime
    end: datetime
    cost: float | None
    is_active: bool
    zone: str
    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)

    @classmethod
    def from_portal(cls, data: dict[str, Any]) -> ParkingSession:
        return cls(
            session_id=int(data["id"]),
            permit_id=int(data.get("permitId") or 0),
            plate=normalize_plate(data.get("lp") or ""),
            label=data.get("lpDescription") or "",
            start=_from_portal_time(data["timeStartUtc"]),
            end=_from_portal_time(data["timeEndUtc"]),
            cost=data.get("costMoney"),
            is_active=bool(data.get("isActive", True)),
            zone=data.get("permitAreaDescription") or data.get("zoneCode") or "",
            raw=data,
        )

    def is_running(self, now: datetime) -> bool:
        """Whether the car may park under this session at the given time."""
        return self.start <= now < self.end


@dataclass(frozen=True, slots=True)
class HistoryItem:
    """A past parking session from the portal's history, with its final cost."""

    session_id: int
    permit_id: int
    plate: str
    label: str
    start: datetime
    end: datetime
    cost: float | None
    zone: str

    @classmethod
    def from_portal(cls, data: dict[str, Any]) -> HistoryItem | None:
        """A history row, or None for what isn't a parking session (a top-up)."""
        key = str(data.get("storeKey") or "")
        if data.get("typeOfData") != "session" or not key[1:].isdigit():
            return None
        if not data.get("startDate") or not data.get("endDate"):
            return None
        cost = data.get("actualCost")
        return cls(
            session_id=int(key[1:]),
            permit_id=int(data.get("permitId") or 0),
            plate=normalize_plate(data.get("licensePlate") or ""),
            label=data.get("lpComment") or "",
            start=_from_portal_time(data["startDate"]),
            end=_from_portal_time(data["endDate"]),
            cost=round(float(cost), 2) if cost is not None else 0.0,
            zone=data.get("parkingZone") or data.get("paidParkingAreaId") or "",
        )


@dataclass(frozen=True, slots=True)
class Balance:
    """The money balance of a permit, as the portal's balance page shows it."""

    permit_id: int
    amount: float | None
    resets_at: str | None
    raw: dict[str, Any] = field(default_factory=dict, compare=False, repr=False)


class ParkStartClient:
    """Client for one account on one ParkStart portal."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        base_url: str,
        email: str,
        password: str,
        *,
        sign_in_pause: timedelta = DEFAULT_SIGN_IN_PAUSE,
    ) -> None:
        """Set up the client. The aiohttp session must have its own cookie jar.

        sign_in_pause: how long reads wait before logging in again after a login
        elsewhere signed this client out.
        """
        self._session = session
        self.sign_in_pause = sign_in_pause
        self._sessions_filter: dict[str, Any] | None = None
        self._base_url = base_url.rstrip("/")
        self._email = email
        self._password = password
        self._logged_in = False

    @property
    def base_url(self) -> str:
        """The portal's address."""
        return self._base_url

    def _url(self, path: str) -> str:
        return urljoin(f"{self._base_url}/", path.lstrip("/"))

    @property
    def _account(self) -> tuple[str, str]:
        return (self._base_url, self._email.casefold())

    @property
    def sign_in_allowed_at(self) -> datetime | None:
        """When reads may log in again, or None when they may now."""
        signed_out = _SIGNED_OUT_AT.get(self._account)
        if signed_out is None:
            return None
        retry_at = signed_out + self.sign_in_pause
        return retry_at if retry_at > datetime.now(UTC) else None

    def _mark_signed_out(self) -> None:
        if self._logged_in:
            _SIGNED_OUT_AT[self._account] = datetime.now(UTC)
        self._logged_in = False

    # -- login ---------------------------------------------------------------

    async def async_login(self) -> None:
        """Log in once. Raises ParkStartAuthError when the portal refuses."""
        self._session.cookie_jar.clear()
        self._logged_in = False
        try:
            async with self._session.get(self._url("/"), timeout=REQUEST_TIMEOUT) as resp:
                page = await resp.text()
                if _blocked(page):
                    raise ParkStartBlockedError(
                        "The portal's firewall blocked the login page; "
                        "the portal's operator can allow it"
                    )
                if resp.status != 200:
                    raise ParkStartConnectionError(f"Login page answered {resp.status}")
                page_url = str(resp.url)

            if captcha_required(page):
                raise ParkStartCaptchaError(
                    "The portal asks for a captcha; log in once on its website first"
                )
            form = next((f for f in _FORM_RE.findall(page) if "Password" in f), page)
            token = _TOKEN_RE.search(form) or _TOKEN_RE.search(page)
            if token is None:
                raise ParkStartConnectionError("No login form found on the portal")
            action = _ACTION_RE.search(form)
            post_url = urljoin(page_url, unescape(action.group(1))) if action else page_url

            payload = {
                "__RequestVerificationToken": token.group(1),
                "Email": self._email,
                "Password": self._password,
                "ReturnUrl": "",
                "RememberMe": "false",
                "ShowCaptcha": "False",
                "ScreenWidth": "1440",
                "ScreenHeight": "900",
            }
            async with self._session.post(
                post_url,
                data=payload,
                allow_redirects=False,
                timeout=REQUEST_TIMEOUT,
            ) as resp:
                location = resp.headers.get("Location", "")
                has_cookie = AUTH_COOKIE in resp.cookies and bool(resp.cookies[AUTH_COOKIE].value)
                if resp.status in (301, 302, 303) and (has_cookie or "/Customer" in location):
                    self._logged_in = True
                    _SIGNED_OUT_AT.pop(self._account, None)
                    return
                body = await resp.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise ParkStartConnectionError(f"Could not reach the portal: {err}") from err

        if captcha_required(body):
            raise ParkStartCaptchaError(
                "The portal asks for a captcha; log in once on its website first"
            )
        raise ParkStartAuthError("The portal refused the email address or password")

    # -- low-level requests ----------------------------------------------------

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        form: dict[str, str] | None = None,
        referer: str = "/Customer/PlanSession",
        expect_json: bool = True,
        retry_unexpected_html: bool = True,
        urgent: bool = False,
    ) -> Any:
        """Send an authenticated request; log in again once if the session expired.

        A read (urgent False) doesn't log in during the sign-in pause after a login
        elsewhere; it raises ParkStartSignedOutError instead.
        """
        for attempt in (1, 2):
            if not self._logged_in:
                if not urgent and (retry_at := self.sign_in_allowed_at) is not None:
                    raise ParkStartSignedOutError(retry_at)
                await self.async_login()
            headers = {
                "X-Requested-With": "XMLHttpRequest",
                "Origin": self._base_url,
                "Referer": self._url(referer),
                "Accept": "application/json, text/javascript, */*; q=0.01",
            }
            kwargs: dict[str, Any] = {
                "headers": headers,
                "allow_redirects": False,
                "timeout": REQUEST_TIMEOUT,
            }
            if json_body is not None:
                kwargs["data"] = json.dumps(json_body)
                headers["Content-Type"] = "application/json; charset=utf-8"
            elif form is not None:
                kwargs["data"] = form
            try:
                async with self._session.request(method, self._url(path), **kwargs) as resp:
                    status = resp.status
                    content_type = resp.headers.get("Content-Type", "")
                    location = resp.headers.get("Location", "")
                    text = await resp.text()
                    _LOGGER.debug(
                        "%s %s: HTTP %s %s %s %.300s",
                        method,
                        path,
                        status,
                        content_type,
                        location,
                        text if status >= 300 or "html" in content_type else "",
                    )
            except (aiohttp.ClientError, TimeoutError) as err:
                raise ParkStartConnectionError(f"Could not reach the portal: {err}") from err

            if _blocked(text):
                # Not processed, and not a sign-out: logging in again would not help.
                raise ParkStartBlockedError(
                    f"The portal's firewall blocked {path} (HTTP {status}); "
                    "the portal's operator can allow it"
                )
            # A redirect or a refusal (403, which the portal also answers with to
            # a session it no longer accepts) means the request was not processed.
            refused = status in (301, 302, 303, 401, 403)
            is_html = "html" in content_type and expect_json
            if refused or is_html:
                # An HTML page with status 200 may mean the request was processed,
                # so only safe calls repeat after one.
                self._mark_signed_out()
                if attempt == 1 and (refused or retry_unexpected_html):
                    _LOGGER.debug("Session expired at %s, logging in again", path)
                    continue
                if status == 403:
                    raise ParkStartConnectionError(
                        f"The portal refused {path} (HTTP 403), even after logging in again"
                    )
                raise ParkStartConnectionError(
                    f"The portal gave an unexpected answer to {path} "
                    f"(HTTP {status}, {location or content_type or 'no content type'})"
                )
            if status >= 400:
                raise ParkStartConnectionError(f"{path} answered {status}")
            if not expect_json:
                return text
            if not text.strip():
                return {}
            try:
                return json.loads(text)
            except ValueError as err:
                raise ParkStartConnectionError(f"{path} did not answer with JSON") from err
        raise ParkStartConnectionError(f"Could not complete {path}")  # pragma: no cover

    async def _plan_session_model(self, *, urgent: bool = False) -> dict[str, Any]:
        """Read the data model the planning page embeds (permits, start template).

        urgent: read it for an action, which logs in even during the sign-in pause.
        """
        page = await self._request(
            "GET", "/Customer/PlanSession", expect_json=False, referer="/", urgent=urgent
        )
        match = _PLAN_SESSION_RE.search(page)
        if match is None:
            # Not the planning page, probably the login page of an expired session.
            self._mark_signed_out()
            page = await self._request(
                "GET", "/Customer/PlanSession", expect_json=False, referer="/", urgent=urgent
            )
            match = _PLAN_SESSION_RE.search(page)
            if match is None:
                raise ParkStartConnectionError("Could not read the planning page")
        literal = match.group(1).replace('\\"', '"').replace("\\\\", "\\")
        try:
            return json.loads(literal)
        except ValueError as err:
            raise ParkStartConnectionError("Could not read the planning page") from err

    # -- reading -------------------------------------------------------------

    async def async_get_permits(self) -> list[Permit]:
        """Return the account's permits."""
        model = await self._plan_session_model()
        return [Permit.from_portal(p) for p in model.get("permitList") or []]

    async def async_get_plates(self, permit: Permit) -> list[Plate]:
        """Return the plates saved on a permit, with their labels."""
        try:
            result = await self._request(
                "POST",
                "/Customer/LicensePlate/GetLPs/",
                form={
                    "requireTotalCount": "true",
                    "skip": "0",
                    "take": "500",
                    "sort[0][selector]": "lp",
                    "sort[0][desc]": "false",
                    "cstId": str(permit.customer_id),
                    "permitId": str(permit.permit_id),
                    "searchString": "",
                    "startIndex": "0",
                    "pageSize": "0",
                    "sortColumn": "",
                    "sortDirection": "",
                    "totalRows": "0",
                    "pageCount": "-2147483648",
                },
                referer="/Customer/LicensePlate",
            )
            rows = result.get("data") if isinstance(result, dict) else None
            if rows is None:
                raise ParkStartConnectionError("No plate list in the answer")
            return [
                Plate(
                    plate=normalize_plate(row.get("lp") or ""),
                    permit_id=int(row.get("permitId") or permit.permit_id),
                    label=(row.get("comment") or "").strip(),
                    plate_id=row.get("lpId") or row.get("id") or None,
                    vehicle=row.get("vehicleName") or "",
                    color=row.get("vehicleColorEn") or row.get("vehicleColor") or "",
                )
                for row in rows
                if row.get("lp")
                and int(row.get("permitId") or permit.permit_id) == permit.permit_id
            ]
        except ParkStartConnectionError as err:
            # Older portals only have the planning page's read-only plate list,
            # without the ids needed to remove plates.
            _LOGGER.debug("Plate management list unavailable (%s), using fallback", err)

        result = await self._request(
            "POST",
            "/Customer/PlanSession/GetLicensePlates",
            json_body={"permitId": permit.permit_id},
        )
        return [
            Plate(
                plate=normalize_plate(row.get("licensePlate") or ""),
                permit_id=permit.permit_id,
                label=(row.get("comment") or "").strip(),
                vehicle=row.get("vehicleName") or "",
                color=row.get("vehicleColorEn") or row.get("vehicleColor") or "",
            )
            for row in result.get("licensePlates") or []
            if row.get("licensePlate")
        ]

    async def async_get_balance(self, permit: Permit) -> Balance:
        """Return the permit's balance."""
        result = await self._request(
            "POST",
            "/Customer/PlanSession/GetBalanceInfo",
            json_body={"permitId": permit.permit_id},
        )
        data = result.get("data", result) if isinstance(result, dict) else {}
        amount = data.get("saldo")
        try:
            amount = float(amount) if amount is not None else None
        except (TypeError, ValueError):
            amount = None
        return Balance(
            permit_id=permit.permit_id,
            amount=amount,
            resets_at=data.get("balanceResetTime"),
            raw=data,
        )

    async def _sessions_page_filter(self, *, urgent: bool = False) -> dict[str, Any]:
        """Read the filter the sessions page embeds (customer id, visitor id)."""
        if self._sessions_filter is None:
            page = await self._request(
                "GET",
                "/Customer/SessionsOverview/Index/",
                expect_json=False,
                referer="/Customer/PlanSession",
                urgent=urgent,
            )
            match = _SESSIONS_FILTER_RE.search(page)
            found: dict[str, Any] = {}
            if match is not None:
                try:
                    found = json.loads(match.group(1).replace('\\"', '"'))
                except ValueError:
                    found = {}
            if not found:
                _LOGGER.debug("No session filter on the sessions page")
            self._sessions_filter = found
        return self._sessions_filter

    async def async_get_sessions(
        self, customer_ids: Iterable[int] = (), *, urgent: bool = False
    ) -> list[ParkingSession]:
        """Return the account's active and planned sessions.

        The portal lists sessions per customer, so the request needs the customer
        id: the one on the sessions page, plus any given (from the permits).
        urgent: read them for an action, which logs in even during the sign-in pause.
        """
        page_filter = await self._sessions_page_filter(urgent=urgent)
        ids = [int(page_filter["cstId"])] if page_filter.get("cstId") else []
        ids += [i for i in customer_ids if i and i not in ids]
        if not ids:
            raise ParkStartConnectionError("Could not find the account's customer id")
        visitor_id = str(page_filter.get("vstId") or 0)

        sessions: dict[int, ParkingSession] = {}
        for customer_id in ids:
            result = await self._request(
                "POST",
                "/Customer/SessionsOverview/GetParkingSessions/",
                form={
                    "sort[0][selector]": "timeStartUtc",
                    "sort[0][desc]": "false",
                    "group": "",
                    "requireTotalCount": "true",
                    "searchOperation": "contains",
                    "searchValue": "",
                    "skip": "0",
                    "take": "100",
                    "cstId": str(customer_id),
                    "vstId": visitor_id,
                    "searchString": "",
                    "startIndex": "0",
                    "pageSize": "0",
                    "sortColumn": "",
                    "sortDirection": "",
                    "totalRows": "0",
                    "pageCount": "-2147483648",
                },
                referer="/Customer/SessionsOverview/Index/",
                urgent=urgent,
            )
            for row in result.get("data") or []:
                if row.get("id") and row.get("timeStartUtc") and row.get("timeEndUtc"):
                    session = ParkingSession.from_portal(row)
                    sessions[session.session_id] = session
        return list(sessions.values())

    async def async_get_history(
        self, since: datetime, until: datetime | None = None
    ) -> list[HistoryItem]:
        """Return the account's past sessions in a period, with their final cost.

        A read: during the sign-in pause it raises ParkStartSignedOutError.
        """
        page_filter = await self._sessions_page_filter()
        if not page_filter.get("cstId"):
            raise ParkStartConnectionError("Could not find the account's customer id")
        until = until or datetime.now(UTC)
        found: dict[int, HistoryItem] = {}
        for page in range(HISTORY_MAX_PAGES):
            result = await self._request(
                "POST",
                "/Customer/History/GetHistoryData/",
                form={
                    "skip": str(page * HISTORY_PAGE_SIZE),
                    "take": str(HISTORY_PAGE_SIZE),
                    "requireTotalCount": "true",
                    "sort[0][selector]": "startDate",
                    "sort[0][desc]": "true",
                    "group": "",
                    "searchOperation": "contains",
                    "searchValue": "",
                    "cstId": str(page_filter["cstId"]),
                    "vstUserId": "0",
                    "startDate": since.astimezone(PORTAL_TIMEZONE).isoformat(),
                    "endDate": until.astimezone(PORTAL_TIMEZONE).isoformat(),
                    "sortField": "startDate",
                    "sortOrder": "desc",
                    "searchString": "",
                    "startIndex": "0",
                    "pageSize": "0",
                    "sortColumn": "",
                    "sortDirection": "",
                    "totalRows": "0",
                    "pageCount": "-2147483648",
                },
                referer="/Customer/History/Index/",
            )
            rows = result.get("data") or []
            for row in rows:
                if (item := HistoryItem.from_portal(row)) is not None:
                    found[item.session_id] = item
            total = result.get("recordsTotal") or 0
            if len(rows) < HISTORY_PAGE_SIZE or (page + 1) * HISTORY_PAGE_SIZE >= total:
                break
        return list(found.values())

    # -- changing --------------------------------------------------------------

    async def async_add_plate(self, permit: Permit, plate: str, label: str) -> None:
        """Save a plate with a label on a permit."""
        lp = normalize_plate(plate)
        result = await self._request(
            "POST",
            "/Customer/LicensePlate/AddNewLP",
            urgent=True,
            json_body={
                "id": 0,
                "permitId": permit.permit_id,
                "permitProduct": None,
                "lp": lp,
                "formattedLP": lp,
                "favorite": False,
                "status": None,
                "comment": label,
                "countryCode": None,
                "duplicateCode": None,
                "lpId": 0,
                "customerId": permit.customer_id,
            },
            referer="/Customer/LicensePlate",
        )
        if not result.get("successful"):
            raise ParkStartRequestError(_messages(result))

    async def async_remove_plate(self, plate: Plate) -> None:
        """Remove a saved plate."""
        if plate.plate_id is None:
            raise ParkStartRequestError(
                "This portal does not tell which id the plate has, so it can't be removed"
            )
        result = await self._request(
            "POST",
            "/Customer/LicensePlate/DeleteLP",
            urgent=True,
            json_body={"lpId": plate.plate_id},
            referer="/Customer/LicensePlate",
        )
        if not result.get("successful"):
            raise ParkStartRequestError(_messages(result))

    async def async_start_session(
        self, permit: Permit, plate: str, start: datetime, end: datetime
    ) -> None:
        """Start (or plan, for a later start) a paid session. Costs money."""
        model = await self._plan_session_model(urgent=True)
        template = model.get("addItem")
        if not isinstance(template, dict):
            raise ParkStartConnectionError("The planning page has no session template")
        payload = {
            **template,
            "permitId": permit.permit_id,
            "currentPermitId": permit.permit_id,
            "lp": normalize_plate(plate),
            "timeStart": _to_portal_time(start),
            "timeEnd": _to_portal_time(end),
            "saveMode": True,
        }
        result = await self._request(
            "POST",
            "/Customer/PlanSession/StartParkingSession",
            urgent=True,
            json_body=payload,
            retry_unexpected_html=False,
        )
        if not result.get("successful"):
            raise ParkStartRequestError(_messages(result))

    async def async_stop_session(self, session_id: int) -> None:
        """Stop an active session, or cancel a planned one."""
        result = await self._request(
            "POST",
            "/Customer/PlanSession/StopParkingSession",
            urgent=True,
            json_body={"parkingSessionId": session_id},
        )
        if not result.get("successful"):
            raise ParkStartRequestError(_messages(result))
