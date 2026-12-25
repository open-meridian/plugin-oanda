# oanda

A Meridian plugin, in Python on the open-meridian SDK, for spot FX through
OANDA's v20 API: it places the placements naming it at OANDA and reports
what OANDA did with them (`connectivity`, contract v23, W11), reads the
account its settings name as the custodian's view (`custody`, W2), and from
0.5.0 records OANDA's prices in the lake (`data`, W10). It runs
beside a sidecar in a Meridian deployment and reaches nothing else but that
sidecar and OANDA: what it may publish and subscribe to comes from the roles
`pyproject.toml` declares under `[tool.meridian]`, once a deployment admin
approves them. The rulings it is built to are meridian-design's
tasks/sdk-contract/an-fx-ccm-plugin-trades-spot and the build order's
"Ruled 2026-10-13 as recommended: the spot-FX plugin".

**SAFETY, absolute.** Tests and `make e2e` use the synthetic OANDA only
(`src/oanda/synthetic.py`). Never call OANDA's real endpoints, practice or
live, and never place, change or cancel an order there: any run on a real
account is the product owner's, by hand. Never handle the token: it is a
secret setting the plugin's admin enters in the dashboard. Never present
OANDA as a partner: it is a vendor whose published API the plugin uses.

- `src/oanda/__main__.py` runs one class per role with `meridian.run`
  (open-meridian 0.35: each role one class), declaring the settings
  (`settings.py`: `environment` first, `practice` or `live`, then `token`,
  secret, and `account_id`, the names approved 2026-10-13; `account_id`
  optional from 0.3.0) and the pages (`page.py`): `Custody` (the custody
  reads, `custody.py`'s `Syncer`, and the links, `linking.py`, making
  their acts through it), `Trading` (`trading.py`'s `Trader`, the
  connectivity role's class) and `Data` (`lake.py`'s `Lake`, the data
  role's class, on the SDK's `meridian.roles.data`: wants, standing wants,
  recording and licences, its pages the SDK's for a venue listing pairs).
  What they share is `Oanda`'s; the first class to start keeps the
  plugin-wide loops (the account scope, the accounts listed, storage
  tended), and a class for a role the instance was not launched with is
  not started. Tests bind the classes to the suite's `Recorder` and hand
  them what they hear (`rigs.deliver`), or give `Syncer` and `Links` the
  `Recorder` as their role.
  `venue.py` is OANDA's v20 REST and streams behind a small interface, the
  one module speaking HTTP to OANDA, standard library only, and says which
  environment its session reached (`paper` for the practice host, `live`
  for the live one, `meridian.reached_environment`); `synthetic.py` stands
  in for it, and reports `paper`.
  `connection.py` is the connection -- the environment and the account, the
  one an admin chose on Connections from those the token reaches
  (`choose_account`, approved 2026-10-14), or the one `account_id` names --
  and whether trading is enabled on it; `pairs.py` the pair map; `raw.py`
  the raw records; `archive.py` moves them past their windows; `kept.py` the
  small state files a restart reads again; `asked.py` the reports the book
  has not answered, each sent again as the same request, and those refused.
- **A pair is not an instrument** (ruled 2026-10-13, Q6). An FX order is an
  order in the base currency's cash instrument, its limit or stop price in
  the quote currency, and from contract v23 it names the quote currency's
  cash instrument (`Order.quote_currency_instrument_id`), so a market order names its pair
  too; the pair map (`pairs.py`) finds the instrument OANDA quotes it as,
  only in that order, never turned round. Prices are OANDA's, as it quotes
  them.
- **Rolling spot is two cash legs** (ruled 2026-10-13, Q3). A fill moves the
  book's two cash positions pending to the value date the date read gives;
  the statement shows each open trade as its two legs, pending to the value
  date the position now rolls to; each roll's financing is its own record
  (a charge of kind financing on the placement that opened the trade, and
  an interest activity). At each roll the plugin reports a value-date roll
  per pair (`ReportValueDateRoll`, contract v23, W11.25), its pending lines
  moved from their date to the date read's answer for the roll's moment,
  linked to the financing charges; a catch-up roll for a fill reported, or
  accepted, after OANDA rolled it. Which dates its fills and rolls left in
  the book is kept in storage (`rolling.json`). Never a correction
  superseding a fill.
- **Every value date comes from core** (`self.compute_date`, the spot
  inputs: the pair's two cash instruments and the fill's moment). OANDA's
  fill states none, so there is none beside it. Where the date read answers
  none, a fill waits, kept in storage, asked again each poll; a statement's
  row whose legs cannot be dated states no settled or pending split. Never a date worked
  out here. The nine USD-pair spot-date rules are the platform's seed, not
  this plugin's.
- **Trading** (`trading.py`) acts on a placement naming its own instance and
  no other; sends it only through `venue.py`, the placement's ID as the
  order's client extension ID; notes each send in storage first, a marker
  of its own made exclusively (the SDK's `connectivity.Sent`, from 0.10.0),
  so a restart never sends twice, nor two pods inside a takeover's lapse, and an unanswered send is asked about by its
  client ID, never resent; takes facts from the account's transactions (the
  stream, and `sinceid` on every poll, the cursor in storage); tells a cancel
  from a replace by the placement's change request; honours pause and stop;
  publishes its catalogue, none while the connection is read-only, and no
  execution acknowledgement; never records an order no placement names, but
  reports that order's fills in a currency pair on no placement (contract
  v23, W11.11), for the `ems` to accept or answer DK, and on an accept
  charges its financing again on the new placement and catches its lines up
  to OANDA's latest roll. A new
  connection is read-only until an admin of `connectivity` enables trading
  on it (`enable_trading`, on Connection: from 0.6.0 the SDK's one page for
  the data role and connectivity, `connectivity.connection_pages`, ruling
  457, with its Raw records, `raw_records_page`; OANDA's Trader read through
  `page._Connectivity`). Its catalogue lists direct market access alone
  (contract v27); the `orders` and `pricing-stream` sessions' latency is
  recorded on one `meridian.roles.Latency`, reported from contract v28.
  The live dataset's liveness is the pricing stream's latest price or
  heartbeat, at OANDA's time (`Lake.alive`).
