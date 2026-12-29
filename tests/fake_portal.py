"""A small fake ParkStart portal that behaves like the real one where it matters."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from aiohttp import web

EMAIL = "guest@example.com"
PASSWORD = "secret"
TOKEN = "tok123"
AUTH_COOKIE = ".AspNet._SSPAuthCookie"

LOGIN_PAGE = f"""<html><body>
<form action="/" method="post">
<input name="__RequestVerificationToken" type="hidden" value="{TOKEN}">
<input name="Email"><input name="Password" type="password">
<input name="ShowCaptcha" type="hidden" value="{{captcha}}">
<div class="g-recaptcha" data-sitekey="x" style="display:none"></div>
</form>
<script src="https://www.google.com/recaptcha/api.js"></script></body></html>"""

PERMIT = {
    "id": 10001,
    "customerId": 555,
    "permitProduct": "Bezoeker bewoner",
    "paidParkingAreaId": "BEZ_S-1",
    "paidParkingAreaIdDescription": "Sector 1 (Example)",
    "unlimitedTimeBalance": True,
    "timeBalance": 10000,
    "status": "Active",
}
ADD_ITEM = {"startedForUser": 20001, "permitId": 0, "lp": "", "saveMode": False}


@dataclass
class PortalState:
    """What the fake portal holds and what it was asked."""

    plates: list[dict[str, Any]] = field(
        default_factory=lambda: [
            {
                "lp": "XX000X",
                "comment": "Visitor A",
                "lpId": 1,
                "permitId": 10001,
                "vehicleName": "VOLKSWAGEN GOLF",
                "vehicleColorEn": "Red",
            },
            {"lp": "YY111Y", "comment": "", "lpId": 2, "permitId": 10001},
        ]
    )
    sessions: list[dict[str, Any]] = field(default_factory=list)
    # Rows of the history page (sessions and top-ups), newest first.
    history: list[dict[str, Any]] = field(default_factory=list)
    history_reads: list[dict[str, str]] = field(default_factory=list)
    captcha: bool = False
    logins: int = 0
    failed_logins: int = 0
    starts: list[dict[str, Any]] = field(default_factory=list)
    stops: list[int] = field(default_factory=list)
    expire_next: bool = False
    # Answer 403 to the current login, as the real portal sometimes does to a
    # session it signed out, until the next login.
    forbidden: bool = False
    # Answer every request as the portal's web firewall does when it blocks a client.
    blocked: bool = False
    requests: int = 0
    has_lp_management: bool = True
    start_answer: dict[str, Any] = field(default_factory=lambda: {"successful": True})
    next_session_id: int = 3000001
    permit_product: str = "Bezoeker bewoner"


def _session_from_start(state: PortalState, body: dict[str, Any]) -> dict[str, Any]:
    """Make the session the portal would list, with its times in Dutch local time."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    def local(value: str) -> str:
        utc = datetime.fromisoformat(value.replace(".000Z", "+00:00"))
        return utc.astimezone(ZoneInfo("Europe/Amsterdam")).strftime("%Y-%m-%dT%H:%M:%S")

    state.next_session_id += 1
    return {
        "id": state.next_session_id,
        "permitId": body["permitId"],
        "lp": body["lp"],
        "lpDescription": "",
        "timeStartUtc": local(body["timeStart"]),
        "timeEndUtc": local(body["timeEnd"]),
        "costMoney": 0.0,
        "isActive": True,
    }


def _logged_in(request: web.Request) -> bool:
    return request.cookies.get(AUTH_COOKIE) == "ok"


