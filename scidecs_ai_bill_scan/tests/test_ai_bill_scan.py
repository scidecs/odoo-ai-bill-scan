# -*- coding: utf-8 -*-
import base64
import json
from unittest.mock import patch

from odoo import release
from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.tests import tagged

from odoo.addons.scidecs_ai_bill_scan.models import ai_provider
from odoo.addons.scidecs_ai_bill_scan.models.ai_provider import set_param

PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"


def bill(**kw):
    data = {
        "document_type": "invoice",
        "vendor": {"name": "Shree Ganesh Traders", "gstin": "27AAPFU0939F1ZV", "tax_id": None,
                   "address": "12 MG Road", "city": "Pune", "zip": "411001", "state": "Maharashtra",
                   "country_code": "IN", "email": None, "phone": None},
        "buyer_gstin": None, "invoice_number": "SGT/2026/118", "invoice_date": "2026-12-01",
        "due_date": "2026-12-31", "currency": None, "place_of_supply": "Maharashtra",
        "lines": [
            {"description": "Copier paper A4 75 GSM", "product_code": None, "hsn_code": "4802", "quantity": 10,
             "unit": "ream", "unit_price": 250.0, "discount_percent": None, "tax_rate_percent": 18,
             "igst_amount": None, "cgst_amount": 225.0, "sgst_amount": 225.0, "line_total": 2500.0},
            {"description": "Freight", "product_code": None, "hsn_code": "9965", "quantity": 1, "unit": None,
             "unit_price": 500.0, "discount_percent": None, "tax_rate_percent": 18, "igst_amount": None,
             "cgst_amount": 45.0, "sgst_amount": 45.0, "line_total": 500.0},
        ],
        "subtotal": 3000.0, "tax_total": 540.0, "total": 3540.0, "notes": None,
    }
    data.update(kw)
    return data


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status
        self.text = json.dumps(payload)

    def json(self):
        return self.payload


def anthropic_answer(data, stop="end_turn"):
    return FakeResponse({"stop_reason": stop, "content": [{"type": "thinking", "thinking": ""},
                                                          {"type": "text", "text": json.dumps(data)}]})


