# -*- coding: utf-8 -*-
from odoo import api, fields, models

from .ai_provider import DEFAULT_MODELS, get_key, get_param, set_key, set_param, tr

PROVIDERS = [
    ("anthropic", "Anthropic Claude"),
    ("openai", "OpenAI"),
    ("gemini", "Google Gemini"),
    ("openai_compatible", "Local or other (OpenAI-compatible: Ollama, LM Studio, OpenRouter ...)"),
]


class AiBillSettings(models.TransientModel):
    """Settings screen. A plain wizard instead of res.config.settings, so the same view works on
    Odoo 16, 17 and 18. Values live in system parameters, readable by administrators only."""
    _name = "ai.bill.settings"
    _description = "AI Bill Scan settings"

    provider = fields.Selection(PROVIDERS, string="AI provider", required=True, default=lambda s: get_param(s.env, "provider", "anthropic"))
    api_key = fields.Char(
        "API key", default=lambda s: get_key(s.env, get_param(s.env, "provider", "anthropic")),
        help="Each provider has its own key. Switching the provider shows the key saved for that one.")
    model = fields.Char(
        "Model", default=lambda s: get_param(s.env, "model"),
        help="Leave empty for the default of the provider. Claude: claude-opus-5-5 (most accurate), "
             "claude-sonnet-5-5 or claude-haiku-5-5 (cheapest).")
    base_url = fields.Char(
        "Server address", default=lambda s: get_param(s.env, "base_url"),
        help="Only for local or other OpenAI-compatible servers, e.g. http://localhost:11434/v1 for Ollama.")
    effort = fields.Selection(
        [("low", "Low (fastest, cheapest)"), ("medium", "Medium"), ("high", "High (most careful)")],
        string="Claude effort", default=lambda s: get_param(s.env, "effort", "medium"))
    journal_id = fields.Many2one(
        "account.journal", "Purchase journal", domain=[("type", "=", "purchase")],
        default=lambda s: int(get_param(s.env, "journal_id", "0") or 0) or False)
    create_vendors = fields.Boolean(
        "Create missing vendors", default=lambda s: get_param(s.env, "create_vendors", "1") == "1",
        help="When no vendor matches the GSTIN / VAT number or name, create one from the bill.")
    block_duplicates = fields.Boolean(
        "Stop duplicate bills", default=lambda s: get_param(s.env, "block_duplicates", "1") == "1",
        help="Do not create a bill when the vendor already has one with the same bill number.")
    default_model_hint = fields.Char(compute="_compute_default_model_hint")
    test_result = fields.Char(readonly=True)

    @api.depends("provider")
    def _compute_default_model_hint(self):
        for rec in self:
            rec.default_model_hint = DEFAULT_MODELS.get(rec.provider or "", "")

    @api.onchange("provider")
    def _onchange_provider(self):
        self.api_key = get_key(self.env, self.provider) if self.provider else False

    @api.model_create_multi
    def create(self, vals_list):
        # The default key is the one of the selected provider: never pair it with another provider.
        vals_list = [
            dict(vals, api_key=get_key(self.env, vals["provider"])) if vals.get("provider") and "api_key" not in vals else vals
            for vals in vals_list]
        return super().create(vals_list)

    def _store(self):
        self.ensure_one()
        set_key(self.env, self.provider, (self.api_key or "").strip())
        for key in ("provider", "model", "base_url", "effort"):
            set_param(self.env, key, (self[key] or "").strip())
        set_param(self.env, "journal_id", str(self.journal_id.id or ""))
        set_param(self.env, "create_vendors", "1" if self.create_vendors else "0")
        set_param(self.env, "block_duplicates", "1" if self.block_duplicates else "0")

    def action_save(self):
        self._store()
        return {"type": "ir.actions.act_window_close"}

    def action_test(self):
        self._store()
        answer = self.env["ai.bill.provider"]._complete(
            "You are a connection test. Reply with the single word OK.", "Reply OK.")
        self.test_result = tr(self.env, "Connected. The model answered: %s", (answer or "")[:60])
        return {
            "type": "ir.actions.act_window", "res_model": self._name, "res_id": self.id,
            "view_mode": "form", "target": "new", "name": tr(self.env, "AI Bill Scan settings"),
        }
