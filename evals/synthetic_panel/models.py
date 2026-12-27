"""The three model services the panel calls, behind one small interface (HIR-1016).

Does: Claude (Anthropic SDK), Gemini (its REST API through the standard library, so no new
dependency) and OpenAI embeddings. Each records the tokens it used and the exact model id
the service answered with; `Spend` prices them and refuses a call that would pass the
run's cap. A generation setting a model refuses (temperature, top_p, two answers from one
call, a thinking level) is dropped once, recorded with the service's own words, and the
call made again without it — HIR-417 asks for that record. That includes a setting the
Anthropic client itself rejects before sending (a TypeError, HIR-1150).

Does NOT: retry an answer that came back empty (that is counted as a failure in the
report), or price a model it doesn't know.
"""

from __future__ import annotations

import base64
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

from app.reread_cost import EUR_PER_USD

CLAUDE = "claude-sonnet-5-5"
GEMINI = "gemini-4-hydrogen"
EMBED = "text-embedding-3-small"
THEMES = CLAUDE

TEMPERATURE = 0.5
TOP_P = 0.9

MTOK = 1_000_000
# Dollars per million tokens (HIR-417: Sonnet 5.5 $2.00 / $10.00, Gemini 4 Hydrogen
# $1.50 / $7.50; Claude's cache prices as in scripts/eval_cost.py; embeddings $0.02).
# Gemini's thinking tokens are billed as output.
PRICES = {
    CLAUDE: {"input": 2.00, "cache_write": 2.50, "cache_read": 0.10, "output": 10.00},
    GEMINI: {"input": 1.50, "cache_write": 1.50, "cache_read": 1.50, "output": 7.50},
    EMBED: {"input": 0.02, "cache_write": 0.02, "cache_read": 0.02, "output": 0.0},
}

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:{verb}"


class OverBudget(RuntimeError):
    pass