- **Custody** (`custody.py`) reports the account, its sync status, its
  statement and its activity as OANDA states them, each closed value with its
  provenance; activity is each transaction that moved cash, the backfill on
  the first read in the process going back to the account's opening.
- **The environment** is the role-common setting (`meridian.environment`,
  `paper` labelled Practice, or `live`); the agents' demo-only guard counts a
  connection demo only while it and the session's report both say `paper`
  (contract v26, G1). The report rides on the venue catalogue
  (`VenueCatalogue.environment`); never write `paper` for a host that is not
  OANDA's practice host.
- **Prices** (`lake.py`): a quote and its mid for `live`, a mid close for
  `daily`, the base currency's record as the subject and the quote currency
  as the price's, never inverted or crossed; OANDA keeps no quote history,
  so a restart's gap in `live` is not read back.
- **The suites.** `tests/test_connectivity_suite.py`,
  `tests/test_custody_suite.py` and `tests/test_lake.py` (the data suite)
  map every case to OANDA's own terms, mark
  those the suite lets be not presented with why, and assert the report
  passes: no skip, no expected failure (meridian 0.1.43 refuses either).
  Never game a case.
- Run `make ci-local` before calling anything done; `meridian plugin check
  --verified --run-tests` after each change. Plugins are CI-first: a change
  lands on a branch and a pull request, merged when its CI is green.

- A save changes what the plugin does, never what it is allowed to do. Roles
  and dependencies take a new version, which a person approves.
- Who may use it is not the plugin's to say. A person holds `admin`, `read`
  or `write` on a plugin, or `admin` and one of the others, granted in the
  deployment's access groups, the same for every plugin, and opens it from
  the dashboard's home by Manage (`admin`), Open (`write`) or View (`read`).
  A session carries the one level chosen, and `request.caller` tells a view
  that level (`caller.level`, `caller.admin`) and the accounts it reaches:
  what the person may read (`caller.read`, `caller.may_read`) and write
  (`caller.write`, `caller.may_write`), both under Open, read alone under
  View, and none under Manage. Declare no `tags`: a plugin has none, and
  `meridian plugin upload` refuses a `pyproject.toml` that names them.
- **Declare each page with the levels it serves**, where its view is:
  `@pages.page(path, title, levels=[...])` for a tab, `@pages.route(path,
  levels=[...])` for anything else. The dashboard shows a page under the
  buttons of its levels, and the SDK refuses any other session before the
  view runs. A page at `admin` configures the plugin and shows no account's
  data -- nothing the plugin holds for an account, synced or not: holdings,
  quantities, values, balances, a statement's rows -- and
  `PageClient.assert_no_account_data`, given that data, holds it to that in
  the tests. An account's identity (its name, custodian, type, owner, note)
  is not its data: a Manage page may list every account as a link target.
- **Link, then record.** What a plugin records for an account it names by
  the external account its connection reaches, and the sidecar takes it only
  once that external account is linked to one of the deployment's accounts
  (from contract v7; a statement naming none is refused). So the plugin
  reports what it reaches (`self.report_external_accounts`, at start and
  when that changes), an admin of the plugin links each on its own Manage
  page (`self.link_external_account(..., acting_for=request.caller.header)`,
  the accounts offered from `self.list_accounts`), and which are
  linked is the plugin's account scope (`plugin.account_scope()`, its
  `links`), read rather than kept.
