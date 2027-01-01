"""Tests of the portal client against the fake portal."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from custom_components.parkstart.api import (
    ParkStartAuthError,
    ParkStartBlockedError,
    ParkStartCaptchaError,
    ParkStartClient,
    ParkStartConnectionError,
    ParkStartRequestError,
    ParkStartSignedOutError,
    normalize_plate,
)

from .fake_portal import EMAIL, PASSWORD, PortalState, history_row, top_up_row


def test_normalize_plate() -> None:
    assert normalize_plate("xx-000 x") == "XX000X"


async def test_login_and_read(client: ParkStartClient, portal_state: PortalState) -> None:
    permits = await client.async_get_permits()
    assert [p.permit_id for p in permits] == [10001]
    assert permits[0].title == "Bezoeker bewoner (Sector 1 (Example))"
    plates = await client.async_get_plates(permits[0])
    assert [(p.plate, p.name, p.plate_id) for p in plates] == [
        ("XX000X", "Visitor A", 1),
        ("YY111Y", "YY111Y", 2),
    ]
    assert plates[0].vehicle == "VOLKSWAGEN GOLF"
    assert portal_state.logins == 1


async def test_wrong_password_is_tried_once(
    client: ParkStartClient, portal_state: PortalState
) -> None:
    client._password = "wrong"
    with pytest.raises(ParkStartAuthError):
        await client.async_get_permits()
    assert portal_state.failed_logins == 1


async def test_captcha(client: ParkStartClient, portal_state: PortalState) -> None:
    portal_state.captcha = True
    with pytest.raises(ParkStartCaptchaError):
        await client.async_login()
    assert portal_state.failed_logins == 0


async def test_signed_out_reads_wait(client: ParkStartClient, portal_state: PortalState) -> None:
    """A login elsewhere signs the client out: reads wait, actions log in again."""
    permit = (await client.async_get_permits())[0]
    portal_state.expire_next = True
    with pytest.raises(ParkStartSignedOutError) as err:
        await client.async_get_plates(permit)
    assert portal_state.logins == 1
    assert err.value.retry_at > datetime.now(UTC)

    # Another client for the same account (a reload) waits too.
    other = ParkStartClient(client._session, client.base_url, EMAIL, PASSWORD)
    with pytest.raises(ParkStartSignedOutError):
        await other.async_get_permits()
    assert portal_state.logins == 1

    # Actions don't wait.
    await client.async_add_plate(permit, "zz-22-zz", "Visitor B")
    assert portal_state.logins == 2
    await client.async_get_plates(permit)
    assert portal_state.logins == 2


async def test_signed_out_reads_resume_after_pause(
    client: ParkStartClient, portal_state: PortalState
) -> None:
    permit = (await client.async_get_permits())[0]
    portal_state.expire_next = True
    with pytest.raises(ParkStartSignedOutError):
        await client.async_get_plates(permit)
    client.sign_in_pause = timedelta(0)
    await client.async_get_plates(permit)
    assert portal_state.logins == 2


async def test_sessions_use_customer_id(client: ParkStartClient, portal_state: PortalState) -> None:
    portal_state.sessions = [
        {
            "id": 7,
            "permitId": 10001,
            "lp": "XX000X",
            "timeStartUtc": "2030-01-07T10:00:00",
            "timeEndUtc": "2030-01-07T15:00:00",
        }
    ]
    sessions = await client.async_get_sessions()
    assert [s.session_id for s in sessions] == [7]
    assert portal_state.logins == 1


async def test_plate_list_fallback(client: ParkStartClient, portal_state: PortalState) -> None:
    portal_state.has_lp_management = False
    permit = (await client.async_get_permits())[0]
    plates = await client.async_get_plates(permit)
    assert [p.plate for p in plates] == ["XX000X", "YY111Y"]
    assert plates[0].plate_id is None
    with pytest.raises(ParkStartRequestError):
        await client.async_remove_plate(plates[0])


async def test_add_and_remove_plate(client: ParkStartClient, portal_state: PortalState) -> None:
    permit = (await client.async_get_permits())[0]
    await client.async_add_plate(permit, "zz-22-zz", "Cleaner")
    plates = await client.async_get_plates(permit)
    added = next(p for p in plates if p.plate == "ZZ22ZZ")
    assert added.label == "Cleaner"
    await client.async_remove_plate(added)
    assert all(p["lp"] != "ZZ22ZZ" for p in portal_state.plates)


async def test_start_payload(client: ParkStartClient, portal_state: PortalState) -> None:
    permit = (await client.async_get_permits())[0]
    start = datetime(2027, 1, 4, 9, 0, 42, tzinfo=UTC)
    end = datetime(2027, 1, 4, 14, 0, tzinfo=UTC)
    await client.async_start_session(permit, "xx-000-x", start, end)
    body = portal_state.starts[0]
    assert body["lp"] == "XX000X"
    assert body["permitId"] == body["currentPermitId"] == 10001
    assert body["timeStart"] == "2027-01-04T09:00:00.000Z"
    assert body["timeEnd"] == "2027-01-04T14:00:00.000Z"
    assert body["saveMode"] is True
    assert body["startedForUser"] == 20001


async def test_refused_start_raises(client: ParkStartClient, portal_state: PortalState) -> None:
    portal_state.start_answer = {
        "successful": False,
        "notifications": [{"message": "Saldo ontoereikend"}],
    }
    permit = (await client.async_get_permits())[0]
    with pytest.raises(ParkStartRequestError, match="Saldo ontoereikend"):
        await client.async_start_session(permit, "XX000X", datetime.now(UTC), datetime.now(UTC))


async def test_sessions_are_local_times(client: ParkStartClient, portal_state: PortalState) -> None:
    portal_state.sessions = [
        {
            "id": 7,
            "permitId": 10001,
            "lp": "XX000X",
            "lpDescription": "Visitor A",
            "timeStartUtc": "2026-10-29T16:44:00",
            "timeEndUtc": "2026-10-29T16:49:00",
            "costMoney": 0.03,
            "isActive": True,
        }
    ]
    sessions = await client.async_get_sessions()
    assert sessions[0].start == datetime(2026, 10, 29, 15, 44, tzinfo=UTC)


async def test_unreachable_portal(socket_enabled: None) -> None:
    import aiohttp

    async with aiohttp.ClientSession() as session:
        client = ParkStartClient(session, "http://127.0.0.1:9", "a", "b")
        with pytest.raises(ParkStartConnectionError):
            await client.async_login()


async def test_balance(client: ParkStartClient) -> None:
    permit = (await client.async_get_permits())[0]
    balance = await client.async_get_balance(permit)
    assert balance.amount == 12.5


def test_captcha_required() -> None:
    from custom_components.parkstart.api import captcha_required

    widget = '<div class="g-recaptcha"></div><script src="recaptcha/api.js"></script>'
    assert not captcha_required(widget + '<input name="ShowCaptcha" type="hidden" value="False">')
    assert captcha_required(widget + '<input name="ShowCaptcha" type="hidden" value="True">')
    assert captcha_required("<input type='hidden' value='True' name='ShowCaptcha' />")
    assert not captcha_required('<input name="Other" value="True">')


async def test_forbidden_counts_as_signed_out(
    client: ParkStartClient, portal_state: PortalState
) -> None:
    """The portal may answer 403 to a session it signed out: reads wait, and an
    action logs in again and goes through."""
    permit = (await client.async_get_permits())[0]
    portal_state.forbidden = True
    with pytest.raises(ParkStartSignedOutError):
        await client.async_get_permits()
    assert portal_state.logins == 1

    now = datetime.now(UTC)
    await client.async_start_session(permit, "XX000X", now, now + timedelta(hours=2))
    assert portal_state.logins == 2
    assert len(portal_state.starts) == 1


async def test_forbidden_after_login_raises(
    client: ParkStartClient, portal_state: PortalState
) -> None:
    """A 403 that stays after logging in again is an error, not a loop of logins."""
    await client.async_get_permits()
    client.sign_in_pause = timedelta(0)
    portal_state.forbidden = True
    real_login = client.async_login

    async def login_still_forbidden() -> None:
        await real_login()
        portal_state.forbidden = True

    client.async_login = login_still_forbidden  # type: ignore[method-assign]
    with pytest.raises(ParkStartConnectionError, match="403"):
        await client.async_get_permits()
    assert portal_state.logins == 2


async def test_history(client: ParkStartClient, portal_state: PortalState) -> None:
    """The history page's sessions with their final cost; top-ups are left out."""
    portal_state.history = [
        history_row(4000002, "XX000X", "2026-03-02T09:00:00Z", "2026-03-02T12:30:00Z", 1.253333),
        top_up_row("2026-03-01T08:00:00Z"),
        history_row(4000001, "YY111Y", "2026-03-01T09:00:00Z", "2026-03-01T09:00:00Z", None),
    ]
    items = await client.async_get_history(datetime(2026, 1, 1, tzinfo=UTC))
    assert sorted(i.session_id for i in items) == [4000001, 4000002]
    first = next(i for i in items if i.session_id == 4000002)
    assert first.plate == "XX000X"
    assert first.cost == 1.25
    assert first.start == datetime(2026, 3, 2, 9, 0, tzinfo=UTC)
    assert next(i for i in items if i.session_id == 4000001).cost == 0.0
    assert portal_state.history_reads[0]["startDate"].startswith("2026-01-01T01:00:00+01:00")