class Spend:
    """Running cost of the run in euros, with a hard cap checked before every call."""

    def __init__(self, cap_eur: float):
        self.cap_eur = cap_eur
        self.usage: dict[str, dict[str, int]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def price_eur(model: str, u: dict) -> float:
        p = PRICES[model]
        usd = (
            u.get("input", 0) * p["input"]
            + u.get("cache_write", 0) * p["cache_write"]
            + u.get("cache_read", 0) * p["cache_read"]
            + u.get("output", 0) * p["output"]
        ) / MTOK
        return usd * EUR_PER_USD

    def add(self, model: str, u: dict) -> None:
        with self._lock:
            t = self.usage.setdefault(
                model, {"input": 0, "cache_write": 0, "cache_read": 0, "output": 0, "calls": 0}
            )
            for k in ("input", "cache_write", "cache_read", "output"):
                t[k] += u.get(k, 0)
            t["calls"] += 1

    def eur(self) -> float:
        with self._lock:
            return sum(self.price_eur(m, u) for m, u in self.usage.items())

    def check(self) -> None:
        spent = self.eur()
        if spent >= self.cap_eur:
            raise OverBudget(f"spent €{spent:.2f}, the cap is €{self.cap_eur:.2f}")


def _refused(message: str, settings: dict) -> str | None:
    """Which of our settings an API error names, in the order we give them up."""
    m = message.lower()
    for key, words in (
        ("top_p", ("top_p", "topp", "top-p")),
        ("candidates", ("candidatecount", "candidate_count", "candidates")),
        ("thinking", ("thinking",)),
        ("temperature", ("temperature",)),
    ):
        if key in settings and any(w in m for w in words):
            return key
    return None


_UNEXPECTED = re.compile(r"unexpected keyword argument '(\w+)'")


def _client_refused(e: Exception, settings: dict) -> str | None:
    """The setting a client library rejected before sending anything (HIR-1150).

    Only a TypeError naming one of our own settings counts; any other TypeError is a bug
    and is raised as before.
    """
    if not isinstance(e, TypeError):
        return None
    m = _UNEXPECTED.search(str(e))
    return m.group(1) if m and m.group(1) in settings else None


def _png_parts(pngs: list[bytes]) -> list[str]:
    return [base64.b64encode(b).decode() for b in pngs]


class Claude:
    name = CLAUDE

    def __init__(self, spend: Spend, client=None):
        if client is None:
            import anthropic  # imported here so tests never need credentials

            client = anthropic.Anthropic(max_retries=6)
        self.client = client
        self.spend = spend
        self.settings = {"temperature": TEMPERATURE, "top_p": TOP_P}
        self.refused: dict[str, str] = {}
        self.model_ids: set[str] = set()
        self._lock = threading.Lock()

    def _messages(self, pngs, description, question):
        content = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": d}}
            for d in _png_parts(pngs)
        ]
        # The page and its description are the same for every call about this page and
        # respondent, so they end the cached prefix; the question comes after it. The second
        # sample and the direct rating then read the page from the cache.
        content.append(
            {"type": "text", "text": description, "cache_control": {"type": "ephemeral"}}
        )
        content.append({"type": "text", "text": question})
        return [{"role": "user", "content": content}]

    def _create(self, **kw):
        while True:
            with self._lock:
                params = {k: v for k, v in self.settings.items()}
            try:
                return self.client.messages.create(**kw, **params)
            except Exception as e:  # anthropic.BadRequestError; kept generic for the fakes
                status = getattr(e, "status_code", None)
                key = _refused(str(e), params) if status == 400 else _client_refused(e, params)
                if key is None:
                    raise
                with self._lock:
                    if key in self.settings:
                        self.settings.pop(key)
                        self.refused[key] = str(e)[:300]

    def generate_detailed(
        self,
        system: str,
        pngs: list[bytes],
        description: str,
        question: str,
        n: int,
        max_tokens: int,
    ) -> list[tuple[str, str | None]]:
        """n `(text, stop_reason)` pairs, one call each (Claude gives one answer per call)."""
        out: list[tuple[str, str | None]] = []
        for _ in range(n):
            self.spend.check()
            r = self._create(
                model=self.name,
                max_tokens=max_tokens,
                system=system,
                messages=self._messages(pngs, description, question),
            )
            u = r.usage
            self.spend.add(
                self.name,
                {
                    "input": u.input_tokens,
                    "cache_write": getattr(u, "cache_creation_input_tokens", 0) or 0,
                    "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0,
                    "output": u.output_tokens,
                },
            )
            self.model_ids.add(r.model)
            text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text").strip()
            out.append((text, getattr(r, "stop_reason", None)))
        return out

    def generate(
        self,
        system: str,
        pngs: list[bytes],
        description: str,
        question: str,
        n: int,
        max_tokens: int,
    ) -> list[str]:
        """n answers, one call each (Claude gives one answer per call)."""
        return [
            t for t, _ in self.generate_detailed(system, pngs, description, question, n, max_tokens)
        ]

    def count(self, system: str, pngs: list[bytes], description: str, question: str) -> int:
        r = self.client.messages.count_tokens(
            model=self.name, system=system, messages=self._messages(pngs, description, question)
        )
        return r.input_tokens

    def text(self, prompt: str, max_tokens: int) -> str:
        """One plain call with no settings (the theme reading)."""
        self.spend.check()
        r = self.client.messages.create(
            model=self.name, max_tokens=max_tokens, messages=[{"role": "user", "content": prompt}]
        )
        u = r.usage
        self.spend.add(self.name, {"input": u.input_tokens, "output": u.output_tokens})
        self.model_ids.add(r.model)
        return "".join(b.text for b in r.content if getattr(b, "type", "") == "text")


class GeminiError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(f"HTTP {status}: {message}")
        self.status_code = status


