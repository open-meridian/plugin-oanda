"""OANDA as a connectivity plugin (contract v23; W11.8 to W11.13, W11.20,
W11.23 to W11.25; meridian-design tasks/sdk-contract/an-fx-ccm-plugin-trades-spot),
built as SnapTrade's is.

**What it does.** It hears each placement naming its own instance, and no
other's. For each queued one it reads the placement's order from the book
(ListOrders) and the order's instrument (ResolveInstrument): a spot FX order
is an order in the base currency's cash instrument, its limit or stop price
in the quote currency (plans/an-order-reaches-a-venue-through-the-book,
"Spot FX needs nothing more"), and from contract v23 the order names the
quote currency's cash instrument (`Order.quote_currency_instrument_id`, W11.1), so a market
order, which states no price, names its pair too (W11.8). The pair is found
in the pair map (pairs.py) as OANDA quotes it, and the order sent to OANDA's
`POST /v3/accounts/{accountID}/orders` in the account the placement's venue
account code names -- OANDA's account ID, the external account custody
reports -- with the placement's ID as the order's client extension ID
(`clientExtensions.id`). Units are OANDA's signed units of the base
currency: a buy positive, a sell negative.

**Facts from the transaction stream.** OANDA states what became of an order
as transactions: the order created, filled (ORDER_FILL), cancelled
(ORDER_CANCEL), and each day's financing at the roll (DAILY_FINANCING). The
plugin follows the account's transaction stream, and on every poll reads the
transactions since the last it took (`sinceid`), so one the stream missed is
taken late, never lost; the last taken is kept in storage, so a restart
takes up where it left off.

- **Acknowledged** from OANDA's answer to the send: its create transaction,
  the order's ID as the venue order ID.
- **Rejected**: what OANDA does not offer for this account, or this plugin
  does not send (below), is rejected `unsupported` with nothing sent; what
  OANDA refused (its orderRejectTransaction) is `venue rejected`, its
  `rejectReason` as reported.
- **Fills** (ReportExecution, kind venue reported): each ORDER_FILL of one of
  its orders, quantity its units, price its `fullVWAP` in the quote
  currency, trade time OANDA's to the nanosecond, trade date OANDA's trading
  day (moments.py), its execution ID derived from the account and the fill's
  transaction ID, the same however often it is read (requirement 33), and
  its commission a fee of kind commission (`FEE_KIND_COMMISSION`, W11.11).
  **The value date** comes from the date read: `ComputeDate` with the pair's
  two cash instruments and the fill's moment (W3.20's spot inputs: the
  spot-date rule of the pair, its trade date taken through the pair's 17:00
  New York cut), sent as `computed_settlement_date` with its basis. OANDA's
  fill states no value date, so there is none beside it. Where the date read
  answers none (a rule or a calendar not held, a date outside coverage), the
  fill waits, kept in storage, and is asked again each poll: never sent with
  a guessed date.
- **Busts**: OANDA's v20 transactions have none, so none is reported.
- **Charges** (ReportCharge): each open trade's financing at a roll
  (DAILY_FINANCING's `openTradeFinancings`), and a trade's financing settled
  when it closes, of kind financing (`FEE_KIND_FINANCING`, W11.12), on the
  placement whose fill opened the trade, each its own record (ruled
  2026-10-13; decisions/031), its amount OANDA's in the account's currency,
  signed as a fee (paid positive, received negative).
- **Unknown outcomes**: a send OANDA never answered is outcome unknown,
  `request unanswered`, and is resolved by asking OANDA for the order by its
  client ID (`GET .../orders/@<placement>`), never by sending it again (the
  order-path plan's Q17). Before every send the placement is noted in
  storage, as the SDK's Trader notes it (`connectivity.Sent`, open-meridian
  0.37.0): a marker of its own, `state/sent/<placement>`, created
  exclusively, so a placement the book still holds queued after a restart
  is asked about, never sent twice, and of two pods inside a takeover's
  lapse -- the deposed holder still sending, the one that took its shard
  reading the book -- only the one that made the marker sends it. The
  `state/sent.json` an earlier release wrote whole is read, never written
  again. An order state the mapping does not know is outcome unknown,
  `venue status not mapped`, as reported.

**Its files** (open-meridian 0.37.0): what it sent, the transactions taken,
the trades, the fills waiting and the roll's state are read from storage
once the plugin registered (`open`), from the class's start: on an instance
run as shards or with a standby pod its storage is the shard's own folder,
known only then. Stopped -- its sidecar lost, or deposed -- it forgets what
it held of the book (`on_stop`), and admitted again reads its files and the
book afresh.

**A report the book does not answer** (`asked.py`). A fill is kept in the
terms of its request before it is first sent, and sent again as the same
request under the same key until the book answers, after a restart too.
Meanwhile its own order's later reports wait behind it, in OANDA's order,
and every other order goes on. IDEMPOTENCY_CONFLICT on its key is the book
holding it. One refused for good is set aside, logged and shown on
Connection. A financing charge is kept and sent the same way, its key made
from the account, OANDA's transaction, the trade and the placement, so one
repeated after an accept has its own. A value-date roll not answered waits
too, its pair's later rolls behind it, and a roll waits for the charges it
names. At most `KEPT_MOST` wait: past that, the account's later transactions
are left at OANDA, unread, until some are answered.

**The value-date roll** (contract v23, W11.25; the spot-FX plugin's Q3,
ruled 2026-10-13). A fill moves the book's two cash positions pending to the
value date the date read gives. OANDA never settles a spot position: at each
17:00 New York it rolls every open trade to the next spot date and charges
or credits its financing (its DAILY_FINANCING transaction). The plugin
reports each trade's financing first, a charge on the placement that opened
it, then, for each pair OANDA rolled, a value-date roll
(ReportValueDateRoll): the venue account code, the pair's two cash
instruments, the value date the pending lines leave, the date read's answer
for the roll's moment with its basis (never a date worked out here), the
roll's moment, the `CHG-` IDs of the pair's financing charges, and the
transaction as its raw record. The pending dates its fills and rolls left
in the book, by pair, are kept in storage (`rolling`), so it knows what each
roll moves; where the date read answers none, the roll waits, kept, and is
asked again each poll. **A catch-up roll** (approved 2026-10-13): a fill
reported after OANDA rolled its pair -- one that waited for its value date,
or a venue-originated fill its `ems` accepted later -- pends to the value
date it was recorded with, and the plugin reports a roll for it from that
date to the date read's answer for OANDA's latest roll's moment, its
financing the charges it reported at the rolls since. Whether OANDA rolled a
fill is read from the transactions' own order: a roll whose transaction
follows the fill's rolled it.

**Venue-originated fills** (contract v23, W11.11, W11.23; the order-path
plan's rulings 1 and 8 to 19, ruled 2026-10-13). OANDA's transactions show
every order on the account, those taken in OANDA's own platform or app, and
those OANDA makes itself (a stop loss, a take profit, a margin closeout),
too. A fill of an order no placement names, in a currency pair, is reported
on no placement: the venue account code, the base currency's cash
instrument, the side, OANDA's order ID as the venue order ID and its client
order ID where one was sent, with its value date as any fill's, so the book
holds it unmatched until its `ems` accepts it or answers it DK. Its trade's
financing is reported on no placement, kept unplaced. Once accepted, the
book creates a placement at filled naming OANDA's order; the plugin hears it
(PlacementChanged), reports the trade's financing charges again on it, and
a catch-up roll where OANDA rolled the trade before the accept; the trade's
later financing is charged to it. OANDA takes no execution acknowledgement,
and its catalogue says so. Only fills after the plugin first watched the
account are reported: what came before is the account's history, which
custody's statement and activity hold. A fill in an instrument that is not
a currency pair (OANDA's metals and CFDs) is not this plugin's, and is said
once and left.

**A change the `ems` asks for** (W11.9; approved 2026-10-13). The placement
carries its change requests (`Placement.change_requests`), and the plugin
tells a cancel from a replace by the request's kind. A cancel is sent to
OANDA's cancel endpoint, its ORDER_CANCEL reporting it cancelled. A replace
is sent to OANDA's replace endpoint (the order cancelled and a new one made
in its place), reported replaced with the new order's ID, its client
extension ID derived from the placement's (`<placement>.r<n>`, since a
client ID is not reused). A change OANDA refused is the placement rejected
while it works, the request ending refused (transitions row 14).

**The firm's controls.** It reads the trading instructions in force on start
and hears each change. Under a pause or a stop on All accounts, on this
instance or on a placement's account, nothing new is sent: a queued
placement is held, and sent once lifted if the book still holds it queued. A
stop cancels at OANDA at once every order it covers, reporting each cancel
as a fact naming the stop's entry (W11.9).

**Its catalogue.** On start and whenever trading is enabled, it publishes
what OANDA's order endpoint takes for its account (ReportVenueCatalogue):
market (FOK, IOC), limit and stop (GTC, GTD, day as OANDA's GFD, FOK, IOC),
none while the connection is read-only; never a strategy (OANDA has no
algorithms); and no execution acknowledgement
(`EXECUTION_ACKNOWLEDGEMENT_NONE`): OANDA's v20 API takes none. From 0.6.0
(contract v27, W11.20) its placement types: direct market access alone
(`PLACEMENT_TYPE_DMA`), none while read-only. OANDA is the counterparty to
every order, at the price it streams, so it takes no request for quote, no
algorithm, no care order and no manual one; a placement of another type is
rejected `unsupported`, nothing sent. From 0.5.0
(contract v26) it carries the environment the session reached, read from
OANDA's host (`paper` for api-fxpractice, `live` for api-fxtrade; venue.py),
the second key of the agents' demo-only guard, published again whenever it
changes.

**Its session's latency** (from 0.6.0; contract v27, the `orders` session,
REST): each call to OANDA's v20 REST its round trip, a send to OANDA's
answer its order acknowledgement, a fill's OANDA time to its reading its
fill delay, and the transaction stream's messages and heartbeats its sign
of life -- recorded on the plugin's `meridian.roles.Latency`, shown on
Connection's Sessions, not yet reported: core receives ReportLatency from
contract v28 (ruling 515).

**Tests and `make e2e` trade only with the synthetic OANDA**
(synthetic.py). Never OANDA's practice or live hosts.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time as clock
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, TypeVar

import meridian
from meridian.client import READ_DEADLINE
from meridian.operations import as_decimal
from meridian.plugin.v1 import operations_pb2 as ops
from meridian.roles import connectivity

from . import moments
from .asked import HELD, REFUSED, WAITS, Asked, outcome_of, said
from .connection import Connection
from .declared import seen_in_fill
from .kept import Kept, file_in
from .pairs import PairMap
from .raw import CANCEL, OFFERED, ORDER, PLACE, REPLACE, STREAMED, RawStore, call, failed
from .venue import Json, VenueError, as_json

log = logging.getLogger("oanda.trading")

T = TypeVar("T")

#: The session OANDA's v20 REST calls make, as its latency names it
#: (contract v27): the SDK's Trader's name for a venue's order calls.
SESSION = "orders"

#: The placement types OANDA takes (contract v27, W11.20): direct market
#: access alone -- OANDA is the counterparty to every order, at the price it
#: streams, so no request for quote, no algorithm, care or manual order.
PLACEMENT_TYPES: tuple[int, ...] = (ops.PLACEMENT_TYPE_DMA,)

POLL_SECONDS = 5
SYNTHETIC_POLL_SECONDS = 1

#: A change's answer kept among the transactions that wait.
CHANGE_ANSWERED = "CHANGE_ANSWERED"

#: The seconds the book is given to answer a report, or a read a report is
#: made with, and how many may go without an answer before one hold of the
#: lock, which a stop needs, keeps the rest unsent for the next.
BOOK_SECONDS = 10.0
UNHEARD_MOST = 3
#: Why a report waits that was kept and not sent.
NOT_SENT = "not sent yet: reports before it went unanswered"
#: The most reports kept to be sent again before no more transactions are read.
KEPT_MOST = 500
#: How often the book is read again for a placement a waiting fill names.
LOOK_AGAIN = timedelta(seconds=60)

#: The source an identifier OANDA names is stated under.
SOURCE = "oanda"

#: The schemes OANDA's words are kept in as reported.
REJECT_SCHEME = "oanda:reject-reason"
STATE_SCHEME = "oanda:order-state"
ERROR_SCHEME = "oanda:error"

#: OANDA's order types this plugin sends, with the times in force each takes
#: (OANDA's order request definitions): a market order fills or is cancelled
#: at once.
ORDER_TYPES: dict[int, str] = {
    ops.ORDER_TYPE_MARKET: "MARKET",
    ops.ORDER_TYPE_LIMIT: "LIMIT",
    ops.ORDER_TYPE_STOP: "STOP",
}
RESTING = (
    ops.TIME_IN_FORCE_GOOD_TILL_CANCELLED,
    ops.TIME_IN_FORCE_GOOD_TILL_DATE,
    ops.TIME_IN_FORCE_DAY,
    ops.TIME_IN_FORCE_FILL_OR_KILL,
    ops.TIME_IN_FORCE_IMMEDIATE_OR_CANCEL,
)
OFFERED_TIMES: dict[int, tuple[int, ...]] = {
    ops.ORDER_TYPE_MARKET: (
        ops.TIME_IN_FORCE_FILL_OR_KILL,
        ops.TIME_IN_FORCE_IMMEDIATE_OR_CANCEL,
    ),
    ops.ORDER_TYPE_LIMIT: RESTING,
    ops.ORDER_TYPE_STOP: RESTING,
}
TIMES_IN_FORCE: dict[int, str] = {
    ops.TIME_IN_FORCE_GOOD_TILL_CANCELLED: "GTC",
    ops.TIME_IN_FORCE_GOOD_TILL_DATE: "GTD",
    # A day order is OANDA's good for day (GFD).
    ops.TIME_IN_FORCE_DAY: "GFD",
    ops.TIME_IN_FORCE_FILL_OR_KILL: "FOK",
    ops.TIME_IN_FORCE_IMMEDIATE_OR_CANCEL: "IOC",
}

#: OANDA's order states, as this plugin converts them.
WORKING = frozenset({"PENDING", "TRIGGERED"})
FILLED = "FILLED"
CANCELLED = "CANCELLED"

#: An ORDER_CANCEL's reasons that end an order expired rather than cancelled.
EXPIRED_REASONS = frozenset({"TIME_IN_FORCE_EXPIRED"})
REPLACED_REASON = "CLIENT_REQUEST_REPLACED"

HOLDING = (ops.TRADING_INSTRUCTION_VALUE_PAUSE, ops.TRADING_INSTRUCTION_VALUE_STOP)

#: The fees an ORDER_FILL states, each its own Fee, by its kind: OANDA's
#: commission is the broker's (`FEE_KIND_COMMISSION`, contract v23, as FIX
#: keeps Commission (12) apart). A guaranteed stop loss's premium is no kind
#: of the contract's closed list (exchange, cancel, network, financing,
#: commission), so it is sent with the kind unspecified, as OANDA states it.
FILL_FEES: dict[str, ops.FeeKind] = {
    "commission": ops.FEE_KIND_COMMISSION,
    "guaranteedExecutionFee": ops.FEE_KIND_UNSPECIFIED,
}

#: OANDA's units' sign, as the contract's side.
BUY, SELL = ops.SIDE_BUY, ops.SIDE_SELL


def _number(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def execution_id(account_id: str, transaction_id: str) -> str:
    """A fill's execution ID: the account and OANDA's own ID of the fill's
    transaction, the same however often it is read (requirement 33)."""
    return f"{account_id}:{transaction_id}"


def replacement_client_id(placement_id: str, n: int) -> str:
    """The client extension ID of the n-th order replacing a placement's."""
    return f"{placement_id}.r{n}"


