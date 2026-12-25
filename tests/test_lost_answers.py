"""A report whose answer is lost, or that the book refuses: it is sent again
as the same request under the same key until it is answered, only its own
order waits meanwhile, and nothing is booked twice. The book here holds each
act by its key and refuses another request under it, as core does.
SIMULATED ONLY."""

from __future__ import annotations

import asyncio
import contextlib
import time
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from meridian import CallFailed, CommandRefused
from meridian.plugin.v1 import operations_pb2 as ops
from meridian.suites import Recorder
from meridian.v1 import sidecar_pb2

from oanda import synthetic, trading
from oanda.asked import REFUSED_MOST
from oanda.connection import Connection
from oanda.kept import Kept
from oanda.trading import execution_id

from rigs import ACCOUNT, TradeRig, asking, decimal, money, not_held, placement, spot_of

ONE = "PLC-01JAE0000000000000000ONE"
TWO = "PLC-01JAE0000000000000000TWO"
ACC = "PLC-01JAE0000000000000000ACC"

Picks = Callable[[Any], bool]


def every(_: Any) -> bool:
    return True


class Book:
    """The book's acts by key: the first request under a key is recorded and
    answered again; another under it is IDEMPOTENCY_CONFLICT."""

    def __init__(self, rig: TradeRig) -> None:
        self.held: dict[str, tuple[bytes, Any]] = {}
        self.recorded: dict[str, list[Any]] = {}
        self.lost: dict[str, Picks] = {}
        self.refused: dict[str, tuple[Picks, int]] = {}
        rolled = lambda _: ops.ReportValueDateRollResult()  # noqa: E731
        for row, reply in (
            ("ReportExecution", rig._executed),
            ("ReportCharge", rig._charged),
            ("ReportValueDateRoll", rolled),
        ):
            rig.recorder.answer(row, self._row(row, reply))

    def _row(self, row: str, reply: Callable[[Any], Any]) -> Callable[[Any], Any]:
        self.recorded[row] = []

        def answered(params: Any) -> Any:
            asked = params.SerializeToString(deterministic=True)
            # The SDK mints a key of its own for an act sent with none.
            key = params.idempotency_key or f"minted-{len(self.held)}"
            picks, reason = self.refused.get(row, (None, 0))
            if picks is not None and picks(params):
                raise CommandRefused(row, "refused", reason)
            if key not in self.held:
                self.held[key] = (asked, reply(params))
                self.recorded[row].append(params)
            elif self.held[key][0] != asked:
                raise CommandRefused(row, key, sidecar_pb2.REFUSAL_REASON_IDEMPOTENCY_CONFLICT)
            if self.lost.get(row, lambda _: False)(params):
                raise CallFailed(row, "timeout", "no answer in its time")
            return self.held[key][1]

        return answered

    def fills(self) -> list[str]:
        """The placement of each fill booked, in order."""
        return [p.placement_id for p in self.recorded["ReportExecution"]]

    def charges(self) -> list[str]:
        return [p.placement_id for p in self.recorded["ReportCharge"]]


def run(work: Any) -> None:
    asyncio.run(work)


async def polled(rig: TradeRig) -> None:
    """One poll as the plugin's loop makes it: a failure ends that poll."""
    try:
        await rig.trader.poll()
    except (CallFailed, CommandRefused):
        rig.trader.shown.error = "this poll stopped"


async def placed(rig: TradeRig, pid: str, **terms: Any) -> ops.Placement:
    held = placement(pid, **terms)
    rig.holds(held)
    try:
        await rig.hear(held)
    except (CallFailed, CommandRefused):
        rig.trader.shown.error = "not taken as heard"
    return held


def of(pid: str) -> Picks:
    return lambda params: params.placement_id == pid


def sends(recorder: Recorder, row: str, pid: str) -> list[bytes]:
    return [
        p.SerializeToString(deterministic=True)
        for p in recorder.on(row)
        if p.placement_id == pid
    ]


async def restarted(rig: TradeRig, *held: ops.Placement) -> None:
    """The plugin started again on the same storage, the book holding
    `held`."""
    rig.holds(*held)
    rig.trader = rig.make()
    await rig.trader.start()


# ── F1: fills ───────────────────────────────────────────────────────────────


def test_a_fill_not_answered_is_sent_again_unchanged_and_only_its_order_waits() -> None:
    recorder = Recorder("oanda")

    async def work() -> None:
        rig = TradeRig(recorder)
        book = Book(rig)
        await rig.started()
        book.lost["ReportExecution"] = of(ONE)
        await placed(rig, ONE)
        await placed(rig, TWO)
        await polled(rig)
        rig.venue.roll()
        await polled(rig)
        assert book.fills() == [ONE, TWO], "the second order's fill is reported"
        assert TWO in book.charges(), "and its financing goes on"
        assert rig.trader.shown.unanswered > 0 and rig.trader.shown.unanswered_since
        book.lost.clear()
        await polled(rig)
        await polled(rig)
        asked = sends(recorder, "ReportExecution", ONE)
        assert len(asked) > 2 and len(set(asked)) == 1, "the same request, however often"
        assert book.fills() == [ONE, TWO], "booked once"
        assert sorted(book.charges()) == [ONE, TWO], "each trade's financing charged once"
        assert rig.trader.shown.unanswered == 0
        # Its lines caught up to the roll it missed.
        assert any(
            r.idempotency_key.startswith("catch-up:")
            for r in book.recorded["ReportValueDateRoll"]
        )

    run(work())


def test_a_fill_not_answered_is_sent_again_unchanged_after_a_restart() -> None:
    recorder = Recorder("oanda")

    async def work() -> None:
        rig = TradeRig(recorder)
        book = Book(rig)
        await rig.started()
        book.lost["ReportExecution"] = every
        await placed(rig, ONE)
        await polled(rig)
        book.lost.clear()
        # The book booked it: the order is filled, and not worked again.
        await restarted(rig, placement(ONE, filled=True))
        await polled(rig)
        await polled(rig)
        assert len(set(sends(recorder, "ReportExecution", ONE))) == 1
        assert book.fills() == [ONE] and rig.trader.shown.unanswered == 0
        rig.venue.roll()
        await polled(rig)
        assert book.charges() == [ONE], "its trade's financing is charged"

    run(work())


