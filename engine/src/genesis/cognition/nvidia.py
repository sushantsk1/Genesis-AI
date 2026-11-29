"""Budgeted ChatNVIDIA adapter, capability probes, strict schema validation, and fallback (§12, §25.6)."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from genesis.cognition.budget import QuotaStore, effective_rpm
from genesis.cognition.prompts import FIXED_SYSTEM_PROMPT, build_decision_user_payload
from genesis.cognition.schemas import DecisionOutput, WorldView
from genesis.config import AIConfig
from genesis.domain.action import CandidateAction, PlanCandidate

SECRET_PATTERNS = (
    re.compile(r"nvapi-[A-Za-z0-9_-]{10,}"),
    re.compile(r"ghp_[A-Za-z0-9]{10,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{10,}"),
)


def sanitize_public_text(text: str, max_chars: int = 400) -> tuple[str, bool, str | None]:
    """Sanitize untrusted model/creator text; strip HTML/control chars and detect secret-like tokens (§24.8)."""
    if not text:
        return "", False, None
    for pat in SECRET_PATTERNS:
        if pat.search(text):
            return "[Message withheld: unsafe token pattern]", True, "secret_pattern"
    if "<script" in text.lower() or "javascript:" in text.lower():
        return "[Message withheld: unsafe markup]", True, "unsafe_markup"
    cleaned = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text).strip()
    cleaned = cleaned.replace("<", "&lt;").replace(">", "&gt;")
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars]
    return cleaned, False, None


def _is_structured_unsupported_error(exc: Exception) -> bool:
    """Detect provider errors indicating structured-output / guided_json is unsupported."""
    msg = str(exc).lower()
    return any(tok in msg for tok in ("response_format", "structured", "guided_json", "nvext"))


def _parse_json_payload(raw: dict[str, Any] | str) -> Any:
    """Parse raw model JSON, tolerating optional markdown ```json fences."""
    if not isinstance(raw, str):
        return raw
    txt = raw.strip()
    if txt.startswith("```"):
        lines = txt.splitlines()
        if lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        txt = "\n".join(lines).strip()
    return json.loads(txt)


def _extract_status_and_retry_after(exc: Exception) -> tuple[int | None, int]:
    """Extract HTTP status code and Retry-After seconds from provider exception without exposing headers."""
    status: int | None = getattr(exc, "status_code", None)
    retry_after = 0
    resp = getattr(exc, "response", None)
    if resp is not None:
        if status is None:
            status = getattr(resp, "status_code", None)
        headers = getattr(resp, "headers", None)
        if headers and "retry-after" in {k.lower() for k in headers}:
            for k, v in headers.items():
                if k.lower() == "retry-after":
                    try:
                        retry_after = max(0, int(float(str(v).strip())))
                    except ValueError:
                        retry_after = 0
                    break
    msg = str(exc)
    if status is None:
        for code in (429, 401, 402, 403, 500, 502, 503, 504):
            if str(code) in msg:
                status = code
                break
    if retry_after == 0 and status == 429:
        m = re.search(r"retry[-_\s]?after[:=\s]+(\d+)", msg, re.IGNORECASE)
        if m:
            retry_after = int(m.group(1))
    return status, retry_after


@dataclass
class InferenceResult:
    output: DecisionOutput | None
    mode: str
    error_reason: str | None = None
    latency_ms: int = 0
    input_tokens: int = 0
    attempts: int = 0


TransportFn = Callable[[str, str, str, float], Awaitable[dict[str, Any] | str]]