def placement_of_client(client_id: str) -> str:
    return client_id.split(".r", 1)[0]


def _opened(fill: Json) -> str:
    """The trade a fill opened, by OANDA's ID; "" for none."""
    opened = fill.get("tradeOpened")
    return str(opened.get("tradeID") or "") if isinstance(opened, dict) else ""


def _pair_key(code: str, pair: str) -> str:
    """A pair on a venue account code, as the roll's state keeps it."""
    return f"{code}|{pair}"


def _txn(transaction_id: str) -> int:
    """OANDA's transaction ID as a number: its transactions' own order."""
    try:
        return int(transaction_id)
    except ValueError:
        return 0


def _place(transaction_id: str) -> tuple[int, int]:
    """Where a report stands among OANDA's transactions: a change's answer
    kept behind one (`<transaction>+<n>`) follows it."""
    after, _, n = transaction_id.partition("+")
    return _txn(after), _txn(n)


def _charge_id(done: Any) -> str:
    """The `CHG-` ID of a charge the book placed; "" for one kept unplaced."""
    charge = getattr(done, "charge", None)
    return str(getattr(charge, "charge_id", "") or "")


def basis_of(basis: ops.DateBasis) -> meridian.DateBasis:
    """The date read's basis, as the SDK's DateBasis carries it on a fill."""
    rule = basis.rule
    return meridian.DateBasis(
        rule=meridian.DateRuleRef(kind=rule.kind, subject=rule.subject, version=rule.version),
        calendars=list(basis.calendars),
    )


def _basis_kept(basis: ops.DateBasis) -> Json:
    rule = basis.rule
    return {
        "rule": [int(rule.kind), rule.subject, rule.version],
        "calendars": [[c.calendar_id, c.version] for c in basis.calendars],
    }


def _basis_again(kept: Json) -> meridian.DateBasis:
    kind, subject, version = kept["rule"]
    return meridian.DateBasis(
        rule=meridian.DateRuleRef(kind=kind, subject=subject, version=version),
        calendars=[ops.CalendarRef(calendar_id=c, version=v) for c, v in kept["calendars"]],
    )


@dataclass
class Worked:
    """A placement OANDA holds an order for, as this plugin works it."""

    placement_id: str
    order_id: str
    code: str
    pair: str
    base_instrument: str
    quote_instrument: str
    quote: str
    quantity: Decimal
    order_ids: list[str] = field(default_factory=list)
    filled: Decimal = Decimal(0)
    executions: dict[str, str] = field(default_factory=dict)
    acknowledged: bool = False
    unknown: str = ""
    unanswered: bool = False
    ended: str = ""
    cancel_sent: bool = False
    changes: set[str] = field(default_factory=set)
    replaced: int = 0
    replacing: tuple[str, Decimal, ops.Money | None, str] | None = None
    #: A replace not sent yet: what OANDA filled of the order is not known.
    replace_waits: tuple[ops.Placement, ops.Order, ops.ChangeRequest] | None = None

    @property
    def oanda_order_id(self) -> str:
        return self.order_ids[-1] if self.order_ids else ""

    def client_ids(self) -> set[str]:
        return {self.placement_id} | {
            replacement_client_id(self.placement_id, n) for n in range(1, self.replaced + 1)
        }


@dataclass
class Shown:
    """What the Connections page shows of trading: counts and states only."""

    working: int = 0
    held: int = 0
    unknown: int = 0
    waiting: int = 0
    #: The replaces not sent yet: what OANDA filled is not known.
    replaces_waiting: int = 0
    last_poll: datetime | None = None
    error: str = ""
    #: The reports the book has not answered, since when, and why the oldest.
    unanswered: int = 0
    unanswered_since: str = ""
    unanswered_why: str = ""
    #: Whether as many are kept as may be, the later transactions unread.
    full: bool = False
    #: The reports the book refused for good, and the latest in words.
    refused: int = 0
    refused_last: str = ""


@contextlib.contextmanager
def _in_time() -> Iterator[None]:
    """Each act and read within given `BOOK_SECONDS` to be answered."""
    token = READ_DEADLINE.set(BOOK_SECONDS)
    try:
        yield
    finally:
        READ_DEADLINE.reset(token)


