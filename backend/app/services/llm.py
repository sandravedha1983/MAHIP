"""Google Gemini Developer API client with bounded, explicit failures."""

import json
import logging
import random
import re
import time
from typing import Any

from app.core.config import get_settings

logger = logging.getLogger(__name__)
_MAX_RETRIES = 2


class LLMUnavailableError(RuntimeError):
    """Raised when genuine Gemini output is unavailable."""


class LLMService:
    def __init__(self):
        self.settings = get_settings()
        self._gemini_client = None

    def _client(self):
        if self.settings.llm_provider != "gemini":
            raise LLMUnavailableError("Gemini is the only configured AI provider.")
        if not self.settings.gemini_api_key or not self.settings.gemini_model:
            raise LLMUnavailableError("GEMINI_API_KEY and GEMINI_MODEL are required.")
        if not self.settings.gemini_allow_medical_data:
            raise LLMUnavailableError(
                "Gemini use with medical information is disabled pending privacy and data-use review."
            )
        if self._gemini_client is None:
            try:
                from google import genai
                from google.genai import types

                self._gemini_client = genai.Client(
                    api_key=self.settings.gemini_api_key,
                    http_options=types.HttpOptions(
                        timeout=int(self.settings.gemini_timeout_seconds * 1000),
                        retry_options=types.HttpRetryOptions(attempts=1),
                    ),
                )
            except Exception as exc:
                logger.error("Unable to initialize Gemini client (%s).", type(exc).__name__)
                raise LLMUnavailableError("The configured Gemini client could not be initialized.") from exc
        return self._gemini_client

    @staticmethod
    def _safe_error_details(exc: Exception, api_key: str | None = None) -> dict[str, Any]:
        """Extract useful provider diagnostics without logging response bodies or prompts."""
        code = getattr(exc, "code", None)
        message = getattr(exc, "message", None)
        if not isinstance(message, str) or not message.strip():
            message = "No provider message was supplied."
        message = re.sub(r"\s+", " ", message).strip()
        if api_key:
            message = message.replace(api_key, "[REDACTED]")
        # Google request IDs are usually exposed as response headers. Never log other headers.
        request_id = getattr(exc, "request_id", None) or getattr(exc, "requestId", None)
        request_id = str(request_id)[:160] if request_id is not None else None
        response = getattr(exc, "response", None)
        headers = getattr(response, "headers", None)
        if headers:
            for header, value in headers.items():
                if header.lower() in ("x-goog-request-id", "x-google-request-id", "x-request-id", "request-id"):
                    request_id = str(value)[:160]
                    break
        lower_message = message.lower()
        if code == 401:
            classification = "authentication"
        elif code == 403:
            classification = "project_or_permission_restriction"
        elif code == 429:
            classification = "quota_or_rate_limit"
        elif code == 400:
            classification = "invalid_request"
        elif code == 404:
            classification = "model_or_endpoint_unavailable"
        elif code in (408, 504) or "timeout" in type(exc).__name__.lower():
            classification = "timeout"
        elif isinstance(code, int) and 500 <= code < 600:
            classification = "temporary_server_failure"
        elif any(term in lower_message for term in ("quota", "resource_exhausted", "rate limit")):
            classification = "quota_or_rate_limit"
        else:
            classification = "other_api_error"
        return {
            "exception": type(exc).__name__,
            "http_status": code if isinstance(code, int) else None,
            "google_status": getattr(exc, "status", None),
            "classification": classification,
            "message": message[:500],
            "request_id": request_id,
        }

    @staticmethod
    def _is_retryable(exc: Exception) -> bool:
        code = getattr(exc, "code", None)
        # Retry only transient server failures and request timeouts. 4xx, including
        # quota (429), authentication, permission and invalid request are terminal.
        return code in (408, 500, 502, 503, 504) or isinstance(exc, TimeoutError) or "timeout" in type(exc).__name__.lower()

    @staticmethod
    def _failure_message(exc: Exception) -> str:
        code = getattr(exc, "code", None)
        provider_message = str(getattr(exc, "message", "")).lower()
        if code in (401, 403):
            return "Gemini API authentication or model permission failed. Check the API key and model access."
        if code == 429:
            return "Gemini free-tier quota is exhausted or rate limited. AI analysis is temporarily unavailable."
        if code == 404 or ("model" in provider_message and any(
            phrase in provider_message for phrase in ("not found", "unavailable", "not supported")
        )):
            return "The configured Gemini model is unavailable to this API project. Check its model access."
        if code in (408, 504) or isinstance(exc, TimeoutError) or "timeout" in type(exc).__name__.lower():
            return "Gemini analysis timed out. Please retry later."
        if isinstance(code, int) and code >= 500:
            return "Gemini is temporarily unavailable. Please retry later."
        if code == 400:
            return "Gemini rejected the request. Check model support and request configuration."
        return "Gemini analysis is temporarily unavailable. Check the API configuration and try again."

    def _generate(self, system: str, user: str, *, json_mode: bool) -> str:
        client = self._client()
        try:
            try:
                from google.genai import types
                config = types.GenerateContentConfig(
                    system_instruction=system,
                    max_output_tokens=1200,
                    response_mime_type="application/json" if json_mode else "text/plain",
                )
            except Exception:
                # Keep the request shape usable for contract tests and compatible
                # clients that do not expose the optional types module.
                config = {
                    "system_instruction": system,
                    "max_output_tokens": 1200,
                    "response_mime_type": "application/json" if json_mode else "text/plain",
                }
            attempt_diagnostics: list[dict[str, Any]] = []
            for attempt in range(_MAX_RETRIES + 1):
                try:
                    response = client.models.generate_content(
                        model=self.settings.gemini_model,
                        contents=user,
                        config=config,
                    )
                    break
                except Exception as exc:
                    details = self._safe_error_details(exc, self.settings.gemini_api_key)
                    attempt_diagnostics.append(details)
                    logger.error("Gemini request failed: %s", json.dumps(details, sort_keys=True))
                    if attempt >= _MAX_RETRIES or not self._is_retryable(exc):
                        exc._mahip_attempt_diagnostics = attempt_diagnostics
                        raise
                    # Capped exponential delay with jitter; never retry 4xx or quota errors.
                    time.sleep(min(2.0, 0.5 * (2 ** attempt)) + random.uniform(0.0, 0.25))
            output = getattr(response, "text", None)
            if not isinstance(output, str) or not output.strip():
                raise LLMUnavailableError("Gemini returned an empty response.")
            return output.strip()
        except LLMUnavailableError:
            raise
        except Exception as exc:
            # Details contain only the provider's safe message and request ID, never prompts.
            unavailable = LLMUnavailableError(self._failure_message(exc))
            unavailable.provider_diagnostics = getattr(
                exc, "_mahip_attempt_diagnostics", [self._safe_error_details(exc, self.settings.gemini_api_key)]
            )
            raise unavailable from exc

    def generate_text(self, system: str, user: str) -> str:
        return self._generate(system, user, json_mode=False)

    def generate_json(self, system: str, user: str, fallback: dict[str, Any] | None = None) -> dict[str, Any]:
        # Retained for caller compatibility; never return a fallback as model output.
        del fallback
        output = self._generate(
            f"{system}\nReturn exactly one valid JSON object and no markdown fences.",
            user,
            json_mode=True,
        )
        try:
            result = json.loads(output)
        except json.JSONDecodeError as exc:
            logger.error("Gemini returned invalid JSON.")
            raise LLMUnavailableError("Gemini returned an invalid structured response.") from exc
        if not isinstance(result, dict):
            raise LLMUnavailableError("Gemini returned a structured response with the wrong shape.")
        return result