class NvidiaAdapter:
    """Single shared ChatNVIDIA adapter with semaphore=2, RPM spacing, timeout, and structured/JSON validation."""

    def __init__(
        self,
        ai_cfg: AIConfig,
        quota_store: QuotaStore | None = None,
        transport: TransportFn | None = None,
        reserved_utc_day: str | None = None,
        enforce_rate_limit: bool = True,
    ) -> None:
        self.ai_cfg = ai_cfg
        self.quota_store = quota_store
        self.transport = transport
        self._clients: dict[str, Any] = {}
        self._structured_supported: dict[str, bool] = {}
        self._reserved_utc_day = reserved_utc_day
        self._enforce_rate_limit = enforce_rate_limit
        self._bound_loop: asyncio.AbstractEventLoop | None = None
        self._semaphore: asyncio.Semaphore | None = None
        self._rate_lock: asyncio.Lock | None = None
        self._last_dispatch_mono = 0.0
        self.used_attempts = 0
        self.used_strategic = 0

    def _ensure_loop_primitives(self) -> tuple[asyncio.Semaphore, asyncio.Lock]:
        loop = asyncio.get_running_loop()
        if self._bound_loop is not loop:
            self._bound_loop = loop
            self._semaphore = asyncio.Semaphore(self.ai_cfg.max_concurrency)
            self._rate_lock = asyncio.Lock()
            self._clients.clear()
        assert self._semaphore is not None and self._rate_lock is not None
        return self._semaphore, self._rate_lock

    def _get_client(self, model: str) -> Any:
        if model in self._clients:
            return self._clients[model]
        from langchain_nvidia_ai_endpoints import ChatNVIDIA

        api_key = os.environ.get("NVIDIA_API_KEY", "")
        if not api_key:
            raise RuntimeError("NVIDIA_API_KEY not set")
        extra_kwargs: dict[str, Any] = {}
        if "nemotron-3.5" in model.lower():
            # Prevent reasoning-by-default Nemotron 3.5 models from consuming token budget on CoT (§12.1)
            extra_kwargs["model_kwargs"] = {"chat_template_kwargs": {"enable_thinking": False}}
        client = ChatNVIDIA(
            model=model,
            api_key=api_key,
            temperature=0.6,
            max_completion_tokens=self.ai_cfg.output_token_budget,
            **extra_kwargs,
        )
        self._clients[model] = client
        return client

    async def _respect_rate_limit(self, now_utc: int) -> None:
        if not self._enforce_rate_limit:
            return
        rpm = effective_rpm(self.ai_cfg)
        if rpm <= 0:
            return
        min_interval = 60.0 / rpm
        _, rate_lock = self._ensure_loop_primitives()
        async with rate_lock:
            wait_s = 0.0
            if self._last_dispatch_mono > 0:
                elapsed_mono = time.monotonic() - self._last_dispatch_mono
                wait_s = max(wait_s, min_interval - elapsed_mono)
            if self.quota_store is not None:
                qdata = self.quota_store.load(now_utc)
                last_disp_utc = int(qdata.get("last_dispatch_utc", 0))
                if last_disp_utc > 0 and now_utc >= last_disp_utc:
                    elapsed_utc = float(now_utc - last_disp_utc)
                    wait_s = max(wait_s, min_interval - elapsed_utc)
            if wait_s > 0:
                await asyncio.sleep(wait_s)
            self._last_dispatch_mono = time.monotonic()

    async def _call_provider(self, model: str, system_prompt: str, user_payload: str) -> dict[str, Any] | str:
        """Issue at most ONE provider network call per invocation; never silently issue a second uncounted call."""
        if self.transport is not None:
            return await self.transport(model, system_prompt, user_payload, float(self.ai_cfg.request_timeout_seconds))

        client = self._get_client(model)
        messages = [("system", system_prompt), ("human", user_payload)]

        if self._structured_supported.get(model, True):
            try:
                structured = client.with_structured_output(DecisionOutput)
            except (NotImplementedError, AttributeError, TypeError):
                # Capability unsupported locally before any network call
                self._structured_supported[model] = False
            else:
                res = await structured.ainvoke(messages)
                if isinstance(res, DecisionOutput):
                    return res.model_dump()
                if isinstance(res, dict):
                    return res
                return str(res)

        res = await client.ainvoke(messages)
        return getattr(res, "content", str(res))

    async def decide(
        self,
        view: WorldView,
        candidates: list[CandidateAction],
        plan_candidates: list[PlanCandidate],
        use_strategic: bool = False,
        now_utc: int | None = None,
    ) -> InferenceResult:
        model = self.ai_cfg.strategic_model if use_strategic else self.ai_cfg.primary_model
        mode = "llm_strategic" if use_strategic else "llm_primary"
        user_payload, est_tokens = build_decision_user_payload(
            view, candidates, plan_candidates, input_token_budget=self.ai_cfg.input_token_budget
        )
        valid_cand_ids = {c.candidate_id for c in candidates}
        plan_map = {p.plan_candidate_id: p for p in plan_candidates}
        cand_map = {c.candidate_id: c for c in candidates}

        attempts = 0
        last_err = "unknown"
        t0 = time.monotonic()

        for _ in range(self.ai_cfg.max_attempts_per_intent):
            ts = int(time.time()) if now_utc is None else now_utc
            if self.quota_store is not None:
                ok_disp, disp_reason = self.quota_store.can_dispatch(
                    self.ai_cfg, ts, reserved_utc_day=self._reserved_utc_day
                )
                if not ok_disp:
                    last_err = disp_reason
                    break

            await self._respect_rate_limit(ts)
            attempts += 1
            self.used_attempts += 1
            if use_strategic:
                self.used_strategic += 1

            try:
                sem, _ = self._ensure_loop_primitives()
                async with sem:
                    raw = await asyncio.wait_for(
                        self._call_provider(model, FIXED_SYSTEM_PROMPT, user_payload),
                        timeout=float(self.ai_cfg.request_timeout_seconds),
                    )
                parsed_dict = _parse_json_payload(raw)
                if isinstance(parsed_dict, dict):
                    if isinstance(parsed_dict.get("rationale"), str) and len(parsed_dict["rationale"]) > 240:
                        parsed_dict["rationale"] = parsed_dict["rationale"][:240]
                    if isinstance(parsed_dict.get("message"), str) and len(parsed_dict["message"]) > 400:
                        parsed_dict["message"] = parsed_dict["message"][:400]
                decision = DecisionOutput.model_validate(parsed_dict)

                if decision.candidate_id not in valid_cand_ids:
                    last_err = "unseen_candidate_id"
                    if self.quota_store:
                        self.quota_store.record_attempt(ts, use_strategic, False)
                    continue

                # Validate optional plan candidate & horizon
                if decision.plan_candidate_id is not None:
                    pc = plan_map.get(decision.plan_candidate_id)
                    if pc is None or decision.horizon_days not in pc.allowed_horizons:
                        decision = decision.model_copy(update={"plan_candidate_id": None, "horizon_days": None})
                elif decision.horizon_days is not None:
                    decision = decision.model_copy(update={"horizon_days": None})

                # Validate optional message only allowed on communication actions
                chosen_cand = cand_map[decision.candidate_id]
                if decision.message is not None:
                    if chosen_cand.action_type not in ("TALK", "SHARE_KNOWLEDGE", "REPLY_CREATOR"):
                        decision = decision.model_copy(update={"message": None})
                    else:
                        safe_msg, withheld, _ = sanitize_public_text(decision.message, self.ai_cfg.max_dialogue_chars)
                        decision = decision.model_copy(update={"message": None if withheld else safe_msg})

                safe_rat, _, _ = sanitize_public_text(decision.rationale, 240)
                decision = decision.model_copy(update={"rationale": safe_rat})

                if self.quota_store:
                    self.quota_store.record_attempt(ts, use_strategic, True)
                return InferenceResult(
                    output=decision,
                    mode=mode,
                    latency_ms=int((time.monotonic() - t0) * 1000),
                    input_tokens=est_tokens,
                    attempts=attempts,
                )
            except TimeoutError:
                last_err = "timeout"
                if self.quota_store:
                    self.quota_store.record_attempt(ts, use_strategic, False)
                break
            except (json.JSONDecodeError, ValidationError):
                last_err = "schema_invalid"
                if self.quota_store:
                    self.quota_store.record_attempt(ts, use_strategic, False)
            except Exception as exc:
                status, retry_after = _extract_status_and_retry_after(exc)
                last_err = f"provider_error_{status}" if status else "provider_error"
                if self.quota_store:
                    self.quota_store.record_attempt(ts, use_strategic, False, status_code=status, retry_after_s=retry_after)
                if status == 429:
                    if 0 < retry_after <= 5 and attempts < self.ai_cfg.max_attempts_per_intent:
                        await asyncio.sleep(retry_after)
                        continue
                    break
                if status in (401, 402, 403) or (status is not None and status >= 500):
                    break
                # Capability error from structured output endpoint -> cache fallback to JSON-only on next counted attempt
                if _is_structured_unsupported_error(exc):
                    self._structured_supported[model] = False

        return InferenceResult(
            output=None,
            mode="fallback",
            error_reason=last_err,
            latency_ms=int((time.monotonic() - t0) * 1000),
            input_tokens=est_tokens,
            attempts=attempts,
        )