def _as_0_11_1(rig: TradeRig, since: str) -> None:
    """The folder as 0.11.1 leaves it where a fill's answer was lost: the
    cursor before the fill, and no file of the requests not answered."""
    rig.kept["cursor"].value[ACCOUNT] = since
    rig.kept["cursor"].save()
    rig.kept["waiting"].value.clear()
    rig.kept["waiting"].save()
    asked = rig.storage / "state" / "asked.json"
    if asked.exists():
        asked.unlink()


def test_a_fill_0_11_1_left_blocked_is_held_by_the_book_and_the_reading_goes_on() -> None:
    recorder = Recorder("oanda")

    async def work() -> None:
        rig = TradeRig(recorder)
        book = Book(rig)
        await rig.started()
        since = rig.kept["cursor"].value[ACCOUNT]
        book.lost["ReportExecution"] = every
        await placed(rig, ONE)
        book.lost.clear()
        _as_0_11_1(rig, since)
        await restarted(rig, placement(ONE, filled=True))
        await polled(rig)
        await polled(rig)
        await placed(rig, TWO)
        await polled(rig)
        assert book.fills() == [ONE, TWO]
        assert rig.kept["waiting"].value == [], "nothing waits for ever"
        rig.venue.roll()
        await polled(rig)
        assert sorted(book.charges()) == [ONE, TWO]

    run(work())


def test_a_fill_taken_outside_and_left_blocked_is_held_and_adopted_once_accepted() -> None:
    """The key's conflict is the book holding it, logged by its name; and
    where the desk accepted it meanwhile, its trade is the placement's."""
    recorder = Recorder("oanda")

    async def work(caplog: pytest.LogCaptureFixture | None = None) -> None:
        rig = TradeRig(recorder)
        book = Book(rig)
        await rig.started()
        since = rig.kept["cursor"].value[ACCOUNT]
        book.lost["ReportExecution"] = every
        order_id = rig.venue.in_the_app("EUR_USD", Decimal(2000))
        await polled(rig)
        book.lost.clear()
        _as_0_11_1(rig, since)
        await restarted(rig, placement(ACC, venue_order_id=order_id, filled=True))
        await polled(rig)
        await placed(rig, TWO)
        rig.orders.append(rig.orders[0])
        await polled(rig)
        assert book.fills() == ["", TWO]
        rig.venue.roll()
        await polled(rig)
        assert sorted(book.charges()) == sorted([ACC, TWO])

    run(work())


def test_a_conflict_on_a_fills_key_is_logged_by_name(
    caplog: pytest.LogCaptureFixture,
) -> None:
    async def work() -> None:
        rig = TradeRig(Recorder("oanda"))
        book = Book(rig)
        await rig.started()
        conflict = sidecar_pb2.REFUSAL_REASON_IDEMPOTENCY_CONFLICT
        book.refused["ReportExecution"] = (of(ONE), conflict)
        await placed(rig, ONE)
        await placed(rig, TWO)
        await polled(rig)
        assert book.fills() == [TWO]
        assert rig.trader.shown.unanswered == 0 and rig.trader.shown.refused == 0

    run(work())
    assert any("IDEMPOTENCY_CONFLICT" in r.getMessage() and ONE in r.getMessage()
               for r in caplog.records)  # fmt: skip


@pytest.mark.parametrize("outside", [False, True])
def test_a_fill_refused_for_good_stops_nothing_but_itself_and_is_shown(outside: bool) -> None:
    async def work() -> None:
        rig = TradeRig(Recorder("oanda"))
        book = Book(rig)
        await rig.started()
        pid = "" if outside else ONE
        book.refused["ReportExecution"] = (
            of(pid),
            sidecar_pb2.REFUSAL_REASON_EXECUTION_ID_SOURCE_CHANGED,
        )
        if outside:
            rig.venue.in_the_app("EUR_USD", Decimal(2000))
        else:
            await placed(rig, ONE)
        await polled(rig)
        await placed(rig, TWO)
        await polled(rig)
        assert book.fills() == [TWO]
        shown = rig.trader.shown
        assert shown.refused == 1 and shown.unanswered == 0
        assert "EXECUTION_ID_SOURCE_CHANGED" in shown.refused_last
        assert ACCOUNT in shown.refused_last
        # Shown after a restart too.
        await restarted(rig)
        await polled(rig)
        assert rig.trader.shown.refused == 1

    run(work())


def test_a_refusal_that_may_clear_is_asked_again_before_it_is_set_aside() -> None:
    async def work() -> None:
        rig = TradeRig(Recorder("oanda"))
        book = Book(rig)
        await rig.started()
        book.refused["ReportExecution"] = (of(ONE), sidecar_pb2.REFUSAL_REASON_ORDER_STATE)
        await placed(rig, ONE)
        await polled(rig)
        assert rig.trader.shown.refused == 0
        book.refused.clear()
        await polled(rig)
        assert book.fills() == [ONE]
        book.refused["ReportExecution"] = (of(TWO), sidecar_pb2.REFUSAL_REASON_ORDER_STATE)
        await placed(rig, TWO)
        for _ in range(REFUSED_MOST):
            await polled(rig)
        assert rig.trader.shown.refused == 1 and rig.trader.shown.unanswered == 0

    run(work())


def test_an_orders_reports_never_overtake_its_fill() -> None:
    """A partial fill not answered, then the rest cancelled and a second
    fill: each is reported after it, in OANDA's order."""
    recorder = Recorder("oanda")

    async def work() -> None:
        rig = TradeRig(recorder)
        book = Book(rig)
        await rig.started()
        await placed(rig, ONE, quantity=f"{synthetic.WORKS}")
        (order,) = rig.venue.orders()
        text = rig.venue._clock.text
        filled = []
        for units in ("3000", "2000"):
            filled += [rig.venue._add(
                "ORDER_FILL", text(), orderID=order["id"], clientOrderID=ONE,
                instrument="EUR_USD", units=units, fullVWAP="1.08000", price="1.08000",
            )["id"]]  # fmt: skip
        rig.venue._add("ORDER_CANCEL", text(), orderID=order["id"], clientOrderID=ONE,
                       reason="CLIENT_REQUEST")  # fmt: skip
        book.lost["ReportExecution"] = every
        await polled(rig)
        await polled(rig)
        asked = {p.venue_execution_id for p in recorder.on("ReportExecution")}
        assert asked == {execution_id(ACCOUNT, filled[0])}, "the second fill waits"
        cancelled = ops.PLACEMENT_EVENT_CANCELLED
        assert all(p.event != cancelled for p in recorder.on("ReportPlacement"))
        book.lost.clear()
        await polled(rig)
        await polled(rig)

    run(work())
    told = [s for s in recorder.sent if s.row in ("ReportExecution", "ReportPlacement")]
    assert told[-1].row == "ReportPlacement"
    assert told[-1].params.event == ops.PLACEMENT_EVENT_CANCELLED
    assert told[-2].row == "ReportExecution"


