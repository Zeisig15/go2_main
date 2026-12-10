"""One request to Claude: image + prompt in, JSON answer out."""

from __future__ import annotations

import base64
import json
import time
from dataclasses import dataclass, field

import anthropic

DEFAULT_MODEL = "claude-opus-5-5"

# Prefix of every credentials error, so the caller can stop the run instead of retrying.
AUTH_ERROR = "no usable Claude API credentials (ant auth login, or set ANTHROPIC_API_KEY): "


@dataclass
class VlmResult:
    answer: dict | None          # parsed JSON answer, None on any failure
    latency_s: float
    model: str = ""
    stop_reason: str = ""
    error: str = ""
    usage: dict = field(default_factory=dict)


class Vlm:
    def __init__(self, model: str = DEFAULT_MODEL, effort: str = "low") -> None:
        # Reads ANTHROPIC_API_KEY (or an `ant auth login` profile).
        # Short timeout and one retry: a late answer is useless for driving.
        self._client = anthropic.Anthropic(timeout=30.0, max_retries=1)
        self.model = model
        self.effort = effort

    def ask(self, jpeg: bytes, prompt: str, schema: dict) -> VlmResult:
        image_b64 = base64.standard_b64encode(jpeg).decode("utf-8")
        t0 = time.monotonic()
        try:
            response = self._client.beta.messages.create(
                model=self.model,
                max_tokens=4000,
                # On a refusal, the API re-runs the request on a fallback model.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                output_config={
                    # Low effort = less thinking = faster answers.
                    "effort": self.effort,
                    "format": {"type": "json_schema", "schema": schema},
                },
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "image",
                         "source": {"type": "base64", "media_type": "image/jpeg", "data": image_b64}},
                        {"type": "text", "text": prompt},
                    ],
                }],
            )
        except anthropic.AuthenticationError:
            return VlmResult(None, time.monotonic() - t0, error=AUTH_ERROR + "the key was rejected")
        except TypeError as e:
            # The SDK raises TypeError before any request when it finds no credentials at all.
            if "authentication" not in str(e):
                raise
            return VlmResult(None, time.monotonic() - t0, error=AUTH_ERROR + "none found")
        except anthropic.RateLimitError:
            return VlmResult(None, time.monotonic() - t0, error="rate limited")
        except anthropic.APIStatusError as e:
            return VlmResult(None, time.monotonic() - t0, error=f"API error {e.status_code}: {e.message}")
        except anthropic.APIConnectionError as e:
            return VlmResult(None, time.monotonic() - t0, error=f"connection error: {e}")

        latency = time.monotonic() - t0
        usage = {"input_tokens": response.usage.input_tokens,
                 "output_tokens": response.usage.output_tokens}
        result = VlmResult(None, latency, model=response.model,
                           stop_reason=response.stop_reason or "", usage=usage)

        if response.stop_reason == "refusal":
            result.error = "model refused"
            return result
        if response.stop_reason == "max_tokens":
            result.error = "answer cut off (max_tokens)"
            return result

        texts = [b.text for b in response.content if b.type == "text"]
        if not texts:
            result.error = "no text in answer"
            return result
        try:
            result.answer = json.loads(texts[-1])
        except json.JSONDecodeError:
            result.error = f"answer is not JSON: {texts[-1][:200]!r}"
        return result