def probe_nvidia_models(ai_cfg: AIConfig, quota_store: QuotaStore | None = None) -> dict[str, Any]:
    """Explicit owner-only capped capability probe (`genesis doctor --probe-nvidia`, max 6 attempts) (§12.1, §12.2)."""
    api_key = os.environ.get("NVIDIA_API_KEY", "")
    if not api_key:
        return {"ok": False, "reason": "NVIDIA_API_KEY_missing", "models": {}}

    async def _run_probe() -> dict[str, Any]:
        adapter = NvidiaAdapter(ai_cfg, quota_store=quota_store, enforce_rate_limit=False)
        results: dict[str, Any] = {}
        sample_payload = json.dumps({
            "candidates": [{"candidate_id": "cand_rest", "action_type": "REST", "summary": "Rest"}],
            "plan_candidates": [],
        })
        for label, model in (("primary", ai_cfg.primary_model), ("strategic", ai_cfg.strategic_model)):
            t0 = time.monotonic()
            for _attempt in range(2):
                try:
                    raw = await asyncio.wait_for(
                        adapter._call_provider(model, FIXED_SYSTEM_PROMPT, sample_payload),
                        timeout=float(ai_cfg.request_timeout_seconds),
                    )
                    parsed = _parse_json_payload(raw)
                    DecisionOutput.model_validate(parsed)
                    if quota_store:
                        quota_store.record_attempt(int(time.time()), label == "strategic", True)
                    results[label] = {
                        "model": model,
                        "ok": True,
                        "structured_output": adapter._structured_supported.get(model, True),
                        "latency_ms": int((time.monotonic() - t0) * 1000),
                    }
                    break
                except Exception as exc:
                    status, retry_after = _extract_status_and_retry_after(exc)
                    if quota_store:
                        quota_store.record_attempt(int(time.time()), label == "strategic", False, status_code=status, retry_after_s=retry_after)
                    if adapter._structured_supported.get(model, True) and _is_structured_unsupported_error(exc):
                        adapter._structured_supported[model] = False
                        continue
                    results[label] = {"model": model, "ok": False, "error": type(exc).__name__, "status": status}
                    break
        return {"ok": any(v["ok"] for v in results.values()), "models": results}

    return asyncio.run(_run_probe())