@pytest.mark.parametrize("dated", [True, False])
def test_a_changes_answer_is_reported_at_once_and_never_again(dated: bool) -> None:
    """While a part's fill waits, unanswered or with no value date, a replace
    OANDA takes and one it refuses are each told as they are answered; one
    the book does not answer is not sent again."""
    recorder = Recorder("oanda")
    dates: dict[str, Any] = {"read": spot_of}

    def told() -> list[int]:
        return events(recorder)[1:]

    async def work() -> None:
        rig = TradeRig(recorder, dates=lambda p: dates["read"](p))
        book = Book(rig)
        await rig.started()
        await placed(rig, ONE, quantity="1003000")
        partly_filled(rig)
        if dated:
            book.lost["ReportExecution"] = every
        else:
            dates["read"] = lambda _: not_held()
        await polled(rig)
        await rig.hear(replacing(rig))
        assert told() == [ops.PLACEMENT_EVENT_REPLACED]
        kept = [each["type"] for each in rig.kept["waiting"].value]
        assert kept == ["ORDER_FILL", "ORDER_CANCEL"], "OANDA's own transactions alone"

        def lost(params: Any) -> Any:
            raise CallFailed("ReportPlacement", "timeout", "no answer in its time")

        recorder.answer("ReportPlacement", lost)
        refused = replacing(rig, "CRQ-2", quantity=decimal(f"{synthetic.REJECTED + 3000}"))
        with contextlib.suppress(CallFailed):
            await rig.hear(refused)
        recorder.answer("ReportPlacement", lambda _: ops.ReportPlacementResult())
        book.lost.clear()
        dates["read"] = spot_of
        for _ in range(3):
            await polled(rig)
        assert told() == [ops.PLACEMENT_EVENT_REPLACED, ops.PLACEMENT_EVENT_REJECTED]
        assert rig.kept["waiting"].value == [] and book.fills() == [ONE]

    run(work())


