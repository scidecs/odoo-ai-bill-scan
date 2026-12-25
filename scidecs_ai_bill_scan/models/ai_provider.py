# -*- coding: utf-8 -*-
"""Calls to the AI model the customer chose: Anthropic Claude, OpenAI, Google Gemini or any
OpenAI-compatible server (Ollama, LM Studio, vLLM, Groq, OpenRouter ...).

Plain HTTPS with ``requests`` (shipped with Odoo), so the app needs no extra Python packages.
The customer's own API key is used; nothing goes through Scidecs.
"""
import base64
import json
import logging
import re

import requests

from odoo import _, api, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

P = "scidecs_ai_bill_scan."
TIMEOUT = 180
MAX_FILE_BYTES = 20 * 1024 * 1024

ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2026-10-21"
# Server-side fallback after a safety refusal; Claude Haiku has none.
ANTHROPIC_FALLBACK_BETA = "server-side-fallback-2026-07-01"
OPENAI_URL = "https://api.openai.com/v1"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent"

DEFAULT_MODELS = {
    "anthropic": "claude-opus-5-5",
    "openai": "gpt-4.1-mini",
    "gemini": "gemini-3.5-flash-lite",
    "openai_compatible": "llama3.2-vision",
}
IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp", "image/gif")


def tr(env, source, *args, **kwargs):
    """Translate on every series: ``env._`` exists from Odoo 18, ``_`` before it."""
    f = getattr(env, "_", None)
    if callable(f):
        return f(source, *args, **kwargs)
    return _(source, *args, **kwargs)


def get_param(env, key, default=""):
    icp = env["ir.config_parameter"].sudo()
    if hasattr(icp, "get_str"):  # Odoo 20
        return icp.get_str(P + key) or default
    return icp.get_param(P + key, default) or default


def set_param(env, key, value):
    icp = env["ir.config_parameter"].sudo()
    if hasattr(icp, "set_str"):
        icp.set_str(P + key, value or "")
    else:
        icp.set_param(P + key, value or "")


def get_key(env, provider):
    """The key saved for this provider. Up to 1.0.4 there was one key for all of them: it belongs to the
    provider that is still selected, and no other provider may get it."""
    key = get_param(env, "api_key_" + provider)
    if not key and provider == get_param(env, "provider", "anthropic"):
        key = get_param(env, "api_key")
    return key


def set_key(env, provider, key):
    """Save the key of one provider. Call it before the selected provider is changed."""
    old = get_param(env, "api_key")
    if old:
        owner = get_param(env, "provider", "anthropic")
        if not get_param(env, "api_key_" + owner):
            set_param(env, "api_key_" + owner, old)
        set_param(env, "api_key", "")
    set_param(env, "api_key_" + provider, key)


def parse_json(text):
    """JSON object from a model answer, also when it is wrapped in ``` fences or prose."""
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start:end + 1])
        raise