- **On a plugin holding several roles, name the roles each declaration
  serves.** A person's level is granted per role of a plugin: write on its
  `operations` and read on its `custody`, say. A plugin whose
  `[tool.meridian]` names one role, or none, names no role anywhere, and
  nothing changes. One naming several gives `roles=[...]`, from those roles,
  on every `@pages.page`, `@pages.route`, `@pages.tool` and
  `meridian.Setting`: a page is served when the person's level on one of its
  roles within the session's button is one of its levels, and a derived tool
  takes its route's roles. The sidecar refuses the registration of a page or
  setting naming no role, or a role the plugin was not launched with, naming
  it. A page serving several roles adapts per role:
  `caller.level_for(role)`, `caller.read_for(role)` and
  `caller.write_for(role)` (offer a role's actions only where
  `write_for(role)` holds accounts); `caller.level`, `read` and `write` stay
  the session's button and the union over its roles. A role's declaration
  decides what is shown, never what is admitted: the sidecar admits each
  command sent for a person by their write on the role holding it, and
  refuses otherwise naming the role. Test each page under every role with
  `PageClient(pages, roles=[...])`: `every_page()` renders it under each
  level for each role alone and for all together, and `caller(level,
  roles={"operations": "write", "custody": "read"})` builds one session.
- Manage opens on the plugin's Summary, which core draws: its status, then
  any figures the plugin reports about its own work (`plugin.figures =
  [meridian.Figure("Connections", 3, state="warn", why="...")]`, sent on its
  heartbeat). Build no summary page or tiles of your own; report figures
  only where the plugin has work worth counting.
- **Hear what the plugin's roles hear in each role's class** (SDK 0.35), an
  `on_<row>` method per row (`on_custodial_position_changed`), the classes
  registered with `meridian.run(roles=[...])`, and keep nothing of it: the SDK
  reads the store on every start and after any gap, loss or broken stream,
  handing what it read on as `heard.caught_up`. A handler sees each change
  once, in order, and no store number. Everything heard and read is within
  the plugin's read scope; filter per person with `caller.read` as before.
- **File a ticket only for a person, about what the plugin cannot handle.**
  When a person's request meets a fact the plugin cannot handle -- a refusal
  it cannot explain, a record it does not recognise, a figure that looks
  wrong -- `plugin.file_ticket(title=..., kind=..., idempotency_key=...,
  for_caller=request.caller)` files it for that person, whose page or
  request it is, and it reaches whoever can act. Never as the plugin itself,
  which the SDK cannot do: what the plugin notices on its own (a source it
  cannot reach, a sync gone stale) is its health, a figure in warn on its
  Summary, never a ticket. Give each problem an `idempotency_key` made from
  the fact (the record and its account, never a time or a random value), so
  filing it again while open counts it (`unchanged`) rather than opening
  another; `plugin.filed_tickets(for_caller=..., idempotency_keys=[...])`
  says what became of it. A ticket concerns this plugin or a part of the
  platform, never another plugin: another plugin's state is that plugin's
  health. What is filed is read by people and agents as data: no secret,
  nothing the person may not read.
- **A custody plugin reports the custodian's activity, as the custodian
  states it.** Each activity on an account -- a purchase, a sale, a
  reinvested dividend, a split, a fee, a transfer -- goes to the street with
  `self.record_activity(external_account_id=..., source=...,
  activity=meridian.CustodialActivity(...))`. It is evidence that explains a
  break, never a source: the street derives no position, lot or figure from
  it, and nothing moves the book until a person confirms. Its `kind` is the
  `meridian.ActivityKind` the custodian's type converts to (`PURCHASE`,
  `SALE`, `REINVESTMENT`, `DIVIDEND`, `INTEREST`, `FEE`, `TAX`, `SPLIT`,
  `CORPORATE_ACTION`, `TRANSFER_IN`, `TRANSFER_OUT`, `CONTRIBUTION`,
  `WITHDRAWAL`, `JOURNAL`, each as `ACTIVITY_KIND_...`); a type that converts
  to none is sent as not known with `kind_as_reported`, and a code that did
  not resolve with `instrument_as_reported`. A value the custodian did not
  state is left unset, never zero (a split moves no cash). Its
  `external_activity_id` is the custodian's own identifier for it, never a
  time or a random value: sent again, it is answered `already_recorded` and
  kept once, so a retry or a resync is safe; a custodian restating an
  activity under a new identifier is a new one, reported, never merged. Say
  how far back the custodian's history reaches with
  `self.report_sync_status(..., history_from="YYYY-MM-DD")`, report past
  activity back to it on first connection (a backfill), then each sync's new
  activity. Report each sync status as it changes, `state` saying what holds
  (`SYNC_STATE_NEEDS_SIGN_IN` when the person must sign in again): the street
  keeps every one, so operations tells "needs sign-in" apart from merely old.
  An activity recorded before its instrument resolved -- a plan's own code
  linked later, a symbol the security master completes later -- is
  re-resolved, never sent again: `plugin.re_resolve_activity(
  external_account_id=..., source=..., external_activity_id=...,
  instrument_id=..., provenance=meridian.Provenance(...),
  resolved_at_ns=...)`, the provenance saying what resolved it (the link and
  who set it, or the rule) and `resolved_at_ns` when that was made. The
  street keeps the activity as first recorded and the re-resolution beside
  it; sent again naming the same instrument, it is answered
  `already_recorded`. Re-resolve an account's activities whenever what
  resolves them changes.