class Gemini:
    name = GEMINI

    def __init__(self, spend: Spend, key: str | None = None, post=None):
        self.key = key or os.environ.get("GEMINI_API_KEY", "")
        self.post = post or self._post
        self.spend = spend
        self.settings = {
            "temperature": TEMPERATURE,
            "top_p": TOP_P,
            "candidates": 2,
            "thinking": "low",
        }
        self.refused: dict[str, str] = {}
        self.model_ids: set[str] = set()
        self._lock = threading.Lock()

    def _post(self, verb: str, body: dict) -> dict:
        req = urllib.request.Request(
            GEMINI_URL.format(model=self.name, verb=verb),
            data=json.dumps(body).encode(),
            headers={"content-type": "application/json", "x-goog-api-key": self.key},
        )
        for attempt in range(6):
            try:
                with urllib.request.urlopen(req, timeout=180) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                text = e.read().decode(errors="replace")
                if e.code in (429, 500, 502, 503, 504) and attempt < 5:
                    time.sleep(2**attempt * 3)
                    continue
                raise GeminiError(e.code, text[:500]) from None
            except (urllib.error.URLError, TimeoutError):
                if attempt < 5:
                    time.sleep(2**attempt * 3)
                    continue
                raise
        raise AssertionError("unreachable")

    @staticmethod
    def _request(system, pngs, description, question):
        parts = [{"inlineData": {"mimeType": "image/png", "data": d}} for d in _png_parts(pngs)]
        parts += [{"text": description}, {"text": question}]
        return {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": parts}],
        }

    def _config(self, params: dict, n: int, max_tokens: int) -> dict:
        c: dict = {"maxOutputTokens": max_tokens}
        if "temperature" in params:
            c["temperature"] = params["temperature"]
        if "top_p" in params:
            c["topP"] = params["top_p"]
        if n > 1 and "candidates" in params:
            c["candidateCount"] = n
        if "thinking" in params:
            c["thinkingConfig"] = {"thinkingLevel": params["thinking"]}
        return c

    def _call(self, body: dict, n: int, max_tokens: int) -> tuple[dict, int]:
        while True:
            with self._lock:
                params = dict(self.settings)
            try:
                self.spend.check()
                r = self.post(
                    "generateContent",
                    {**body, "generationConfig": self._config(params, n, max_tokens)},
                )
                got = params.get("candidates", 1) if n > 1 else 1
                return r, min(got, n)
            except GeminiError as e:
                key = _refused(str(e), params) if e.status_code == 400 else None
                if key is None:
                    raise
                with self._lock:
                    if key in self.settings:
                        self.settings.pop(key)
                        self.refused[key] = str(e)[:300]

    def generate_detailed(
        self,
        system: str,
        pngs: list[bytes],
        description: str,
        question: str,
        n: int,
        max_tokens: int,
    ) -> list[tuple[str, str | None]]:
        """n `(text, finishReason)` pairs: one call asking for n candidates, or one call each if refused."""
        body = self._request(system, pngs, description, question)
        out: list[tuple[str, str | None]] = []
        while len(out) < n:
            r, got = self._call(body, n - len(out), max_tokens)
            m = r.get("usageMetadata", {})
            self.spend.add(
                self.name,
                {
                    "input": m.get("promptTokenCount", 0),
                    "output": m.get("candidatesTokenCount", 0) + m.get("thoughtsTokenCount", 0),
                },
            )
            if r.get("modelVersion"):
                self.model_ids.add(r["modelVersion"])
            cands = r.get("candidates") or []
            pairs: list[tuple[str, str | None]] = [
                (
                    "".join(
                        p.get("text", "")
                        for p in (c.get("content") or {}).get("parts", [])
                        if not p.get("thought")
                    ).strip(),
                    c.get("finishReason"),
                )
                for c in cands
            ]
            # a blocked or missing candidate is an empty answer
            pairs += [("", None)] * (got - len(pairs))
            out += pairs[:got]
        return out

    def generate(
        self,
        system: str,
        pngs: list[bytes],
        description: str,
        question: str,
        n: int,
        max_tokens: int,
    ) -> list[str]:
        """n answers: one call asking for n candidates, or one call each if that is refused."""
        return [
            t for t, _ in self.generate_detailed(system, pngs, description, question, n, max_tokens)
        ]

    def count(self, system: str, pngs: list[bytes], description: str, question: str) -> int:
        body = self._request(system, pngs, description, question)
        r = self.post(
            "countTokens", {"generateContentRequest": {"model": f"models/{self.name}", **body}}
        )
        return int(r.get("totalTokens", 0))


class Embedder:
    name = EMBED

    def __init__(self, spend: Spend, client=None):
        if client is None:
            import openai  # imported here so tests never need credentials

            client = openai.OpenAI(max_retries=6)
        self.client = client
        self.spend = spend

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 100):
            self.spend.check()
            chunk = texts[i : i + 100]
            r = self.client.embeddings.create(model=self.name, input=chunk)
            self.spend.add(self.name, {"input": r.usage.total_tokens})
            out += [d.embedding for d in sorted(r.data, key=lambda d: d.index)]
        return out