class Trader(connectivity.Role):
    """OANDA's connectivity work, beside its custody reads: the connectivity
    role's class (open-meridian 0.35: each role one class), its acts made on
    itself -- registered with `meridian.run`, or bound to the suite's
    `Recorder` in its tests."""

    # Its start reads the book itself: what was recorded before it started is
    # not handed it again (as its `receive(seed=False)` was).
    seed = False

    def __init__(
        self,
        connection: Callable[[], Connection | None],
        *,
        now: Callable[[], datetime],
        pairs: PairMap,
        raw: RawStore | None = None,
        secrets: Callable[[], Sequence[str]] = lambda: (),
        scope: Callable[[], meridian.AccountScope] = meridian.AccountScope,
        latency: Any = None,
        poll_seconds: Callable[[], int] = lambda: POLL_SECONDS,
    ) -> None:
        #: The plugin's `meridian.roles.Latency`, where it keeps one (contract
        #: v27): the `orders` session's round trips, order acknowledgements,
        #: fill delays and sign of life.
        self.latency = latency
        if latency is not None:
            latency.session(SESSION, "rest")
        self._connection = connection
        self._now = now
        self._pairs = pairs
        self._raw = raw
        self._secrets = secrets
        self._scope = scope
        self._poll_seconds = poll_seconds
        # Its files, held in memory until it is opened on its storage once
        # registered (`open`).
        self.open(None)
        self.instructions: dict[tuple[Any, ...], ops.TradingInstruction] = {}
        self.working: dict[str, Worked] = {}
        self.held: dict[str, ops.Placement] = {}
        self.decided: set[str] = set()
        self.outside: set[str] = set()
        self.watermark: ops.Watermark | None = None
        self.published: dict[
            str, tuple[tuple[tuple[int, tuple[int, ...]], ...], str, tuple[int, ...]]
        ] = {}
        # Whether placements and instructions heard before start are left to
        # start's own reads (`waits_to_start`, set where the plugin hears them
        # on a stream opened before there is a connection: under
        # `meridian.run`, always), and whether it has started.
        self.waits_to_start = False
        self.started = False
        self.shown = Shown()
        self._lock = asyncio.Lock()
        self._said: set[str] = set()
        # The date read's last answer that gave no date, for the log.
        self._last_outcome = ""
        # The reports given no answer in this hold of the lock; when each kept
        # one was last tried, in turns; and when the book was last read for
        # the placement a waiting fill names.
        self._unheard = 0
        self._turns = 0
        self._tried: dict[str, int] = {}
        self._looked: dict[str, datetime] = {}
        # The currencies reported missing in this process.
        self._missing: set[str] = set()
        # The account's currency, in which OANDA states fees, financing and
        # profit: read from the account on start.
        self.home = "USD"

    @property
    def me(self) -> str:
        """This instance's ID, as placements name their connectivity."""
        return str(self.plugin.identity.instance_id)

    def open(self, storage: Path | None) -> None:
        """Its files read from `storage`, the plugin's storage once it
        registered -- on an instance run as shards or with a standby pod,
        its shard's own folder (open-meridian 0.37.0) -- or held in memory
        where none is granted. Read again each time it is registered."""
        # The placements sent, each a marker of its own beside
        # `state/sent.json`, which an earlier release wrote whole and is read
        # as it stands (the SDK's `Sent`, as its Trader keeps them).
        self._sent = connectivity.Sent(file_in(storage, "sent.json"))
        # The last transaction taken, by account.
        self._cursor = Kept(file_in(storage, "cursor.json"), {})
        # Each trade a placement's fill opened, and each charge reported.
        self._trades = Kept(file_in(storage, "trades.json"), {})
        # Fills waiting for their value date, as OANDA stated them.
        self._waiting = Kept(file_in(storage, "waiting.json"), [])
        # The reports the book has not answered, and those it refused.
        self._asked = Asked(file_in(storage, "asked.json"))
        # The value-date roll's state (contract v23): by pair, the pending
        # dates its fills and rolls left in the book and OANDA's latest roll;
        # the venue-originated fills and their trades' charges; the charges
        # of a trade whose opening fill waits; the rolls waiting for a date.
        self._rolling = Kept(file_in(storage, "rolling.json"), {})

    async def on_stop(self) -> None:
        """Stopped -- its sidecar lost, or deposed, or the plugin stopping:
        what it held of the book is forgotten, so that admitted again it
        reads its files (`open`) and the book (`start`) afresh rather than
        work on what it knew when deposed."""
        self.started = False
        self.working.clear()
        self.held.clear()
        self.decided.clear()
        self.outside.clear()
        self.instructions.clear()
        self.published.clear()
        self._tried.clear()
        self._looked.clear()
        self.watermark = None
        await super().on_stop()

    # ── Latency (contract v27) ──────────────────────────────────────────

    async def _timed(self, call: Awaitable[T], ack: bool = False) -> T:
        """One call to OANDA's v20 REST, its duration the `orders` session's
        round trip, and with `ack` a send's order acknowledgement too (OANDA's
        answer is its acknowledgement); a 429 counted rate-limited."""
        started = clock.perf_counter_ns()
        try:
            answered = await call
        except VenueError as failure:
            if self.latency is not None:
                self.latency.rtt(SESSION, clock.perf_counter_ns() - started)
                if failure.status == 429:
                    self.latency.count(SESSION, rate_limited=1)
            raise
        if self.latency is not None:
            took = clock.perf_counter_ns() - started
            self.latency.rtt(SESSION, took)
            if ack:
                self.latency.order_ack(SESSION, took)
        return answered

    # ── One act at a time ───────────────────────────────────────────────

    @contextlib.asynccontextmanager
    async def _turn(self) -> AsyncIterator[None]:
        """The lock, held for one act. A stop waits for it, so at most
        `UNHEARD_MOST` reports go unanswered while it is held."""
        async with self._lock:
            self._unheard = 0
            yield

    def _not_heard(self, failed: BaseException) -> None:
        if not isinstance(failed, meridian.CommandRefused):
            self._unheard += 1

    # ── Reading the book ────────────────────────────────────────────────

    async def start(self) -> None:
        """On start: the instructions in force, the placements it works, the
        pair map, and its catalogue."""
        listed = await self.list_trading_instructions()
        for instruction in listed.instructions:
            self._hold(instruction)
        await self._read_pairs()
        await self._read_home()
        await self.catch_up(since=None)
        await self.publish()

    async def _read_home(self) -> None:
        connection = self._connection()
        if connection is None:
            return
        try:
            held = await self._timed(connection.venue.account(connection.account_id))
        except VenueError as failure:
            log.warning("the account's currency was not read: %s", failure)
            return
        account = as_json(held.get("account"))
        self.home = str(account.get("currency") or self.home)
        if not self._cursor.value.get(connection.account_id):
            # First start on this account: what came before is no
            # placement's; transactions are taken from here on.
            self._cursor.value[connection.account_id] = str(
                held.get("lastTransactionID") or "0"
            )
            self._cursor.save()

    async def catch_up(self, since: ops.Watermark | None) -> None:
        """The placements naming it, as the book holds them now or changed
        since `since`."""
        cursor = ""
        while True:
            listed = await self.list_orders(since=since, cursor=cursor)
            orders = {order.order_id: order for order in listed.orders}
            for order in listed.orders:
                for placement in order.placements:
                    await self._resume(placement, order, listed.executions)
            for placement in listed.placements:
                await self._resume(placement, orders.get(placement.order_id), listed.executions)
            if listed.HasField("watermark"):
                self.watermark = listed.watermark
            if not listed.next_cursor:
                return
            cursor = listed.next_cursor

    async def _resume(
        self,
        placement: ops.Placement,
        order: ops.Order | None,
        executions: Sequence[ops.Execution],
    ) -> None:
        if placement.connectivity_instance_id != self.me:
            return
        state = placement.status.state
        worked = self.working.get(placement.placement_id)
        if worked is None and await self._adopt(placement):
            return
        if worked is None and state in (ops.PLACEMENT_STATE_SENT, ops.PLACEMENT_STATE_WORKING):
            order = order if order is not None else await self._order_of(placement)
            if order is None:
                return
            worked = await self._work_again(placement, order, executions)
            if worked is None:
                return
        if (
            state == ops.PLACEMENT_STATE_QUEUED
            and placement.placement_id not in self.decided
            and placement.placement_id not in self.working
        ):
            await self.on_queued(placement, order)
        if worked is not None:
            await self._asked_to_change(placement, order, worked)

    async def _work_again(
        self,
        placement: ops.Placement,
        order: ops.Order,
        executions: Sequence[ops.Execution],
    ) -> Worked | None:
        """A placement as the book holds it, worked in this process."""
        worked = await self._worked(placement, order)
        if worked is None:
            return None
        ids = list(placement.venue_order_ids)
        if placement.venue_order_id and placement.venue_order_id not in ids:
            ids.append(placement.venue_order_id)
        worked.order_ids = ids
        worked.acknowledged = bool(ids)
        worked.unanswered = not ids
        for execution in executions:
            if execution.placement_id == placement.placement_id and not execution.supersedes:
                worked.executions[execution.venue_execution_id] = execution.execution_id
                worked.filled += as_decimal(execution.quantity)
        self._changed_since(worked)
        self.working[placement.placement_id] = worked
        self.decided.add(placement.placement_id)
        log.info("working %s again: %s filled", placement.placement_id, worked.filled)
        return worked

    def _changed_since(self, worked: Worked) -> None:
        """What OANDA answered to the order's changes and the book has not
        heard, taken from what is kept: a replacing order's ID, its quantity
        and its number, and the requests answered, never asked of OANDA
        again."""
        worked.replaced = max(0, len(worked.order_ids) - 1)
        answers = [
            each
            for each in self._waiting.value
            if each.get("type") == CHANGE_ANSWERED and each["placement"] == worked.placement_id
        ]
        for each in sorted(answers, key=lambda each: _place(str(each["id"]))):
            answer = each["answer"]
            worked.changes.update(answer["requests"])
            if answer["event"] != ops.PLACEMENT_EVENT_REPLACED:
                continue
            new_id = str(answer["venue_order_id"])
            if new_id not in worked.order_ids:
                worked.order_ids.append(new_id)
            worked.quantity = Decimal(answer["quantity"])
            worked.replaced = max(int(answer["replaced"]), len(worked.order_ids) - 1)

    async def _in_book(
        self, looked_for: str, named: Callable[[ops.Placement], bool]
    ) -> tuple[ops.Placement, ops.Order, list[ops.Execution]] | None:
        """This instance's placement `named`, read for through the whole book,
        with its order and executions; for one thing at most each
        `LOOK_AGAIN`."""
        last = self._looked.get(looked_for)
        if last is not None and self._now() - last < LOOK_AGAIN:
            return None
        found: tuple[ops.Placement, ops.Order] | None = None
        executions: dict[str, ops.Execution] = {}
        cursor = ""
        while True:
            listed = await self.list_orders(cursor=cursor)
            for order in listed.orders:
                for placement in order.placements:
                    if placement.connectivity_instance_id == self.me and named(placement):
                        found = (placement, order)
                executions.update((e.execution_id, e) for e in order.executions)
            executions.update((e.execution_id, e) for e in listed.executions)
            cursor = listed.next_cursor
            if not cursor:
                break
        if found is None:
            self._looked[looked_for] = self._now()
            return None
        self._looked.pop(looked_for, None)
        return (*found, list(executions.values()))

    async def _order_of(self, placement: ops.Placement) -> ops.Order | None:
        listed = await self.list_orders(account_id=placement.account_id)
        for order in listed.orders:
            if order.order_id == placement.order_id:
                found: ops.Order = order
                return found
        return None

    # ── Hearing ─────────────────────────────────────────────────────────

    async def on_placement_changed(self, heard: Any) -> None:
        placement: ops.Placement = heard.message.placement
        if placement.connectivity_instance_id != self.me:
            return
        if self.waits_to_start and not self.started:
            return  # start reads the book's placements itself
        async with self._turn():
            await self._resume(placement, None, ())
            await self._take_transactions()

    async def on_trading_instruction_changed(self, heard: Any) -> None:
        instruction: ops.TradingInstruction = heard.message.instruction
        if self.waits_to_start and not self.started:
            return  # start reads the instructions in force itself
        async with self._turn():
            self._hold(instruction)
            if instruction.value == ops.TRADING_INSTRUCTION_VALUE_STOP:
                await self._stop(instruction)
            elif instruction.value == ops.TRADING_INSTRUCTION_VALUE_ACTIVE:
                await self._release_held()

    @staticmethod
    def _key(instruction: ops.TradingInstruction) -> tuple[Any, ...]:
        target = instruction.target
        return (
            target.all_accounts,
            target.account_id,
            target.instance_id,
            target.subject,
            target.service_account_id,
            instruction.setter_level,
        )

    def _hold(self, instruction: ops.TradingInstruction) -> None:
        key = self._key(instruction)
        if instruction.value in HOLDING:
            self.instructions[key] = instruction
        else:
            self.instructions.pop(key, None)

    def _covers(self, instruction: ops.TradingInstruction, account_id: str) -> bool:
        """Whether an instruction binds this plugin's placements in an
        account: on All accounts, this instance, or the account. One aimed at
        a person or a service account binds the plugins acting for them."""
        target = instruction.target
        if target.subject or target.service_account_id:
            return False
        if target.instance_id and target.instance_id != self.me:
            return False
        if target.account_id:
            return bool(target.account_id == account_id)
        return bool(target.all_accounts or target.instance_id == self.me)

    def in_force(self, account_id: str) -> ops.TradingInstruction | None:
        binding = [i for i in self.instructions.values() if self._covers(i, account_id)]
        binding.sort(key=lambda i: i.value != ops.TRADING_INSTRUCTION_VALUE_STOP)
        return binding[0] if binding else None

    async def _stop(self, instruction: ops.TradingInstruction) -> None:
        """A stop's cancels at OANDA at once, each reported as a fact naming
        the stop's entry (W11.9), never waiting for the book."""
        for worked in list(self.working.values()):
            if worked.ended or worked.cancel_sent or not worked.oanda_order_id:
                continue
            account = await self._account_of(worked)
            if account and not self._covers(instruction, account):
                continue
            await self._cancel(worked, cause=instruction.entry, reason="a stop is in force")
        await self._take_transactions()

    async def _account_of(self, worked: Worked) -> str:
        listed = await self.list_orders()
        for order in listed.orders:
            if order.order_id == worked.order_id:
                return str(order.account_id)
        return ""

    async def _release_held(self) -> None:
        for placement_id, placement in list(self.held.items()):
            if self.in_force(placement.account_id) is not None:
                continue
            self.held.pop(placement_id, None)
            order = await self._order_of(placement)
            current = next(
                (
                    p
                    for p in (order.placements if order else ())
                    if p.placement_id == placement_id
                ),
                placement,
            )
            if current.status.state == ops.PLACEMENT_STATE_QUEUED:
                await self.on_queued(current, order)
        await self._take_transactions()

    # ── The pair map ────────────────────────────────────────────────────

    async def _read_pairs(self) -> None:
        connection = self._connection()
        if connection is None:
            return
        try:
            self._pairs.take(
                await self._timed(connection.venue.instruments(connection.account_id))
            )
        except VenueError as failure:
            log.warning("the pair map was not read again: %s", failure)

    async def _cash(self, code: str) -> str:
        """The deployment's cash instrument for a currency, by its ISO 4217
        code (W3.1); "" where it holds none, which is reported missing, once
        in the process for a fill asked about again each poll."""
        identifiers = [meridian.Identifier(scheme="iso4217", value=code)]
        found = await self.resolve_identifier(
            identifiers=identifiers,
            stated_asset_class="cash",
            stated_currency=code,
        )
        if found.instrument_id:
            return str(found.instrument_id)
        if code in self._missing:
            return ""
        self._missing.add(code)
        now_ns = moments.of(self._now())
        await self.report_missing_instrument(
            source=SOURCE,
            asset_class="cash",
            identifiers=identifiers,
            as_of_ns=now_ns,
            reason=found.miss_reason or ops.MISS_REASON_NOT_FOUND,
            observed_at_ns=now_ns,
        )
        return ""

    async def _currency_of(self, instrument_id: str) -> str:
        """The ISO 4217 code of a cash instrument; "" for one that is not
        cash or names none."""
        found = await self.resolve_instrument(instrument_id=instrument_id)
        if not found.found:
            return ""
        record = found.instrument
        if record.asset_class not in (ops.ASSET_CLASS_CASH,):
            return ""
        for held in record.identifiers:
            if held.scheme == "iso4217" and held.value:
                return str(held.value)
        return str(record.currency or "")

    async def _quote_of(
        self, placement: ops.Placement, order: ops.Order
    ) -> tuple[str, str, str]:
        """The order's quote currency: its code, the cash instrument the
        order names for it ("" where it names none), and why it has none.

        From contract v23 the order names it (`Order.quote_currency_instrument_id`, W11.1),
        so a market order, which states no price, names its pair (W11.8);
        an order naming none is read from its limit or stop price, in the
        quote currency, as in v22."""
        priced = (
            placement.limit_price
            if placement.HasField("limit_price")
            else order.limit_price
            if order.HasField("limit_price")
            else order.stop_price
            if order.HasField("stop_price")
            else None
        )
        stated = ""
        if priced is not None:
            stated = priced.currency_code or (
                await self._currency_of(priced.instrument_id) if priced.instrument_id else ""
            )
        if order.quote_currency_instrument_id:
            quote = await self._currency_of(order.quote_currency_instrument_id)
            if not quote:
                return "", "", "the order's quote currency is no currency's cash instrument"
            if stated and stated != quote:
                # The book refuses this on the proposal (W11.1); held here too.
                return (
                    "",
                    "",
                    f"the order's price is in {stated}, not its quote currency {quote}",
                )
            return quote, str(order.quote_currency_instrument_id), ""
        if not stated:
            return (
                "",
                "",
                "the order names no quote currency (Order.quote_currency) and no limit or stop "
                "price in it",
            )
        return stated, "", ""

    # ── Sending ─────────────────────────────────────────────────────────

    async def on_queued(self, placement: ops.Placement, order: ops.Order | None) -> None:
        pid = placement.placement_id
        if self.in_force(placement.account_id) is not None:
            self.held[pid] = placement
            log.info("holding %s back: trading is paused or stopped", pid)
            return
        connection = self._connection()
        if connection is None:
            return
        order = order if order is not None else await self._order_of(placement)
        if order is None:
            return
        if pid in self._sent:
            # Sent before this process, or by another pod: asked about, never
            # sent again.
            await self._sent_before(placement, order)
            return
        self.decided.add(pid)
        why, worked = await self._decide(connection, placement, order)
        if why or worked is None:
            await self._reject_unsupported(connection, placement, why)
            return
        body = self._body(placement, order, worked, worked.placement_id)
        if not self._sent.note(pid):
            # Another pod noted it first on the shard's folder -- a
            # takeover's lapse, the deposed holder still sending: its note
            # alone may send it. Asked about, never sent again.
            await self._sent_before(placement, order)
            return
        self.working[pid] = worked
        try:
            answer = await self._timed(
                connection.venue.place(connection.account_id, body), ack=True
            )
        except VenueError as failure:
            raw = self._keep(
                connection,
                [failed(PLACE, str(failure), failure.said or None, _note(body))],
                "place",
            )
            await self._send_failed(worked, failure, raw)
            return
        raw = self._keep(connection, [call(PLACE, answer, _note(body))], "place")
        await self._answered(connection, worked, answer, raw)

    async def _sent_before(self, placement: ops.Placement, order: ops.Order) -> None:
        """A placement noted as sent, by an earlier process or another pod:
        its order asked for at OANDA by its client ID each poll, never sent
        again."""
        worked = await self._worked(placement, order)
        if worked is not None:
            worked.unanswered = True
            self.working[placement.placement_id] = worked
            self.decided.add(placement.placement_id)

    async def _decide(
        self, connection: Connection, placement: ops.Placement, order: ops.Order
    ) -> tuple[str, Worked | None]:
        """Why OANDA or this plugin does not take the placement, or what it
        is sent as."""
        if placement.venue_account_code != connection.code:
            return (
                "OANDA holds no account under this venue account code for this instance",
                None,
            )
        if not connection.trading:
            return "trading is not enabled on this connection: it is read-only", None
        if (placement.placement_type or ops.PLACEMENT_TYPE_DMA) not in PLACEMENT_TYPES:
            return (
                "OANDA's catalogue lists no such placement type: it takes direct market "
                "access alone, and no request for quote",
                None,
            )
        if placement.HasField("strategy") and placement.strategy.kind:
            return "OANDA works no strategy: it has no broker algorithms", None
        if order.side not in (ops.SIDE_BUY, ops.SIDE_SELL):
            return "OANDA takes buys and sells of a currency: no short sale", None
        if order.order_type not in ORDER_TYPES:
            return "OANDA's catalogue lists no such order type", None
        tif = placement.time_in_force or order.time_in_force
        if tif not in OFFERED_TIMES[order.order_type]:
            return "OANDA's catalogue lists no such time in force for the order type", None
        if tif == ops.TIME_IN_FORCE_GOOD_TILL_DATE and not (
            order.expire_time_ns or order.expire_date
        ):
            return "a good-till-date order states no date", None
        if order.HasField("cash_quantity"):
            return "OANDA takes units of the base currency, never an amount of cash", None
        base = await self._currency_of(order.instrument_id)
        if not base:
            return "the order's instrument is no currency's cash instrument", None
        if (
            order.dealt_currency_instrument_id
            and order.dealt_currency_instrument_id != order.instrument_id
        ):
            return (
                "OANDA takes the quantity in units of the base currency; this order deals in "
                "the other currency",
                None,
            )
        quote, named, why = await self._quote_of(placement, order)
        if why:
            return why, None
        pair = self._pairs.find(base, quote)
        if pair is None:
            await self._read_pairs()
            pair = self._pairs.find(base, quote)
        if pair is None:
            other = self._pairs.quoted_the_other_way(base, quote)
            if other is not None:
                return (
                    f"OANDA quotes the pair as {other.name}: the order is placed in "
                    f"{other.base}'s cash instrument, priced in {other.quote}",
                    None,
                )
            return f"OANDA lists no {base}_{quote}", None
        if not pair.tradeable:
            return f"OANDA lists {pair.name} as {pair.kind}, not a currency pair", None
        quote_instrument = named or pair.quote_instrument or await self._cash(quote)
        if not quote_instrument:
            return f"the deployment holds no cash instrument for {quote}", None
        pair = self._pairs.resolved(pair.name, order.instrument_id, quote_instrument) or pair
        return "", Worked(
            placement_id=placement.placement_id,
            order_id=order.order_id,
            code=connection.code,
            pair=pair.name,
            base_instrument=order.instrument_id,
            quote_instrument=quote_instrument,
            quote=quote,
            quantity=as_decimal(placement.quantity),
        )

    def _body(
        self,
        placement: ops.Placement,
        order: ops.Order,
        worked: Worked,
        client_id: str,
        *,
        quantity: Decimal | None = None,
        limit: ops.Money | None = None,
        tif: int = 0,
    ) -> Json:
        """The order as OANDA's order request takes it."""
        units = quantity if quantity is not None else as_decimal(placement.quantity)
        signed = units if order.side == ops.SIDE_BUY else -units
        tif = tif or placement.time_in_force or order.time_in_force
        made: Json = {
            "type": ORDER_TYPES[order.order_type],
            "instrument": worked.pair,
            "units": f"{signed:f}",
            "timeInForce": TIMES_IN_FORCE[tif],
            "positionFill": "DEFAULT",
            "clientExtensions": {"id": client_id, "tag": "meridian", "comment": order.order_id},
        }
        if order.order_type == ops.ORDER_TYPE_LIMIT:
            price = limit or (
                placement.limit_price
                if placement.HasField("limit_price")
                else order.limit_price
            )
            made["price"] = f"{as_decimal(price.amount):f}"
        elif order.order_type == ops.ORDER_TYPE_STOP:
            made["price"] = f"{as_decimal(order.stop_price.amount):f}"
        if tif == ops.TIME_IN_FORCE_GOOD_TILL_DATE:
            made["gtdTime"] = moments.rfc3339(self._expiry_ns(order))
        return {"order": made}

    @staticmethod
    def _expiry_ns(order: ops.Order) -> int:
        """A good-till-date order's end: its time, or its date's end as
        OANDA's trading day ends, 17:00 New York."""
        if order.expire_time_ns:
            return int(order.expire_time_ns)
        day = date.fromisoformat(order.expire_date)
        ends = datetime.combine(day, time(moments.DAY_ENDS), tzinfo=moments.NEW_YORK)
        return moments.of(ends)

    async def _answered(
        self, connection: Connection, worked: Worked, answer: Json, raw: ops.RawRecordRef
    ) -> None:
        """OANDA's answer to a send: acknowledged by its create transaction;
        with none, the order asked for by its client ID."""
        created = answer.get("orderCreateTransaction")
        if isinstance(created, dict) and created.get("id"):
            await self._acknowledged(worked, str(created["id"]), created.get("time"), raw)
            await self._take_transactions()
            return
        # Answered with no create transaction: what OANDA holds is asked.
        await self._ask(connection, worked)

    async def _acknowledged(
        self, worked: Worked, oanda_order_id: str, at: Any, raw: ops.RawRecordRef
    ) -> None:
        if oanda_order_id not in worked.order_ids:
            worked.order_ids.append(oanda_order_id)
        if worked.acknowledged and not worked.unknown:
            return
        worked.acknowledged = True
        worked.unknown = ""
        worked.unanswered = False
        await self.report_placement(
            placement_id=worked.placement_id,
            event=ops.PLACEMENT_EVENT_ACKNOWLEDGED,
            venue_order_id=oanda_order_id,
            routed_at_ns=moments.ns(at) or moments.of(self._now()),
            routed_precision=ops.TIME_PRECISION_NANOSECOND,
            raw_record=raw,
        )

    async def _send_failed(
        self, worked: Worked, failure: VenueError, raw: ops.RawRecordRef
    ) -> None:
        if failure.answered:
            worked.ended = "rejected"
            rejected = failure.said.get("orderRejectTransaction")
            if isinstance(rejected, dict) and rejected.get("rejectReason"):
                said = ops.AsReported(
                    scheme=REJECT_SCHEME,
                    code=str(rejected["rejectReason"]),
                    text=str(failure.said.get("errorMessage") or rejected["rejectReason"]),
                )
            else:
                code = str(failure.said.get("errorCode") or failure.status or "")
                said = ops.AsReported(
                    scheme=ERROR_SCHEME,
                    code=code,
                    text=str(failure.said.get("errorMessage") or "OANDA refused the order"),
                )
            await self.report_placement(
                placement_id=worked.placement_id,
                event=ops.PLACEMENT_EVENT_REJECTED,
                rejection_reason=ops.REJECTION_REASON_VENUE_REJECTED,
                rejection_as_reported=said,
                raw_record=raw,
            )
            return
        # Never answered: asked about each poll, never sent again.
        worked.unanswered = True
        await self.report_placement(
            placement_id=worked.placement_id,
            event=ops.PLACEMENT_EVENT_OUTCOME_UNKNOWN,
            unknown_reason=ops.UNKNOWN_REASON_REQUEST_UNANSWERED,
            raw_record=raw,
        )

    async def _reject_unsupported(
        self, connection: Connection, placement: ops.Placement, why: str
    ) -> None:
        stated: Json = {
            "why": why,
            "venue_account_code": placement.venue_account_code,
            "connection": connection.connection_id,
            "trading": connection.trading,
            "catalogue": [
                {
                    "order_type": ops.OrderType.Name(t),
                    "times_in_force": [ops.TimeInForce.Name(f) for f in tifs],
                }
                for t, tifs in self.catalogue(connection)
            ],
            "placement_types": [
                ops.PlacementType.Name(t) for t in self.placement_types(connection)
            ],
        }
        raw = self._keep(connection, [call(OFFERED, stated, why)], "offered")
        log.info("rejected %s unsupported: %s", placement.placement_id, why)
        await self.report_placement(
            placement_id=placement.placement_id,
            event=ops.PLACEMENT_EVENT_REJECTED,
            rejection_reason=ops.REJECTION_REASON_UNSUPPORTED,
            raw_record=raw,
        )

    async def _worked(self, placement: ops.Placement, order: ops.Order) -> Worked | None:
        connection = self._connection()
        if connection is None:
            return None
        base = await self._currency_of(order.instrument_id)
        quote, named, _ = await self._quote_of(placement, order)
        pair = self._pairs.find(base, quote) if base and quote else None
        if pair is None:
            await self._read_pairs()
            pair = self._pairs.find(base, quote) if base and quote else None
        if pair is None:
            log.warning("%s: its pair is not in OANDA's list", placement.placement_id)
            return None
        quote_instrument = named or pair.quote_instrument or await self._cash(quote)
        return Worked(
            placement_id=placement.placement_id,
            order_id=order.order_id,
            code=placement.venue_account_code or connection.code,
            pair=pair.name,
            base_instrument=order.instrument_id,
            quote_instrument=quote_instrument,
            quote=quote,
            quantity=as_decimal(placement.quantity),
        )

    # ── Asking about an order ───────────────────────────────────────────

    async def _ask(self, connection: Connection, worked: Worked) -> None:
        """What OANDA holds for a placement whose send went unanswered, or
        was answered with no create transaction: its order, by client ID."""
        specifier = f"@{worked.placement_id}"
        try:
            answer = await self._timed(connection.venue.order(connection.account_id, specifier))
        except VenueError as failure:
            if failure.status == 404:
                self._once(
                    f"ask:{worked.placement_id}",
                    f"{worked.placement_id}: OANDA holds no order for it yet; asked "
                    "again each poll, never sent again",
                )
                return
            log.warning("%s: %s", worked.placement_id, failure)
            return
        raw = self._keep(connection, [call(ORDER, answer, specifier)], "order")
        held = as_json(answer.get("order"))
        state = str(held.get("state") or "")
        oanda_order_id = str(held.get("id") or "")
        if state not in WORKING | {FILLED, CANCELLED}:
            if worked.unknown != state:
                worked.unknown = state
                worked.unanswered = False
                await self.report_placement(
                    placement_id=worked.placement_id,
                    event=ops.PLACEMENT_EVENT_OUTCOME_UNKNOWN,
                    unknown_reason=ops.UNKNOWN_REASON_VENUE_STATUS_NOT_MAPPED,
                    status_as_reported=ops.AsReported(
                        scheme=STATE_SCHEME, code=state, text=state
                    ),
                    raw_record=raw,
                )
            return
        await self._acknowledged(worked, oanda_order_id, held.get("createTime"), raw)
        # Its fill or cancel follows from the transactions, read next.

    # ── Changing: a cancel or a replace ─────────────────────────────────

    async def _asked_to_change(
        self, placement: ops.Placement, order: ops.Order | None, worked: Worked
    ) -> None:
        pending = [
            request
            for request in placement.change_requests
            if request.outcome == ops.CHANGE_REQUEST_OUTCOME_PENDING
            and request.HasField("placement_change")
            and request.change_request_id not in worked.changes
        ]
        if not pending or worked.ended:
            return
        if not worked.acknowledged or not worked.oanda_order_id:
            # Answered once OANDA has acknowledged the order: the book
            # delivers the placement again with its acknowledgement.
            return
        worked.changes.update(request.change_request_id for request in pending)
        worked.replace_waits = None  # the later request stands
        kinds = [request.placement_change.kind for request in pending]
        if ops.PLACEMENT_CHANGE_KIND_CANCEL in kinds:
            if not worked.cancel_sent:
                requests = [request.change_request_id for request in pending]
                await self._cancel(worked, cause=None, reason="", requests=requests)
            return
        replaces = [
            request
            for request in pending
            if request.placement_change.kind == ops.PLACEMENT_CHANGE_KIND_REPLACE
        ]
        if replaces:
            await self._replace(placement, order, worked, replaces[-1])

    async def _cancel(
        self,
        worked: Worked,
        *,
        cause: ops.EntryMeta | None,
        reason: str,
        requests: Sequence[str] = (),
    ) -> None:
        connection = self._connection()
        if connection is None or not worked.oanda_order_id:
            return
        worked.cancel_sent = True
        try:
            answer = await self._timed(
                connection.venue.cancel(connection.account_id, worked.oanda_order_id)
            )
        except VenueError as failure:
            raw = self._keep(
                connection,
                [failed(CANCEL, str(failure), failure.said or None, worked.oanda_order_id)],
                "cancel",
            )
            log.info("%s: the cancel was not taken: %s", worked.placement_id, failure)
            worked.cancel_sent = False
            if failure.answered and cause is None:
                await self._change_refused(worked, requests, failure, raw)
            return
        self._keep(connection, [call(CANCEL, answer, worked.oanda_order_id)], "cancel")
        if cause is not None:
            await self.request_placement_change(
                placement_id=worked.placement_id,
                change=meridian.PlacementChange(kind=ops.PLACEMENT_CHANGE_KIND_CANCEL),
                reason=reason,
                cause=ops.EntryMeta(entry_id=cause.entry_id),
                idempotency_key=f"stop:{cause.entry_id}:{worked.placement_id}",
            )

    async def _replace(
        self,
        placement: ops.Placement,
        order: ops.Order | None,
        worked: Worked,
        request: ops.ChangeRequest,
    ) -> None:
        connection = self._connection()
        order = order if order is not None else await self._order_of(placement)
        if connection is None or order is None or not worked.oanda_order_id:
            return
        change = request.placement_change
        quantity = (
            as_decimal(change.quantity) if change.HasField("quantity") else worked.quantity
        )
        limit = (
            change.limit_price
            if change.HasField("limit_price")
            else (placement.limit_price if placement.HasField("limit_price") else None)
        )
        tif = change.time_in_force or placement.time_in_force or order.time_in_force
        why = ""
        if order.order_type not in ORDER_TYPES or order.order_type == ops.ORDER_TYPE_MARKET:
            why = "OANDA replaces a limit or stop order that works, never a market order"
        elif tif not in OFFERED_TIMES[order.order_type]:
            why = "OANDA's catalogue lists no such time in force for the order type"
        elif tif == ops.TIME_IN_FORCE_GOOD_TILL_DATE and not (
            order.expire_time_ns or order.expire_date
        ):
            why = "a good-till-date order states no date"
        filled = Decimal(0)
        if not why:
            # What OANDA filled and the book does not hold yet counts too:
            # OANDA is asked for the rest alone, never for more.
            read = await self._take_transactions()
            known = self._filled_at_oanda(worked)
            if not read or known is None or worked.code != connection.account_id:
                worked.replace_waits = (placement, order, request)
                self._once(
                    f"replace:{request.change_request_id}",
                    f"{worked.placement_id}: the replace waits, nothing sent: what OANDA "
                    "filled of the order is not all read yet; looked at again each poll",
                )
                return
            filled = known
            if quantity <= filled:
                why = "the new quantity is no more than what is filled"
        worked.replace_waits = None
        if why:
            # Its raw record names the venue account and the connection, as a
            # placement's rejection does (0.6.0, as SDK 0.32.0's Trader).
            stated: Json = {
                "why": why,
                "venue_account_code": worked.code,
                "connection": connection.connection_id,
            }
            raw = self._keep(connection, [call(OFFERED, stated, why)], "offered")
            log.info("%s: the replace was rejected unsupported: %s", worked.placement_id, why)
            await self._change_answered(
                worked,
                {
                    "event": int(ops.PLACEMENT_EVENT_REJECTED),
                    "requests": [request.change_request_id],
                    "reason": int(ops.REJECTION_REASON_UNSUPPORTED),
                    "raw": raw.key,
                },
            )
            return
        client_id = replacement_client_id(worked.placement_id, worked.replaced + 1)
        body = self._body(
            placement,
            order,
            worked,
            client_id,
            quantity=quantity - filled,
            limit=limit,
            tif=tif,
        )
        try:
            answer = await self._timed(
                connection.venue.replace(connection.account_id, worked.oanda_order_id, body)
            )
        except VenueError as failure:
            raw = self._keep(
                connection,
                [failed(REPLACE, str(failure), failure.said or None, _note(body))],
                "replace",
            )
            if failure.answered:
                asked = [request.change_request_id]
                await self._change_refused(worked, asked, failure, raw)
                return
            worked.replaced += 1
            worked.replacing = (request.change_request_id, quantity, limit, client_id)
            log.info(
                "%s: the replace was not answered; asked about each poll", worked.placement_id
            )
            return
        worked.replaced += 1
        raw = self._keep(connection, [call(REPLACE, answer, _note(body))], "replace")
        created = answer.get("orderCreateTransaction")
        new_id = str(created.get("id") or "") if isinstance(created, dict) else ""
        await self._replaced(worked, request.change_request_id, new_id, quantity, limit, raw)
        await self._take_transactions()

    def _filled_at_oanda(self, worked: Worked) -> Decimal | None:
        """What OANDA filled of a placement's orders, of the transactions
        read: the executions in the book, the fills that wait, and those the
        book refused. None where one that waits states no units."""
        outside = dict(self._asked.refused_units.get(worked.placement_id) or {})
        for each in self._waiting.value:
            if (
                each.get("type") == "ORDER_FILL"
                and self._order_named(each) == worked.placement_id
            ):
                outside[self._transaction_named(each)] = str(each.get("units") or "")
        total = worked.filled
        for execution, stated in outside.items():
            if execution in worked.executions:
                continue
            units = _number(stated)
            if not units:
                return None
            total += abs(units)
        return total

    async def _replace_waiting(self) -> None:
        """The replaces not sent yet, looked at again; none under a stop."""
        for worked in list(self.working.values()):
            if worked.replace_waits is None:
                continue
            placement, order, request = worked.replace_waits
            if worked.ended:
                worked.replace_waits = None
                continue
            held = self.in_force(placement.account_id)
            stopped = held is not None and held.value == ops.TRADING_INSTRUCTION_VALUE_STOP
            if not stopped and not worked.cancel_sent:
                await self._replace(placement, order, worked, request)

    async def _replaced(
        self,
        worked: Worked,
        request: str,
        new_id: str,
        quantity: Decimal,
        limit: ops.Money | None,
        raw: ops.RawRecordRef,
    ) -> None:
        worked.replacing = None
        if new_id and new_id not in worked.order_ids:
            worked.order_ids.append(new_id)
        worked.quantity = quantity
        answer: Json = {
            "event": int(ops.PLACEMENT_EVENT_REPLACED),
            "requests": [request],
            "replaced": worked.replaced,
            "venue_order_id": worked.oanda_order_id,
            "quantity": f"{quantity:f}",
            "raw": raw.key,
        }
        if limit is not None:
            answer["limit"] = [f"{as_decimal(limit.amount):f}", limit.currency_code]
        await self._change_answered(worked, answer)

    async def _change_refused(
        self,
        worked: Worked,
        requests: Sequence[str],
        failure: VenueError,
        raw: ops.RawRecordRef,
    ) -> None:
        code = str(failure.said.get("errorCode") or failure.status or "")
        text = str(failure.said.get("errorMessage") or "OANDA refused the change")
        await self._change_answered(
            worked,
            {
                "event": int(ops.PLACEMENT_EVENT_REJECTED),
                "requests": list(requests),
                "reason": int(ops.REJECTION_REASON_VENUE_REJECTED),
                "as_reported": {"scheme": ERROR_SCHEME, "code": code, "text": text},
                "raw": raw.key,
            },
        )

    async def _replace_unanswered(self, connection: Connection, worked: Worked) -> None:
        """A replace OANDA never answered: its new order asked for by the
        client ID it was sent with, reported replaced once OANDA holds it."""
        if worked.replacing is None:
            return
        request, quantity, limit, client_id = worked.replacing
        try:
            answer = await self._timed(
                connection.venue.order(connection.account_id, f"@{client_id}")
            )
        except VenueError:
            return
        held = as_json(answer.get("order"))
        if not held.get("id"):
            return
        raw = self._keep(connection, [call(ORDER, answer, f"@{client_id}")], "order")
        await self._replaced(worked, request, str(held["id"]), quantity, limit, raw)

    # ── The transactions ────────────────────────────────────────────────

    async def poll(self) -> None:
        """One poll: the book's placements changed since the last, the
        unanswered asked about, then the account's transactions since the
        last taken, and fills waiting for their value date asked again."""
        async with self._turn():
            connection = self._connection()
            if connection is None:
                return
            if self.watermark is not None:
                await self.catch_up(since=self.watermark)
            for worked in list(self.working.values()):
                if worked.ended:
                    continue
                if worked.unanswered or worked.unknown:
                    await self._ask(connection, worked)
                if worked.replacing is not None:
                    await self._replace_unanswered(connection, worked)
            await self._take_transactions()
            await self._replace_waiting()
        # The lock is let go between, so a stop heard meanwhile comes first.
        async with self._turn():
            connection = self._connection()
            if connection is None:
                return
            await self._retry_waiting(connection)
        async with self._turn():
            await self._retry_rolls()
            rolls = self._rolling.value.get("waiting_rolls") or []
            unanswered = [
                each
                for each in (
                    *self._asked.fills.values(),
                    *self._asked.charges.values(),
                    *self._waiting.value,
                    *rolls,
                )
                if each.get("why")
            ]
            oldest = min(unanswered, key=lambda each: str(each["since"]), default={})
            refused = self._asked.refused
            self.shown = Shown(
                working=sum(1 for w in self.working.values() if not w.ended),
                held=len(self.held),
                unknown=sum(
                    1
                    for w in self.working.values()
                    if not w.ended and (w.unknown or w.unanswered)
                ),
                waiting=sum(
                    1
                    for each in self._waiting.value
                    if each.get("type") == "ORDER_FILL"
                    and self._transaction_named(each) not in self._asked.fills
                    and not self._behind(each)
                )
                + sum(1 for roll in rolls if not roll.get("why") and not self._uncharged(roll)),
                replaces_waiting=sum(
                    1
                    for w in self.working.values()
                    if not w.ended and w.replace_waits is not None
                ),
                last_poll=self._now(),
                unanswered=len(unanswered),
                unanswered_since=str(oldest.get("since") or ""),
                unanswered_why=str(oldest.get("why") or ""),
                full=self._full(),
                refused=self._asked.refused_count,
                refused_last=f"{refused[-1]['name']}: {refused[-1]['why']}" if refused else "",
            )

    async def _take_transactions(self) -> bool:
        """The account's transactions since the last taken, each in turn;
        True where OANDA's last is taken."""
        connection = self._connection()
        if connection is None:
            return False
        account = connection.account_id
        since = str(self._cursor.value.get(account) or "")
        try:
            if not since:
                # First start on this account: what came before is no
                # placement's; taken from here on.
                held = await self._timed(connection.venue.account(account))
                self._cursor.value[account] = str(held.get("lastTransactionID") or "0")
                self._cursor.save()
                return True
            transactions, _ = await self._timed(
                connection.venue.transactions_since(account, since)
            )
        except VenueError as failure:
            self.shown.error = str(failure)
            log.warning("transactions not read: %s", failure)
            return False
        for transaction in transactions:
            if self._unheard >= UNHEARD_MOST:
                return False  # the book answers little now: the rest at the next read
            if self._full():
                self._once(
                    "full",
                    f"{account}: {KEPT_MOST} reports wait to be sent again; OANDA's later "
                    "transactions are read once some are answered",
                )
                return False
            await self.take(connection, transaction)
            self._cursor.value[account] = str(transaction.get("id") or since)
            self._cursor.save()
        return True

    async def take(self, connection: Connection, transaction: Json) -> None:
        """One transaction, as the stream or a read gave it."""
        kind = str(transaction.get("type") or "")
        if kind in ("ORDER_FILL", "ORDER_CANCEL"):
            named = self._transaction_named(transaction)
            if any(self._transaction_named(each) == named for each in self._waiting.value):
                return  # kept before the cursor was: the process stopped between
            if self._behind(transaction):
                self._wait(transaction)
            elif kind == "ORDER_CANCEL":
                await self._cancelled(connection, transaction)
            else:
                try:
                    await self._fill(connection, transaction)
                except meridian.MeridianError as failed:
                    # What it is reported with was not read: it waits alone.
                    self._not_heard(failed)
                    log.warning("fill %s waits: %s", transaction.get("id"), said(failed))
                    self._wait(transaction)
        elif kind == "DAILY_FINANCING":
            await self._financing(connection, transaction)
        elif kind.endswith("_ORDER") and transaction.get("replacesOrderID"):
            replaced = str(transaction["replacesOrderID"])
            worked = self._by_order(connection.account_id, replaced, "")
            if worked is not None and str(transaction.get("id")) not in worked.order_ids:
                worked.order_ids.append(str(transaction.get("id")))

    def _by_order(self, account: str, oanda_order_id: str, client_id: str) -> Worked | None:
        """The placement on `account` an order of OANDA's was sent for."""
        for worked in self.working.values():
            if worked.code != account:
                continue
            if oanda_order_id and oanda_order_id in worked.order_ids:
                return worked
            if client_id and client_id in worked.client_ids():
                return worked
        return None

    def _account_named(self, transaction: Json) -> str:
        """The account a transaction is of: OANDA's IDs are one account's
        own. One kept naming none, by an earlier version, is taken as the
        account's in use."""
        connection = self._connection()
        in_use = connection.account_id if connection is not None else ""
        return str(transaction.get("accountID") or in_use)

    def _transaction_named(self, transaction: Json) -> str:
        """A transaction by its account and OANDA's ID in it."""
        return execution_id(self._account_named(transaction), str(transaction.get("id") or ""))

    def _full(self) -> bool:
        """Whether as many reports of the account in use are kept as may be:
        what another account left does not count."""
        connection = self._connection()
        if connection is None:
            return False
        account = connection.account_id
        rolls = self._rolling.value.get("waiting_rolls") or []
        kept = (
            sum(self._account_named(each) == account for each in self._waiting.value)
            + sum(each["code"] == account for each in self._asked.charges.values())
            + sum(str(each["pair_key"]).startswith(_pair_key(account, "")) for each in rolls)
        )
        return kept >= KEPT_MOST

    def _order_named(self, transaction: Json) -> str:
        """The order a transaction is of: the placement it was sent for, else
        OANDA's own order, by its account."""
        if transaction.get("type") == CHANGE_ANSWERED:
            return str(transaction["placement"])
        account = self._account_named(transaction)
        order_id = str(transaction.get("orderID") or "")
        client = str(transaction.get("clientOrderID") or "")
        worked = self._by_order(account, order_id, client)
        if worked is not None:
            return worked.placement_id
        if client and placement_of_client(client) in self._sent:
            return placement_of_client(client)
        return f"{account}:{order_id}"

    def _behind(self, transaction: Json) -> bool:
        """Whether an earlier report of the same order still waits."""
        return self._waits_before(
            self._order_named(transaction), str(transaction.get("id") or "")
        )

    def _charge_behind(self, charge: Json) -> bool:
        """Whether an earlier report of a charge's order still waits."""
        named = charge["placement"] or f"{charge['code']}:{charge['order']}"
        return self._waits_before(named, charge["txn"])

    def _waits_before(self, named: str, transaction_id: str) -> bool:
        """Whether a report of the order `named`, from a transaction before
        this one, still waits: a fill or a cancel, or a charge."""
        place = _place(transaction_id)
        return any(before < place for before in self._places(named))

    def _places(self, named: str) -> list[tuple[int, int]]:
        """Where each report of the order `named` that waits stands."""
        return [
            _place(str(each.get("id") or ""))
            for each in self._waiting.value
            if self._order_named(each) == named
        ] + [
            _place(each["txn"])
            for each in self._asked.charges.values()
            if named in (each["placement"], f"{each['code']}:{each['order']}")
        ]

    async def _change_answered(self, worked: Worked, answer: Json) -> None:
        """OANDA's answer to a change of an order: kept, then reported unless
        an earlier report of the order waits. It stands after every
        transaction taken so far, so the order's later ones follow it."""
        before = self._places(worked.placement_id)
        taken = _txn(str(self._cursor.value.get(worked.code) or ""))
        after, n = max([*before, (taken, 0)])
        kept = self._wait(
            {
                "id": f"{after}+{n + 1}",
                "type": CHANGE_ANSWERED,
                "accountID": worked.code,
                "placement": worked.placement_id,
                "since": self._now().isoformat(),
                "answer": {**answer, "order": worked.oanda_order_id},
            }
        )
        if not before and await self._send_change(kept):
            self._done_waiting(kept)

    async def _send_change(self, kept: Json) -> bool:
        """A change's answer sent from its kept terms, its key made from the
        request it answers; True where it is done with."""
        placement_id, answer = str(kept["placement"]), kept["answer"]
        limit, reported = answer.get("limit"), answer.get("as_reported")
        key = f"change:{placement_id}:{','.join(answer['requests'])}"
        outcome, _ = await self._told(
            key,
            f"{placement_id}: OANDA's answer to a change of order "
            f"{answer.get('venue_order_id') or answer['order']}",
            kept,
            lambda: self.report_placement(
                placement_id=placement_id,
                event=answer["event"],
                rejection_reason=answer.get("reason"),
                rejection_as_reported=None if reported is None else ops.AsReported(**reported),
                venue_order_id=answer.get("venue_order_id", ""),
                quantity=Decimal(answer["quantity"]) if "quantity" in answer else None,
                limit_price=(
                    None if limit is None else meridian.Money(Decimal(limit[0]), limit[1])
                ),
                raw_record=self.plugin.raw_record(answer["raw"]),
                idempotency_key=key,
            ),
        )
        if outcome == WAITS:
            self._waiting.save()
        elif outcome == REFUSED:
            self._asked.save()
        return outcome != WAITS

    async def _told(
        self, key: str, name: str, entry: Json, act: Callable[[], Awaitable[Any]]
    ) -> tuple[str, Any]:
        """A report sent under its key, from the terms kept of it: what
        became of it, and the book's answer where it gave one. Nothing is
        raised; why it waits is noted on its entry. Not sent where the book
        left as many unanswered already as may be."""
        if self._unheard >= UNHEARD_MOST:
            entry.setdefault("why", NOT_SENT)
            entry.setdefault("since", self._now().isoformat())
            return WAITS, None
        try:
            with _in_time():
                return HELD, await act()
        except Exception as failed:
            outcome, why = outcome_of(failed, entry), said(failed)
            if outcome == HELD:
                log.warning("%s: held by the book already: %s", name, why)
            elif outcome == REFUSED:
                log.error("%s: refused by the book for good, set aside: %s", name, why)
                self._asked.set_aside(key, name, why, self._now().isoformat(), entry)
            else:
                if entry.get("why", NOT_SENT) == NOT_SENT:
                    log.warning("%s: not answered, sent again each poll: %s", name, why)
                self._not_heard(failed)
                entry["why"] = why
                entry.setdefault("since", self._now().isoformat())
            return outcome, None

    async def _fill(self, connection: Connection, fill: Json) -> None:
        worked = self._by_order(
            connection.account_id,
            str(fill.get("orderID") or ""),
            str(fill.get("clientOrderID") or ""),
        )
        if worked is None:
            client = str(fill.get("clientOrderID") or "")
            if client and placement_of_client(client) in self._sent:
                # One of its own, not worked in this process yet: the book is
                # read again, and the fill taken on the next poll.
                self._wait(fill)
                return
            await self._originated(connection, fill)
            return
        await self._report_fill(connection, worked, fill)

    def _wait(self, transaction: Json) -> Json:
        """A transaction kept to be taken later, and as it is kept."""
        kept = {**transaction, "accountID": self._account_named(transaction)}
        self._waiting.value.append(kept)
        self._waiting.save()
        return kept

    def _done_waiting(self, kept: Json) -> None:
        self._waiting.value = [each for each in self._waiting.value if each is not kept]
        self._waiting.save()

    async def _value_date(
        self, base_instrument: str, quote_instrument: str, at_ns: int
    ) -> ops.ComputeDateResult | None:
        """The date read's spot date for the pair at a moment (W3.20), or
        None where it answers none: never a date worked out here. Asked of
        the latest rules and calendars held (`as_of_ns` zero), so a rule the
        deployment pulled after the moment answers the next ask; the moment
        chooses the trade date, and the answer's basis names the versions."""
        if self._unheard >= UNHEARD_MOST:
            self._last_outcome = "not asked yet"
            return None
        try:
            with _in_time():
                settles = await self.compute_date(
                    spot=ops.SpotDateInputs(
                        pair_instrument_ids=[base_instrument, quote_instrument], at_ns=at_ns
                    ),
                    as_of_ns=0,
                )
        except meridian.MeridianError as failed:
            self._not_heard(failed)
            self._last_outcome = said(failed)
            return None
        if settles.outcome == ops.DATE_OUTCOME_COMPUTED and settles.date:
            found: ops.ComputeDateResult = settles
            return found
        self._last_outcome = ops.DateOutcome.Name(settles.outcome)
        return None

    def _fees(self, fill: Json) -> list[meridian.Fee]:
        """A fill's fees, each with its kind, in the account's currency."""
        fees = []
        for name, kind in FILL_FEES.items():
            amount = _number(fill.get(name))
            if amount:
                fees.append(
                    meridian.Fee(kind=kind or None, amount=meridian.Money(amount, self.home))
                )
        for scheme, name in seen_in_fill(fill, "connectivity"):
            self.plugin.note_not_carried(scheme, name)
        return fees

    def _ask_for(
        self, connection: Connection, fill: Json, settles: ops.ComputeDateResult, terms: Json
    ) -> Json:
        """The terms a fill's request is made from, kept before it is sent."""
        transaction_id = str(fill.get("id") or "")
        units, price, at_ns = self._terms(fill)
        raw = self._keep(connection, [call(STREAMED, fill, transaction_id)], "fill")
        fees = [
            [int(fee.kind or 0), f"{fee.amount.amount:f}", fee.amount.currency_code]
            for fee in self._fees(fill)
        ]
        entry: Json = {
            "execution": execution_id(connection.account_id, transaction_id),
            "txn": transaction_id,
            "units": f"{units:f}",
            "price": f"{price:f}",
            "at_ns": at_ns,
            "date": settles.date,
            "basis": _basis_kept(settles.basis),
            "fees": fees,
            "raw": raw.key,
            "since": self._now().isoformat(),
            **terms,
        }
        self._asked.fills[entry["execution"]] = entry
        self._asked.save()
        return entry

    async def _send_fill(self, entry: Json) -> Any:
        """A fill's request, made from its kept terms alone: the same however
        often it is sent."""
        units, at_ns = Decimal(entry["units"]), int(entry["at_ns"])
        on: dict[str, Any] = {"placement_id": entry["placement"]}
        if not entry["placement"]:
            on = {
                "instrument_id": entry["base"],
                "side": BUY if units > 0 else SELL,
                "venue_order_id": entry["order"],
                "venue_client_order_id": entry["client"],
            }
        return await self.report_execution(
            **on,
            venue_account_code=entry["code"],
            venue_execution_id=entry["execution"],
            execution_id_source=ops.EXECUTION_ID_SOURCE_VENUE,
            kind=ops.EXECUTION_KIND_VENUE_REPORTED,
            source=ops.EXECUTION_SOURCE_PRIMARY,
            quantity=abs(units),
            price=meridian.Money(Decimal(entry["price"]), entry["currency"]),
            trade_time_ns=at_ns,
            trade_date=moments.trading_day(at_ns).isoformat(),
            finality=meridian.Finality(level=ops.FINALITY_LEVEL_FINAL, at_ns=at_ns),
            computed_settlement_date=entry["date"],
            settlement_date_basis=_basis_again(entry["basis"]),
            fees=[
                meridian.Fee(kind=kind or None, amount=meridian.Money(Decimal(amount), code))
                for kind, amount, code in entry["fees"]
            ],
            raw_record=self.plugin.raw_record(entry["raw"]),
            idempotency_key=f"fill:{ops.FINALITY_LEVEL_FINAL}:{entry['execution']}",
        )

    async def _book_fill(
        self, connection: Connection, fill: Json, entry: Json, retried: bool
    ) -> bool:
        """A fill sent from its kept terms, and once the book holds it, what
        follows from it; kept waiting where it is not answered. True where it
        is done with."""
        name = f"{entry['placement'] or entry['order']}: fill {entry['execution']}"
        worked = self.working.get(entry["placement"])
        outcome, done = HELD, None
        if worked is None or entry["execution"] not in worked.executions:
            key = f"fill:{entry['execution']}"
            outcome, done = await self._told(key, name, entry, lambda: self._send_fill(entry))
        if outcome == WAITS:
            self._asked.save()
            if not retried:
                self._wait(fill)
            return False
        if outcome == REFUSED:
            opened = _opened(fill)
            if opened:
                # Its trade's financing, held till now and each later day's,
                # is on no fill in the book: set aside too (`_financed`).
                self._trades.value.setdefault("refused", {})[
                    execution_id(entry["code"], opened)
                ] = entry["execution"]
                self._trades.save()
                await self._charge_held(connection, opened)
            if entry["placement"]:
                units = self._asked.refused_units.setdefault(entry["placement"], {})
                units[entry["execution"]] = entry["units"]
            # The trades it closed may be other fills', which the book holds.
            raw = self.plugin.raw_record(entry["raw"])
            await self._closing_charges(connection, fill, entry["txn"], entry["at_ns"], raw)
        elif entry["placement"]:
            await self._own_booked(connection, worked, fill, entry, done)
        else:
            await self._outside_booked(connection, fill, entry, done)
        self._asked.fills.pop(entry["execution"], None)
        self._asked.save()
        return True

    async def _report_fill(
        self, connection: Connection, worked: Worked | None, fill: Json, retried: bool = False
    ) -> bool:
        """A fill of a placement's order reported, or kept waiting for its
        value date or the book's answer; True where it is done with."""
        transaction_id = str(fill.get("id") or "")
        venue_id = execution_id(connection.account_id, transaction_id)
        entry = self._asked.fills.get(venue_id)
        if entry is None:
            if worked is None:
                return False
            units, price, at_ns = self._terms(fill)
            if units == 0 or price is None:
                log.warning(
                    "%s: a fill states no units or price: %s",
                    worked.placement_id,
                    transaction_id,
                )
                return True
            settles = await self._value_date(
                worked.base_instrument, worked.quote_instrument, at_ns
            )
            if settles is None:
                if not retried:
                    self._wait(fill)
                self._once(
                    f"wait:{transaction_id}",
                    f"{worked.placement_id}: no value date yet for fill {venue_id} "
                    f"({self._last_outcome}); asked again each poll, never guessed",
                )
                return False
            if self.latency is not None and not retried:
                # OANDA's time of the fill to its reading here (contract v27).
                delay = moments.of(self._now()) - at_ns
                if delay > 0:
                    self.latency.fill_delay(SESSION, delay)
            terms = {
                "placement": worked.placement_id,
                "order": str(fill.get("orderID") or ""),
                "code": worked.code,
                "pair": worked.pair,
                "base": worked.base_instrument,
                "quote": worked.quote_instrument,
                "currency": worked.quote,
            }
            entry = self._ask_for(connection, fill, settles, terms)
        return await self._book_fill(connection, fill, entry, retried)

    async def _own_booked(
        self, connection: Connection, worked: Worked | None, fill: Json, entry: Json, done: Any
    ) -> None:
        """What follows from a placement's fill the book holds."""
        if worked is not None and entry["execution"] not in worked.executions:
            execution = getattr(done, "execution", None)
            worked.executions[entry["execution"]] = str(
                getattr(execution, "execution_id", "") or ""
            )
            worked.filled += abs(Decimal(entry["units"]))
            if worked.filled >= worked.quantity:
                worked.ended = "filled"
        pair_key = self._booked_pair(
            entry["code"], entry["pair"], entry["base"], entry["quote"]
        )
        charges: list[str] = []
        opened = _opened(fill)
        if opened:
            self._trades.value.setdefault("trades", {})[opened] = entry["placement"]
            self._trades.save()
            charges = await self._charge_held(connection, opened)
        raw = self.plugin.raw_record(entry["raw"])
        await self._closing_charges(connection, fill, entry["txn"], int(entry["at_ns"]), raw)
        # A fill booked after OANDA rolled its pair: caught up (W11.25). Once
        # for each fill: its date or roll is saved with the note of it, so a
        # stop before the fill is done with adds neither again.
        followed: list[str] = self._rolling.value.setdefault("followed", [])
        if entry["execution"] not in followed:
            followed.append(entry["execution"])
            del followed[:-KEPT_MOST]
            self._catch_up(
                pair_key,
                entry["date"],
                entry["txn"],
                charges,
                f"catch-up:{entry['code']}:{entry['txn']}",
            )
            self._rolling.save()
        await self._retry_rolls({pair_key})

    def _terms(self, fill: Json) -> tuple[Decimal, Decimal | None, int]:
        """A fill's units (signed as OANDA signs them), price and moment."""
        units = _number(fill.get("units")) or Decimal(0)
        price = _number(fill.get("fullVWAP")) or _number(fill.get("price"))
        at_ns = moments.ns(fill.get("time")) or moments.of(self._now())
        return units, price, at_ns

    async def _closing_charges(
        self,
        connection: Connection,
        fill: Json,
        transaction_id: str,
        at_ns: int,
        raw: ops.RawRecordRef,
    ) -> None:
        """A trade a fill closed or reduced settles its financing: a charge
        on the placement that opened it."""
        closing = list(fill.get("tradesClosed") or [])
        if isinstance(fill.get("tradeReduced"), dict):
            closing.append(fill["tradeReduced"])
        for each in closing:
            amount = _number(each.get("financing")) if isinstance(each, dict) else None
            if amount:
                await self._financed(
                    connection,
                    transaction_id,
                    str(each.get("tradeID") or ""),
                    amount,
                    at_ns,
                    raw,
                )

    # ── Venue-originated fills (contract v23) ───────────────────────────

    @property
    def _originals(self) -> dict[str, Json]:
        held: dict[str, Json] = self._rolling.value.setdefault("originated", {})
        return held

    async def _originated(
        self, connection: Connection, fill: Json, retried: bool = False
    ) -> bool:
        """A fill of an order no placement names -- taken in OANDA's own
        platform, or made by OANDA itself -- reported on no placement for
        its `ems` to accept or answer DK (W11.11); True where it is done
        with, False where it waits."""
        transaction_id = str(fill.get("id") or "")
        order_id = str(fill.get("orderID") or "")
        venue_id = execution_id(connection.account_id, transaction_id)
        entry = self._asked.fills.get(venue_id)
        if entry is not None:
            return await self._book_fill(connection, fill, entry, retried)
        held = self._originals.get(order_id)
        if held is not None and held.get("execution") == venue_id:
            return True
        name = str(fill.get("instrument") or "")
        pair = self._pairs.get(name)
        if pair is None:
            await self._read_pairs()
            pair = self._pairs.get(name)
        if pair is None or not pair.tradeable:
            self._once(
                f"outside:{transaction_id}",
                f"{connection.code}: OANDA filled an order no placement names ({order_id}) in "
                f"{name}, which is not a currency pair: not this plugin's, kept as received",
            )
            return True
        units, price, at_ns = self._terms(fill)
        if units == 0 or price is None:
            log.warning("%s: a fill states no units or price: %s", order_id, transaction_id)
            return True
        with _in_time():
            base_instrument = pair.base_instrument or await self._cash(pair.base)
            quote_instrument = pair.quote_instrument or await self._cash(pair.quote)
        if not (base_instrument and quote_instrument):
            if not retried:
                self._wait(fill)
            self._once(
                f"wait:{transaction_id}",
                f"{connection.code}: the deployment holds no cash instrument for {name}'s "
                f"currencies; its fill {venue_id} on no placement asked again each poll",
            )
            return False
        self._pairs.resolved(name, base_instrument, quote_instrument)
        settles = await self._value_date(base_instrument, quote_instrument, at_ns)
        if settles is None:
            if not retried:
                self._wait(fill)
            self._once(
                f"wait:{transaction_id}",
                f"{connection.code}: no value date yet for fill {venue_id} on no placement "
                f"({self._last_outcome}); asked again each poll, never guessed",
            )
            return False
        terms = {
            "placement": "",
            "order": order_id,
            "client": str(fill.get("clientOrderID") or ""),
            "code": connection.code,
            "pair": name,
            "base": base_instrument,
            "quote": quote_instrument,
            "currency": pair.quote,
        }
        entry = self._ask_for(connection, fill, settles, terms)
        return await self._book_fill(connection, fill, entry, retried)

    async def _outside_booked(
        self, connection: Connection, fill: Json, entry: Json, done: Any
    ) -> None:
        """What follows from a fill on no placement the book holds."""
        order_id, opened = entry["order"], _opened(fill)
        known = self._originals.get(order_id)
        again = known is not None and known.get("execution") == entry["execution"]
        self._originals[order_id] = {
            "code": entry["code"],
            "pair": entry["pair"],
            "base": entry["base"],
            "quote": entry["quote"],
            "value_date": entry["date"],
            "txn": entry["txn"],
            "execution": entry["execution"],
            "trade": opened,
            "charges": known["charges"] if known is not None and again else [],
            "adopted": known["adopted"] if known is not None and again else "",
        }
        self._rolling.save()
        log.info(
            "%s: OANDA filled an order no placement names (%s), taken outside the platform: "
            "reported on no placement, for its ems to accept or answer DK",
            entry["code"],
            order_id,
        )
        if opened:
            await self._charge_held(connection, opened)
        raw = self.plugin.raw_record(entry["raw"])
        await self._closing_charges(connection, fill, entry["txn"], int(entry["at_ns"]), raw)
        if done is None or entry.get("why"):
            # Booked before its answer was heard, so its ems may have
            # accepted it already, on a placement heard and passed over.
            with _in_time():
                made = await self._in_book(
                    f"accept:{order_id}",
                    lambda p: order_id in (p.venue_order_id, *p.venue_order_ids),
                )
            if made is not None:
                await self._adopt(made[0])

    def _originated_trade(self, trade_id: str) -> Json | None:
        for held in self._originals.values():
            if trade_id and held.get("trade") == trade_id and not held.get("adopted"):
                return held
        return None

    async def _adopt(self, placement: ops.Placement) -> bool:
        """A placement an accept created (W11.23), naming a venue order whose
        fill was reported on no placement: its trade's financing charged
        again on it, and a catch-up roll where OANDA rolled the trade before
        the accept (W11.25). True where the placement is one."""
        ids = list(
            dict.fromkeys(
                i for i in (placement.venue_order_id, *placement.venue_order_ids) if i
            )
        )
        named = [i for i in ids if i in self._originals]
        if not named:
            return False
        connection = self._connection()
        if connection is None:
            return True
        pid = placement.placement_id
        groups: dict[tuple[str, str], tuple[str, list[str]]] = {}
        new = [o for o in named if not self._originals[o].get("adopted")]
        kept: list[str] = []
        for order_id in new:
            held = self._originals[order_id]
            if held.get("trade"):
                self._trades.value.setdefault("trades", {})[held["trade"]] = pid
            again: list[str] = []
            for charge in held.get("charges") or []:
                kept.append(
                    self._keep_charge(
                        of=charge["key"],
                        code=str(held["code"]),
                        placement_id=pid,
                        order=pid,
                        amount=charge["amount"],
                        currency=charge["currency"],
                        day=charge["day"],
                        raw=charge["raw"],
                    )
                )
                again.append(charge["key"])
            pair_key = self._booked_pair(
                held["code"], held["pair"], held["base"], held["quote"]
            )
            group = (pair_key, str(held["value_date"]))
            first, collected = groups.get(group, (str(held["txn"]), []))
            if _txn(str(held["txn"])) < _txn(first):
                first = str(held["txn"])
            groups[group] = (first, collected + again)
            log.info("%s: OANDA's order %s accepted to %s", connection.code, order_id, pid)
        if not new:
            return True
        # Every charge and roll is kept before the accept is noted as taken,
        # and only then is any sent: a stop anywhere here loses none.
        self._asked.save()
        self._trades.save()
        for (pair_key, value_date), (first, charges) in groups.items():
            self._catch_up(pair_key, value_date, first, charges, f"catch-up:{pid}:{value_date}")
        for order_id in new:
            self._originals[order_id]["adopted"] = pid
        self._rolling.save()
        for key in kept:
            await self._send_unless_behind(key)
        await self._retry_rolls({pair_key for pair_key, _ in groups})
        return True

    # ── Financing, and the value-date roll (contract v23) ───────────────

    async def _financing(self, connection: Connection, financing: Json) -> None:
        """OANDA's roll: each open trade's financing charged, then a
        value-date roll for each pair it rolled (W11.25)."""
        at_ns = moments.ns(financing.get("time")) or moments.of(self._now())
        transaction_id = str(financing.get("id") or "")
        raw = self._keep(connection, [call(STREAMED, financing, transaction_id)], "financing")
        rolls: dict[str, Json] = self._rolling.value.setdefault("rolls", {})
        rolled: dict[str, list[str]] = {}
        for position in financing.get("positionFinancings") or []:
            if not isinstance(position, dict) or not position.get("instrument"):
                continue
            charges: list[str] = []
            for each in position.get("openTradeFinancings") or []:
                if not isinstance(each, dict):
                    continue
                amount = _number(each.get("financing"))
                if amount:
                    charged = await self._financed(
                        connection,
                        transaction_id,
                        str(each.get("tradeID") or ""),
                        amount,
                        at_ns,
                        raw,
                    )
                    if charged:
                        charges.append(charged)
            pair_key = _pair_key(connection.code, str(position["instrument"]))
            rolls[pair_key] = {"txn": transaction_id, "at_ns": at_ns, "raw": raw.key}
            rolled[pair_key] = charges
        for pair_key, charges in rolled.items():
            self._keep_roll(
                {
                    "pair_key": pair_key,
                    "txn": transaction_id,
                    "at_ns": at_ns,
                    "charge_ids": self._charge_ids(charges),
                    "charges": charges,
                    "raw": raw.key,
                }
            )
        self._rolling.save()
        await self._retry_rolls(set(rolled))

    async def _financed(
        self,
        connection: Connection,
        transaction_id: str,
        trade_id: str,
        financing: Decimal,
        at_ns: int,
        raw: ops.RawRecordRef,
    ) -> str:
        """A trade's financing, once: a charge of kind financing on the
        placement whose fill opened it, its key (`<transaction>:<trade>`)
        returned, whether or not it is answered yet; on no placement for a
        trade a venue-originated fill opened, kept unplaced until an accept
        (W11.12); held while the trade's opening fill waits; set aside where
        the book refused that fill; none for a trade no fill it reported
        opened (the account's history). OANDA's amount signed as a fee is:
        paid positive."""
        key = f"{transaction_id}:{trade_id}"
        charged: list[str] = self._trades.value.setdefault("charged", [])
        placement_id = (self._trades.value.get("trades") or {}).get(trade_id)
        if key in charged or any(
            (e["code"], e["of"]) == (connection.code, key) for e in self._asked.charges.values()
        ):
            return key if placement_id else ""
        day = moments.trading_day(at_ns).isoformat()
        amount = f"{-financing:f}"
        if placement_id:
            await self._charge(
                of=key,
                code=connection.code,
                placement_id=placement_id,
                order=placement_id,
                amount=amount,
                currency=self.home,
                day=day,
                raw=raw.key,
            )
            return key
        held = self._originated_trade(trade_id)
        if held is not None:
            charges = held.setdefault("charges", [])
            if all(each["key"] != key for each in charges):
                charges.append(
                    {
                        "key": key,
                        "amount": amount,
                        "currency": self.home,
                        "day": day,
                        "raw": raw.key,
                    }
                )
                self._rolling.save()
            order = next(o for o, each in self._originals.items() if each is held)
            await self._charge(
                of=key,
                code=connection.code,
                placement_id="",
                order=order,
                amount=amount,
                currency=self.home,
                day=day,
                raw=raw.key,
            )
            return ""
        refused = (self._trades.value.get("refused") or {}).get(
            execution_id(connection.code, trade_id)
        )
        if refused:
            name = f"{connection.code}: financing {key}"
            why = f"the book refused the fill {refused}, which opened its trade"
            log.error("%s: not charged, set aside: %s", name, why)
            entry = {"of": key, "amount": amount, "currency": self.home, "day": day}
            at = self._now().isoformat()
            self._asked.set_aside(
                f"charge:{connection.code}:{key}", name, why, at, {**entry, "raw": raw.key}
            )
            self._asked.save()
            return ""
        if trade_id and any(_opened(fill) == trade_id for fill in self._waiting.value):
            waits: list[Json] = self._rolling.value.setdefault("held_charges", {}).setdefault(
                trade_id, []
            )
            if all(each.get("key") != key for each in waits):
                waits.append(
                    {
                        "key": key,
                        "txn": transaction_id,
                        "amount": f"{financing:f}",
                        "at_ns": at_ns,
                        "raw": raw.key,
                    }
                )
                self._rolling.save()
        return ""

    async def _charge(self, **terms: str) -> None:
        """A charge kept, then sent unless an earlier report of its order
        waits."""
        key = self._keep_charge(**terms)
        self._asked.save()
        await self._send_unless_behind(key)

    async def _send_unless_behind(self, key: str) -> None:
        kept = self._asked.charges.get(key)
        if kept is not None and not self._charge_behind(kept):
            await self._send_charge(key)

    def _keep_charge(
        self,
        *,
        of: str,
        code: str,
        placement_id: str,
        order: str,
        amount: str,
        currency: str,
        day: str,
        raw: str,
    ) -> str:
        """A charge's terms, to be saved before it is sent, and its key: the
        account's, OANDA's transaction's, the trade's and the placement's
        (none before an accept), so however often it is asked the book
        records it once."""
        key = f"charge:{code}:{of}:{placement_id}"
        if key not in self._asked.charges:
            self._asked.charges[key] = {
                "of": of,
                "code": code,
                "txn": of.split(":", 1)[0],
                "placement": placement_id,
                "order": order,
                "amount": amount,
                "currency": currency,
                "day": day,
                "raw": raw,
                "since": self._now().isoformat(),
            }
        return key

    async def _send_charge(self, key: str) -> bool:
        """A kept charge sent from its terms; True where it is done with."""
        entry = self._asked.charges[key]
        amount = meridian.Money(Decimal(entry["amount"]), entry["currency"])
        outcome, done = await self._told(
            key,
            f"{entry['placement'] or entry['order']}: financing {entry['of']}",
            entry,
            lambda: self.report_charge(
                placement_id=entry["placement"],
                fee=meridian.Fee(kind=ops.FEE_KIND_FINANCING, amount=amount),
                trade_date=entry["day"],
                settlement_date=entry["day"],
                raw_record=self.plugin.raw_record(entry["raw"]),
                idempotency_key=key,
            ),
        )
        if outcome != WAITS:
            charged: list[str] = self._trades.value.setdefault("charged", [])
            if entry["of"] not in charged:
                charged.append(entry["of"])
                self._trades.save()
            charge_id = _charge_id(done)
            if charge_id:
                self._rolling.value.setdefault("charge_ids", {})[entry["of"]] = charge_id
                self._rolling.save()
            del self._asked.charges[key]
        self._asked.save()
        return outcome != WAITS

    def _charge_ids(self, charges: Sequence[str]) -> list[str]:
        """The `CHG-` IDs the book gave the charges of these keys."""
        known: dict[str, str] = self._rolling.value.get("charge_ids") or {}
        return [known[key] for key in charges if key in known]

    def _uncharged(self, roll: Json) -> bool:
        """Whether a charge a roll names is not answered yet."""
        named = roll.get("charges") or []
        code = str(roll["pair_key"]).split("|", 1)[0]
        return any(
            entry["placement"] and entry["code"] == code and entry["of"] in named
            for entry in self._asked.charges.values()
        )

    async def _charge_held(self, connection: Connection, trade_id: str) -> list[str]:
        """The financing held for a trade while its opening fill waited,
        charged now it is reported; the charges' keys."""
        held: dict[str, list[Json]] = self._rolling.value.get("held_charges") or {}
        waits = held.get(trade_id) or []
        made = []
        for each in waits:
            charged = await self._financed(
                connection,
                str(each["txn"]),
                trade_id,
                Decimal(each["amount"]),
                int(each["at_ns"]),
                self.plugin.raw_record(each["raw"]),
            )
            if charged:
                made.append(charged)
        if waits:
            del held[trade_id]
            self._rolling.save()
        return made

    def _booked_pair(self, code: str, pair: str, base: str, quote: str) -> str:
        """The pair's entry in the book's pending dates, made where new."""
        key = _pair_key(code, pair)
        pairs: dict[str, Json] = self._rolling.value.setdefault("pairs", {})
        held = pairs.setdefault(key, {"dates": []})
        held.update(code=code, pair=pair, base=base, quote=quote)
        self._rolling.save()
        return key

    def _catch_up(
        self,
        pair_key: str,
        from_date: str,
        fill_transaction: str,
        charges: list[str],
        key: str,
    ) -> None:
        """Lines a fill booked at `from_date`: where OANDA's latest roll of
        the pair followed the fill, a catch-up roll from that date to the
        date read's answer for the roll's moment (W11.25, approved
        2026-10-13); otherwise the date is held as the pair's. Kept, for its
        caller to save and send."""
        roll = (self._rolling.value.get("rolls") or {}).get(pair_key)
        if roll is None or _txn(str(roll["txn"])) <= _txn(fill_transaction):
            held = self._rolling.value["pairs"][pair_key]
            held["dates"] = sorted(set(held["dates"]) | {from_date})
            return
        self._keep_roll(
            {
                "pair_key": pair_key,
                "txn": roll["txn"],
                "at_ns": roll["at_ns"],
                "charge_ids": self._charge_ids(charges),
                "charges": charges,
                "raw": roll["raw"],
                "from": from_date,
                "key": key,
            }
        )

    def _keep_roll(self, entry: Json) -> None:
        """A roll put with those that wait, once, for its caller to save
        before it is sent."""
        waiting: list[Json] = self._rolling.value.setdefault("waiting_rolls", [])
        same = ("pair_key", "txn", "from", "key")
        if all(any(each.get(k) != entry.get(k) for k in same) for each in waiting):
            waiting.append(entry)

    async def _roll(self, entry: Json) -> bool:
        """One kept value-date roll (W11.25): the pending lines this
        instance's fills and rolls left on each earlier date in the pair,
        moved to the date read's answer for the roll's moment, never a date
        worked out here. A catch-up names its own from date. True where done,
        and no longer kept; it stays, in order, while the date read answers
        none or the book does not answer."""
        held = (self._rolling.value.get("pairs") or {}).get(entry["pair_key"])
        catching_up = bool(entry.get("from"))
        if held is None or not (catching_up or held.get("dates")):
            self._roll_done(entry)
            return True
        if self._uncharged(entry):
            # It names its charges: it follows once the book has answered them.
            return False
        at_ns = int(entry["at_ns"])
        dates = set(held["dates"])
        asked = entry.get("asked")
        if asked is None:
            answer = await self._value_date(str(held["base"]), str(held["quote"]), at_ns)
            if answer is None:
                self._once(
                    f"roll:{entry['txn']}:{entry['pair_key']}:{entry.get('from', '')}",
                    f"{held['code']}: no value date yet for OANDA's roll of {held['pair']} at "
                    f"{moments.rfc3339(at_ns)} ({self._last_outcome}); asked again each poll, "
                    "never guessed",
                )
                return False
            to = answer.date
            if catching_up:
                froms = [str(entry["from"])] if str(entry["from"]) < to else []
            else:
                # Lines on a date the roll's trading day has reached are not
                # pending any more: OANDA held no trade there to roll.
                day = moments.trading_day(at_ns).isoformat()
                froms = sorted(d for d in dates if day < d < to)
            # Saved before it is sent: sent again as it was, after a stop too.
            asked = entry["asked"] = {
                "to": to,
                "froms": froms,
                "basis": _basis_kept(answer.basis),
                "charge_ids": (
                    self._charge_ids(entry["charges"])
                    if "charges" in entry
                    else list(entry["charge_ids"])
                ),
            }
            self._rolling.save()
        to, froms = asked["to"], asked["froms"]
        for n, from_date in enumerate(froms):
            ids = asked["charge_ids"] if n == len(froms) - 1 else []
            key = entry.get("key") or f"roll:{held['code']}:{entry['txn']}:{held['pair']}"
            key = f"{key}:{from_date}"
            outcome, _ = await self._told(
                key,
                f"{held['code']}: OANDA's roll {entry['txn']} of {held['pair']} "
                f"from {from_date}",
                entry,
                lambda key=key, from_date=from_date, ids=ids: self.report_value_date_roll(  # type: ignore[misc]
                    venue_account_code=str(held["code"]),
                    pair_instrument_ids=[str(held["base"]), str(held["quote"])],
                    from_value_date=from_date,
                    to_value_date=to,
                    value_date_basis=_basis_again(asked["basis"]),
                    rolled_at_ns=at_ns,
                    charge_ids=ids,
                    raw_record=self.plugin.raw_record(str(entry["raw"])),
                    idempotency_key=key,
                ),
            )
            if outcome == WAITS:
                # The dates before it are answered from the book again, under
                # their own keys.
                self._rolling.save()
                return False
            if outcome == REFUSED:
                self._asked.save()
        if catching_up:
            dates.add(to if froms else str(entry["from"]))
        else:
            day = moments.trading_day(at_ns).isoformat()
            dates = {d for d in dates if d >= to or (froms and d > max(froms))} | (
                {to} if froms else set()
            )
        held["dates"] = sorted(dates)
        self._roll_done(entry)
        return True

    def _roll_done(self, entry: Json) -> None:
        """A roll no longer kept, saved with the dates it left."""
        waiting = self._rolling.value.get("waiting_rolls") or []
        self._rolling.value["waiting_rolls"] = [each for each in waiting if each is not entry]
        self._rolling.save()

    async def _retry_rolls(self, pairs: set[str] | None = None) -> None:
        """The rolls kept, of `pairs` or of all, each pair's in order."""
        stuck: set[str] = set()
        for entry in list(self._rolling.value.get("waiting_rolls") or []):
            pair_key = entry["pair_key"]
            if pair_key in stuck or (pairs is not None and pair_key not in pairs):
                continue
            if self._unheard >= UNHEARD_MOST or not await self._roll(entry):
                stuck.add(pair_key)

    async def _retry_waiting(self, connection: Connection) -> None:
        """What waits tried again, the least lately tried first, each order's
        in OANDA's order, as far as the book answers."""
        seen: set[str] = set()
        while self._unheard < UNHEARD_MOST:
            fills = {
                self._transaction_named(each): each
                for each in self._waiting.value
                if not self._behind(each)
            }
            charges = [
                key
                for key, each in self._asked.charges.items()
                if not self._charge_behind(each)
            ]
            ready = [key for key in (*fills, *charges) if key not in seen]
            if not ready:
                return
            turn = min(ready, key=lambda key: self._tried.get(key, 0))
            seen.add(turn)
            self._turns += 1
            self._tried[turn] = self._turns
            try:
                if turn in fills:
                    done = await self._again(connection, fills[turn])
                else:
                    done = await self._send_charge(turn)
            except meridian.MeridianError as failed:
                self._not_heard(failed)
                log.warning("%s waits: %s", turn, said(failed))
                continue
            if done:
                self._tried.pop(turn, None)
            if done and turn in fills:
                self._done_waiting(fills[turn])

    async def _again(self, connection: Connection, transaction: Json) -> bool:
        """One waiting transaction tried again; True where it is done with."""
        if self._account_named(transaction) != connection.account_id:
            return False  # another account's, in use before: taken on its return
        if transaction.get("type") == "ORDER_CANCEL":
            await self._cancelled(connection, transaction)
            return True
        if transaction.get("type") == CHANGE_ANSWERED:
            return await self._send_change(transaction)
        client = str(transaction.get("clientOrderID") or "")
        order_id = str(transaction.get("orderID") or "")
        worked = self._by_order(connection.account_id, order_id, client)
        pid = placement_of_client(client) if client else ""
        if worked is None and not (pid and pid in self._sent):
            return await self._originated(connection, transaction, retried=True)
        if worked is None and self._transaction_named(transaction) not in self._asked.fills:
            # Its own order, ended in the book, so not worked again on start.
            with _in_time():
                found = await self._in_book(pid, lambda p: p.placement_id == pid)
            if found is not None:
                worked = await self._work_again(*found)
                state = found[0].status.state
                working = (ops.PLACEMENT_STATE_SENT, ops.PLACEMENT_STATE_WORKING)
                if worked is not None and state not in working:
                    worked.ended = "ended in the book"
        return await self._report_fill(connection, worked, transaction, retried=True)

    async def _cancelled(self, connection: Connection, cancel: Json) -> None:
        order_id = str(cancel.get("orderID") or "")
        worked = self._by_order(connection.account_id, order_id, "")
        if worked is None or worked.ended:
            return
        reason = str(cancel.get("reason") or "")
        if reason == REPLACED_REASON:
            return
        if str(cancel.get("orderID")) != worked.oanda_order_id:
            return
        raw = self._keep(
            connection, [call(STREAMED, cancel, str(cancel.get("id") or ""))], "cancel"
        )
        expired = reason in EXPIRED_REASONS
        worked.ended = "expired" if expired else "cancelled"
        await self.report_placement(
            placement_id=worked.placement_id,
            event=ops.PLACEMENT_EVENT_EXPIRED if expired else ops.PLACEMENT_EVENT_CANCELLED,
            raw_record=raw,
        )

    # ── The catalogue ───────────────────────────────────────────────────

    def catalogue(self, connection: Connection) -> tuple[tuple[int, tuple[int, ...]], ...]:
        """What OANDA's order endpoint takes on the account: none while the
        connection is read-only."""
        if not connection.trading:
            return ()
        return tuple((kind, OFFERED_TIMES[kind]) for kind in ORDER_TYPES)

    @staticmethod
    def placement_types(connection: Connection) -> tuple[int, ...]:
        """The placement types OANDA takes on the account (contract v27,
        W11.20): direct market access alone; none while read-only."""
        return PLACEMENT_TYPES if connection.trading else ()

    async def publish(self) -> None:
        """The account's catalogue, where it changed since last published."""
        connection = self._connection()
        if connection is None:
            return
        offered = self.catalogue(connection)
        environment = connection.venue.environment
        types = self.placement_types(connection)
        if self.published.get(connection.code) == (offered, environment, types):
            return
        stated_at = moments.of(self._now())
        await self.report_venue_catalogue(
            catalogue=meridian.VenueCatalogue(
                venue_account_code=connection.code,
                order_types=[
                    meridian.VenueOrderType(
                        order_type=ops.OrderType.Name(kind),
                        times_in_force=[ops.TimeInForce.Name(t) for t in tifs],
                        stated_at_ns=stated_at,
                    )
                    for kind, tifs in offered
                ],
                execution_acknowledgement=ops.EXECUTION_ACKNOWLEDGEMENT_NONE,
                # The environment the session reached (contract v26, W11.20).
                environment=environment,
                # The placement types it takes (contract v27, W11.20).
                placement_types=[ops.PlacementType.Name(t) for t in types],
            )
        )
        self.published[connection.code] = (offered, environment, types)

    # ── Raw records ─────────────────────────────────────────────────────

    def _keep(self, connection: Connection, calls: list[Json], what: str) -> ops.RawRecordRef:
        key = ""
        if self._raw is not None:
            key = self._raw.keep_trading(
                connection.account_id,
                self._now(),
                calls,
                connection.synthetic,
                self._secrets(),
            )
        reference: ops.RawRecordRef = self.plugin.raw_record(
            f"trading/{connection.account_id}/{key or 'unkept'}/{what}"
        )
        return reference

    def _once(self, key: str, said: str) -> None:
        if key not in self._said:
            self._said.add(key)
            log.info("%s", said)

    # ── Running ─────────────────────────────────────────────────────────

    async def follow(self) -> None:
        """The account's transaction stream: each transaction a cue to read
        the transactions since the last taken, so stream and poll take the
        same ones in order; reconnected after a pause when it ends."""
        while True:
            connection = self._connection()
            if connection is None:
                await asyncio.sleep(1)
                continue
            try:
                async for heard in connection.venue.stream(connection.account_id):
                    if self.latency is not None:
                        # A transaction or a heartbeat: the session's sign of
                        # life (contract v27).
                        self.latency.alive(SESSION)
                    if heard.get("type") == "HEARTBEAT":
                        continue
                    async with self._turn():
                        await self._take_transactions()
                    if self._connection() != connection:
                        break
            except VenueError as failure:
                self.shown.error = str(failure)
                log.warning("the transaction stream ended: %s", failure)
            except meridian.MeridianError as failure:
                log.warning("a streamed transaction was not taken: %s", failure)
            await asyncio.sleep(2)

    async def run(self) -> None:
        """Start, follow the stream and poll until cancelled. Placements and
        instructions are heard on the plugin's one stream (`meridian.run`),
        opened before there is a connection: those heard before start are
        left to start's reads, which come after them (`waits_to_start`)."""
        while self._connection() is None:
            await asyncio.sleep(1)
        async with self._turn():
            self.started = True
            await self.start()
        following = asyncio.create_task(self.follow())
        try:
            while True:
                try:
                    await self.poll()
                    await self.publish()
                except meridian.MeridianError as failure:
                    self.shown.error = str(failure)
                    log.warning("this poll stopped: %s", failure)
                await asyncio.sleep(self._poll_seconds())
        finally:
            following.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await following


def _note(body: Json) -> str:
    from .raw import dumps

    return dumps(body)
