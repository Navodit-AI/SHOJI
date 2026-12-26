"""OpenAI-compatible proxy application."""

import asyncio
import json
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime

import httpx
from fastapi import FastAPI, Query, Request
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from shoji.audit import AuditLog, empty_stats
from shoji.capture import Capture, RequestRecord, request_id_from
from shoji.config import Settings
from shoji.demo import RateLimiter, client_ip, is_sample
from shoji.detect import Entity, Registry, default_registry
from shoji.redact import Mapping, redact, redact_messages, restore
from shoji.streaming import MID_STREAM_ERROR, SseRestorer, relay
from shoji.upstream import send_with_retry
from shoji.vault import open_vault

REQUEST_ID_HEADER = "X-Request-ID"
# Optional: lets the vault keep a conversation's placeholders across requests.
CONVERSATION_HEADER = "X-Shoji-Conversation"

# Startup messages go to uvicorn's server log, next to "Application startup complete".
log = logging.getLogger("uvicorn.error")


def _error(status: int, message: str, err_type: str = "invalid_request_error") -> JSONResponse:
    """Return an error in the OpenAI response shape, so existing clients parse it."""
    return JSONResponse(
        status_code=status,
        content={"error": {"message": message, "type": err_type, "code": None}},
    )


def _upstream_error(resp: httpx.Response) -> Response:
    """Pass the provider's error through if it is already OpenAI-shaped; otherwise wrap it.

    Gateways in front of providers sometimes return HTML or plain-text error pages, which
    OpenAI client SDKs cannot parse.
    """
    try:
        payload = resp.json()
    except ValueError:
        payload = None
    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
        return Response(
            content=resp.content, status_code=resp.status_code, media_type="application/json"
        )
    return _error(
        resp.status_code, f"Upstream provider returned HTTP {resp.status_code}.", "upstream_error"
    )


def _restore_completion(resp: httpx.Response, mapping: Mapping) -> bytes:
    """The response body with placeholders in ``choices[].message.content`` restored."""
    try:
        payload = resp.json()
    except ValueError:
        return resp.content
    changed = False
    choices = payload.get("choices") if isinstance(payload, dict) else None
    for choice in choices if isinstance(choices, list) else []:
        message = choice.get("message") if isinstance(choice, dict) else None
        if isinstance(message, dict) and isinstance(message.get("content"), str):
            restored = restore(message["content"], mapping)
            if restored != message["content"]:
                message["content"] = restored
                changed = True
    return json.dumps(payload, ensure_ascii=False).encode() if changed else resp.content


class PlaygroundRequest(BaseModel):
    text: str = Field(min_length=1)
    # Also send the redacted text to the provider and return its raw and restored reply.
    call_llm: bool = False
    model: str | None = None


def segments(text: str, entities: list[Entity], mapping: Mapping) -> list[dict]:
    """``text`` cut into plain and entity pieces, in order, so a UI can highlight entities
    without converting Python code-point offsets to JavaScript UTF-16 ones."""
    out: list[dict] = []
    pos = 0
    for e in sorted(entities, key=lambda e: e.start):
        if e.start > pos:
            out.append({"text": text[pos : e.start]})
        out.append(
            {
                "text": e.text,
                "type": str(e.type),
                # Already issued by redact(); the same value always gets the same one.
                "placeholder": mapping.placeholder_for(e.type, e.text),
                "score": e.score,
                "recognizer": e.recognizer,
            }
        )
        pos = e.end
    if pos < len(text):
        out.append({"text": text[pos:]})
    return out


_NO_BUILD = """<!doctype html><meta charset="utf-8"><title>SHOJI dashboard</title>
<body style="font-family: system-ui, sans-serif; max-width: 40rem; margin: 3rem auto">
<h1>The dashboard is not built</h1>
<p>Build it once (needs Node.js 20+), then reload this page:</p>
<pre>cd dashboard &amp;&amp; npm ci &amp;&amp; npm run build</pre>
<p>The proxy and its <code>/api</code> endpoints work without it.</p></body>"""


