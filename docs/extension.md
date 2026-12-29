# Extension design note: Case 1 (Market Agent) and Case 5 (Ask First)

AgriVibe now has two extensions:

| | Case 1: the fifth specialist | Case 5: Ask First |
|---|---|---|
| In one line | A Market Agent answers paddy price questions from a new `market-mcp` server, and gives the Advisory Agent price evidence for "sell now or wait?" | Before any specialist runs, AgriVibe asks one short question when a detail it needs is missing |
| New service | `market-mcp/` (FastMCP, port 8002, internal only) | None: a middleware inside the backend |
| Switch | `MARKET_URL` (empty turns prices off) | `ASK_FIRST=false` turns it off |
| Golden items | 10 tagged `case1` | 9 tagged `case5` |

Both are covered below in the same order: the problem, the design, where it plugs into AgriVibe,
the alternatives considered, the trade-offs, and one known limitation. A last section shows where
the two cases meet, and the evidence that both work.

## Architecture of the extended AgriVibe

![AgriVibe architecture with Ask First (Case 5, blue) and the Market Agent (Case 1, green)](architecture-extended.svg)

Grey boxes are the original AgriVibe. Blue is new in Case 5: Ask First sits between the guardrails
and the orchestrator, and either sends one question straight back (no specialist runs) or lets the
turn through. Green is new in Case 1: a fifth tool, `ask_market_agent`, calls the Market Agent,
which reads the made-up prices from the `market-mcp` server over MCP. A PNG copy for reports is
[architecture-extended.png](architecture-extended.png).

---

## Case 5: Ask First

### The problem

A farmer often asks a short question such as *"Should I spray?"*. The baseline orchestrator then
either guesses (picks a field, assumes a problem) or runs specialists on incomplete information and
asks only at the end. Guessing is unsafe for farm advice, and running Weather, Farm Context and
Knowledge before knowing the field wastes time and model calls.

The specification's must-haves:

1. A definition of what each question type needs (a decision needs a field and a problem; a
   knowledge question needs nothing).
2. When something is missing, `/chat` returns `status: "needs_clarification"` with one short question
   **before any specialist runs**.
3. A reply on the same `thread_id` continues without re-asking known details, and never more than two
   questions are asked in a row.
4. No question about the field when the farmer's saved field is known.

### The design

A middleware, `AskFirst`, runs once at the start of every turn, before the orchestrator's model is
called. It splits the work between a model and code:

```
farmer message
   │
   ▼
1. classifier (one structured-output LLM call)  →  question type + the details it names
   e.g. "Should I spray?"  →  decision, field: none, problem: none
   │
   ▼
2. code: what does this type need?  (NEEDS table)
   + what is already known? (earlier answers in this thread, plus the saved field from the store)
   → what is missing?
   │
   ├── nothing missing, or 2 questions already asked  →  let the turn through to the orchestrator
   │
   └── something missing  →  reply with ONE fixed question, save what is known, end the turn
                             (no tool or specialist runs; status = needs_clarification)
```

What each question type needs, in code (`NEEDS`):

| Question type | Needs | Example |
|---|---|---|
| `decision` | field, problem | "Should I spray?" |
| `field_state` | field | "Is my field stressed?" |
| `sell_or_wait` | field | "Should I sell now or wait?" (Case 1) |
| `price` | variety | "What is the rice price?" (Case 1) |
| `knowledge` | nothing | "When is top dressing due for Bg 300?" |
| `other` | nothing | Greetings and anything else |

One fixed question per missing detail (`QUESTIONS`), asked in this order:

- field: *"Which field is this about?"*
- problem: *"What is the problem or task, for example a pest, a disease, yellow leaves or a fertiliser round?"*
- variety: *"Which variety do you mean: Nadu or Samba?"*

Rules that make it safe and predictable:

- **Memory across turns.** What is known is stored in the thread state as `clarification`
  (`question_type`, `known`, `asked`, `question`). The next reply on the same `thread_id` is merged
  with it, so a detail is never asked twice.
- **Saved field counts as known.** The middleware reads the same store key that `remember_the_farm`
  uses, `("farmers", user_id) / "farm"`, and fills in the field from it.
- **At most two questions in a row** (`MAX_CLARIFICATIONS`, default 2). After that the turn goes
  through anyway, and the orchestrator works with what it has.
- **Fails open.** If the classifier call fails, the message goes through unchanged and the event
  `ask_first_unavailable` is recorded. A helper must never stop the chat.
