"""The typed records the pages' routes take and answer, for a person's form
and an agent's tool alike (contract v12).

Each action's record names its inputs as its form names them, so one path
names one field for a person and one argument for an agent, and a refusal
names it by that path. The reads answer what their page shows, as data:
under Manage, how the connection is and which external account it reaches,
linked or not, and no account's data (a plugin admin is account agnostic);
under Open and View, the statement of the account the person may read.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from meridian.roles import custody, data

#: The longest ID or name a form here takes.
MOST_ID = 200


# ── Actions ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class AccountAsked:
    """Which of the accounts the token reaches to use, by its v20 ID, as
    read_connections lists it under `reached`."""

    account_id: str = field(
        default="",
        metadata={
            "max_length": MOST_ID,
            "description": "the v20 account, as read_connections lists it under reached",
        },
    )


@dataclass(frozen=True)
class AccountChosen:
    """The account in use after the action, and the connection it makes:
    a new one is read-only."""

    account_id: str
    connection_id: str
    trading: bool
    said: str


@dataclass(frozen=True)
class ListAgainAsked:
    """List the accounts the token reaches again, now. Takes nothing."""


@dataclass(frozen=True)
class ListedAgain:
    """What OANDA's listing answered: how many accounts the token reaches,
    why it did not list them where it did not, and where that was OANDA's
    own failure, when it is asked again by itself (ISO 8601, UTC)."""

    listed: bool
    accounts: int
    listing_error: str
    listing_retry_at: str
    said: str


@dataclass(frozen=True)
class ReadAsked:
    """Read OANDA now; `back` is the page a browser is answered with."""

    back: str = field(default="", metadata={"max_length": MOST_ID})


@dataclass(frozen=True)
class ReadStarted:
    said: str


@dataclass(frozen=True)
class LinkAsked:
    """Link the external account the connection reaches to one of the
    deployment's (`link`), create one for it and link it (`create`, for a
    deployment admin alone), or unlink it (`unlink`)."""

    intent: str = field(default="", metadata={"choices": ("link", "create", "unlink")})
    external_account_id: str = field(
        default="",
        metadata={"max_length": MOST_ID, "description": "as read_account_links names it"},
    )
    account_id: str = field(
        default="",
        metadata={"max_length": MOST_ID, "description": "the deployment's account, to link"},
    )
    new_account_name: str = field(default="", metadata={"max_length": MOST_ID})
    new_account_custodian: str = field(default="", metadata={"max_length": MOST_ID})
    new_account_type: str = field(default="", metadata={"max_length": MOST_ID})


@dataclass(frozen=True)
class Linked:
    external_account_id: str
    account_id: str
    account_name: str
    said: str


# ── Reads ───────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ConnectionRead(custody.ConnectionRead):
    """The connection: its ID, its environment and the agents' guard's
    badge. From 0.6.0 its trading -- read-only until enabled, and the
    placements on it -- is Connection's (`read_connection`, the SDK's
    connectivity sections)."""

    connection_id: str = ""
    environment: str = ""
    # The agents' demo-only guard's two keys (contract v26, G1): the
    # environment its session reached, read from OANDA's host (`paper`,
    # `live`), and the badge both keys make, "Demo", "Live" or "Live
    # (environment not confirmed)".
    reached_environment: str = ""
    badge: str = ""


@dataclass(frozen=True)
class ReachedRead:
    """One account the token reaches, as OANDA lists it: usable, or not and
    why (a v1 account)."""

    account_id: str
    usable: bool = True
    reason: str = ""


@dataclass(frozen=True)
class ConnectionsRead(custody.ConnectionsRead):
    """The connection, and the account it is for: the accounts the token
    reaches (`reached`; `listing_error` where OANDA did not list them, and
    `listing_retry_at` where it is asked again by itself), the one in use
    (`account_id`) and where it came from (`account_from`: `setting`, the
    Account ID setting; `chosen`, an admin's pick here, by
    `account_chosen_by`; empty, none yet), and the one preselected because it
    is the only usable one, which is not in use until an admin confirms it
    with choose_account."""

    connections: list[ConnectionRead] = field(default_factory=list)  # type: ignore[assignment]
    mode: str = ""
    # The Environment setting's saved value where this version cannot read it
    # (`practice`, from before 0.5.0): the SDK delivers it unset (0.31.1), and
    # the agents' guard counts the connection live until it is saved again;
    # empty otherwise.
    environment_to_save: str = ""
    reached: list[ReachedRead] = field(default_factory=list)
    listed: bool = False
    listing_error: str = ""
    # Where OANDA failed to list the accounts (a server error, or no answer):
    # when they are asked for again by itself, ISO 8601 in UTC; empty
    # otherwise.
    listing_retry_at: str = ""
    account_id: str = ""
    account_from: str = ""
    account_chosen_by: str = ""
    preselected: str = ""


@dataclass(frozen=True)
class AccountLinksRead(custody.AccountLinksRead):
    pass


@dataclass(frozen=True)
class PendingRead:
    value_date: str
    quantity: str


@dataclass(frozen=True)
class RowRead:
    """One row of a statement: a currency (or a metal), its quantity, its
    settled quantity, and what is pending on each value date."""

    currency: str
    quantity: str
    settled: str
    pending: list[PendingRead] = field(default_factory=list)


@dataclass(frozen=True)
class StatementRead(custody.StatementRead):
    rows: list[RowRead] = field(default_factory=list)


@dataclass(frozen=True)
class StatementsRead(custody.StatementsRead):
    statements: list[StatementRead] = field(default_factory=list)  # type: ignore[assignment]


@dataclass(frozen=True)
class LakeConnectionRead(data.VenueConnection):
    """The data role's Connection (`read_connection`): the role's common
    fields and OANDA's as the venue (`VenueConnection`), the pricing stream's
    session as `meridian.roles.data.pairs` names it -- "off" while nothing
    stands on it, "connecting", "open", or "waiting" to open again after a
    drop; the pairs on it, how often it opened and dropped, its messages.
    From 0.6.0 the environment, the badge and the account's trading are
    connectivity's sections (`trading`, the SDK's `connection_pages`), and
    OANDA's nuance beside them: where trading on the connection was last
    turned off by a switch away from it, when and why (a person enables it
    again on returning), and how many fills wait for a value date."""

    stream_state: str = "off"
    streaming: int = 0
    stream_opened: int = 0
    stream_dropped: int = 0
    stream_messages: int = 0
    last_message_at: str = ""
    stream_error: str = ""
    trading_turned_off: str = ""
    waiting_for_a_value_date: int = 0
    #: The replaces not sent yet: what OANDA filled is not all read.
    replaces_waiting: int = 0
    #: The reports the book has not answered, sent again each poll: since
    #: when, why the oldest, and whether as many wait as may.
    reports_unanswered: int = 0
    reports_unanswered_since: str = ""
    reports_unanswered_why: str = ""
    reports_full: bool = False
    #: The reports the book refused for good, and the latest.
    reports_refused: int = 0
    reports_refused_last: str = ""