def make_app(state: PortalState) -> web.Application:
    routes = web.RouteTableDef()

    def page_guard(request: web.Request) -> None:
        if not _logged_in(request):
            raise web.HTTPFound("/")
        if state.forbidden:
            raise web.HTTPForbidden()

    def ajax_guard(request: web.Request) -> web.StreamResponse | None:
        if state.forbidden and _logged_in(request):
            raise web.HTTPForbidden()
        if state.expire_next:
            state.expire_next = False
            raise web.HTTPFound("/")
        if not _logged_in(request):
            raise web.HTTPFound("/")
        if request.headers.get("X-Requested-With") != "XMLHttpRequest":
            raise web.HTTPFound("/Error/Error")
        return None

    @routes.get("/")
    async def login_page(request: web.Request) -> web.Response:
        resp = web.Response(
            text=LOGIN_PAGE.format(captcha="True" if state.captcha else "False"),
            content_type="text/html",
        )
        if _logged_in(request):
            # The real portal logs you out when you load the login page.
            resp.del_cookie(AUTH_COOKIE)
        return resp

    @routes.post("/")
    async def login(request: web.Request) -> web.Response:
        form = await request.post()
        if form.get("__RequestVerificationToken") != TOKEN:
            return web.Response(status=400)
        if form.get("Email") == EMAIL and form.get("Password") == PASSWORD and not state.captcha:
            state.logins += 1
            state.forbidden = False
            resp = web.HTTPFound("/Customer/PlanSession")
            resp.set_cookie(AUTH_COOKIE, "ok")
            raise resp
        state.failed_logins += 1
        return web.Response(text=LOGIN_PAGE.format(captcha="False"), content_type="text/html")

    @routes.get("/Customer/PlanSession")
    async def plan_session(request: web.Request) -> web.Response:
        page_guard(request)
        model = json.dumps(
            {"permitList": [{**PERMIT, "permitProduct": state.permit_product}], "addItem": ADD_ITEM}
        )
        escaped = model.replace("\\", "\\\\").replace('"', '\\"')
        return web.Response(
            text=f"<script>planSession.init('{escaped}');</script>",
            content_type="text/html",
        )

    @routes.post("/Customer/LicensePlate/GetLPs/")
    async def get_lps(request: web.Request) -> web.Response:
        ajax_guard(request)
        if not state.has_lp_management:
            raise web.HTTPNotFound()
        return web.json_response({"data": state.plates, "totalCount": len(state.plates)})

    @routes.post("/Customer/PlanSession/GetLicensePlates")
    async def get_plates(request: web.Request) -> web.Response:
        ajax_guard(request)
        return web.json_response(
            {
                "licensePlates": [
                    {"licensePlate": p["lp"], "comment": p["comment"]} for p in state.plates
                ]
            }
        )

    @routes.post("/Customer/LicensePlate/AddNewLP")
    async def add_lp(request: web.Request) -> web.Response:
        ajax_guard(request)
        body = await request.json()
        state.plates.append(
            {"lp": body["lp"], "comment": body["comment"], "lpId": 99, "permitId": body["permitId"]}
        )
        return web.json_response({"successful": True})

    @routes.post("/Customer/LicensePlate/DeleteLP")
    async def delete_lp(request: web.Request) -> web.Response:
        ajax_guard(request)
        body = await request.json()
        state.plates = [p for p in state.plates if p["lpId"] != body["lpId"]]
        return web.json_response({"successful": True})

    @routes.get("/Customer/SessionsOverview/Index/")
    async def sessions_page(request: web.Request) -> web.Response:
        page_guard(request)
        model = json.dumps({"parkingSessionsFilter": {"cstId": PERMIT["customerId"], "vstId": 0}})
        escaped = model.replace("\\", "\\\\").replace('"', '\\"')
        return web.Response(
            text=f"<script>sessionsOverview.init('{escaped}');</script>",
            content_type="text/html",
        )

    @routes.post("/Customer/SessionsOverview/GetParkingSessions/")
    async def get_sessions(request: web.Request) -> web.Response:
        ajax_guard(request)
        form = await request.post()
        if form.get("cstId") != str(PERMIT["customerId"]):
            # The real portal answers a request without the right customer id
            # with a redirect, as if the session had expired.
            raise web.HTTPFound("/")
        return web.json_response({"data": state.sessions})

    @routes.post("/Customer/History/GetHistoryData/")
    async def get_history(request: web.Request) -> web.Response:
        ajax_guard(request)
        form = await request.post()
        if form.get("cstId") != str(PERMIT["customerId"]):
            raise web.HTTPFound("/")
        state.history_reads.append({k: str(v) for k, v in form.items()})
        since = datetime.fromisoformat(str(form["startDate"]))
        rows = [r for r in state.history if datetime.fromisoformat(r["endDate"]) > since]
        skip, take = int(form["skip"]), int(form["take"])
        return web.json_response(
            {
                "data": rows[skip : skip + take],
                "recordsTotal": len(rows),
                "recordsFiltered": len(rows),
            }
        )

    @routes.post("/Customer/PlanSession/GetBalanceInfo")
    async def balance(request: web.Request) -> web.Response:
        ajax_guard(request)
        return web.json_response({"data": {"saldo": 12.5, "balanceResetTime": None}})

    @routes.post("/Customer/PlanSession/StartParkingSession")
    async def start(request: web.Request) -> web.Response:
        ajax_guard(request)
        body = await request.json()
        state.starts.append(body)
        if state.start_answer.get("successful"):
            state.sessions.append(_session_from_start(state, body))
        return web.json_response(state.start_answer)

    @routes.post("/Customer/PlanSession/StopParkingSession")
    async def stop(request: web.Request) -> web.Response:
        ajax_guard(request)
        body = await request.json()
        state.stops.append(body["parkingSessionId"])
        state.sessions = [s for s in state.sessions if s["id"] != body["parkingSessionId"]]
        return web.json_response({"successful": True})

    @web.middleware
    async def firewall(request: web.Request, handler: Any) -> web.StreamResponse:
        state.requests += 1
        if state.blocked:
            return web.json_response(
                {
                    "page_title": "Web Page Blocked!",
                    "display_message": "The page cannot be displayed.",
                    "attack_ID": "20000008",
                },
                status=500,
            )
        return await handler(request)

    app = web.Application(middlewares=[firewall])
    app.add_routes(routes)
    return app


def history_row(
    session_id: int, plate: str, start: str, end: str, cost: float | None, permit_id: int = 10001
) -> dict[str, Any]:
    """A session row of the history page; times in UTC as the portal gives them."""
    return {
        "typeOfData": "session",
        "storeKey": f"s{session_id}",
        "status": "successPs",
        "licensePlate": plate,
        "lpComment": "",
        "permitId": permit_id,
        "startDate": start,
        "endDate": end,
        "actualCost": cost,
        "parkingZone": "Zone 1",
    }


def top_up_row(when: str) -> dict[str, Any]:
    """A balance top-up on the history page: not a parking session."""
    return {
        "typeOfData": "transaction",
        "storeKey": "t5000001",
        "status": "success",
        "addedFunds": 10,
        "permitId": None,
        "startDate": when,
        "endDate": when,
        "actualCost": None,
    }
