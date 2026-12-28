# Privacy Firewall for LLM Apps

## What this is
A proxy that sits between any application and an LLM API. It detects personal data in
prompts, replaces it with reversible placeholders before anything leaves the machine,
restores the real values in the model's response, and keeps an audit log.

Apps integrate by changing one base URL: the proxy exposes an OpenAI-compatible
`/v1/chat/completions` endpoint, including streaming.

## Why it exists (the portfolio story)
- Target audience: AI/ML and AI full-stack companies.
- It has to show both a real ML contribution and production engineering. It must not read as an API wrapper.
- Differentiator: strong coverage of Indian personal-data formats (Aadhaar, PAN, UPI IDs,
  Indian phone numbers, IFSC, GSTIN, Indian names and addresses), which existing open-source
  tools such as Microsoft Presidio handle poorly.
- Headline result to aim for: detection precision/recall vs Presidio on an Indian-format
  test set, plus the measured effect of redaction on LLM answer quality, plus added latency.

## Hard constraints
- **Zero budget.** Free tools and free tiers only (Groq / Gemini / OpenRouter free tiers for
  LLM calls; Kaggle or Colab free GPUs for any fine-tuning; free hosting for the demo).
- **Dev machine:** MacBook Pro M3, 8 GB RAM. Everything that runs locally must stay
  lightweight: CPU-friendly models, no large local LLMs.
- Provider-agnostic design: switching LLM providers should be a config change, since free
  tiers change without notice.
- Never send real personal data to free-tier APIs during development or testing; use
  synthetic data only.

## Architecture (target)
1. **Proxy layer:** OpenAI-compatible endpoint, streaming pass-through, provider routing,
   timeouts, retries, fallback across providers.
2. **Detection:**
   - Rule-based recognizers for structured formats (with checksum validation where one
     exists, e.g. Aadhaar Verhoeff check).
   - Small NER model (e.g. GLiNER, CPU-friendly) for names, addresses and organisations.
   - Merge and resolve overlapping detections.
3. **Redact/restore:** consistent placeholders per request (`<PERSON_1>`, `<PHONE_1>`, …),
   with the same value always getting the same placeholder within a conversation. Restore
   must handle placeholders split across streamed chunks.
4. **Vault and audit log:** an encrypted mapping store and per-request audit records
   (entity types caught, counts, latency added; never the raw values in plaintext).
5. **Dashboard:** catches over time, entity breakdown, latency, request history, plus a
   live "try it" playground showing original vs what the LLM actually saw.
6. **Evaluation harness:** reproducible scripts producing the headline numbers.

## Suggested stack (open to change)
Python + FastAPI + httpx (async streaming) for the proxy; SQLite for development
(Postgres-ready schema) for the vault and audit log; a React/Next.js dashboard; pytest.

## Build stages (each stage must work end-to-end before the next)
1. Pass-through proxy with streaming, one free provider, request logging.
2. Rule-based detection for structured Indian and generic formats, with unit tests.
3. Redact/restore, including streaming restoration and the encrypted vault.
4. ML-based detection (names/addresses) merged with the rules.
5. Audit log + dashboard + playground.
6. Evaluation: synthetic Indian-format test set; compare against Presidio; measure answer
   quality with vs without redaction; measure latency overhead.
7. Fine-tune the NER model on free GPUs if evaluation shows gaps; deploy a public demo.

## Evaluation principles
- Every claim on the resume must come from a reproducible script in this repo.
- Report precision, recall and F1 per entity type, not only overall.
- The public demo must not need paid calls or expose any real data.

## Out of scope (for now)
Multi-tenant auth, enterprise SSO, non-text modalities (images/PDFs), languages beyond
English and Hinglish.

## Related, later
A second project ("Counterfactual", causal failure attribution for LLM agents) will reuse
the LLM-traffic interception ideas from this proxy layer. Keep the proxy's request/response
capture clean and reusable.

## Workflow
- One GitHub issue per unit of work; each build stage is a milestone.
- Per issue: `git switch main && git pull`, then a branch like `proxy/3-streaming-passthrough`.
- Claude writes code + tests and runs `ruff check .`, `ruff format --check .` and `pytest`
  locally, then shows Navodit the diff summary and test output. Nothing is pushed and no PR
  is opened until Navodit approves.
- Commits: conventional style (`feat(proxy): ...`, `test(detect): ...`, `docs: ...`).
  PR body includes `Closes #N`. Navodit merges.
- Never push to main (the initial scaffold commit was the only exception), never force-push,
  never rebase a pushed branch; bring in main by merging.
- No Claude attribution in commits or PRs (no Co-Authored-By, no "Generated with" lines).
- Tests never call real LLM APIs: mock the upstream with `respx`. Real calls only in manual
  smoke scripts, with synthetic data.
- Secrets live in `.env` (gitignored); `.env.example` documents them.
- A stage closes only when it works end to end: README demo command + green CI.
- Every reported number comes from a script in `eval/` writing to `results/`.