def _mount_dashboard(app: FastAPI, settings: Settings) -> None:
    """Serve the built React app at /dashboard, or a page explaining how to build it."""
    build = settings.shoji_dashboard_dir
    built = (build / "index.html").is_file()

    @app.get("/", include_in_schema=False)
    async def root() -> RedirectResponse:
        return RedirectResponse("/dashboard/")

    if built:
        app.mount("/dashboard", StaticFiles(directory=build, html=True), name="dashboard")
        return
    log.warning(
        "Dashboard not built (%s missing); run: cd dashboard && npm ci && npm run build",
        build / "index.html",
    )

    @app.get("/dashboard", include_in_schema=False)
    @app.get("/dashboard/{path:path}", include_in_schema=False)
    async def not_built(path: str = "") -> HTMLResponse:
        return HTMLResponse(_NO_BUILD, status_code=404)


def build_registry(settings: Settings) -> Registry:
    """The rule recognizers, plus the NER model when ``SHOJI_ML`` is on."""
    if not settings.shoji_ml:
        return default_registry()
    from shoji.detect.ml import ml_registry

    return ml_registry(settings.shoji_ml_model, settings.shoji_ml_thresholds)


def create_app(
    settings: Settings | None = None,
    capture: Capture | None = None,
    registry: Registry | None = None,
) -> FastAPI:
    """Build the proxy. ``registry`` replaces the detector built from settings (for tests)."""
    settings = settings or Settings()
    capture = capture or Capture()
    provider = settings.provider()
    registry = registry or build_registry(settings)
    audit = AuditLog(settings.shoji_audit_db) if settings.shoji_audit_db else None
    if audit is not None:
        capture.sinks.append(audit)

    def detector(text: str) -> list[Entity]:
        return registry.detect(text, min_score=settings.shoji_min_score)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if registry.learned:
            # Load the NER model before serving, so the first request isn't slow and a
            # missing [ml] extra fails here with a clear message.
            t0 = time.perf_counter()
            await asyncio.to_thread(registry.warm_up)
            log.info("NER model ready in %.1fs", time.perf_counter() - t0)
        async with httpx.AsyncClient(
            base_url=provider.base_url,
            timeout=settings.shoji_upstream_timeout,
        ) as client:
            app.state.upstream = client
            # Used by redaction from #26; opened here so a bad key fails at startup.
            app.state.vault = open_vault(
                settings.shoji_vault_key, settings.shoji_vault_path, settings.shoji_vault_ttl_hours
            )
            try:
                yield
            finally:
                if app.state.vault is not None:
                    app.state.vault.close()
                if audit is not None:
                    audit.close()

    app = FastAPI(title="SHOJI", lifespan=lifespan)

    _mount_dashboard(app, settings)
    limiter = (
        RateLimiter(
            settings.shoji_demo_llm_per_ip_per_hour,
            3600,
            settings.shoji_demo_llm_per_minute,
            60,
        )
        if settings.shoji_demo
        else None
    )

    @app.get("/api/config")
    async def config() -> dict:
        """What the dashboard needs to know about this deployment."""
        return {
            "demo": settings.shoji_demo,
            "default_model": settings.shoji_default_model,
            "ml": registry.learned,
        }

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "provider": provider.name}

    @app.get("/api/stats")
    async def stats(since: datetime | None = None) -> dict:
        """Dashboard totals; ``enabled`` is false (and the rest empty) without an audit log."""
        if audit is None:
            return {"enabled": False, **empty_stats()}
        return {"enabled": True, **await asyncio.to_thread(audit.stats, since)}

    @app.get("/api/requests")
    async def requests(limit: int = Query(50, ge=1, le=500), offset: int = Query(0, ge=0)) -> dict:
        """Request history, newest first; empty without an audit log."""
        if audit is None:
            return {"enabled": False, "total": 0, "limit": limit, "offset": offset, "items": []}
        return {"enabled": True, **await asyncio.to_thread(audit.requests, limit, offset)}

    @app.post("/api/playground")
    async def playground(req: PlaygroundRequest, request: Request) -> Response:
        """Show what SHOJI does to one text. Never touches the vault."""
        if len(req.text) > settings.shoji_playground_max_chars:
            return _error(
                413, f"Text is longer than {settings.shoji_playground_max_chars} characters."
            )
        record = RequestRecord(
            request_id=request_id_from(request.headers.get(REQUEST_ID_HEADER)),
            provider=provider.name,
            route="playground",
            model=(req.model or settings.shoji_default_model) if req.call_llm else None,
        )
        t0 = time.perf_counter()
        if registry.learned:
            entities = await asyncio.to_thread(detector, req.text)
        else:
            entities = detector(req.text)
        mapping = Mapping()
        redacted = redact(req.text, entities, mapping)
        record.redaction_ms = round((time.perf_counter() - t0) * 1000, 2)
        counts: dict[str, int] = {}
        for e in entities:
            counts[str(e.type)] = counts.get(str(e.type), 0) + 1
        record.entity_counts = dict(sorted(counts.items()))
        result: dict = {
            "original": req.text,
            "redacted": redacted,
            "segments": segments(req.text, entities, mapping),
            "entity_counts": record.entity_counts,
            "redaction_ms": record.redaction_ms,
            "llm": None,
        }
        status = 200
        if req.call_llm and settings.shoji_demo:
            refusal = _demo_refusal(req, request)
            if refusal is not None:
                record.error_type = "demo_limit"
                result["llm"], status = refusal
        if req.call_llm and status == 200:
            result["llm"], status = await _playground_llm(request, record, redacted, mapping)
        capture.finish(record, status)
        response = JSONResponse(result, status_code=status)
        response.headers[REQUEST_ID_HEADER] = record.request_id
        return response

    def _demo_refusal(req: PlaygroundRequest, request: Request) -> tuple[dict, int] | None:
        """Why the public demo won't send this text to the LLM, or None if it will."""
        if not is_sample(req.text):
            return {"error": "In the public demo only the samples are sent to the LLM."}, 403
        if req.model and req.model != settings.shoji_default_model:
            return {"error": "The public demo uses its default model only."}, 403
        assert limiter is not None
        if not limiter.allow(client_ip(request)):
            return {"error": "The demo's LLM limit is reached; try again later."}, 429
        return None

    async def _playground_llm(
        request: Request, record: RequestRecord, redacted: str, mapping: Mapping
    ) -> tuple[dict, int]:
        if not record.model:
            record.error_type = "invalid_request"
            return {"error": "Pick a model (or set SHOJI_DEFAULT_MODEL)."}, 400
        upstream: httpx.AsyncClient = request.app.state.upstream
        upstream_request = upstream.build_request(
            "POST",
            "/chat/completions",
            json={
                "model": record.model,
                "messages": [{"role": "user", "content": redacted}],
                **({"max_tokens": settings.shoji_demo_max_tokens} if settings.shoji_demo else {}),
            },
            headers={"Authorization": f"Bearer {provider.api_key}"},
        )
        try:
            resp = await send_with_retry(
                upstream,
                upstream_request,
                stream=False,
                retries=settings.shoji_upstream_retries,
                backoff=settings.shoji_retry_backoff,
            )
        except httpx.TimeoutException:
            record.mark_upstream()
            record.error_type = "upstream_timeout"
            return {"error": "The provider did not respond in time."}, 504
        except httpx.TransportError:
            record.mark_upstream()
            record.error_type = "upstream_unavailable"
            return {"error": "Could not reach the provider."}, 502
        record.mark_upstream()
        try:
            reply = resp.json()["choices"][0]["message"]["content"] if resp.is_success else None
        except (ValueError, KeyError, IndexError, TypeError):
            reply = None
        if not isinstance(reply, str):
            record.error_type = "upstream_error"
            return {"error": f"The provider returned HTTP {resp.status_code}."}, 502
        return {"model": record.model, "raw": reply, "restored": restore(reply, mapping)}, 200

    @app.post("/v1/chat/completions")
    async def chat_completions(request: Request) -> Response:
        if settings.shoji_demo:
            return _error(
                403,
                "The proxy endpoint is disabled in the public demo; run SHOJI locally to use it.",
                "demo_disabled",
            )
        record = RequestRecord(
            request_id=request_id_from(request.headers.get(REQUEST_ID_HEADER)),
            provider=provider.name,
        )
        response = await _proxy(request, record)
        response.headers[REQUEST_ID_HEADER] = record.request_id
        if not isinstance(response, StreamingResponse):
            capture.finish(record, response.status_code)
        # Streaming responses finish their record when the stream ends (see _stream_body).
        return response

    async def _proxy(request: Request, record: RequestRecord) -> Response:
        try:
            body = await request.json()
        except json.JSONDecodeError:
            record.error_type = "invalid_request"
            return _error(400, "Request body must be valid JSON.")
        if not isinstance(body, dict):
            record.error_type = "invalid_request"
            return _error(400, "Request body must be a JSON object.")

        if "model" not in body and settings.shoji_default_model:
            body["model"] = settings.shoji_default_model
        stream = bool(body.get("stream"))
        record.model = body.get("model") if isinstance(body.get("model"), str) else None
        record.stream = stream

        mapping = None
        if settings.shoji_redact and isinstance(body.get("messages"), list):
            if registry.learned:
                # Model inference takes tens of milliseconds: keep it off the event loop so
                # other requests and open streams keep moving.
                mapping = await asyncio.to_thread(_redact, body, request, record)
            else:
                mapping = _redact(body, request, record)

        # The client's own Authorization header is never forwarded: the proxy holds the key.
        upstream: httpx.AsyncClient = request.app.state.upstream
        upstream_request = upstream.build_request(
            "POST",
            "/chat/completions",
            json=body,
            headers={"Authorization": f"Bearer {provider.api_key}"},
        )
        try:
            resp = await send_with_retry(
                upstream,
                upstream_request,
                stream=stream,
                retries=settings.shoji_upstream_retries,
                backoff=settings.shoji_retry_backoff,
            )
        except httpx.TimeoutException:
            record.mark_upstream()
            record.error_type = "upstream_timeout"
            return _error(
                504,
                f"Upstream provider did not respond within {settings.shoji_upstream_timeout:g}s.",
                "upstream_timeout",
            )
        except httpx.TransportError:
            record.mark_upstream()
            record.error_type = "upstream_unavailable"
            return _error(502, "Could not reach the upstream provider.", "upstream_unavailable")
        record.mark_upstream()

        if stream and resp.is_success:
            return StreamingResponse(
                _stream_body(resp, record, mapping),
                status_code=resp.status_code,
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache"},
            )
        if stream:
            # Errors arrive as a normal body even for stream requests.
            await resp.aread()
            await resp.aclose()

        if not resp.is_success:
            record.error_type = "upstream_error"
            return _upstream_error(resp)
        return Response(
            content=_restore_completion(resp, mapping) if mapping else resp.content,
            status_code=resp.status_code,
            media_type=resp.headers.get("content-type", "application/json"),
        )

    def _redact(body: dict, request: Request, record: RequestRecord) -> Mapping:
        """Redact ``body["messages"]`` in place; return the mapping to restore the reply with."""
        t0 = time.perf_counter()
        vault = request.app.state.vault
        conversation = request.headers.get(CONVERSATION_HEADER) or None
        stored = vault.load(conversation) if vault and conversation else None
        result = redact_messages(body["messages"], detector=detector, mapping=stored)
        body["messages"] = result.messages
        if vault and conversation:
            vault.save(conversation, result.mapping)
        record.entity_counts = {str(t): n for t, n in sorted(result.counts.items())}
        record.redaction_ms = round((time.perf_counter() - t0) * 1000, 2)
        return result.mapping

    async def _stream_body(
        resp: httpx.Response, record: RequestRecord, mapping: Mapping | None
    ) -> AsyncIterator[bytes]:
        restorer = SseRestorer(mapping) if mapping else None
        try:
            async for event in relay(resp.aiter_bytes(), resp.aclose, restorer):
                if event is MID_STREAM_ERROR:
                    record.error_type = "upstream_error_mid_stream"
                yield event
        except (GeneratorExit, asyncio.CancelledError):
            record.error_type = "client_disconnected"
            raise
        finally:
            capture.finish(record, resp.status_code)

    return app