@tagged("post_install", "-at_install")
class TestAiBillScan(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        company = cls.env.company
        Tax = cls.env["account.tax"]
        cgst = Tax.create({"name": "CGST 9%", "amount": 9, "amount_type": "percent", "type_tax_use": "none", "company_id": company.id})
        sgst = Tax.create({"name": "SGST 9%", "amount": 9, "amount_type": "percent", "type_tax_use": "none", "company_id": company.id})
        cls.gst18 = Tax.create({"name": "GST 18%", "amount_type": "group", "type_tax_use": "purchase", "amount": 0,
                                "children_tax_ids": [(6, 0, [cgst.id, sgst.id])], "company_id": company.id})
        cls.igst18 = Tax.create({"name": "IGST 18%", "amount": 18, "amount_type": "percent",
                                 "type_tax_use": "purchase", "company_id": company.id})
        company.vat = "27AAACS1234A1Z1"
        set_param(cls.env, "provider", "anthropic")
        set_param(cls.env, "api_key", "test-key")
        set_param(cls.env, "model", "")

    def _att(self, name="bill.pdf", data=PDF, mimetype="application/pdf"):
        return self.env["ir.attachment"].create({"name": name, "datas": base64.b64encode(data), "mimetype": mimetype})

    def _upload(self, answer, att=None):
        wiz = self.env["ai.bill.upload"].create({"attachment_ids": [(6, 0, (att or self._att()).ids)]})
        with patch.object(ai_provider.requests, "post", return_value=answer) as post:
            wiz.action_scan()
        scan = self.env["ai.bill.scan"].search([("attachment_id", "in", wiz.attachment_ids.ids)], limit=1)
        return scan, post

    def test_01_pdf_to_draft_bill_intrastate(self):
        scan, post = self._upload(anthropic_answer(bill()))
        self.assertEqual(scan.state, "done", scan.error)
        move = scan.move_id
        self.assertEqual(move.move_type, "in_invoice")
        self.assertEqual(move.state, "draft")
        self.assertEqual(move.ref, "SGT/2026/118")
        self.assertEqual(str(move.invoice_date), "2026-12-01")
        self.assertEqual(move.partner_id.name, "Shree Ganesh Traders")
        self.assertEqual(move.partner_id.vat, "27AAPFU0939F1ZV")
        self.assertEqual(move.partner_id.country_id.code, "IN")
        self.assertEqual(move.partner_id.state_id.name, "Maharashtra")
        self.assertFalse(move.message_ids.filtered(lambda m: m.author_id == self.env.ref("base.partner_root")
                                                   and "not updated from the attachment" in (m.body or "")))
        self.assertEqual(len(move.invoice_line_ids), 2)
        self.assertEqual(move.invoice_line_ids.mapped("tax_ids"), self.gst18)
        self.assertAlmostEqual(move.amount_total, 3540.0)
        self.assertFalse(scan.warnings and "Total on the document" in scan.warnings)
        self.assertEqual(scan.attachment_id.res_model, "account.move")
        self.assertEqual(scan.attachment_id.res_id, move.id)
        # request shape: PDF document block, JSON schema output, version header, fallback for non-Haiku
        args, kwargs = post.call_args
        body = json.loads(kwargs["data"])
        self.assertEqual(args[0], ai_provider.ANTHROPIC_URL)
        self.assertEqual(body["model"], "claude-opus-5-5")
        self.assertEqual(body["messages"][0]["content"][0]["type"], "document")
        self.assertEqual(body["output_config"]["format"]["type"], "json_schema")
        self.assertNotIn("temperature", body)
        self.assertEqual(kwargs["headers"]["anthropic-version"], ai_provider.ANTHROPIC_VERSION)
        self.assertEqual(body["fallbacks"], "default")

    def test_02_interstate_uses_igst_and_existing_vendor(self):
        vendor = self.env["res.partner"].create({"name": "Other name", "vat": "29AAPFU0939F1ZV", "is_company": True})
        lines = [dict(bill()["lines"][0], cgst_amount=None, sgst_amount=None, igst_amount=450.0)]
        data = bill(lines=lines, total=2950.0, vendor=dict(bill()["vendor"], gstin="29AAPFU0939F1ZV"))
        scan, _post = self._upload(anthropic_answer(data))
        self.assertEqual(scan.move_id.partner_id, vendor)
        self.assertEqual(scan.move_id.invoice_line_ids.tax_ids, self.igst18)

    def test_03_duplicates_are_stopped(self):
        first, _p = self._upload(anthropic_answer(bill()))
        second, _p = self._upload(anthropic_answer(bill()))
        self.assertEqual(second.state, "duplicate")
        self.assertEqual(second.duplicate_move_id, first.move_id)
        second.action_create_anyway()
        self.assertEqual(second.state, "done")
        self.assertNotEqual(second.move_id, first.move_id)

    def test_04_errors_are_kept_on_the_scan(self):
        scan, _p = self._upload(FakeResponse({"error": {"message": "invalid x-api-key"}}, status=401))
        self.assertEqual(scan.state, "error")
        self.assertIn("invalid x-api-key", scan.error)
        scan2, _p = self._upload(anthropic_answer(bill(), stop="refusal"))
        self.assertEqual(scan2.state, "error")
        scan3, _p = self._upload(anthropic_answer(bill(document_type="other")))
        self.assertEqual(scan3.state, "error")
        self.assertFalse(scan3.move_id)

    def test_05_credit_note_and_total_mismatch_warning(self):
        scan, _p = self._upload(anthropic_answer(bill(document_type="credit_note", total=9999.0)))
        self.assertEqual(scan.move_id.move_type, "in_refund")
        self.assertIn("Total on the document is 9,999.00 but the bill totals 3,540.00", scan.warnings)

    def test_06_openai_and_gemini(self):
        set_param(self.env, "provider", "openai")
        answer = FakeResponse({"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(bill())}}]})
        scan, post = self._upload(answer, self._att("bill.png", b"\x89PNG fake", "image/png"))
        self.assertEqual(scan.state, "done", scan.error)
        body = json.loads(post.call_args[1]["data"])
        self.assertEqual(body["response_format"]["type"], "json_schema")
        self.assertEqual(body["messages"][1]["content"][1]["type"], "image_url")
        set_param(self.env, "provider", "gemini")
        fenced = "```json\n%s\n```" % json.dumps(bill(invoice_number="G-1"))
        answer = FakeResponse({"candidates": [{"content": {"parts": [{"text": fenced}]}}]})
        scan, post = self._upload(answer)
        self.assertEqual(scan.move_id.ref, "G-1")
        self.assertIn("inline_data", json.loads(post.call_args[1]["data"])["contents"][0]["parts"][0])
        set_param(self.env, "provider", "anthropic")

    def test_07_scan_button_on_draft_bill(self):
        move = self.env["account.move"].create({"move_type": "in_invoice"})
        att = self._att()
        att.write({"res_model": "account.move", "res_id": move.id})
        with patch.object(ai_provider.requests, "post", return_value=anthropic_answer(bill())):
            move.action_ai_bill_scan()
        self.assertEqual(move.ref, "SGT/2026/118")
        self.assertEqual(len(move.invoice_line_ids), 2)

    def test_08_write_with_ai(self):
        product = self.env["product.template"].create({"name": "Steel almirah 4 door"})
        answer = FakeResponse({"stop_reason": "end_turn", "content": [{"type": "text", "text": "Sturdy four-door steel almirah."}]})
        with patch.object(ai_provider.requests, "post", return_value=answer):
            action = product.action_ai_write_description()
        wiz = self.env["ai.write.wizard"].browse(action["res_id"])
        wiz.action_apply()
        self.assertIn("Sturdy four-door", product.description_sale)

    def test_09_settings_and_missing_key(self):
        settings = self.env["ai.bill.settings"].create({"provider": "gemini", "api_key": "k2", "model": "gemini-x"})
        settings.action_save()
        self.assertEqual(self.env["ai.bill.provider"]._config()["model"], "gemini-x")
        set_param(self.env, "api_key_gemini", "")
        scan, _p = self._upload(anthropic_answer(bill()))
        self.assertEqual(scan.state, "error")
        set_param(self.env, "provider", "anthropic")
        set_param(self.env, "api_key", "test-key")
        set_param(self.env, "model", "")

    def test_11_message_history_on_the_scan_form(self):
        arch = self.env["ai.bill.scan"].get_view(view_type="form")["arch"]
        if release.version_info[0] >= 18:
            self.assertIn("<chatter", arch)
            self.assertNotIn("oe_chatter", arch)
        else:
            self.assertIn("oe_chatter", arch)

    def test_12_saved_server_address_is_only_for_local_servers(self):
        Settings = self.env["ai.bill.settings"]
        ok = FakeResponse({"choices": [{"finish_reason": "stop", "message": {"content": "OK"}}]})
        with patch.object(ai_provider.requests, "post", return_value=ok) as post:
            Settings.create({"provider": "openai_compatible", "api_key": "", "base_url": "http://old-server:11434/v1/"}).action_test()
            self.assertEqual(post.call_args[0][0], "http://old-server:11434/v1/chat/completions")
            # The old address is still saved, but the OpenAI key must go to OpenAI only.
            Settings.create({"provider": "openai", "api_key": "sk-secret"}).action_test()
        self.assertEqual(ai_provider.get_param(self.env, "base_url"), "http://old-server:11434/v1/")
        self.assertEqual(post.call_args[0][0], "https://api.openai.com/v1/chat/completions")
        self.assertEqual(post.call_args[1]["headers"]["Authorization"], "Bearer sk-secret")

    def test_13_each_provider_keeps_its_own_key(self):
        """The key saved up to 1.0.4 stays with its provider and is never sent to another one."""
        Settings = self.env["ai.bill.settings"]
        set_param(self.env, "provider", "openai")
        set_param(self.env, "api_key", "sk-openai")
        self.assertEqual(self.env["ai.bill.provider"]._config()["api_key"], "sk-openai")
        self.assertEqual(Settings.create({}).api_key, "sk-openai")

        form = Settings.new({"provider": "openai", "api_key": "sk-openai"})
        for provider in ("openai_compatible", "anthropic", "gemini"):
            form.provider = provider
            form._onchange_provider()
            self.assertFalse(form.api_key)
        form.provider = "openai"
        form._onchange_provider()
        self.assertEqual(form.api_key, "sk-openai")

        ok = FakeResponse({"choices": [{"finish_reason": "stop", "message": {"content": "OK"}}]})
        with patch.object(ai_provider.requests, "post", return_value=ok) as post:
            Settings.create({"provider": "openai_compatible", "base_url": "http://local:11434/v1"}).action_test()
            self.assertEqual(post.call_args[0][0], "http://local:11434/v1/chat/completions")
            self.assertNotIn("sk-openai", str(post.call_args))
            Settings.create({"provider": "openai_compatible", "api_key": "local-key", "base_url": "http://local:11434/v1"}).action_test()
            self.assertEqual(post.call_args[1]["headers"]["Authorization"], "Bearer local-key")
            Settings.create({"provider": "openai"}).action_test()
            self.assertEqual(post.call_args[1]["headers"]["Authorization"], "Bearer sk-openai")
        for provider in ("anthropic", "gemini"):
            Settings.create({"provider": provider}).action_save()
            self.assertFalse(self.env["ai.bill.provider"]._config()["api_key"])
        # A key that was cleared stays cleared.
        Settings.create({"provider": "openai", "api_key": ""}).action_save()
        self.assertFalse(self.env["ai.bill.provider"]._config()["api_key"])
        self.assertFalse(ai_provider.get_param(self.env, "api_key"))

    def test_10_json_parsing(self):
        self.assertEqual(ai_provider.parse_json('Here: {"a": 1} done'), {"a": 1})
        self.assertEqual(ai_provider.parse_json('```json\n{"a": 2}\n```'), {"a": 2})