- **A plugin at the edge declares the kinds of raw record it keeps, and
  moves them past their window through the SDK.** A plugin holding `connectivity`,
  `custody`, `servicing`, `confirmation`, `settlement`, `data` or `reporting` keeps
  what its vendor sent in its own storage (`meridian.edge.storage_dir()`)
  and declares each kind in its declaration: `Storage(kinds=[
  meridian.RecordKind("activity", "Reported activity", window_days=2555)])`,
  `archivable=False` for state read and updated in place. Declare no window
  setting of your own: the SDK declares `<kind>_window_days` and
  `<kind>_past_window` for every kind, and refuses a plugin that takes either
  name. Keep each kind in units it can find again -- a file or directory per
  account and month, say -- and name a record by its path within its unit
  (`plugin.raw_record("activity/ACC-1/2019-03/act-77.json")`). When a unit's
  last record is past the kind's window, do what `<kind>_past_window` says:
  `archived`, `plugin.archive_unit(kind, unit, record_count=...,
  first_received_ns=..., last_received_ns=...)`; `deleted`,
  `plugin.delete_unit(...)` the same way; `kept`, nothing. Never delete a
  unit any other way: the SDK reports each move before it removes anything,
  and a deletion inside the deployment's hold is refused
  (`CommandRefused`, `REFUSAL_REASON_WITHIN_HOLD`) and kept. Say what each
  kind holds in storage on every change, `plugin.stored =
  [meridian.StoredSpan(record_kind=..., record_count=...,
  first_received_ns=..., last_received_ns=...)]`. On the plugin's own page,
  resolve a row's record through `plugin.find_record(key)` (archived and
  restorable, restored or deleted) and offer a restore at `write` as a form
  posting `record_kind` and `unit` to `/archive/restore`, which the SDK
  declares; `plugin.restore_unit` answers where a restored unit is readable,
  for seven days.
- **A custody plugin keeps each activity's raw record at least as long as
  the history it reported.** Declare the record of each activity the
  custodian reported as a kind of its own, with a long window
  (`RecordKind("activity", "Reported activity", window_days=2555)`, seven
  years), and what each read answered as another with a short one
  (`RecordKind("responses", "Raw responses", window_days=30)`); both are
  archivable, since the custodian keeps no past copy of what it answered.
  An admin lengthens a window in the dashboard's Settings form. Where
  `activity_window_days` is set shorter than the history the custodian
  reported reaches back (its `history_from`), hold the activity's records to
  that history anyway: delete no unit of it inside the history, whatever
  `activity_past_window` says, and say on the plugin's page how long they
  are kept, as set and as kept. So each activity the street holds can have
  its record read back, from storage or restored from the archive.
- **A data plugin puts its source's prices into the lake, converted at the
  edge, and shows none.** Declare each dataset in the declaration's
  catalogue, from code: `Declaration(catalogue=[meridian.DatasetDeclaration(
  key="daily", vendor=..., data_types=["meridian.v1.Price"], modes=["pull"],
  licence_default=meridian.DatasetLicence(...), day_time_zone="Etc/UTC",
  venue_id=...)])`, a daily dataset and a live one apart. Resolve every
  subject (`resolve_identifier`) and venue (`resolve_venue`) before recording,
  and report what does not resolve (`report_missing_instrument`,
  `report_missing_venue`); keep the vendor's product map in storage, never a
  vendor's code as a key. Record in batches of at most 500
  (`self.record_prices`, `self.record_bars`), each row's `row_key` made
  from its raw record so a repeat changes nothing and the day still forming is
  restated under the same key, its `business_date` a `datetime.date` in the
  dataset's declared day, its number parsed from the vendor's text as a
  `Decimal` (never through a `float`), and a price in a stablecoin on the
  token's own cash instrument (`Money(amount, instrument_id=...)`), never a
  fiat code. Hear wants in the data role's class (`on_observations_wanted`,
  `on_want_withdrawn`, registered with `meridian.run`), record against each (`want_id=`) or decline it per
  subject (`self.decline_want`). Its pages show its connection and its
  datasets, never a price: prices are the reading roles'. Hold it to the
  suite: `meridian.suites.run("data", producers)` on synthetic exchanges, each
  case mapped to the plugin's own conversion.
