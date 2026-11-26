"""Domain models for poker freeroll tournaments."""

from dataclasses import dataclass, field
from datetime import date, time, datetime
import hashlib
import json
import re
from typing import Optional, Union

from .prize import Prize
from .poker_room import PokerRoom

_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class Tournament:
    """Represents an immutable poker freeroll tournament event with Value Objects."""
    name: str
    room: PokerRoom
    date: date
    time: Optional[time]
    is_all_day: bool
    prize: Prize
    password: str = "not required"
    source: str = "unknown"
    url: Optional[str] = None
    _event_hash: Optional[str] = field(default=None, init=False, repr=False, compare=False)

    @classmethod
    def from_raw(
        cls,
        name: str,
        room: Union[PokerRoom, str],
        date: date,
        time: Optional[time],
        is_all_day: bool,
        prize: Union[Prize, str],
        password: str = "not required",
        source: str = "unknown",
        url: Optional[str] = None,
    ) -> "Tournament":
        """Factory creating a Tournament with automatic normalization of Value Objects."""
        room_obj = room if isinstance(room, PokerRoom) else PokerRoom.from_raw(room)
        prize_obj = prize if isinstance(prize, Prize) else Prize.from_raw(prize)
        return cls(
            name=name,
            room=room_obj,
            date=date,
            time=time,
            is_all_day=is_all_day,
            prize=prize_obj,
            password=password or "not required",
            source=source,
            url=url,
        )

    @property
    def start_datetime(self) -> datetime:
        """Get the start datetime of the tournament."""
        if self.is_all_day or self.time is None:
            return datetime.combine(self.date, time.min)
        return datetime.combine(self.date, self.time)

    @property
    def prize_value(self) -> int:
        """Extract numeric amount of the prize."""
        return self.prize.amount

    @property
    def room_name(self) -> str:
        """Display name of the poker room."""
        return self.room.name

    @property
    def clean_room_name(self) -> str:
        """Sanitized room ID for logo matching."""
        return self.room.clean_id

    @property
    def event_hash(self) -> str:
        """Compute once and cache SHA256 hash for deduplication across all scraper sources."""
        if self._event_hash is None:
            clean_name = _WHITESPACE_RE.sub(" ", self.name.strip().lower())
            room_id = self.room.clean_id if isinstance(self.room, PokerRoom) else PokerRoom.from_raw(self.room).clean_id
            data = {
                "date": self.date.isoformat(),
                "time": self.time.isoformat() if self.time else None,
                "is_all_day": self.is_all_day,
                "room": room_id,
                "name": clean_name,
            }
            data_str = json.dumps(data, sort_keys=True)
            digest = hashlib.sha256(data_str.encode("utf-8")).hexdigest()
            object.__setattr__(self, "_event_hash", digest)
        return self._event_hash

    @property
    def has_password(self) -> bool:
        """Check if tournament requires a known password."""
        return bool(
            self.password
            and self.password.lower() not in ("not required", "n/a", "none", "")
        )