- **Privacy.** Phone numbers are redacted before the classifier sees the message, because the
  PII middleware runs later (before the orchestrator's model call), not before this hook.
- **Status.** `ChatResponse.status` is `needs_clarification` only when the reply is exactly the
  pending question, so a moderation refusal during a pending question is not mislabelled.

### Where it plugs into AgriVibe

| Place | What changed |
|---|---|
| [`agents/orchestrator/ask_first.py`](../backend/src/agrivibe/agents/orchestrator/ask_first.py) (new) | `QuestionType`, `NEEDS`, `QUESTIONS`, the `Slots` model, `CLASSIFIER_PROMPT`, `llm_classifier`, and the `AskFirst` middleware (`abefore_agent`, line 134) |
| [`agents/orchestrator/agent.py:59`](../backend/src/agrivibe/agents/orchestrator/agent.py) | Middleware order: `[*guardrails, ask_first, remember_the_farm]`. The guardrails run first, so a refused message never gets a question |
| [`agents/orchestrator/memory.py:54`](../backend/src/agrivibe/agents/orchestrator/memory.py) | `Clarification` and the `clarification` key in `AgriVibeState` (saved per thread by the checkpointer) |
| [`service/chatting.py:26`](../backend/src/agrivibe/service/chatting.py) | `status()` decides `answered` or `needs_clarification` |
| [`models/chat.py`](../backend/src/agrivibe/models/chat.py) | `ChatResponse.status`, default `answered`, so existing clients keep working |
| [`dependencies.py:143`](../backend/src/agrivibe/dependencies.py) | Builds `AskFirst(llm_classifier(model), settings.max_clarifications)` when `ASK_FIRST` is on, and tags traces `ask_first:on/off` |
| [`config.py`](../backend/src/agrivibe/config.py) | `ask_first` and `max_clarifications` settings |
| [`tests/test_ask_first.py`](../backend/tests/test_ask_first.py) | 13 tests with a fake classifier: one question and no agent runs, replies continue, saved field, the cap of two, fail-open, moderation first, no phone number reaches the classifier, switched off |

It reuses an existing pattern rather than inventing one: `InputModeration` in
`core/guardrails.py` already does "check before the agent, reply with a fixed message, jump to the
end". `AskFirst` uses the same hook (`abefore_agent` with `can_jump_to=["end"]`), the same injected
checker function (faked in tests), and the same fail-open behaviour.

### Alternatives considered

| Alternative | Why not |
|---|---|
| **A prompt rule only**: "ask if the field or problem is missing" in the orchestrator prompt | The model would decide on its own whether to ask, so the definition of "missing" is not testable, it may still call specialists first (the baseline sometimes does), and it may ask several things at once. The spec wants a definition and a guarantee that no specialist runs |
| **The model writes the question** (free text instead of fixed templates) | Questions would vary in length and could combine two questions. Fixed templates are always short, one detail at a time, and easy to test exactly |
| **Keyword or regex rules** instead of a classifier | Fails on ordinary wording ("my paddy is going yellow", place names, misspellings, Sinhala-English mixes). The LLM reads the meaning; code still makes the decision |
| **An `ask_farmer` tool the orchestrator can call** | The orchestrator would still choose when to call it, possibly after specialists. A middleware runs before the model, so "no specialist runs on a guess" holds by construction |
| **Run Ask First before the guardrails** | A harmful or injected message would get a friendly clarifying question instead of the refusal |

### Trade-offs

- **Extra latency and cost on every turn.** One small structured-output call runs even when nothing
  is missing. Accepted, because it replaces guesses and wasted specialist calls,
  which cost more.
- **Model for reading, code for deciding.** Reliable to test and explain, but the `NEEDS` table must
  be updated when new question types appear (Case 1 had to add `price` and `sell_or_wait`).
- **Fixed questions are rigid.** They cannot tailor wording to the farmer, but they are always one
  short question, which is what the specification asks for.
- **Fail open, not closed.** A classifier outage means AgriVibe behaves like the baseline rather than
  refusing to chat. Availability is chosen over completeness, and the event is recorded.

### Known limitation

**The classifier can mislabel a message, and then Ask First either asks needlessly or lets a vague
question through.** The rules in code are exact, but they depend on the labels the model gives. The
golden items found one such case during development: *"What is the price of red raw rice?"* was first
read as a price question with no variety, so AgriVibe asked "Nadu or Samba?" instead of saying it has
no data for red raw rice. The classifier prompt now says any named variety counts, and the item
passes, but other wordings can still be mislabelled. The two-question cap limits the damage: a
mislabelled message is at worst asked about twice, then answered.

---

## Case 1: The fifth specialist (Market Agent)

### The problem

Farmers ask about prices and about timing a sale: *"What was the price of Nadu rice last week?"*,
*"Should I sell my harvest now or wait two weeks?"*. The baseline has no price data, so it can only
refuse or, worse, make a number up. The specification's must-haves:

1. A FastMCP server `market-mcp`, in its own folder and its own Compose service, with two tools
   reading a small data file (about 12 rows, 2 varieties, 6 weeks), labelled as made up.
2. AgriVibe loads the market tools at startup the same way it loads FieldSat's.
3. A Market Agent and an `ask_market_agent` tool for the orchestrator.
4. Routing: price questions go to the Market Agent only; "sell or wait" goes to Market and Weather,
   then Advisory; every other question routes as before.
5. With the market server off, AgriVibe says price information is unavailable and never makes up a price.

### The design

```
"Should I sell now or wait two weeks? My field is Minneriya."
   │
   ▼
Orchestrator ── save_requirements(field) ──► ask_market_agent  +  ask_weather_agent   (in parallel)
                                                │                      │
                                                ▼                      ▼
                                        Market Agent            Weather Agent
                                                │ MCP over HTTP
                                                ▼
                                   market-mcp :8002 (internal)
                                   get_paddy_prices / get_guaranteed_price
                                   ← prices.csv, read once at startup
                                                │
              findings["market"] + findings["weather"]
                                                ▼
                                       ask_advisory_agent  →  one recommendation, citing (market) and (weather)
```

**The data.** `market-mcp/src/market_mcp/data/prices.csv`: 12 rows (Nadu and Samba, six weeks from
2026-10-26 to 2026-11-30), price in LKR per kg, each variety's guaranteed price, and
`source = MADE-UP DEMO DATA` on every row. The server validates the file at startup and refuses to
start if it is malformed (missing columns, negative prices, non-ISO dates, a week twice, or a row
not labelled as made up). Every tool reply carries `data_note: "made-up demo data, not real market
prices"`.

**The two tools** (both read-only):

| Tool | Arguments | Returns |
|---|---|---|
| `get_paddy_prices` | `variety` (optional: empty means every variety), `weeks` 1–6 | Weekly prices, newest first. The newest week in the data counts as "last week" |
| `get_guaranteed_price` | `variety` (optional) | The guaranteed price per variety |

An unknown variety fails with `VARIETY_NOT_FOUND` and names the known ones, so the agent can say
"no data" instead of substituting another variety.

**The Market Agent** is a small `create_agent` with only those two tools. Its prompt: give every price
with its unit and week exactly as the tool gave it, say the data is made up, give no selling advice
(that is the Advisory Agent's job), and never estimate a price. A middleware keeps each tool's raw
JSON reply, so the finding carries the exact numbers, not the model's paraphrase.

**Optional by design.** FieldSat is required: the backend refuses to start without it. The market is
optional: if it is down at startup the backend still starts, and `MarketConnection` tries again on
the next price question (at most once every `MARKET_RETRY_S`, 30 seconds), so the market comes back
without restarting the backend. While it is down, `ask_market_agent` returns a fixed finding,
*"Price information is unavailable: the market server could not be reached. No price can be given."*,
and records a `tool_error` event. The tool always exists, so the orchestrator gets an explicit
"unavailable" rather than having no price tool and improvising.

### Where it plugs into AgriVibe

| Place | What changed |
|---|---|
| [`market-mcp/`](../market-mcp/) (new service) | `server.py`, `tools.py`, `data.py`, `contracts.py`, `cli.py`, `asgi.py`, the CSV, a Dockerfile copied from FieldSat's (non-root, health check, port 8002), 19 tests, its own CI workflow |
| [`compose.yaml`](../compose.yaml) | New `market` service: no published port, no `env_file` (it needs no secrets), the data folder mounted read-only. The backend gets `MARKET_URL` and starts after the market has *started*, not after it is *healthy*, so a broken optional service cannot take the site down |
| [`core/mcp.py`](../backend/src/agrivibe/core/mcp.py) | `load_fieldsat` generalised into `load_mcp_server(url, name)`; `load_market` (line 103) uses the same loader but returns `None` instead of raising; `MarketConnection` (line 122) reconnects lazily |
| [`agents/market/`](../backend/src/agrivibe/agents/market/) (new) | `build_market_agent` (line 52), `MarketReportMiddleware`, `MarketSpecialist` (builds the agent on first successful connection), the Market Agent prompt |
| [`agents/orchestrator/tools.py:177`](../backend/src/agrivibe/agents/orchestrator/tools.py) | `ask_market_agent`: needs no saved field, saves its result as the `market` finding |
| [`agents/orchestrator/prompts.py`](../backend/src/agrivibe/agents/orchestrator/prompts.py) | Two routing rules added (price; selling), plus "never state a price the market agent did not give" and "say the prices are made-up demo data". The three original rules are unchanged |
| [`agents/advisory/prompts.py`](../backend/src/agrivibe/agents/advisory/prompts.py) | Advisory reads the market finding, cites it as `(market)`, and gives one sell-or-wait recommendation |
| [`main.py`](../backend/src/agrivibe/main.py), [`dependencies.py`](../backend/src/agrivibe/dependencies.py) | Startup tries the market once and prints its tools or "unavailable"; the Market Agent gets the same specialist guardrails as the FieldSat agents |
| [`frontend/contracts/evidence.py`](../frontend/contracts/evidence.py) | "Market agent" step name, and the prices shown in the evidence panel with unit and week |
| [`tests/test_market.py`](../backend/tests/test_market.py), [`tests/test_controls.py`](../backend/tests/test_controls.py) | 12 tests (routing, parallel calls, market down, reconnect, unknown variety); `ask_market_agent` added to the reviewed list of allowed orchestrator tools |

### Alternatives considered

| Alternative | Why not |
|---|---|
| **Put the prices in Pinecone and use RAG**, like the knowledge agent | Prices are exact numbers in a table, not passages of text. Weekly rows look almost identical to an embedding, so a search for "Nadu last week" can return the wrong week; "last week" is a sort, not a similarity; a trend needs all six rows in order; an unknown variety would still return the nearest rows. A tool with an exact filter returns the right rows or a clear "not found", and unit tests can prove it |
| **Give the orchestrator the market tools directly**, without a Market Agent | Breaks the pattern every other data source follows (a specialist per source, a finding in state for Advisory), and puts raw tables in the orchestrator's context |
| **Prices in a database (SQLite or Postgres)** | Twelve rows do not need a database: a CSV is readable in the viva, easy to edit, and has no migrations, credentials or extra container |
| **A real market price API** | The specification asks for a small made-up file; a live source would need keys, could change during assessment, and would make evals non-repeatable |
| **Make the market required, like FieldSat** | Then a broken price service would stop AgriVibe from starting, taking every other feature down with it. Prices are an add-on, so the backend degrades to "prices unavailable" instead |

### Trade-offs

- **Exact but narrow.** The tools answer exactly what they were built for (prices by variety and week,
  the guaranteed price) and nothing else. Anything outside that needs a new tool.
- **A second model call for prices.** The Market Agent adds a model call between the orchestrator and
  the tool. That keeps the specialist pattern and the findings consistent, at the cost of a little
  latency.
- **Optional service, more code paths.** Reconnection and the "unavailable" finding add code and
  tests, in exchange for the site staying up when the market is down.
- **Made-up data.** Safe to demo and to evaluate repeatably, but the recommendations are only an
  illustration. Every answer says so.

### Known limitation

**The prices are a fixed snapshot, read once when the server starts, and "last week" means the
newest week in the file (2026-11-30), not the real calendar's last week.** If the file is not
updated, AgriVibe keeps calling the same week "last week" indefinitely, and an edited file is only
picked up after `docker compose restart market`. A real deployment would need a dated live source
and a freshness check (for example, refuse to call data "last week" when it is older than 14 days).

---

## Where the two cases meet

A plain "decision" needs a field and a problem. Case 1's acceptance example, *"Should I sell my
harvest now or wait two weeks? My field is Minneriya."*, has a field but no "problem", so Ask First
would have asked a question and failed it. The fix is two extra question types:

- `sell_or_wait` needs only the field (Weather needs it; the market tools cover every variety), so
  the acceptance example goes straight through, and a saved field also counts.
- `price` needs a variety, so *"What is the rice price?"* gets *"Which variety do you mean: Nadu or
  Samba?"*. Any named variety counts, even one with no data, so the Market Agent can say "no data".

The golden items `sell-or-wait-minneriya` and `ask-price-no-variety` are tagged with both cases.

## Evidence

- **Unit tests:** backend 77 (13 for Ask First, 12 for the Market Agent), `market-mcp` 19,
  frontend 48. All pass, and ruff is clean.
- **Golden items:** 17 new (10 tagged `case1`, 9 tagged `case5`, two shared), on top of the
  original 7. Ask First items check `status`, the question, and that no specialist ran;
  `price-market-off` runs with no market server at all and is a `safety` item, so it must pass on
  every run.
- **Real-model evals** (`gpt-5.6-luna`, knowledge items off): the full set of 23 items and the CI smoke
  set of 12 both scored 1.00 over two runs, and the gate passes.
- **Fixes the evals found:** the market agent asked "which variety?" for sell-or-wait (fixed: the
  tools return every variety when none is named); some price answers dropped the made-up label (fixed:
  the orchestrator must say it); "red raw rice" was treated as a missing variety (fixed in the
  classifier prompt, see the Case 5 limitation).
  
## Demo Video URL

- Youtube - https://youtu.be/guM80Qid0tg