- **A data plugin streaming trades and quotes records them as its source states
  them, converted at the edge.** Declare them in a live dataset apart
  (`data_types=["meridian.v1.Trade", "meridian.v1.Quote"]`, `modes=["stream"]`)
  and record in batches of at most 500 (`self.record_trades`,
  `self.record_quotes`), keyed by UTC instants with no `business_date`. A
  trade carries its `meridian.TradeAttributes` in the platform's words,
  converted from the source's condition codes (a code with no conversion
  kept as reported in `meta.unconverted`, never guessed), and its
  `aggressor`, the side that took liquidity: where the source names the
  resting order's side, record the other; where it says nothing, leave it
  unset. A withdrawn trade is a new version under the same `row_key`
  (`cancelled=True`); a quote's empty side is left unset. Keep a standing
  want of a streamed dataset current from the stream. A case of the suite
  about a kind of data the plugin declares it never publishes (its `about`:
  trades, quotes, bars) is named in `not_presented`, with why; so is one
  about a field its source never states (its `about_field`, such as a
  trade's aggressor); every other case is mapped. On start, before resuming
  its stream, it backfills a restart's gap
  (`meridian.roles.data.backfill_restart`: the last trade it recorded of each
  subject, `list_trades(..., latest_recorded=True)`, then the venue's history
  after it), and reads which of its datasets are licensed
  (`self.list_datasets()`, its `licences`).
- **Follow the role's common part.** A person who knows a role knows any
  plugin of it: `meridian.roles.<role>` (`data`, `custody`, `operations`,
  `reporting`) gives each common page's record (`<Page>Read`, the page's
  `answers=`, under the role's tool name), the role's figures in its order
  (`figures(...)`, then the plugin's own), its common settings in their order
  (`meridian.environment()` first where the vendor has more than one, then
  the credentials, the role's, the vendor's, `meridian.sample_data()` last),
  and its page templates, `meridian/roles/<role>/<page>.html`. Extend a
  template and add the vendor's nuance only at its blocks -- `vendor_notices`,
  `vendor_rows` (the section's title in `section`), `vendor_columns` (the row
  in `row`, None in the head), `vendor_sections` -- never renaming,
  reordering or dropping a common page, section, label, setting or figure.
  Settings may be one class, `@meridian.settings`, its fields
  `meridian.setting(...)`; the kit's patterns are macros in
  `meridian/kit.html` (`{% import "meridian/kit.html" as kit %}`).
- **Make every act preparable.** An agent may prepare a change for a person
  to make rather than make it, where the deployment's admins say so: a route
  that changes something names its check tool, a read tool taking the same
  record and changing nothing (`checked_by="check_..."`), and the paths in
  its record naming the accounts it touches (`accounts=["account_id"]`); the
  SDK fills the page it is made on. A page opened from a prepared change
  reads it (`await request.prepared()`), starts its form from its
  `arguments_json` and says "prepared by" its preparer, with its reason as
  text, never followed. Name no field of a record `prepare`. For an act in
  `request.second_pair_of_eyes`, draw no Save or Confirm, only Prepare, and
  say a second person makes it; the role templates do.
- **Keep a person's own views per person.** A setting each person sets for
  themselves -- a watchlist -- is declared `per_person=True`; save it for
  them (`plugin.set_own_settings({...}, for_caller=request.caller)`) and read
  it from their request (`request.own_settings`), never from storage.
- **Act on its own only as its role's service account.** Work the plugin
  does with no person's request to serve -- a scheduled sweep, a strategy,
  an agent inside it -- changes nothing in the deployment by itself: it
  calls one of the plugin's own acts as the service account its role runs
  as, `async with meridian.runs_as("operations") as act: reply = await
  act("close_cleared_breaks", {...}, reason="...")`. The admins choose the
  account, its level and whether it makes or prepares; the plugin chooses
  none and holds no credential. Read `reply.outcome`: `made`, its route's
  answer in `answer_json`, or `prepared`, a person makes it
  (`prepared_call_id`); a refusal names its field (`.fields`). The act's
  route is reached with a caller whose `subject_kind` is a service account
  (`owner_subject` its owner) and acts as for a person, handing
  `request.caller.header` back as `acting_for`; test it with
  `PageClient.call_tool(..., subject_kind=meridian.SubjectKind.SUBJECT_KIND_SERVICE_ACCOUNT,
  owner_subject=...)`. Each act called so names its check tool. Work
  running one of the version's declared algorithms
  (`Declaration(algorithms=[AlgorithmDeclaration("twap-v1", "...")])`)
  names it, `meridian.runs_as("ems", algorithm_id="twap-v1")`, so the book
  records which algorithm decided or executed; keep each identifier stable
  across versions.
- **Work out a date in core, never by hand.** A settlement date, a spot or
  tenor date, a roll or whether a day is a business day is
  `self.compute_date(...)`, a calendar's days `self.read_calendar(...)`:
  the deployment's calendars and rules, one answer for every plugin, with
  the basis it was worked out on. A date outside a calendar's coverage is
  answered as such, never guessed.

This file is for any coding agent working on the plugin, and is committed with
it for whoever works on it next. It is the canonical one: `CLAUDE.md` and the
`develop-live` skill lead Claude Code here rather than repeating it.
`.dockerignore` keeps all of them out of the image and the live instance.

## Checking it: `meridian plugin check`

Whatever in this file can be decided from the text is checked, not only
said: `meridian plugin check` holds the plugin to the rules every Meridian
plugin is built to (the template's
shape, `[tool.meridian]`, the kit linked and no raw colour, nothing from
another origin, settings declared rather than read from the environment, no
secret logged or put in a page, the deployment reached only through the SDK,
and tests). It needs no deployment and no session, and changes nothing. It
came in `meridian` 0.1.15; with an older one, the person runs
`meridian upgrade`.

- **Run `meridian plugin check` after each change.** Exit 0: every rule
  holds. Exit 1: at least one does not. Each failure names the rule, the file
  and line, and what to write instead: fix each one as it says, then run it
  again, until it exits 0. Never work around a rule; if one seems wrong for
  this plugin, tell the person.
- **`meridian plugin check --run-tests`** also runs the tests under `tests/`
  with pytest, in the plugin's `.venv` if it has one, otherwise with the
  `python3` on the PATH, which needs the plugin and pytest installed
  (`pip install -e . pytest`). `tests/test_page.py` asks the pages under
  Manage, Open and View with `meridian.testing.PageClient`, and the operation
  they send against a stand-in for the sidecar; replace its tests as you
  replace the pages, and add one for each page and each operation.
- The plugin's CI (`.github/workflows/check.yaml`) runs the same
  `meridian plugin check --run-tests` on every push.

What the check cannot decide stays advice, below: which component fits, the
page's layout, custom properties the kit does not define, figures as strings,
and names.

## Building its pages: the kit

Build every page with Open Meridian's plugin UI kit, and nothing else for its
look. Then it looks like the rest of the platform, follows each person's
colour scheme, light or dark, and their market-direction convention, and
needs no design work. The kit is plain CSS and web components: it works from
plain HTML, as the templates write it, and from React, Vue or Svelte alike.

**It is linked for you.** Each page's template, under `templates/`, is a
Jinja2 template that extends the SDK's base template,
`{% extends "meridian/base.html" %}`, which links the kit from the path the
dashboard serves it at on this plugin's own host and draws the page's heading
and tab row (the kit drops both when the dashboard frames the page and draws
its own). A template fills three blocks: `content`, the page itself;
`head_actions`, buttons marked `data-om-action="<id>"`, which the dashboard
draws in its header; and `status`, an `<om-status data-om-header>` it draws
beside the plugin's name. `pages.render("x.html", ...)` renders it, every
value escaped, with `caller` and `level` (admin, write or read) in it; a
template adapts by `{% if level == "write" %}`, and `{% include %}` and
macros share pieces between pages. A form that posts puts `{{ csrf_input }}`
inside it (a script sends `request.csrf_token` as `X-CSRF-Token`): every
request but GET and HEAD without this plugin's token is refused before the
view runs, so another site's page cannot act here as the person. A GET
changes nothing.

Never copy the kit into the plugin, and never load it, or anything else for
the page, from another origin or a CDN.

**Which component for what:**

| For | Use |
|---|---|
| A table of records | `<om-grid row-key="…">`: set `columns`, then `setRows(rows)`; `upsert(rows)` replaces rows by key in place; figures sort exactly |
| A stream: thousands of rows, many changes a second | `<om-grid high-rate>`: only the rows in view are drawn, only changed cells are touched, and they flash up or down; `freeze-sort` stops rows jumping while streaming |
| Live data from the plugin's server | `<om-live src="events" snapshot="snapshot.json" for="grid-id">`: follows server-sent events in sequence, and reads the snapshot again after a gap or a reconnect, so nothing is missed |
| The date the figures are as of | `<om-asof>` |
| Choosing an instrument | `<om-instrument-picker src="…" asof="…">`, searching through the plugin's own server |
| A time series | `<om-chart type="line">` (or `bar`), `series` set in script |
| Several views on one page, resizable and rearrangeable | `<om-panels layout-id="…">`, a `data-panel` child per view; each person's arrangement is remembered |
| Everything else | The kit's classes: `.page`, `.page-head`, `.panel` and `.panel-body`, `.tiles`, `.tabs`, `.field`, `.filters`, `.notice`, `.badge`, `button.primary` and `.danger`, `table` and `.num`, `.empty-state` |

Give a component its data as JSON inside it, `<script
type="application/json">{{ grid | tojson }}</script>`, which needs no script of the
page's; or set it (`columns`, `rows`, `series`) as properties, in a
`customElements.whenDefined(...)` callback. The kit's README
(open-meridian/meridian-ui) documents every component, attribute and event.

**Colour.** Only the kit's custom properties, never a hex, `rgb()`, `hsl()` or
a colour's name: not in a stylesheet, an inline style, an SVG or a script. A
person chooses their scheme and their deployment's administrator may add
schemes; a raw colour is one no scheme can change and no contrast check has
seen. Prefer a class to a property, and a property to anything else:

- surfaces `--page`, `--card`, `--hover`; text `--ink`, `--ink-soft`,
  `--ink-faint`; edges `--line`, `--line-soft`, `--line-strong`
- `--accent` and `--accent-wash`; `--primary` and `--primary-ink`
- status, which never changes meaning: `--good`, `--danger`, `--warn-ink`,
  `--violet`, each with its `-wash`
- **market direction:** `--buy` for a buy, a rise or a gain, and `--sell` for a
  sell, a fall or a loss, with `--buy-wash` and `--sell-wash`. Never green and
  red, and never `--good` and `--danger`, for a price move: where a person
  reads red as up (China, Japan, Korea, Taiwan) the kit swaps buy and sell for
  them. In markup, `.buy-ink` and `.sell-ink`, `.badge.buy` and `.badge.sell`;
  in a grid, a column's `tone: "sign"`.

Spacing, radii, shadows and type are the kit's too: `var(--space-1)` to
`var(--space-10)`, `var(--radius)`, `var(--shadow)`, `var(--sans)`,
`var(--mono)`.

**No chrome, no theme code.** The dashboard frames the page and draws the
plugin's name, its tab row, the way back to the dashboard and the person. The
page draws only its content, which the base template puts inside `<main
class="page">`: no header bar, navigation, logo, sign-in or sign-out, and no
light and dark switch. The kit applies the
person's theme, which the frame hands it, with no code of the page's.

**Money is exact.** Send prices and quantities to the page as decimal strings
and show them as sent; never `parseFloat` one. The grid sorts them exactly.

**The kit's rules, which a page keeps too:** no raw colour; no custom
property the kit does not define, other than the page's own layout ones; the
page reaches only its own origin, the plugin's server, which proxies anything
further; figures are strings, never floats.

**Where the kit is not served.** Until every dashboard serves `/.meridian/ui/`,
build pages that work without it, as the templates do: put a plain `<table>`
inside `<om-grid>` (a browser shows it as it is, and the kit's grid replaces
it), give components their data as JSON inside them, and make actions plain
forms. Without the kit the page is unstyled, but everything on it works.

A short page, whole: the view, in `page.py`,

```python
COLUMNS = [
    {"key": "symbol", "label": "Instrument"},
    {"key": "quantity", "label": "Quantity", "type": "decimal", "group": True},
    {"key": "market_value", "label": "Market value", "type": "decimal", "group": True},
    {"key": "day_pnl", "label": "Day P&L", "type": "decimal", "group": True, "tone": "sign"},
]


@pages.page("/positions", "Positions", levels=["write", "read"])
def positions(request: meridian.Request) -> str:
    return pages.render("positions.html", grid={"columns": COLUMNS, "rows": []})
```

and its template, `templates/positions.html`:

```html+jinja
{% extends "meridian/base.html" %}
{% block head_actions %}
<om-live src="events" snapshot="positions.json" for="positions"></om-live>
{% endblock %}
{% block content %}
<p class="muted">Every account you may read here.</p>
<section class="panel">
  <om-grid id="positions" row-key="position_id" high-rate sort="market_value:desc" caption="Positions">
    <script type="application/json">{{ grid | tojson }}</script>
    <table><tr><th>Instrument</th><th>Quantity</th><th>Market value</th></tr></table>
  </om-grid>
</section>
{% endblock %}
```

The plugin's server answers `positions.json` with `{ "sequence": "41", "rows":
[…] }` and `events` as server-sent events, each `id: <sequence>` and `data:
{ "rows": […] }` carrying whole records; `om-live` feeds them to the grid.

## Developing it live

On a Meridian deployment installed for development, `meridian plugin dev`
runs this plugin as you write it: each saved file is sent, the plugin's process
restarts on it in the same pod, and it is running again in about a second. The
pod, its sidecar and what it is allowed to do stay as they were.

Everything here runs on the person's own session with the deployment, and is
theirs.

### Before starting

- `meridian --version` is 0.1.21 or later. Older ones have no `--level` on
  `plugin open`, before 0.1.15 no `plugin check`, and before 0.1.3 no
  `plugin dev`: the person runs `meridian upgrade`.
- The person has run `meridian connect` (with the address, for a deployment
  not on this machine). You cannot do it for them: it signs in through their
  browser. `meridian plugin list` says whether the
  session is there: it lists the catalogue, or exits **3**. Whenever any
  command exits 3, the session is missing or has lapsed. Stop, tell the person
  to run the `meridian connect` the command printed, and carry on once they
  have. There is no `meridian status`.
- The deployment was installed for development (`meridian up --development`).
  Elsewhere `plugin dev` is refused, and nothing is wrong with the plugin.

### Start the loop

The instance is called `oanda` below. Use whatever the person
wants it called, and the same name in every command.

**The first time an instance is launched, the person approves what it asks
for.** Show them the `roles` in `pyproject.toml`'s `[tool.meridian]`
and ask. Only once they say yes, pass `--yes`; never pass it to get past a
question they have not answered. An instance that is live already asks
nothing.

Run it in the background, and keep it running for the whole session:

```sh
mkdir -p .meridian
meridian plugin dev --instance oanda --yes --json > .meridian/dev.jsonl 2> .meridian/dev.err
```

Its output goes under `.meridian/` on purpose. `plugin dev` sends every file
in this directory that changes, except `.meridian/` and what `.dockerignore`
names. Anywhere else in this directory, its own output would be sent to the
plugin as a change, again and again. Not under your own agent's directory
(`.claude/`, `.cursor/` and the like) either: some agents guard theirs, and
writing there needs a permission a session may not have. `.meridian/` is
git-ignored, since it is this session's, not the plugin's.

`.meridian/dev.jsonl` gets one JSON object a line:

| `event` | Means |
|---|---|
| `seeded` | The live folder was filled from the plugin's image, the first time it runs live |
| `sent` | This process sent a change; `revision` is the number it was given |
| `synced` | The sidecar wrote it |
| `restarted` | The plugin's process started on that revision |
| `ready` | It connected to its sidecar again: that revision is running |
| `crashed` | It stopped with an error. `traceback` has the last of what it printed |
| `exited` | It stopped by itself, without an error |
| `refused` | The sidecar refused it something; `reason` says what |

Wait for the first `ready` before changing anything. `.meridian/dev.err` says
what it is doing, and why it stopped if it did. The first run builds and
uploads the plugin's image, which takes a minute or two.

### Change something

1. Edit and save. There is nothing to run: the save is the deploy.
2. Find the `sent` line after your save, and its `revision`, R.
3. Wait for `ready` or `crashed` at R. Nothing about R is known before then.
4. On `crashed`, read its `traceback`, fix the cause, and save again: the next
   revision replaces it. Nothing needs restarting.

Several saves close together can land as one revision. Read the newest `sent`.

### Check it

Ask the question that answers what you changed:

| To know | Run |
|---|---|
| What a page shows, as the person is served it | `meridian plugin open --instance oanda --level open --print /` for Accounts under Open (`--level view` under View), and `--level manage --print /setup` for Setup under Manage: any path on the plugin, at a level it is declared with |
| What the plugin printed or logged since your change | `meridian plugin logs --instance oanda --since <R-1>` |
| What the sidecar refused it, or what else happened | `meridian plugin events --instance oanda --since <R-1> --json` |
| What the person sees in a browser | `meridian plugin open --instance oanda --level open`: a link one browser opens once, at that level. Give it to the person, or open it in your browser pane |

`--level` is the home's button the session is opened by: `manage`, `open` or
`view`. Name it every time. A page answers 403 at a level it is not declared
with, and without `--level` the dashboard opens at the first level the person
holds, Manage before Open before View, so on a development deployment, where
they hold `admin`, `/` would be asked under Manage and refused.

`--print` exits non-zero when the plugin answers with an error, and prints what
it answered. Prefer it to a browser for checking your own work: it needs no
browser and gives the same page every time.

### What a save cannot change

- **What it is allowed to do.** A `refused` event is its grants working, not a
  bug to code around. Adding a role to `pyproject.toml` changes nothing
  live: it takes a new version, and a person approves it.
- **Its dependencies.** The live code runs on the image the instance was
  launched from. A new package in `pyproject.toml` needs a new version.

Tell the person when a change needs either, rather than looking for a way
round it.

### Release it

When the person is satisfied:

1. Run `meridian plugin check --run-tests`, and fix what fails until it
   exits 0.
2. Raise `version` in `pyproject.toml`. A version is never replaced.
3. Show the person the roles again, and get their yes.
4. Run `meridian plugin dev --release --instance oanda --yes`.

That uploads this directory as that version and runs it in place of the live
instance. It is then an ordinary version in the deployment's catalogue.

### Stop

Stop the background `plugin dev`. The instance keeps running, live, as it was.
`meridian plugin stop oanda` ends it, which is the person's call.