async def test_history_pages(
    client: ParkStartClient, portal_state: PortalState, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("custom_components.parkstart.api.HISTORY_PAGE_SIZE", 2)
    portal_state.history = [
        history_row(
            4000000 + n, "XX000X", f"2026-03-{n:02}T09:00:00Z", f"2026-03-{n:02}T10:00:00Z", 1
        )
        for n in range(5, 0, -1)
    ]
    items = await client.async_get_history(datetime(2026, 1, 1, tzinfo=UTC))
    assert len(items) == 5
    assert len(portal_state.history_reads) == 3


async def test_history_waits_when_signed_out(
    client: ParkStartClient, portal_state: PortalState
) -> None:
    """Reading the history is a read: it never logs in during the sign-in pause."""
    await client.async_get_permits()
    portal_state.expire_next = True
    with pytest.raises(ParkStartSignedOutError):
        await client.async_get_history(datetime(2026, 1, 1, tzinfo=UTC))
    assert portal_state.logins == 1


async def test_firewall_block(client: ParkStartClient, portal_state: PortalState) -> None:
    """The portal's firewall blocking us is neither a sign-out nor a reason to log in."""
    permit = (await client.async_get_permits())[0]
    portal_state.blocked = True
    with pytest.raises(ParkStartBlockedError):
        await client.async_get_plates(permit)
    assert portal_state.logins == 1
    # A fresh client doesn't get as far as sending the password.
    other = ParkStartClient(client._session, client.base_url, EMAIL, PASSWORD)
    with pytest.raises(ParkStartBlockedError):
        await other.async_get_permits()
    assert portal_state.logins == 1