## State
- 18 Nov 2026: repo scaffolded (pyproject, CI, README).
- 23 Nov 2026: Stage 1 complete (issues #1-#5, PRs #6-#10). Proxy modules:
  `config.py` (providers/settings), `app.py` (endpoint), `upstream.py` (retry),
  `streaming.py` (SSE event re-splitting; Stage 3 restoration hooks in here),
  `capture.py` (RequestRecord + sinks; Stage 5 audit log = another sink).
  Verified live against Groq with `openai/gpt-oss-20b`.
- 24 Nov 2026: Stage 2 complete (issues #11-#16, PRs #17-#22). `detect/`: `entity.py`
  (Entity, EntityType), `recognizer.py` (Recognizer, PatternRecognizer, Registry),
  `resolve.py` (longest span, then score), `checksums.py`, `formats.py`,
  `data/upi_handles.txt`, `recognizers/` (aadhaar, tax_codes, phone_upi, generic),
  `metrics.py` (per-type P/R/F1), `__main__.py` (CLI). `synthetic/`: seeded fake-data
  generator with gold spans and look-alike decoys.
- Plain-language project explainer ("SHOJI: The Story So Far", a Claude Doc) is updated
  after every merged PR.
- 26 Nov 2026: Stage 3 complete (issues #23-#27, PRs #28-#32). `redact/`: `mapping.py`
  (Mapping, value_key; placeholders numbered by first appearance, so resent history redacts
  identically), `text.py` (redact/restore), `messages.py` (redact_messages), `stream.py`
  (StreamRestorer). `streaming.py`: SseRestorer in `relay()`. `vault.py`: SQLite + Fernet,
  HMAC lookups, TTL, used only with `SHOJI_VAULT_KEY` + `X-Shoji-Conversation`. `app.py`
  redacts requests and restores replies (`SHOJI_REDACT`, `SHOJI_MIN_SCORE`); records carry
  `entity_counts` and `redaction_ms`. Manual live check: `scripts/smoke_redact.py` (Groq).
- 12 Dec 2026: Stage 4 complete (issues #33-#37, PRs #38-#41 + #37's PR). `detect/ml.py`:
  `NerRecognizer`, `GlinerBackend` (lazy, lock-serialised), `ml_registry`; default model
  `urchade/gliner_multi_pii-v1` chosen by `eval/ner_models.py`. `resolve.merge`: rules win
  over ML spans; an ML ADDRESS swallows inner rule spans. `SHOJI_ML=true`: model warmed up
  in the app lifespan, detection runs via `asyncio.to_thread`. `create_app(registry=...)`
  injects a detector for tests. CLI `--ml`; `scripts/smoke_redact.py --ml`.
- #42: `audit.py` (AuditLog: SQLite sink + `stats()`/`requests()` queries, `empty_stats()`),
  `RequestRecord.route` ("chat" | "playground"), `SHOJI_AUDIT_DB`, `/api/stats`,
  `/api/requests`, `/api/playground` (detect + redact one text; optional LLM call; returns
  `segments` so the UI needs no offset conversion; never uses the vault).
- #43: React app in `dashboard/` (Vite + TS, Recharts, Vitest + Testing Library, ESLint).
  `npm run build` writes to `src/shoji/static/dashboard/` (gitignored); `app.py` mounts it
  at `/dashboard` (`SHOJI_DASHBOARD_DIR`), or serves a "not built" page; `/` redirects there.
  CI has a `dashboard` job. Charts: one series each (no categorical palette), animation off.
  Stage 5 closes with this PR.
- #44: `eval/build_testset.py` (results/testset.jsonl: `dev` split = shoji.synthetic templates,
  `heldout` = 37 eval-only templates; quote heldout), `eval/compare_presidio.py` (SHOJI rules,
  rules+ML, Presidio default and India-recognizers-on; Presidio threshold tuned on dev; typed
  P/R/F1 exact+overlap plus type-blind hidden/decoy rates), `eval/latency.py` (mock upstream
  on localhost; needs `SHOJI_BASE_URL`, added here), `eval/answer_quality.py` (Groq, replies
  cached in results/cache/, `--offline` reruns without a key). `[eval]` extra = Presidio +
  `python -m spacy download en_core_web_lg`. README Results section. Stage 6 closes here.
  Gaps for #45: ML ADDRESS F1 0.53 (split addresses), Aadhaar 1.00 -> 0.92 with ML, Devanagari.
- 26 Dec 2026: #45 merged (PR #50). Detection: PIN-anchored address rule; merge keeps
  rule ID spans whole under ML spans; `NerRecognizer` drops PERSON/ORG spans that are only a
  role word (`_ROLE_WORDS` in `detect/ml.py`: "name", "sender", "customer", "office", ...).
  Test set gained `handwritten` (36, addresses) and `blind` (30, names/orgs) splits; quote
  those next to `heldout`, whose address 1.00 is generator-friendly. Eval: `--ft-model` for
  a fine-tuned GLiNER (none shipped); answer-quality cache keyed on the redacted text.
  Demo: `demo.py` (`SHOJI_DEMO`: proxy 403, only `SAMPLES` reach the LLM, rate limits),
  `/api/config`, `Dockerfile` (port 7860, uid 1000, model baked in),
  `scripts/push_space.py`, `deploy/huggingface/`. No Docker on the dev Mac.
- #51: CI `docker` job builds the image and runs `scripts/smoke_demo.py <base-url>` (no LLM
  calls); the same script checks the Space after deploying.
- Left: deploy the Space and smoke-test it, close the "Finish: Stages 4-7" milestone.
  Optional: fine-tune GLiNER (hand-written person F1 0.71, org 0.57; Devanagari weak).

## Local dev notes
- Manual server checks: start uvicorn in a thread from a Python script and set
  `server.should_exit = True` at the end. Do not background `python -m shoji` and pkill it:
  on macOS the process is named `Python -m shoji`, so a lowercase pkill misses it and the
  server is left running on port 8000.