def test_what_waits_is_bounded_and_the_rest_is_left_at_oanda(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(trading, "KEPT_MOST", 2, raising=False)

    async def work() -> None:
        rig = TradeRig(Recorder("oanda"))
        book = Book(rig)
        await rig.started()
        book.lost["ReportExecution"] = every
        for _ in range(4):
            rig.venue.in_the_app("EUR_USD", Decimal(1000))
        for _ in range(4):
            await polled(rig)
        assert len(rig.kept["waiting"].value) == 2 and rig.trader.shown.full
        book.lost.clear()
        for _ in range(3):
            await polled(rig)
        assert len(book.fills()) == 4 and not rig.trader.shown.full
        assert rig.kept["waiting"].value == []

    run(work())


# ── F6: financing ───────────────────────────────────────────────────────────


def test_a_charge_not_answered_is_booked_once_and_its_roll_names_it() -> None:
    recorder = Recorder("oanda")

    async def work() -> None:
        rig = TradeRig(recorder)
        book = Book(rig)
        await rig.started()
        await placed(rig, ONE)
        await placed(rig, TWO)
        await polled(rig)
        book.lost["ReportCharge"] = of(ONE)
        rig.venue.roll()
        await polled(rig)
        await polled(rig)
        assert sorted(book.charges()) == [ONE, TWO], "the other's is charged meanwhile"
        book.lost.clear()
        await polled(rig)
        assert sorted(book.charges()) == [ONE, TWO], "booked once"
        asked = sends(recorder, "ReportCharge", ONE)
        assert len(asked) > 1 and len(set(asked)) == 1
        (rolled,) = book.recorded["ReportValueDateRoll"]
        assert len(rolled.charge_ids) == 2

    run(work())


def test_a_charge_not_answered_is_booked_once_after_a_restart() -> None:
    async def work() -> None:
        rig = TradeRig(Recorder("oanda"))
        book = Book(rig)
        await rig.started()
        await placed(rig, ONE)
        await polled(rig)
        book.lost["ReportCharge"] = every
        rig.venue.roll()
        await polled(rig)
        book.lost.clear()
        await restarted(rig, placement(ONE, filled=True))
        await polled(rig)
        assert book.charges() == [ONE]

    run(work())


def test_a_charge_repeated_after_an_accept_is_booked_once() -> None:
    recorder = Recorder("oanda")

    async def work() -> None:
        rig = TradeRig(recorder)
        book = Book(rig)
        await rig.started()
        order_id = rig.venue.in_the_app("EUR_USD", Decimal(2000))
        await polled(rig)
        rig.venue.roll()
        await polled(rig)
        book.lost["ReportCharge"] = of(ACC)
        made = placement(ACC, venue_order_id=order_id, filled=True)
        rig.holds(made)
        with contextlib.suppress(CallFailed):
            await rig.hear(made)
        await polled(rig)
        book.lost.clear()
        await restarted(rig, made)
        await polled(rig)
        assert book.charges() == ["", ACC]
        keys = [p.idempotency_key for p in book.recorded["ReportCharge"]]
        assert len(set(keys)) == 2 and all(keys)
        (rolled,) = book.recorded["ReportValueDateRoll"]
        assert list(rolled.charge_ids) == ["CHG-1"]

    run(work())


def test_a_charge_refused_for_good_stops_nothing_but_itself_and_is_shown() -> None:
    async def work() -> None:
        rig = TradeRig(Recorder("oanda"))
        book = Book(rig)
        await rig.started()
        await placed(rig, ONE)
        await placed(rig, TWO)
        await polled(rig)
        reason = sidecar_pb2.REFUSAL_REASON_ORDER_STATE
        book.refused["ReportCharge"] = (of(ONE), reason)
        rig.venue.roll()
        for _ in range(REFUSED_MOST):
            await polled(rig)
        assert book.charges() == [TWO]
        assert rig.trader.shown.refused == 1 and rig.trader.shown.unanswered == 0
        (rolled,) = book.recorded["ReportValueDateRoll"]
        assert len(rolled.charge_ids) == 1, "the roll goes on, naming what is booked"

    run(work())


def test_a_roll_not_answered_stops_nothing_and_is_recorded_once() -> None:
    async def work() -> None:
        rig = TradeRig(Recorder("oanda"))
        book = Book(rig)
        await rig.started()
        await placed(rig, ONE)
        await polled(rig)
        book.lost["ReportValueDateRoll"] = every
        rig.venue.roll()
        await polled(rig)
        await placed(rig, TWO)
        await polled(rig)
        assert book.fills() == [ONE, TWO]
        book.lost.clear()
        await polled(rig)
        await polled(rig)
        rolled = [
            r for r in book.recorded["ReportValueDateRoll"]
            if r.idempotency_key.startswith("roll:")
        ]  # fmt: skip
        assert len(rolled) == 1

    run(work())


# ── What must hold ──────────────────────────────────────────────────────────


def test_a_fills_id_is_oandas_own_under_the_accounts_prefix() -> None:
    """The book finds an old fill by its ID under a new key: another ID, or
    another source of it, would book every old fill again."""
    recorder = Recorder("oanda")

    async def work() -> None:
        rig = TradeRig(recorder)
        Book(rig)
        await rig.started()
        await placed(rig, ONE)
        rig.venue.in_the_app("EUR_USD", Decimal(2000))
        await polled(rig)
        filled = [t["id"] for t in rig.venue.transactions() if t["type"] == "ORDER_FILL"]
        sent = recorder.on("ReportExecution")
        assert [p.venue_execution_id for p in sent] == [f"{ACCOUNT}:{i}" for i in filled[-2:]]
        assert {p.execution_id_source for p in sent} == {ops.EXECUTION_ID_SOURCE_VENUE}
        final = ops.FINALITY_LEVEL_FINAL
        assert [p.idempotency_key for p in sent] == [
            f"fill:{final}:{p.venue_execution_id}" for p in sent
        ]

    run(work())


def test_an_0_11_1_folder_with_a_fill_and_a_roll_waiting_is_read_as_it_is(
    tmp_path: Path,
) -> None:
    dates: dict[str, Any] = {"read": lambda _: not_held()}

    async def work() -> None:
        rig = TradeRig(Recorder("oanda"), storage=tmp_path, dates=lambda p: dates["read"](p))
        book = Book(rig)
        await rig.started()
        await placed(rig, ONE)
        await polled(rig)
        assert [f["type"] for f in rig.kept["waiting"].value] == ["ORDER_FILL"]
        asked = tmp_path / "state" / "asked.json"
        if asked.exists():
            asked.unlink()
        dates["read"] = spot_of
        await restarted(rig, placement(ONE, state=ops.PLACEMENT_STATE_SENT))
        await polled(rig)
        assert book.fills() == [ONE] and rig.kept["waiting"].value == []

    run(work())


# ── A stop, and what follows it ─────────────────────────────────────────────


class Stopped(BaseException):
    """The process stopped: nothing after it runs."""


def stops(book: Book, row: str, after: int) -> None:
    """The process stops once the book recorded `after` more acts on `row`,
    before it hears the answer."""
    recorded, ends = book.recorded[row], len(book.recorded[row]) + after

    def stopping(_: Any) -> bool:
        if len(recorded) >= ends:
            book.lost.pop(row)
            raise Stopped
        return False

    book.lost[row] = stopping


def test_a_stop_during_an_accept_loses_no_charge_and_no_roll() -> None:
    async def work() -> None:
        rig = TradeRig(Recorder("oanda"))
        book = Book(rig)
        await rig.started()
        order_id = rig.venue.in_the_app("EUR_USD", Decimal(2000))
        await polled(rig)
        for _ in range(3):
            rig.venue.roll()
            await polled(rig)
        made = placement(ACC, venue_order_id=order_id, filled=True)
        rig.holds(made)
        stops(book, "ReportCharge", 2)
        with pytest.raises(Stopped):
            await rig.hear(made)
        await restarted(rig, made)
        await polled(rig)
        await polled(rig)
        assert book.charges().count(ACC) == 3
        (rolled,) = book.recorded["ReportValueDateRoll"]
        assert len(rolled.charge_ids) == 3

    run(work())


# ── A refused fill, and other trades' financing ─────────────────────────────

SOURCE_CHANGED = sidecar_pb2.REFUSAL_REASON_EXECUTION_ID_SOURCE_CHANGED


def trade_of(rig: TradeRig) -> str:
    """The trade the account's last fill opened."""
    fills = [t for t in rig.venue.transactions() if t["type"] == "ORDER_FILL"]
    return str(fills[-1]["tradeOpened"]["tradeID"])


def test_a_refused_fill_still_charges_the_trades_in_the_book_it_closes() -> None:
    async def work() -> None:
        rig = TradeRig(Recorder("oanda"))
        book = Book(rig)
        await rig.started()
        await placed(rig, ONE)
        await polled(rig)
        one = trade_of(rig)
        book.refused["ReportExecution"] = (of(TWO), SOURCE_CHANGED)
        await placed(rig, TWO)
        await polled(rig)
        two = trade_of(rig)
        assert one != two
        book.refused["ReportExecution"] = (of(""), SOURCE_CHANGED)
        closed = [{"tradeID": t, "units": "-10000", "financing": "-0.25"} for t in (one, two)]
        rig.venue._add(
            "ORDER_FILL", rig.venue._clock.text(), orderID="9000", instrument="EUR_USD",
            units="-20000", fullVWAP="1.08000", price="1.08000", tradesClosed=closed,
        )  # fmt: skip
        await polled(rig)
        assert book.charges() == [ONE], "the trade in the book is charged"
        shown = rig.trader.shown
        assert shown.refused == 3, "both fills, and the financing of the one not in the book"
        assert shown.unanswered == 0

    run(work())


@pytest.mark.parametrize("outside", [False, True])
def test_the_financing_of_a_refused_fills_trade_is_shown(outside: bool) -> None:
    """Held while the fill waited for its value date, and each later day's."""
    dates: dict[str, Any] = {"read": lambda _: not_held()}

    async def work() -> None:
        rig = TradeRig(Recorder("oanda"), dates=lambda p: dates["read"](p))
        book = Book(rig)
        await rig.started()
        if outside:
            rig.venue.in_the_app("EUR_USD", Decimal(2000))
        else:
            await placed(rig, ONE)
        await polled(rig)
        trade = trade_of(rig)
        rig.venue.roll()
        await polled(rig)
        dates["read"] = spot_of
        book.refused["ReportExecution"] = (every, SOURCE_CHANGED)
        await polled(rig)
        assert rig.trader.shown.refused == 2, "the fill, and the financing held for it"
        await restarted(rig)
        rig.venue.roll()
        await polled(rig)
        assert rig.trader.shown.refused == 3, "and the next day's"
        assert f":{trade}" in rig.trader.shown.refused_last
        assert book.charges() == []

    run(work())


# ── Two accounts, whose transactions bear the same IDs ──────────────────────

OTHER = ACCOUNT[:-1] + "9"


class OtherAccount(synthetic.SyntheticOanda):
    """Another account's OANDA: its transactions numbered as the first's."""

    def _check(self, account_id: str, asked: str) -> None:
        assert account_id == OTHER, asked

    async def transactions_since(self, account_id: str, since_id: str) -> tuple[list[Any], str]:
        found, last = await super().transactions_since(account_id, since_id)
        return [{**each, "accountID": OTHER} for each in found], last


def in_use(rig: TradeRig, account: str, venue: Any) -> None:
    """The account an admin chose, the same process going on."""
    rig.trader._connection = lambda: Connection(
        connection_id=f"synthetic:{account}",
        account_id=account,
        environment="synthetic",
        venue=venue,
        synthetic=True,
        trading=True,
    )


def test_two_accounts_equal_transactions_are_told_apart(tmp_path: Path) -> None:
    async def work() -> None:
        rig = TradeRig(Recorder("oanda"))
        book = Book(rig)
        await rig.started()
        other = OtherAccount(rig.clock, synthetic.state_file(tmp_path))
        in_use(rig, OTHER, other)
        await polled(rig)
        in_use(rig, ACCOUNT, rig.venue)
        book.lost["ReportExecution"] = every
        order_id = rig.venue.in_the_app("EUR_USD", Decimal(2000))
        await polled(rig)
        first = rig.venue.transactions()[-1]["id"]
        book.lost.clear()
        in_use(rig, OTHER, other)
        assert other.in_the_app("EUR_USD", Decimal(3000)) == order_id
        assert other.transactions()[-1]["id"] == first
        again = other._add(
            "ORDER_FILL", other._clock.text(), orderID=order_id, instrument="EUR_USD",
            units="1000", fullVWAP="1.08000", price="1.08000",
        )["id"]  # fmt: skip
        await polled(rig)
        booked = [p.venue_execution_id for p in book.recorded["ReportExecution"]]
        assert booked[1:] == [execution_id(OTHER, first), execution_id(OTHER, again)]
        assert len(rig.kept["waiting"].value) == 1, "the first account's waits for its return"
        in_use(rig, ACCOUNT, rig.venue)
        await polled(rig)
        assert rig.kept["waiting"].value == [] and len(book.fills()) == 3

    run(work())


def test_one_accounts_leftovers_do_not_fill_anothers_bound(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(trading, "KEPT_MOST", 2)

    async def work() -> None:
        rig = TradeRig(Recorder("oanda"))
        book = Book(rig)
        await rig.started()
        other = OtherAccount(rig.clock, synthetic.state_file(tmp_path))
        in_use(rig, OTHER, other)
        await polled(rig)
        in_use(rig, ACCOUNT, rig.venue)
        book.lost["ReportExecution"] = every
        for _ in range(2):
            rig.venue.in_the_app("EUR_USD", Decimal(2000))
        await polled(rig)
        assert rig.trader.shown.full
        book.lost.clear()
        in_use(rig, OTHER, other)
        other.in_the_app("EUR_USD", Decimal(3000))
        await polled(rig)
        assert not rig.trader.shown.full
        assert book.recorded["ReportExecution"][-1].venue_account_code == OTHER

    run(work())


def test_what_0_11_1_kept_naming_no_account_is_read(tmp_path: Path) -> None:
    dates: dict[str, Any] = {"read": lambda _: not_held()}

    async def work() -> None:
        rig = TradeRig(Recorder("oanda"), storage=tmp_path, dates=lambda p: dates["read"](p))
        book = Book(rig)
        await rig.started()
        rig.venue.in_the_app("EUR_USD", Decimal(2000))
        await polled(rig)
        (kept,) = rig.kept["waiting"].value
        del kept["accountID"]
        rig.kept["waiting"].save()
        dates["read"] = spot_of
        await restarted(rig)
        await polled(rig)
        filled = execution_id(ACCOUNT, str(kept["id"]))
        assert [p.venue_execution_id for p in book.recorded["ReportExecution"]] == [filled]
        assert rig.kept["waiting"].value == []

    run(work())


# ── What one act may hold a stop up by ──────────────────────────────────────


def test_after_three_sends_without_an_answer_the_rest_are_kept_unsent() -> None:
    recorder = Recorder("oanda")

    async def work() -> None:
        rig = TradeRig(recorder)
        book = Book(rig)
        await rig.started()
        await placed(rig, ONE)
        for _ in range(19):
            rig.venue.in_the_app("EUR_USD", Decimal(1000))
        await polled(rig)
        assert len(book.fills()) == 20
        book.lost["ReportCharge"] = every
        rig.venue.roll()
        # One act under the lock: the financing is read as a placement is heard.
        await rig.hear(placement(ONE, filled=True))
        assert len(recorder.on("ReportCharge")) == trading.UNHEARD_MOST
        assert len(rig.trader._asked.charges) == 20, "each kept"
        for _ in range(3):
            before = len(recorder.on("ReportCharge"))
            await polled(rig)
            assert len(recorder.on("ReportCharge")) - before <= trading.UNHEARD_MOST
        assert rig.trader.shown.unanswered == 20, "and shown"
        book.lost.clear()
        await polled(rig)
        await polled(rig)
        assert len(book.charges()) == 20 and rig.trader.shown.unanswered == 0

    run(work())


def test_a_date_read_that_does_not_answer_is_asked_three_times_at_most() -> None:
    asked: list[Any] = []

    def silent(params: Any) -> Any:
        asked.append(params)
        raise CallFailed("ComputeDate", "timeout", "no answer in its time")

    async def work() -> None:
        rig = TradeRig(Recorder("oanda"), dates=silent)
        Book(rig)
        await rig.started()
        for _ in range(9):
            rig.venue.in_the_app("EUR_USD", Decimal(1000))
        await rig.hear(placement(ONE, filled=True))
        assert len(asked) == trading.UNHEARD_MOST

    run(work())


def partly_filled(rig: TradeRig, units: str | None = "3000") -> None:
    """A part of ONE's order filled at OANDA."""
    order = rig.venue.orders()[0]
    stated = {} if units is None else {"units": units}
    rig.venue._add(
        "ORDER_FILL", rig.venue._clock.text(), orderID=order["id"], clientOrderID=ONE,
        instrument="EUR_USD", fullVWAP="1.08000", price="1.08000", **stated,
    )  # fmt: skip


def replacing(rig: TradeRig, crq: str = "CRQ-1", **change: Any) -> ops.Placement:
    """ONE as the book holds it, working, with a replace asked for."""
    held = placement(
        ONE,
        quantity="1003000",
        state=ops.PLACEMENT_STATE_WORKING,
        venue_order_id=rig.venue.orders()[0]["id"],
    )
    change = change or {"limit_price": money("1.07500")}
    return asking(held, ops.PLACEMENT_CHANGE_KIND_REPLACE, crq=crq, **change)


def events(recorder: Recorder) -> list[int]:
    return [p.event for p in recorder.on("ReportPlacement")]


def test_a_retry_of_many_waiting_fills_takes_no_time_to_speak_of(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """400 fills of a pair with no value date: every one is asked again."""
    asked: list[Any] = []

    def undated(params: Any) -> Any:
        asked.append(params)
        return not_held()

    monkeypatch.setattr(trading, "HOLD_SECONDS", 1e9, raising=False)  # one hold does all

    async def work() -> None:
        rig = TradeRig(Recorder("oanda"), dates=undated)
        await rig.started()
        for _ in range(400):
            rig.venue.in_the_app("EUR_USD", Decimal(1000))
        await polled(rig)
        asked.clear()
        began = time.process_time()
        await polled(rig)
        assert len(asked) == 400
        assert time.process_time() - began < 1
        assert rig.trader.shown.waiting == 400

    run(work())


def test_slow_reads_of_the_book_let_a_stop_in_after_a_second_and_pass_none_by(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fills taken outside whose answer was lost each read the whole book: a
    second's worth is done, a stop heard meanwhile comes next, then the rest."""
    recorder = Recorder("oanda")
    clock, held = [0.0], [0.0]
    did: list[str] = []
    due: list[str] = []
    monkeypatch.setattr(trading, "monotonic", lambda: clock[0], raising=False)
    slow = 0.4

    async def work() -> None:
        rig = TradeRig(recorder)
        book = Book(rig)
        await rig.started()
        await placed(rig, ONE, quantity=f"{synthetic.WORKS}")
        book.lost["ReportExecution"] = every
        for _ in range(9):
            rig.venue.in_the_app("EUR_USD", Decimal(1000))
        for _ in range(4):
            await polled(rig)
        assert len(rig.trader._asked.fills) == 9
        book.lost.clear()
        due.extend(sorted(rig.trader._asked.fills, key=lambda each: rig.trader._tried[each]))
        turn, cancel = rig.trader._turn, rig.venue.cancel
        stops: list[asyncio.Task[None]] = []

        @contextlib.asynccontextmanager
        async def timed() -> Any:
            async with turn():
                began = clock[0]
                yield
                held.append(clock[0] - began)

        def read(params: Any) -> Any:
            clock[0] += slow
            return rig._listed(params)

        def reported(params: Any) -> Any:
            did.append(params.venue_execution_id)
            if not stops:
                stop = rig.instruct(ops.TRADING_INSTRUCTION_VALUE_STOP)
                stops.append(asyncio.create_task(stop))
            return ops.ReportExecutionResult()

        async def cancelled(*of: Any) -> Any:
            did.append("stop")
            return await cancel(*of)

        monkeypatch.setattr(rig.trader, "_turn", timed)
        monkeypatch.setattr(rig.venue, "cancel", cancelled)
        recorder.answer("ListOrders", read)
        recorder.answer("ReportExecution", reported)
        await polled(rig)
        await asyncio.gather(*stops)
        assert rig.trader._asked.fills == {}, "each is done with in the one poll"

    run(work())
    assert clock[0] > 9 * slow and max(held) <= trading.HOLD_SECONDS + slow
    assert did.index("stop") <= 3, "after a second's worth"
    did.remove("stop")
    assert did == due, "each once, the least lately tried first"


def test_a_poll_whose_holds_do_one_report_each_leaves_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Transactions, waiting fills and rolls all go on at the next hold."""
    monkeypatch.setattr(trading, "HOLD_SECONDS", 0)
    dates: dict[str, Any] = {"read": spot_of}

    async def work() -> None:
        rig = TradeRig(Recorder("oanda"), dates=lambda p: dates["read"](p))
        book = Book(rig)
        await rig.started()
        await placed(rig, ONE)
        await placed(rig, TWO)
        await polled(rig)
        dates["read"] = lambda _: not_held()
        for _ in range(5):
            rig.venue.in_the_app("EUR_USD", Decimal(1000))
        rig.venue.roll()
        take, turn, taken = rig.trader.take, rig.trader._turn, [0]

        def held() -> Any:
            taken.append(0)
            return turn()

        async def counted(*transaction: Any) -> None:
            taken[-1] += 1
            await take(*transaction)

        monkeypatch.setattr(rig.trader, "_turn", held)
        monkeypatch.setattr(rig.trader, "take", counted)
        await polled(rig)
        assert max(taken) == 1 and sum(taken) > 5
        assert rig.trader.shown.waiting == 6, "five fills and the pair's roll"
        dates["read"] = spot_of
        await polled(rig)
        assert len(book.fills()) == 7 and len(book.charges()) == 7
        assert len(book.recorded["ReportValueDateRoll"]) == 1
        assert rig.trader.shown.waiting == rig.trader.shown.unanswered == 0

    run(work())


def test_a_charge_a_retried_fill_makes_is_not_overtaken_by_its_orders_next() -> None:
    """Outside, a fill closes ONE's trade; ONE's next part follows. Both wait
    for a date, then the charge the first makes on ONE is not answered."""
    dates: dict[str, Any] = {"read": spot_of}

    async def work() -> None:
        rig = TradeRig(Recorder("oanda"), dates=lambda p: dates["read"](p))
        book = Book(rig)
        await rig.started()
        await placed(rig, ONE)
        await polled(rig)
        dates["read"] = lambda _: not_held()
        closed = [{"tradeID": trade_of(rig), "units": "-10000", "financing": "-0.25"}]
        rig.venue._add(
            "ORDER_FILL", rig.venue._clock.text(), orderID="9000", instrument="EUR_USD",
            units="-10000", fullVWAP="1.08000", price="1.08000", tradesClosed=closed,
        )  # fmt: skip
        partly_filled(rig)
        await polled(rig)
        dates["read"] = spot_of
        book.lost["ReportCharge"] = every
        await polled(rig)
        assert book.fills() == [ONE, ""] and book.charges() == [ONE]
        book.lost.clear()
        await polled(rig)
        assert book.fills() == [ONE, "", ONE] and book.charges() == [ONE]

    run(work())


# ── A replacement's quantity ────────────────────────────────────────────────


@pytest.mark.parametrize("how", ["unanswered", "no value date", "refused", "restarted"])
def test_a_replacement_leaves_out_what_is_filled_and_not_in_the_book(how: str) -> None:
    dates: dict[str, Any] = {"read": spot_of}

    async def work() -> None:
        rig = TradeRig(Recorder("oanda"), dates=lambda p: dates["read"](p))
        book = Book(rig)
        await rig.started()
        await placed(rig, ONE, quantity="1003000")
        partly_filled(rig)
        if how == "no value date":
            dates["read"] = lambda _: not_held()
        elif how == "refused":
            book.refused["ReportExecution"] = (every, SOURCE_CHANGED)
        else:
            book.lost["ReportExecution"] = every
        asked = replacing(rig)
        if how == "restarted":
            await polled(rig)
            await restarted(rig, asked)
        else:
            rig.holds(asked)
            await rig.hear(asked)
        _, new = rig.venue.orders()
        assert Decimal(new["units"]) == 1_000_000

    run(work())


@pytest.mark.parametrize("how", ["unread", "no units"])
def test_a_replace_waits_while_what_is_filled_is_not_known(
    how: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    dates: dict[str, Any] = {"read": spot_of}

    async def work() -> None:
        rig = TradeRig(Recorder("oanda"), dates=lambda p: dates["read"](p))
        book = Book(rig)
        await rig.started()
        await placed(rig, ONE, quantity="1003000")
        if how == "unread":
            monkeypatch.setattr(trading, "KEPT_MOST", 1)
            book.lost["ReportExecution"] = every
            rig.venue.in_the_app("EUR_USD", Decimal(2000))
            partly_filled(rig)
        else:
            book.lost["ReportExecution"] = every
            partly_filled(rig)
            partly_filled(rig, None)
        await polled(rig)
        asked = replacing(rig)
        rig.holds(asked)
        await rig.hear(asked)
        await polled(rig)
        assert sum(o["state"] == "PENDING" for o in rig.venue.orders()) == 1
        assert not any(o.get("replacesOrderID") for o in rig.venue.orders())
        assert rig.trader.shown.replaces_waiting == 1, "and says so"
        book.lost.clear()
        for _ in range(3):
            await polled(rig)
        new = [o for o in rig.venue.orders() if o["state"] == "PENDING"]
        assert [Decimal(o["units"]) for o in new] == [Decimal(1_000_000)]
        assert rig.trader.shown.replaces_waiting == 0

    run(work())


def test_a_replace_waits_where_the_reading_before_it_stops() -> None:
    """Another order's end, read before the replace is sent, is not answered:
    the replace is kept, shown at once, and sent at the next poll."""
    recorder = Recorder("oanda")
    dead = [True]

    def reported(params: Any) -> Any:
        if dead and params.event == ops.PLACEMENT_EVENT_CANCELLED:
            raise CallFailed("ReportPlacement", "timeout", "no answer in its time")
        return ops.ReportPlacementResult()

    async def work() -> None:
        rig = TradeRig(recorder)
        Book(rig)
        recorder.answer("ReportPlacement", reported)
        await rig.started()
        await placed(rig, ONE, quantity="1003000")
        await placed(rig, TWO, quantity="1003000")
        await rig.venue.cancel(ACCOUNT, rig.venue.orders()[1]["id"])
        asked = replacing(rig)
        rig.holds(asked)
        with contextlib.suppress(CallFailed):
            await rig.hear(asked)
        assert len(rig.venue.orders()) == 2, "nothing is sent"
        assert rig.trader.shown.replaces_waiting == 1, "and says so"
        dead.clear()
        await polled(rig)
        new = [o for o in rig.venue.orders() if o["state"] == "PENDING"]
        assert [Decimal(o["units"]) for o in new] == [Decimal(1_003_000)]
        assert events(recorder)[-1] == ops.PLACEMENT_EVENT_REPLACED
        assert rig.trader.shown.replaces_waiting == 0

    run(work())


# ── A stop at every step ────────────────────────────────────────────────────


class Steps:
    """The process stopped at its `at`-th step, once: a file written, or an
    act the book recorded whose answer is not heard."""

    def __init__(self, at: int) -> None:
        self.at, self.taken, self.on = at, 0, False

    def __call__(self, _: Any = None) -> bool:
        if self.on:
            self.taken += 1
            if self.taken == self.at:
                self.on = False
                raise Stopped
        return False


async def _an_accept(rig: TradeRig, book: Book) -> None:
    """A fill of its own and one from OANDA's app, a roll, the accept of the
    second, another roll, and a fill closing the first's trade."""
    held = placement(ONE)
    rig.holds(held)
    await rig.hear(held)
    order_id = rig.venue.in_the_app("EUR_USD", Decimal(2000))
    await rig.trader.poll()
    trade = trade_of(rig)
    rig.venue.roll()
    await rig.trader.poll()
    made = placement(ACC, venue_order_id=order_id, filled=True)
    rig.holds(placement(ONE, filled=True), made)
    await rig.hear(made)
    rig.venue.roll()
    await rig.trader.poll()
    rig.venue._add(
        "ORDER_FILL", rig.venue._clock.text(), orderID="9000", instrument="EUR_USD",
        units="-2000", fullVWAP="1.08000", price="1.08000",
        tradesClosed=[{"tradeID": trade, "units": "-2000", "financing": "-0.25"}],
    )  # fmt: skip
    await rig.trader.poll()


async def _a_refused_fill(rig: TradeRig, book: Book) -> None:
    """A fill the book refuses, which closed another's trade, and a roll."""
    held = placement(ONE)
    rig.holds(held)
    await rig.hear(held)
    await rig.trader.poll()
    trade = trade_of(rig)
    book.refused["ReportExecution"] = (of(""), SOURCE_CHANGED)
    rig.venue._add(
        "ORDER_FILL", rig.venue._clock.text(), orderID="9000", instrument="EUR_USD",
        units="-2000", fullVWAP="1.08000", price="1.08000",
        tradesClosed=[{"tradeID": trade, "units": "-2000", "financing": "-0.25"}],
        tradeOpened={"tradeID": "9001", "units": "-1"},
    )  # fmt: skip
    await rig.trader.poll()
    rig.venue._add(
        "DAILY_FINANCING", rig.venue._clock.text(), positionFinancings=[{
            "instrument": "EUR_USD", "financing": "-0.5", "openTradeFinancings": [
                {"tradeID": trade, "financing": "-0.25"},
                {"tradeID": "9001", "financing": "-0.25"},
            ],
        }],
    )  # fmt: skip
    await rig.trader.poll()


def _booked(book: Book, rig: TradeRig) -> dict[str, Any]:
    """What the book holds, and what the plugin's files keep for later. An
    order's acknowledgement carries no key, so it is left out."""
    rolling = rig.kept["rolling"].value
    return {
        **{
            row: sorted(p.idempotency_key for p in acts if p.idempotency_key)
            for row, acts in book.recorded.items()
        },
        "rolled": sorted(
            (r.from_value_date, r.to_value_date, len(r.charge_ids))
            for r in book.recorded["ReportValueDateRoll"]
        ),
        "refused": sorted(each["key"] for each in rig.trader._asked.refused),
        "count": rig.trader._asked.refused_count,
        "left": [
            rig.kept["waiting"].value,
            rig.trader._asked.fills,
            rig.trader._asked.charges,
            rolling.get("waiting_rolls") or [],
        ],
        "dates": {k: v["dates"] for k, v in (rolling.get("pairs") or {}).items()},
    }


@pytest.mark.parametrize("scene", [_an_accept, _a_refused_fill])
def test_a_stop_at_any_step_loses_nothing_and_doubles_nothing(
    scene: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    steps = Steps(0)
    saved = Kept.save

    def save(self: Kept) -> None:
        saved(self)
        steps()

    monkeypatch.setattr(Kept, "save", save)

    async def played(at: int) -> dict[str, Any]:
        nonlocal steps
        steps = Steps(at)
        rig = TradeRig(Recorder("oanda"))
        book = Book(rig)
        book.lost = dict.fromkeys(
            ("ReportExecution", "ReportCharge", "ReportValueDateRoll"), steps
        )
        await rig.started()
        hears = rig.hear

        async def again(act: Callable[[], Any]) -> None:
            """An act, and where the process stops in it, a new process."""
            try:
                await act()
            except Stopped:
                rig.trader = rig.make()
                await rig.trader.start()
                await rig.trader.poll()

        async def hear(*held: ops.Placement) -> None:
            await again(lambda: hears(*held))

        monkeypatch.setattr(rig, "hear", hear)
        making = rig.make

        def polls(trader: Any) -> Any:
            poll = trader.poll
            trader.poll = lambda: again(poll)
            return trader

        rig.make = lambda: polls(making())  # type: ignore[method-assign]
        polls(rig.trader)
        steps.on = True
        await scene(rig, book)
        taken, steps.on = steps.taken, False
        for _ in range(3):
            await rig.trader.poll()
        return {**_booked(book, rig), "steps": taken}

    whole = asyncio.run(played(0))
    assert whole["left"] == [[], {}, {}, []] and whole.pop("steps") > 10
    count = 0
    for at in range(1, 200):
        stopped = asyncio.run(played(at))
        if stopped.pop("steps") < at:
            break
        count = at
        assert stopped == whole, f"stopped at step {at}"
    assert count > 10


def test_a_fill_is_moved_by_a_roll_once_where_the_plugin_stopped_before_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stopped at each step of a fill's report, and OANDA rolls its pair
    before the plugin is started again: its lines are moved once."""
    steps = Steps(0)
    saved = Kept.save

    def save(self: Kept) -> None:
        saved(self)
        steps()

    monkeypatch.setattr(Kept, "save", save)

    async def played(at: int) -> bool:
        nonlocal steps
        steps = Steps(at)
        dates: dict[str, Any] = {"read": lambda _: not_held()}
        rig = TradeRig(Recorder("oanda"), dates=lambda p: dates["read"](p))
        book = Book(rig)
        await rig.started()
        await placed(rig, ONE)
        await rig.trader.poll()  # the fill waits for its value date
        dates["read"] = spot_of
        steps.on = True
        stopped = False
        try:
            await rig.trader.poll()
        except Stopped:
            stopped = True
        steps.on = False
        rig.venue.roll()
        await restarted(rig, placement(ONE, filled=True))
        for _ in range(3):
            await rig.trader.poll()
        assert book.fills() == [ONE] and book.charges() == [ONE], at
        (rolled,) = book.recorded["ReportValueDateRoll"]
        (pair,) = rig.kept["rolling"].value["pairs"].values()
        assert pair["dates"] == [rolled.to_value_date], at
        return stopped

    count = 0
    while asyncio.run(played(count + 1)):
        count += 1
    assert count > 5
