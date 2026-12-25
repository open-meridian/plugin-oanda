"""The reports the book has not answered (`state/asked.json`): each kept
before it is first sent, in the terms its request is made from, so that it is
sent again as the same request under the same key, after a restart too, until
the book answers. Core compares whole requests: another one under a key it
holds, were only the raw record's reference new, is IDEMPOTENCY_CONFLICT.

Beside them, the reports the book refused for good: the latest
`REFUSED_KEPT`, and how many in all.
"""

from __future__ import annotations

from pathlib import Path

from meridian import CallFailed, CommandRefused
from meridian.v1 import sidecar_pb2

from .kept import Kept
from .venue import Json

#: How many times the book refuses a report for a reason that may clear
#: before it is set aside.
REFUSED_MOST = 10
#: The refused reports kept to be shown.
REFUSED_KEPT = 100

#: What became of a report: held by the book, to be sent again, or refused
#: for good.
HELD, WAITS, REFUSED = "held", "waits", "refused"


def said(failed: BaseException) -> str:
    """A failure in words, a refusal with its code."""
    if isinstance(failed, CommandRefused):
        return f"{failed} ({failed.reason_name})"
    return str(failed) or type(failed).__name__


def outcome_of(failed: Exception, entry: Json) -> str:
    """What a report's failure means for it, a refusal that may clear counted
    on its entry. A conflict on its own key is the book holding it: the key
    names OANDA's transaction, so only this report was ever sent under it."""
    if isinstance(failed, CommandRefused):
        if failed.reason == sidecar_pb2.REFUSAL_REASON_IDEMPOTENCY_CONFLICT:
            return HELD
        if failed.reason == sidecar_pb2.REFUSAL_REASON_EXECUTION_ID_SOURCE_CHANGED:
            return REFUSED
        if failed.retryable:
            return WAITS
        entry["refusals"] = int(entry.get("refusals") or 0) + 1
        return REFUSED if entry["refusals"] >= REFUSED_MOST else WAITS
    if isinstance(failed, ValueError):
        return REFUSED  # the SDK sends nothing it finds malformed
    malformed = isinstance(failed, CallFailed) and failed.kind == "invalid"
    return REFUSED if malformed else WAITS


class Asked:
    """The file: `fills` by their execution ID, which names the account
    and OANDA's transaction, `charges` by their idempotency key, and the `refused`."""

    def __init__(self, file: Path | None) -> None:
        self._kept = Kept(file, {})

    def save(self) -> None:
        self._kept.save()

    @property
    def fills(self) -> dict[str, Json]:
        held: dict[str, Json] = self._kept.value.setdefault("fills", {})
        return held

    @property
    def charges(self) -> dict[str, Json]:
        held: dict[str, Json] = self._kept.value.setdefault("charges", {})
        return held

    @property
    def refused(self) -> list[Json]:
        held: list[Json] = self._kept.value.setdefault("refused", [])
        return held

    @property
    def refused_count(self) -> int:
        return int(self._kept.value.get("refused_count") or 0)

    @property
    def refused_units(self) -> dict[str, dict[str, str]]:
        """The units of each placement's refused fills, by execution ID:
        filled at OANDA, and on no execution of the book."""
        held: dict[str, dict[str, str]] = self._kept.value.setdefault("refused_units", {})
        return held

    def set_aside(self, key: str, name: str, why: str, at: str, entry: Json) -> None:
        """A report the book refused for good, or that cannot be made, kept
        with its terms, once by its key: a stop before what waited is done
        with has it told again."""
        if any(each.get("key") == key for each in self.refused):
            return
        self.refused.append(
            {"key": key, "name": name, "why": why, "at": at, "asked": dict(entry)}
        )
        del self.refused[:-REFUSED_KEPT]
        self._kept.value["refused_count"] = self.refused_count + 1
