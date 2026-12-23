"""Past parking sessions of an account, kept between restarts.

Home Assistant records each session it sees end; the portal's own history, read
now and then without logging in aggressively, corrects and completes them (it
knows the final cost, and sessions that started and ended between two updates).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .api import ParkingSession, normalize_plate
from .const import DOMAIN

# How long and how many sessions to keep.
KEEP_FOR = timedelta(days=400)
KEEP_AT_MOST = 1000


@dataclass(frozen=True, slots=True)
class PastSession:
    """A parking session that has ended."""

    session_id: int
    permit_id: int
    plate: str
    name: str
    start: datetime
    end: datetime
    cost: float | None
    zone: str = ""
    # manual or automatic, when Home Assistant knows how it started.
    started_by: str | None = None
    # Whether the portal confirmed it (final cost), rather than only HA seeing it end.
    confirmed: bool = False

    @classmethod
    def from_session(
        cls,
        session: ParkingSession,
        *,
        name: str = "",
        end: datetime | None = None,
        started_by: str | None = None,
        confirmed: bool = False,
    ) -> PastSession:
        return cls(
            session_id=session.session_id,
            permit_id=session.permit_id,
            plate=session.plate,
            name=name or session.label,
            start=session.start,
            end=end or session.end,
            cost=session.cost,
            zone=session.zone,
            started_by=started_by,
            confirmed=confirmed,
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> PastSession:
        return cls(
            session_id=int(data["session_id"]),
            permit_id=int(data.get("permit_id") or 0),
            plate=normalize_plate(data.get("plate") or ""),
            name=data.get("name") or "",
            start=dt_util.parse_datetime(data["start"]) or dt_util.utcnow(),
            end=dt_util.parse_datetime(data["end"]) or dt_util.utcnow(),
            cost=data.get("cost"),
            zone=data.get("zone") or "",
            started_by=data.get("started_by"),
            confirmed=bool(data.get("confirmed")),
        )

    def to_dict(self) -> dict[str, Any]:
        """For storage, the page and action responses."""
        data = asdict(self)
        data["start"] = self.start.isoformat()
        data["end"] = self.end.isoformat()
        data["minutes"] = round((self.end - self.start).total_seconds() / 60)
        return data


class ParkingHistory:
    """An account's past sessions, newest first."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.{entry_id}.history")
        self._sessions: dict[int, PastSession] = {}

    async def async_load(self) -> None:
        stored = await self._store.async_load() or {}
        self._sessions = {}
        for data in stored.get("sessions", []):
            try:
                session = PastSession.from_dict(data)
            except (KeyError, TypeError, ValueError):
                continue
            self._sessions[session.session_id] = session

    def record(self, session: PastSession) -> None:
        """Add a session Home Assistant saw end; the portal's version wins."""
        known = self._sessions.get(session.session_id)
        if known is not None and known.confirmed:
            return
        self._sessions[session.session_id] = session
        self._trim_and_save()

    def merge(self, sessions: Iterable[PastSession]) -> bool:
        """Take in sessions from the portal's history. Whether anything changed."""
        changed = False
        for session in sessions:
            known = self._sessions.get(session.session_id)
            if known is not None and known.started_by and not session.started_by:
                # The portal doesn't know how Home Assistant started it.
                session = PastSession(**{**asdict(session), "started_by": known.started_by})
            if known != session:
                self._sessions[session.session_id] = session
                changed = True
        if changed:
            self._trim_and_save()
        return changed

    def sessions(
        self,
        *,
        plate: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
        limit: int | None = None,
    ) -> list[PastSession]:
        """Past sessions, newest first, optionally for one plate or a period."""
        wanted = normalize_plate(plate) if plate else None
        found = [
            s
            for s in sorted(self._sessions.values(), key=lambda s: s.start, reverse=True)
            if (wanted is None or s.plate == wanted)
            and (since is None or s.end > since)
            and (until is None or s.start < until)
        ]
        return found[:limit] if limit is not None else found

    def _trim_and_save(self) -> None:
        oldest = dt_util.utcnow() - KEEP_FOR
        kept = sorted(
            (s for s in self._sessions.values() if s.end > oldest),
            key=lambda s: s.start,
            reverse=True,
        )[:KEEP_AT_MOST]
        self._sessions = {s.session_id: s for s in kept}
        self._store.async_delay_save(
            lambda: {"sessions": [s.to_dict() for s in self._sessions.values()]}, 1
        )