class AiBillProvider(models.AbstractModel):
    _name = "ai.bill.provider"
    _description = "AI Bill Scan: AI model connection"

    # ------------------------------------------------------------------ config
    @api.model
    def _config(self):
        provider = get_param(self.env, "provider", "anthropic")
        return {
            "provider": provider,
            "api_key": get_key(self.env, provider),
            "model": get_param(self.env, "model") or DEFAULT_MODELS.get(provider, ""),
            # Only for local or other servers. An address left over from one must never receive the key
            # or the bills meant for OpenAI.
            "base_url": (get_param(self.env, "base_url") or "").rstrip("/") if provider == "openai_compatible" else "",
            "effort": get_param(self.env, "effort", "medium"),
        }

    # ------------------------------------------------------------------ public
    @api.model
    def _extract_json(self, system, prompt, files, schema):
        """Send the documents and the prompt; return the parsed JSON object."""
        cfg = self._config()
        self._check(cfg)
        for mimetype, data, _name in files:
            if len(data) > MAX_FILE_BYTES:
                raise UserError(tr(self.env, "The file is larger than 20 MB. Split it or scan a smaller copy."))
        text = getattr(self, "_call_" + cfg["provider"])(cfg, system, prompt, files, schema)
        try:
            return parse_json(text)
        except ValueError:
            _logger.info("AI Bill Scan: answer was not JSON: %s", (text or "")[:500])
            raise UserError(tr(self.env, "The AI model did not return readable data. Try again or choose a stronger model."))

    @api.model
    def _complete(self, system, prompt):
        """Plain text answer (Write with AI)."""
        cfg = self._config()
        self._check(cfg)
        return (getattr(self, "_call_" + cfg["provider"])(cfg, system, prompt, [], None) or "").strip()

    # ------------------------------------------------------------------ helpers
    def _check(self, cfg):
        if cfg["provider"] not in DEFAULT_MODELS:
            raise UserError(tr(self.env, "Choose an AI provider in Accounting > Configuration > AI Bill Scan > Settings."))
        if cfg["provider"] != "openai_compatible" and not cfg["api_key"]:
            raise UserError(tr(self.env, "Enter your AI API key in Accounting > Configuration > AI Bill Scan > Settings."))
        if cfg["provider"] == "openai_compatible" and not cfg["base_url"]:
            raise UserError(tr(self.env, "Enter the server address (for example http://localhost:11434/v1) in AI Bill Scan settings."))

    def _post(self, url, headers, body):
        headers = dict(headers, **{"content-type": "application/json"})
        try:
            resp = requests.post(url, headers=headers, data=json.dumps(body), timeout=TIMEOUT)
        except requests.RequestException as err:
            raise UserError(tr(self.env, "Could not reach the AI service: %s", err))
        if resp.status_code >= 400:
            detail = resp.text[:400]
            try:
                err = resp.json().get("error")
                detail = (err.get("message") if isinstance(err, dict) else err) or detail
            except ValueError:
                pass
            raise UserError(tr(self.env, "The AI service refused the request (HTTP %s): %s", resp.status_code, detail))
        try:
            return resp.json()
        except ValueError:
            raise UserError(tr(self.env, "The AI service sent an unreadable answer."))

    @staticmethod
    def _b64(data):
        return base64.b64encode(data).decode()

    def _pdf_text(self, data):
        """Text layer of a PDF, for models that cannot read PDF files."""
        try:
            from odoo.tools.pdf import PdfFileReader
            import io
            reader = PdfFileReader(io.BytesIO(data), strict=False)
            pages = getattr(reader, "pages", None) or [reader.getPage(i) for i in range(reader.getNumPages())]
            out = []
            for page in pages:
                fn = getattr(page, "extract_text", None) or getattr(page, "extractText")
                out.append(fn() or "")
            return "\n".join(out).strip()
        except Exception as err:  # noqa: BLE001 - any PDF library error means "no text"
            _logger.info("AI Bill Scan: PDF text extraction failed: %s", err)
            return ""

    # ------------------------------------------------------------------ Anthropic
    def _call_anthropic(self, cfg, system, prompt, files, schema):
        content = []
        for mimetype, data, _name in files:
            src = {"type": "base64", "media_type": mimetype, "data": self._b64(data)}
            content.append({"type": "document" if mimetype == "application/pdf" else "image", "source": src})
        content.append({"type": "text", "text": prompt})
        model = cfg["model"]
        body = {
            "model": model,
            "max_tokens": 16000,
            "system": system,
            "messages": [{"role": "user", "content": content}],
            "output_config": {"effort": cfg["effort"] or "medium"},
        }
        if schema:
            body["output_config"]["format"] = {"type": "json_schema", "schema": schema}
        headers = {"x-api-key": cfg["api_key"], "anthropic-version": ANTHROPIC_VERSION}
        if "haiku" not in model:
            headers["anthropic-beta"] = ANTHROPIC_FALLBACK_BETA
            body["fallbacks"] = "default"
        data = self._post(ANTHROPIC_URL, headers, body)
        stop = data.get("stop_reason")
        if stop == "refusal":
            raise UserError(tr(self.env, "The AI model declined to read this document."))
        if stop == "max_tokens":
            raise UserError(tr(self.env, "The document is too long for one scan. Split it into smaller files."))
        return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")

    # ------------------------------------------------------------------ OpenAI and compatible servers
    def _openai_messages(self, cfg, system, prompt, files, pdf_as_file):
        parts = [{"type": "text", "text": prompt}]
        for mimetype, data, name in files:
            if mimetype == "application/pdf":
                if pdf_as_file:
                    parts.append({"type": "file", "file": {
                        "filename": name or "bill.pdf",
                        "file_data": "data:application/pdf;base64," + self._b64(data)}})
                else:
                    text = self._pdf_text(data)
                    if not text:
                        raise UserError(tr(self.env, "This PDF has no text layer and your local model cannot read PDF files. Upload a photo (PNG or JPG) of the bill instead."))
                    parts.append({"type": "text", "text": "Bill text:\n" + text[:60000]})
            else:
                parts.append({"type": "image_url", "image_url": {"url": "data:%s;base64,%s" % (mimetype, self._b64(data))}})
        return [{"role": "system", "content": system}, {"role": "user", "content": parts}]

    def _call_openai(self, cfg, system, prompt, files, schema):
        body = {"model": cfg["model"], "messages": self._openai_messages(cfg, system, prompt, files, True)}
        if schema:
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "vendor_bill", "strict": True, "schema": schema}}
        data = self._post(OPENAI_URL + "/chat/completions", {"Authorization": "Bearer " + cfg["api_key"]}, body)
        return self._openai_text(data)

    def _call_openai_compatible(self, cfg, system, prompt, files, schema):
        if schema:
            prompt += "\n\nAnswer with one JSON object that follows this JSON schema:\n" + json.dumps(schema)
        body = {"model": cfg["model"], "messages": self._openai_messages(cfg, system, prompt, files, False)}
        if schema:
            body["response_format"] = {"type": "json_object"}
        headers = {"Authorization": "Bearer " + cfg["api_key"]} if cfg["api_key"] else {}
        return self._openai_text(self._post(cfg["base_url"] + "/chat/completions", headers, body))

    def _openai_text(self, data):
        try:
            choice = data["choices"][0]
        except (KeyError, IndexError, TypeError):
            raise UserError(tr(self.env, "The AI service sent an empty answer."))
        msg = choice.get("message") or {}
        if msg.get("refusal"):
            raise UserError(tr(self.env, "The AI model declined to read this document."))
        if choice.get("finish_reason") == "length":
            raise UserError(tr(self.env, "The document is too long for one scan. Split it into smaller files."))
        return msg.get("content") or ""

    # ------------------------------------------------------------------ Gemini
    def _call_gemini(self, cfg, system, prompt, files, schema):
        parts = [{"inline_data": {"mime_type": m, "data": self._b64(d)}} for m, d, _n in files]
        if schema:
            prompt += "\n\nAnswer with one JSON object that follows this JSON schema:\n" + json.dumps(schema)
        parts.append({"text": prompt})
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": parts}],
        }
        if schema:
            body["generationConfig"] = {"responseMimeType": "application/json"}
        data = self._post(GEMINI_URL % cfg["model"], {"x-goog-api-key": cfg["api_key"]}, body)
        cands = data.get("candidates") or []
        if not cands:
            raise UserError(tr(self.env, "The AI model declined to read this document."))
        return "".join(p.get("text", "") for p in (cands[0].get("content") or {}).get("parts", []))
