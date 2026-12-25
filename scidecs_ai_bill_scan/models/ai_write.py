# -*- coding: utf-8 -*-
"""Write with AI: product sales descriptions and email replies, with the same AI connection."""
from odoo import fields, models
from odoo.exceptions import UserError
from odoo.tools import html2plaintext, plaintext2html

from .ai_provider import tr

WRITER = ("You write short, clear business text for a company's Odoo system. Plain text only, no "
          "markdown, no placeholders such as [Name]. Never invent prices, dates, specifications or promises "
          "that are not in the information given.")


class AiWriteWizard(models.TransientModel):
    _name = "ai.write.wizard"
    _description = "Write with AI"

    res_model = fields.Char(required=True)
    res_id = fields.Integer(required=True)
    target_field = fields.Char(required=True)
    instruction = fields.Char("Instruction", help="For example: two short sentences, highlight durability")
    result = fields.Text("Text")

    def _record(self):
        return self.env[self.res_model].browse(self.res_id).exists()

    def _prompt(self, rec):
        if self.res_model == "product.template":
            facts = ["Product: %s" % rec.display_name]
            for fname in ("default_code", "categ_id", "description_sale", "description_purchase", "description"):
                if fname in rec._fields and rec[fname]:
                    val = rec[fname]
                    val = val.display_name if hasattr(val, "display_name") and not isinstance(val, str) else val
                    facts.append("%s: %s" % (rec._fields[fname].string, html2plaintext(str(val))[:1000]))
            return ("Write a sales description for quotations and invoices (2 to 4 sentences).\n" + "\n".join(facts)
                    + ("\nInstruction: " + self.instruction if self.instruction else ""))
        return self.instruction or ""

    def action_generate(self):
        self.ensure_one()
        rec = self._record()
        if not rec:
            raise UserError(tr(self.env, "The record no longer exists."))
        self.result = self.env["ai.bill.provider"]._complete(WRITER, self._prompt(rec))
        return {"type": "ir.actions.act_window", "res_model": self._name, "res_id": self.id,
                "view_mode": "form", "target": "new", "name": tr(self.env, "Write with AI")}

    def action_apply(self):
        self.ensure_one()
        rec = self._record()
        if rec and self.result:
            field = rec._fields[self.target_field]
            rec.write({self.target_field: plaintext2html(self.result) if field.type == "html" else self.result})
        return {"type": "ir.actions.act_window_close"}


class ProductTemplate(models.Model):
    _inherit = "product.template"

    def action_ai_write_description(self):
        self.ensure_one()
        wiz = self.env["ai.write.wizard"].create({"res_model": self._name, "res_id": self.id,
                                                   "target_field": "description_sale"})
        return wiz.action_generate()


class MailComposeMessage(models.TransientModel):
    _inherit = "mail.compose.message"

    ai_instruction = fields.Char("AI instruction",
                                 help="What the reply should say, e.g. 'confirm delivery on Friday, politely decline the discount'")

    def _ai_res_id(self):
        if "res_ids" in self._fields and hasattr(self, "_evaluate_res_ids"):  # Odoo 17+
            ids = self._evaluate_res_ids() or []
            return ids[0] if ids else False
        return getattr(self, "res_id", False)

    def action_ai_draft(self):
        self.ensure_one()
        thread = []
        res_id = self._ai_res_id()
        if self.model and res_id:
            msgs = self.env["mail.message"].search([
                ("model", "=", self.model), ("res_id", "=", res_id),
                ("message_type", "in", ("email", "comment"))], order="date desc, id desc", limit=6)
            for m in reversed(msgs):
                thread.append("From %s:\n%s" % (m.author_id.display_name or m.email_from or "?",
                                                html2plaintext(m.body or "")[:2500]))
            record = self.env[self.model].browse(res_id).exists()
            about = record.display_name if record else ""
        else:
            about = ""
        prompt = ("Draft the body of an email reply in the language of the conversation. Sign off with the "
                  "sender's name: %s.\nAbout: %s\nSubject: %s\n\nConversation (oldest first):\n%s\n\nWhat to say: %s"
                  % (self.env.user.name, about, self.subject or "", "\n\n".join(thread) or "(none)",
                     self.ai_instruction or "a helpful, polite reply to the last message"))
        text = self.env["ai.bill.provider"]._complete(WRITER, prompt)
        self.body = plaintext2html(text)
        return {"type": "ir.actions.act_window", "res_model": self._name, "res_id": self.id,
                "view_mode": "form", "target": "new", "context": self.env.context,
                "name": tr(self.env, "Compose Email")}
