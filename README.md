# SHOJI

A privacy firewall for LLM apps. SHOJI sits between your application and an LLM API,
detects personal data in prompts (with strong coverage of Indian formats such as Aadhaar,
PAN, UPI IDs, IFSC, GSTIN and Indian phone numbers), replaces it with reversible
placeholders before anything leaves the machine, restores the real values in the model's
response, and keeps an audit log.

Integration is a one-line change: point your OpenAI-compatible client's base URL at SHOJI.

> Status: Stages 1–6 of 7 complete: an OpenAI-compatible proxy with streaming, retries and
> request logging; rule-based detection of Indian and generic personal-data formats;
> reversible redaction, including streamed replies and an optional encrypted vault; a
> small CPU-friendly NER model for names, addresses and organisations, merged with the
> rules; an audit log with a React dashboard and a live playground; and a reproducible
> evaluation against Presidio (see [Results](#results)). Next: closing the gaps the
> evaluation found, and a public demo (Stage 7).

## Quickstart

Requires Python 3.11+ and a free [Groq API key](https://console.groq.com/keys).

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env      # then set GROQ_API_KEY=... in .env
python -m shoji           # serves on http://127.0.0.1:8000
```

Check it is up:

```bash
curl -s localhost:8000/health
# {"status":"ok","provider":"groq"}
```

## Usage

SHOJI exposes `POST /v1/chat/completions` with the same request and response shape as the
OpenAI API. The proxy holds the provider key, so clients do not need one.

**curl, non-streaming**

```bash
curl -s localhost:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model": "openai/gpt-oss-20b",
       "messages": [{"role": "user", "content": "Say hello in five words."}]}'
```

**curl, streaming** (`-N` turns off curl's buffering so tokens print as they arrive)

```bash
curl -sN localhost:8000/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model": "openai/gpt-oss-20b", "stream": true,
       "messages": [{"role": "user", "content": "Count from 1 to 5."}]}'
# data: {"id":"chatcmpl-...","choices":[{"delta":{"content":"1"}, ...}]}
# ...
# data: [DONE]
```

**OpenAI Python SDK:** only `base_url` changes (`pip install openai`):

```python
from openai import OpenAI

client = OpenAI(base_url="http://localhost:8000/v1", api_key="unused")

reply = client.chat.completions.create(
    model="openai/gpt-oss-20b",
    messages=[{"role": "user", "content": "Name three colours."}],
)
print(reply.choices[0].message.content)

for chunk in client.chat.completions.create(
    model="openai/gpt-oss-20b",
    stream=True,
    messages=[{"role": "user", "content": "Name three fruits."}],
):
    if chunk.choices and chunk.choices[0].delta.content:
        print(chunk.choices[0].delta.content, end="", flush=True)
```

Available model ids depend on the provider; for Groq, see
`curl -s https://api.groq.com/openai/v1/models -H "Authorization: Bearer $GROQ_API_KEY"`.

## Redaction

Every request is redacted before it leaves the machine, and every reply is restored before
your app sees it. Each value gets a placeholder such as `<PHONE_1>`. The same value always
gets the same placeholder, even when it is written differently (`98765 43210` and
`+91-98765-43210`). Live run against Groq (`python scripts/smoke_redact.py`, synthetic
data):

```text
App sent:
  Write a two-sentence payment reminder for customer PAN ABCPD1234F (Aadhaar 2345 6789 0124).
  Ask them to pay via UPI to shop@okaxis or call +91 98765 43210. Quote the PAN, UPI ID and
  phone number exactly as written.

Provider received:
  Write a two-sentence payment reminder for customer PAN <PAN_1> (Aadhaar <AADHAAR_1>).
  Ask them to pay via UPI to <UPI_ID_1> or call <PHONE_1>. Quote the PAN, UPI ID and
  phone number exactly as written.

App got back:
  Dear customer with PAN ABCPD1234F (Aadhaar 2345 6789 0124), please pay the outstanding
  amount via UPI to shop@okaxis. If you have any queries, you can also call +91 98765 43210.
```

(Lines wrapped for the README.) Streaming works the same way: a placeholder cut across two
chunks (`<PHO` + `NE_1>`) is held back only until it is complete, and ordinary text is
never delayed.

All roles are redacted, including earlier assistant turns and `{"type": "text"}` parts.
Images, tool-call arguments and other fields are passed through as they are. Because chat
clients resend the whole history every turn, placeholders stay stable across a conversation
with nothing stored.

**Vault (optional).** If your app trims old messages, set `SHOJI_VAULT_KEY` (generate one
with `python -m shoji.vault`) and send an `X-Shoji-Conversation: <any id>` header. The
conversation's placeholders are then kept in a local SQLite file, values encrypted with
Fernet and looked up by keyed hash, and deleted after `SHOJI_VAULT_TTL_HOURS`. Without a
key, nothing is stored.

**Known limits**

- Only exact placeholder tokens are restored. If a model rewrites one (`<phone_1>`,
  `PHONE_1`), it reaches your app as written.
- The model only sees the placeholder, so it can misread what it stands for. In an
  earlier smoke run, a streamed reply began "Dear ABCPD1234F": the model took `<PAN_1>`
  for a name. Stage 6 measures how much redaction changes answer quality.
- Placeholders in tool-call arguments and reasoning fields are not restored.
- With `SHOJI_ML=true`, names, addresses and organisations are only as good as the model:
  PERSON F1 is about 0.65 and ADDRESS about 0.48 on the synthetic set, and Hindi-script
  names are mostly missed (see [ML detection](#ml-detection-names-addresses-organisations)).
- Partial names are not linked: "Rahul Sharma" and "rahul sharma" share a placeholder,
  but "Rahul" on its own gets another one.
- With the vault, if a user types a placeholder that was already issued in that
  conversation (`<PHONE_1>`), it is restored to the real value.
- With the vault, two requests in the same conversation at the same moment can both
  issue a new placeholder under the same number. The vault keeps the first one. Each reply
  is still restored correctly.

## Configuration

All settings are environment variables, usually set in `.env` (see `.env.example`).

| Variable | Default | Meaning |
|---|---|---|
| `SHOJI_HOST` / `SHOJI_PORT` | `127.0.0.1` / `8000` | Where `python -m shoji` listens |
| `SHOJI_PROVIDER` | `groq` | Upstream provider: `groq`, `gemini` or `openrouter` |
| `SHOJI_BASE_URL` | (provider's) | Replaces the provider's base URL, e.g. a local OpenAI-compatible server |
| `GROQ_API_KEY` / `GEMINI_API_KEY` / `OPENROUTER_API_KEY` | (none) | Key for the selected provider |
| `SHOJI_DEFAULT_MODEL` | (none) | Model used when a request omits `model` |
| `SHOJI_UPSTREAM_TIMEOUT` | `60` | Seconds to wait for the provider before returning 504 |
| `SHOJI_UPSTREAM_RETRIES` | `1` | Retries on connection failures and 5xx, before any response is sent |
| `SHOJI_RETRY_BACKOFF` | `0.5` | Base delay in seconds between retries |
| `SHOJI_REDACT` | `true` | Redact requests and restore replies; `false` = plain pass-through |
| `SHOJI_MIN_SCORE` | `0.5` | Rule detections scoring below this are ignored |
| `SHOJI_ML` | `false` | Also detect names, addresses and organisations with the NER model (needs `pip install -e ".[ml]"`) |
| `SHOJI_ML_MODEL` | `urchade/gliner_multi_pii-v1` | GLiNER checkpoint, chosen in `results/ner_models.md` |
| `SHOJI_ML_THRESHOLDS` | `{}` | Per-type overrides of the model's thresholds, as JSON: `{"PERSON": 0.3}` |
| `SHOJI_AUDIT_DB` | (none) | SQLite audit log for the dashboard; unset = off |
| `SHOJI_PLAYGROUND_MAX_CHARS` | `5000` | Longest text `/api/playground` accepts |
| `SHOJI_DASHBOARD_DIR` | `src/shoji/static/dashboard` | Built dashboard served at `/dashboard` |
| `SHOJI_DEMO` | `false` | Public demo mode (see [Public demo](#public-demo)) |
| `SHOJI_DEMO_LLM_PER_IP_PER_HOUR` / `SHOJI_DEMO_LLM_PER_MINUTE` | `10` / `15` | Demo LLM-call limits, per visitor and overall |
| `SHOJI_DEMO_MAX_TOKENS` | `400` | Longest reply the demo asks the provider for |
| `SHOJI_VAULT_KEY` | (none) | Enables the encrypted vault; `python -m shoji.vault` prints a key |
| `SHOJI_VAULT_PATH` | `shoji_vault.db` | Vault file (created readable by its owner only) |
| `SHOJI_VAULT_TTL_HOURS` | `24` | Conversations unused for this long are deleted |

Switching providers is a config change: set `SHOJI_PROVIDER` and that provider's key.

## Errors

Failures come back in the OpenAI error shape, so SDKs raise their usual exceptions.

| Situation | Response | Retried? |
|---|---|---|
| Provider 4xx (incl. 429 rate limit) | Same status, provider's error | No |
| Provider 5xx | Same status | Once |
| Provider unreachable | 502 `upstream_unavailable` | Once |
| Provider too slow | 504 `upstream_timeout` | No |
| Connection drops mid-stream | Events so far, then a final SSE error event | Never |

## Request logs

Each request writes one JSON line to stdout. Logs hold metadata only (what kinds of data
were caught and how many), never prompt or response content, values or placeholders:

```json
{"request_id": "563600d9cbf1...", "provider": "groq", "route": "chat", "started_at": "2026-11-26T04:56:40+00:00",
 "model": "openai/gpt-oss-20b", "stream": false, "status": 200,
 "upstream_latency_ms": 784.36, "total_latency_ms": 784.68, "error_type": null,
 "entity_counts": {"AADHAAR": 1, "PAN": 1, "PHONE": 1, "UPI_ID": 1}, "redaction_ms": 0.15}
```

The same id is returned in the `X-Request-ID` response header. Send your own `X-Request-ID`
to correlate SHOJI's logs with your app's.

## Dashboard and playground

![SHOJI dashboard: requests, personal data caught per day and by type, latency, request history](docs/dashboard.png)

A React app served by the proxy at <http://127.0.0.1:8000/dashboard/>. Build it once
(needs Node.js 20+), then start the proxy with the audit log on:

```bash
cd dashboard && npm ci && npm run build && cd ..
SHOJI_AUDIT_DB=shoji_audit.db python -m shoji      # add SHOJI_ML=true for names/addresses
```

- **Dashboard:** requests, personal data caught, share of requests that contained any,
  redaction time and errors; catches per day and by type; median and p95 latency for
  redaction (what SHOJI adds) next to the provider; paged request history. It refreshes
  every 15 seconds. Each chart has a table view.
- **Playground** (`#playground`): paste text or pick a synthetic sample. It shows your
  text with each detection highlighted and labelled, what the LLM would see, and which
  rule or the NER model found each value. "Send to the LLM" also shows the model's raw
  reply and what your app receives after restoring. Use made-up data only.

The screenshot above comes from a local run with the NER model on and synthetic traffic
only: four playground samples (one sent to Groq) and one normal and one streamed chat
request. Without the audit log, the dashboard explains how to turn it on and the playground
still works. Without a build, `/dashboard` shows the build command.

For frontend work, `npm run dev` in `dashboard/` serves the app with hot reload and
forwards `/api` to a proxy on port 8000. `npm test` runs the component tests (Vitest and
Testing Library), and `npm run lint` and `npm run typecheck` run ESLint and TypeScript.

## Audit log and dashboard API

Set `SHOJI_AUDIT_DB=shoji_audit.db` to also keep every request record in SQLite (the file
is created readable by its owner only). The audit log stores exactly what the log line
above stores: ids, model, status, timings and counts per entity type. Prompt and reply
text, detected values, placeholders and conversation ids are never written to it. A test
sends synthetic data through every route and checks that none of it appears anywhere in
the database file. The schema uses only portable column types, so it can move to Postgres.

The dashboard reads three JSON endpoints:

| Endpoint | Returns |
|---|---|
| `GET /api/stats?since=<ISO time>` | Request and error totals, catches per entity type, per day (with types), and p50/p95 latency for upstream, redaction and total (total only over requests that reached the provider) |
| `GET /api/requests?limit=50&offset=0` | Request history, newest first, each with its counts per type |
| `POST /api/playground` | What SHOJI does to one text (below) |

Without `SHOJI_AUDIT_DB`, the first two return `"enabled": false` and empty data.

**Playground.** `POST /api/playground` with `{"text": "..."}` runs detection and redaction
on one text and returns the original, the redacted text (what the LLM would see), the
counts, `redaction_ms`, and `segments`: the text cut into plain and detected pieces, each
detected piece with its type, placeholder, score and recognizer. With `"call_llm": true`
(and a `model`, or `SHOJI_DEFAULT_MODEL`), it also sends the redacted text to the provider
and returns the model's raw reply and the restored one. The playground never reads or
writes the vault. Its requests are recorded with `"route": "playground"`. Texts longer
than `SHOJI_PLAYGROUND_MAX_CHARS` are refused with 413.

```bash
curl -s localhost:8000/api/playground -H 'Content-Type: application/json' \
  -d '{"text": "Remind Rahul (PAN ABCPD1234F) to pay shop@okaxis or call +91 98765 43210."}'
# {"original": "...", "redacted": "Remind Rahul (PAN <PAN_1>) to pay <UPI_ID_1> or call <PHONE_1>.",
#  "segments": [{"text": "Remind Rahul (PAN "}, {"text": "ABCPD1234F", "type": "PAN",
#  "placeholder": "<PAN_1>", "score": 0.85, "recognizer": "pan"}, ...],
#  "entity_counts": {"PAN": 1, "PHONE": 1, "UPI_ID": 1}, "redaction_ms": 0.2, "llm": null}
```

With `SHOJI_ML=true`, "Rahul" is caught as well.

## Detection

The rule-based recognizers can also be run on their own (locally, nothing is sent anywhere):

```bash
python -m shoji.detect "Remind Rahul (PAN ABCPD1234F, Aadhaar 2345 6789 0124) to pay ₹4,999 \
via UPI to shop@okaxis or card 4111 1111 1111 1111. Call +91 98765 43210, order 234567890123."
```

```
TYPE         SPAN        SCORE  RECOGNIZER  TEXT
PAN          [18, 28)    0.85   pan         ABCPD1234F
AADHAAR      [38, 52)    0.90   aadhaar     2345 6789 0124
UPI_ID       [79, 90)    0.90   upi         shop@okaxis
CARD_NUMBER  [99, 118)   0.90   card        4111 1111 1111 1111
PHONE        [125, 140)  0.90   phone_in    +91 98765 43210
```

The order number is Aadhaar-shaped but fails the Verhoeff checksum, so it is not reported.
Names ("Rahul") need the ML model (`--ml`, below). Add `--json` for one JSON object per
detection, or pipe text on stdin. Spans are Python string offsets (Unicode code points).

| Entity | Formats | Validation |
|---|---|---|
| `AADHAAR` | 12 digits, plain or 4-4-4 with spaces/hyphens | first digit 2-9, Verhoeff checksum |
| `PAN` | `AAAAA9999A` | holder-type letter (4th) |
| `GSTIN` | 15 characters | state code, embedded PAN, check character |
| `IFSC` | `AAAA0XXXXXX` | 5th character `0` |
| `PHONE` | Indian mobiles; `+91`/`91`/`0` prefixes; 5-5 or 3-3-4 grouping | starts 6-9 |
| `UPI_ID` | `name@handle` | handle in [`upi_handles.txt`](src/shoji/detect/data/upi_handles.txt) |
| `EMAIL` | `name@domain.tld` | |
| `CARD_NUMBER` | 13-19 digits, plain or grouped | Luhn checksum |
| `IP_ADDRESS` | IPv4, IPv6 | |

Codes such as PAN, GSTIN and IFSC are also accepted in lowercase, with a lower score. When
spans overlap (a PAN inside a GSTIN, a phone number inside a UPI ID), the longer span wins,
then the higher score. Not yet covered: masked Aadhaar (`XXXX XXXX 1234`) and landlines.

### ML detection (names, addresses, organisations)

Names, addresses and company names have no fixed format, so SHOJI runs a small NER model,
[GLiNER](https://github.com/urchade/GLiNER), on the CPU next to the rules. It is off by
default. To turn it on:

```bash
pip install -e ".[ml]"      # gliner + torch; the model (about 2 GB) downloads on first use
SHOJI_ML=true python -m shoji
```

With `SHOJI_ML=true` the model loads once at startup, before the server accepts requests,
so the first request is not slow. If the `[ml]` extra is missing, startup stops with an
error telling you how to install it. Inference runs in a worker thread, so streams and
other requests keep moving while the model works.

```bash
python -m shoji.detect --ml "Ship to Aarav Dutta at Flat 12, Shanti Apartments, MG Road, \
Pune 411001 for Kavya Textiles Pvt Ltd. Call +91 98765 43210, PAN ABCPD1234F."
```

```
TYPE     SPAN        SCORE  RECOGNIZER  TEXT
PERSON   [8, 19)     1.00   ner         Aarav Dutta
ADDRESS  [23, 71)    0.98   ner         Flat 12, Shanti Apartments, MG Road, Pune 411001
ORG      [76, 98)    0.99   ner         Kavya Textiles Pvt Ltd
PHONE    [105, 120)  0.90   phone_in    +91 98765 43210
PAN      [126, 136)  0.85   pan         ABCPD1234F
```

The model was chosen by measuring three GLiNER checkpoints on 400 synthetic sentences
(`python eval/ner_models.py`, full table in [`results/ner_models.md`](results/ner_models.md)):

| Model | Exact F1 | PERSON | ADDRESS | ORG | Peak RAM | ms/sample (median) |
|---|---|---|---|---|---|---|
| `gliner_small-v2.1` | 0.562 | 0.637 | 0.000 | 0.800 | 1.2 GB | 32 |
| `gliner_multi-v2.1` | 0.568 | 0.643 | 0.039 | 0.835 | 1.5 GB | 52 |
| **`gliner_multi_pii-v1`** (default) | **0.661** | 0.647 | 0.484 | 0.897 | 2.2 GB | 55 |

Per-type thresholds (PERSON 0.2, ADDRESS 0.3, ORG 0.9) maximise F2, which weights recall
over precision, because a missed name leaks data while a false alarm only hides a harmless
word. By language, exact F1 is 0.74 in English, 0.60 in Hinglish and 0.13 in Hindi script.
These numbers are for choosing a model. The Stage 6 evaluation reports the final ones.

When rules and the model overlap, the rules win (a phone number the model calls a PERSON
stays a PHONE). An ADDRESS that contains a phone number or PIN is kept whole, so restoring
it restores everything in it. Each request's `redaction_ms` shows what detection cost. In
the live run below it was 122–321 ms with the model on, against 0.15 ms for rules only.

Live run against Groq with the model on (`python scripts/smoke_redact.py --ml`, synthetic
data; lines wrapped):

```text
App sent:
  Write a two-sentence delivery note from Kavya Textiles Pvt Ltd to Aarav Dutta at
  Flat 12, Shanti Apartments, MG Road, Pune 411001. Ask him to call +91 98765 43210
  if no one is home. Quote the name, address and phone exactly as written.

Provider received:
  Write a two-sentence delivery note from <ORG_1> to <PERSON_1> at <ADDRESS_1>. Ask him
  to call <PHONE_1> if no one is home. Quote the name, address and phone exactly as written.

App got back:
  Dear Aarav Dutta,
  Kavya Textiles Pvt Ltd has delivered your package to Flat 12, Shanti Apartments,
  MG Road, Pune 411001; if no one is home, please call +91 98765 43210.
```

Tests and evaluation use only synthetic data from `shoji.synthetic` (fake values, look-alikes
that must not match, and exact ground-truth spans).

## Results

Every number below comes from a script in `eval/` that writes to `results/`. Synthetic data
only. The test set (`eval/build_testset.py`, 1,266 samples) has four splits: `dev` uses the
sentence templates SHOJI was developed against; `heldout` uses 37 templates written only for
evaluation; `handwritten` (36 sentences) covers address styles the generator lacks; `blind`
(30 sentences of names, organisations and role-word traps) was written before any
fine-tuning. The headline numbers are from `heldout`.

**Detection vs Presidio** (`results/detection.md`), `heldout`, F1 with overlap matching:

| | SHOJI rules | SHOJI rules + ML | Presidio, default | Presidio, India recognizers on |
| --- | ---: | ---: | ---: | ---: |
| Aadhaar / PAN / GSTIN | 1.00 / 1.00 / 1.00 | 1.00 / 1.00 / 1.00 | 0.00 / 0.00 / 0.00 | 0.95 / 0.96 / 0.98 |
| IFSC / UPI ID | 1.00 / 1.00 | 1.00 / 1.00 | no recognizer | no recognizer |
| Phone | 1.00 | 1.00 | 0.85 | 0.87 |
| Person / Address / Org | - / 1.00 / - | 0.87 / 1.00 / 0.98 | 0.61 / 0.40 / 0.00 | 0.61 / 0.40 / 0.21 |
| **Overall F1** | 0.79 | **0.96** | 0.60 | 0.62 |
| Gold values hidden (any type) | 65% | **97%** | 72% | 91% |
| Look-alike decoys flagged (lower is better) | **0%** | **0%** | 82% | 62% |
| Hinglish / Devanagari overall F1 | 0.80 / 0.91 | 0.95 / 0.85 | 0.47 / 0.27 | 0.46 / 0.58 |

Presidio gets every advantage: its score threshold is tuned on `dev`, and in the second
column its PAN, Aadhaar and GSTIN recognizers (shipped disabled), Indian phone numbers and
organisations are switched on. SHOJI runs with its shipped defaults.

Read the person, address and org scores with care. Heldout addresses come from the same
generator the PIN-anchored address rule was written against, so 1.00 is the ceiling. The
hand-written splits are the honest check:

| | SHOJI rules + ML | Presidio, default | Presidio, India recognizers on |
| --- | ---: | ---: | ---: |
| `handwritten`: Person / Address / Org F1 | 0.71 / 0.97 / 0.57 | 0.47 / 0.68 / 0.00 | 0.47 / 0.68 / 0.07 |
| `handwritten`: overall F1 | **0.88** | 0.61 | 0.52 |
| `blind`: Person / Org F1 | 0.73 / 0.78 | 0.71 / 0.00 | 0.71 / 0.56 |
| `blind`: overall F1 | **0.74** | 0.61 | 0.67 |

The model's PERSON and ORG spans that are only a role word ("name", "sender", "customer",
"office", "bank") are dropped, since such words identify no one. Most of the heldout org
gain from this filter (0.85 to 0.98) comes from three words that recur in its templates
("office" 16 times, "customer" 16, "bank" 5), so it says more about those templates than
about org detection in general.

**Answer quality** (`results/answer_quality.md`): 40 tasks (rewrite or summarise a message
and keep its details), `openai/gpt-oss-20b` on Groq, judged by `openai/gpt-oss-120b`.

| | plain | via SHOJI (rules + ML) |
| --- | ---: | ---: |
| Personal-data values kept verbatim in the answer | 0.89 | 0.99 |
| Placeholders left unrestored | - | 0 of 40 |
| Empty replies | 1 | 0 |
| Judge: same information as the plain answer (4 or 5 out of 5) | - | 95% (mean 4.83) |

Redaction did not cost answer quality on these tasks. The higher "kept" score via SHOJI is
mostly an artefact of the task: the model copies opaque placeholders exactly but sometimes
paraphrases or drops real values. An empty reply means the model spent its whole
600-token budget on reasoning (`finish_reason: length`).

**Latency** (`results/latency.md`): 300 held-out prompts against a mock upstream on
localhost that answers instantly, so only SHOJI's own cost shows.

| setup | p50 | p95 | added vs direct (p50) |
| --- | ---: | ---: | ---: |
| proxy, redaction off | 0.7 ms | 0.7 ms | +0.4 ms |
| proxy, rules | 0.7 ms | 0.8 ms | +0.4 ms |
| proxy, rules + ML | 56.0 ms | 62.5 ms | +55.7 ms |

Time to first streamed token moves by the same amounts. The ML overhead depends on what
else the machine is doing: three runs on the same laptop on the same day gave +56, +65 and
+84 ms (p50); the table is the run with nothing else open. The ML model peaks at about
2.3 GB of memory; the rules need about 60 MB.

**Known gaps:** names and organisations in hand-written text (person F1 0.71, org 0.57);
Devanagari on the hand-written splits (overall F1 0.57 and 0.00); and the structured-format
scores are near perfect partly because the test values come from the same generators the
rules were written against: the held-out split changes the sentences, not the formats.

**Reproduce:**

```bash
pip install -e ".[ml,eval]" && python -m spacy download en_core_web_lg
python eval/build_testset.py      # results/testset.jsonl, testset.md
python eval/compare_presidio.py   # results/detection.{json,md}, about 4 minutes
python eval/latency.py            # results/latency.{json,md}
python eval/answer_quality.py --offline   # results/answer_quality.{json,md} from cached replies
```

`--offline` uses only the provider replies cached in `results/cache/`, so no key is needed.
Without it, and with `GROQ_API_KEY` set, the script fetches any replies that are missing
(for example after changing `--model`).

## Public demo

**Live (rules only): [shoji.onrender.com](https://shoji.onrender.com).** It runs free on Render, so the first visit after 15 idle
minutes takes about a minute while the server wakes up.

The hosted copy is the dashboard and playground with **rule-based detection only**
(`deploy/render/Dockerfile`, deployed by `render.yaml`). Render's free web service has
512 MB of RAM, which can't hold PyTorch and the GLiNER model. So it catches Aadhaar, PAN,
GSTIN, IFSC, UPI IDs, phones, emails, cards and PIN-anchored addresses, but not names or
organisations. The banner says so. For the full rules + ML demo, run the root `Dockerfile`
locally (below).

`SHOJI_DEMO=true` (set in both images) makes a shared deployment safe to leave open:

- `/v1/chat/completions` returns 403, so the provider key can't be used as an open proxy.
- Any text can be detected and redacted, but only the built-in synthetic samples are sent
  to the LLM, with the default model, at most `SHOJI_DEMO_LLM_PER_IP_PER_HOUR` per visitor
  and `SHOJI_DEMO_LLM_PER_MINUTE` overall.
- The dashboard shows a "never paste real personal data" banner.

Run the full image (rules + ML) locally (needs Docker):

```bash
docker build -t shoji . && docker run -p 7860:7860 -e GROQ_API_KEY=... shoji
# open http://localhost:7860
```

CI builds both images and runs `scripts/smoke_demo.py` against each (the rules image under a
512 MB memory limit). Run the same check against a deployment:

```bash
python scripts/smoke_demo.py http://localhost:7860               # full image
python scripts/smoke_demo.py https://shoji.onrender.com --rules-only --timeout 180  # the Render demo
```

Deploy your own copy: in Render, choose New > Blueprint, pick the repo, and enter
`GROQ_API_KEY` when asked. It's stored as a Render secret. Without it, the demo still
detects and redacts. `scripts/push_space.py` publishes the full image to a Hugging Face
Space instead, but Docker Spaces now need a paid PRO account.

## Development

```bash
pytest           # all tests mock the provider and the NER model; no API calls, no key needed
SHOJI_TEST_MODEL=1 pytest   # also run the real-model tests (needs the [ml] extra)
ruff check .
ruff format --check .
```

`scripts/smoke_redact.py` is a manual check against the real Groq free tier with synthetic
data (`--ml` turns the NER model on). It needs `GROQ_API_KEY` and is not run in CI.

## Roadmap

1. ~~Pass-through proxy with streaming, one provider, request logging~~ (done)
2. ~~Rule-based detection for structured Indian and generic formats~~ (done)
3. ~~Redact/restore, including streaming restoration and an encrypted vault~~ (done)
4. ~~ML-based detection (names, addresses) merged with the rules~~ (done)
5. ~~Audit log, dashboard and playground~~ (done)
6. ~~Evaluation against Presidio; answer quality and latency overhead~~ (done)
7. NER fine-tuning if evaluation shows gaps; public demo

All test and demo data is synthetic. No real personal data is ever sent to an LLM API.
