# -*- coding: utf-8 -*-
import base64
import json
import logging
import re

from lxml import etree
from markupsafe import Markup, escape

from odoo import api, fields, models, release
from odoo.exceptions import UserError, ValidationError

from .ai_bill_settings import PROVIDERS
from .ai_provider import IMAGE_TYPES, get_param, tr

_logger = logging.getLogger(__name__)

GSTIN_RE = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][A-Z\d]Z[A-Z\d]$")
NUM = {"type": ["number", "null"]}
STR = {"type": ["string", "null"]}

BILL_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["document_type", "vendor", "buyer_gstin", "invoice_number", "invoice_date", "due_date",
                 "currency", "place_of_supply", "lines", "subtotal", "tax_total", "total", "notes"],
    "properties": {
        "document_type": {"type": "string", "enum": ["invoice", "credit_note", "other"]},
        "vendor": {
            "type": "object",
            "additionalProperties": False,
            "required": ["name", "gstin", "tax_id", "address", "city", "zip", "state", "country_code", "email", "phone"],
            "properties": {
                "name": STR, "gstin": STR, "tax_id": STR, "address": STR, "city": STR, "zip": STR,
                "state": STR, "country_code": STR, "email": STR, "phone": STR,
            },
        },
        "buyer_gstin": STR,
        "invoice_number": STR,
        "invoice_date": STR,
        "due_date": STR,
        "currency": STR,
        "place_of_supply": STR,
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["description", "product_code", "hsn_code", "quantity", "unit", "unit_price",
                             "discount_percent", "tax_rate_percent", "igst_amount", "cgst_amount", "sgst_amount",
                             "line_total"],
                "properties": {
                    "description": {"type": "string"}, "product_code": STR, "hsn_code": STR,
                    "quantity": NUM, "unit": STR, "unit_price": NUM, "discount_percent": NUM,
                    "tax_rate_percent": NUM, "igst_amount": NUM, "cgst_amount": NUM, "sgst_amount": NUM,
                    "line_total": NUM,
                },
            },
        },
        "subtotal": NUM,
        "tax_total": NUM,
        "total": NUM,
        "notes": STR,
    },
}

SYSTEM = (
    "You read supplier invoices (vendor bills) and credit notes for an accounting system. "
    "Copy values exactly as printed; never guess a value that is not on the document, use null instead."
)
PROMPT = """Extract this vendor bill.

Rules:
- vendor is the supplier who issued the document, not the buyer.
- gstin: the supplier's 15-character Indian GSTIN if printed; tax_id: any other VAT / TRN / tax number.
- Dates as YYYY-MM-DD. currency as a 3-letter ISO code (INR when amounts are in rupees).
- One entry in lines per billed item or service, in printed order. quantity and unit_price before tax;
  unit_price is the price of one unit after converting any per-100 or per-pack prices; discount_percent
  only when a discount is printed for the line.
- tax_rate_percent is the total GST / VAT rate of the line (for example 18 when CGST 9% + SGST 9%).
  Fill igst_amount, cgst_amount and sgst_amount with the printed tax amounts of the line when shown.
- line_total is the printed taxable value of the line (before tax).
- Freight, packing and other charges billed on the document are lines too. Round-off is not a line.
- subtotal is the total before tax, tax_total the total tax, total the grand total payable.
- document_type is credit_note for a credit note, other when the file is not an invoice at all."""


def _num(value, default=0.0):
    try:
        return float(value) if value not in (None, "") else default
    except (TypeError, ValueError):
        return default


class AiBillScan(models.Model):
    _name = "ai.bill.scan"
    _description = "AI Bill Scan"
    _inherit = ["mail.thread"]
    _order = "id desc"

    name = fields.Char(required=True, default="/", tracking=True)
    company_id = fields.Many2one("res.company", required=True, default=lambda s: s.env.company)
    attachment_id = fields.Many2one("ir.attachment", "Document", ondelete="set null")
    state = fields.Selection(
        [("draft", "To scan"), ("scanned", "Read"), ("done", "Bill created"),
         ("duplicate", "Duplicate"), ("error", "Failed")],
        string="Status", default="draft", required=True, tracking=True)
    move_id = fields.Many2one("account.move", "Vendor bill", ondelete="set null", tracking=True)
    duplicate_move_id = fields.Many2one("account.move", "Existing bill", ondelete="set null")
    partner_id = fields.Many2one("res.partner", "Vendor")
    vendor_name = fields.Char("Vendor name")
    vendor_gstin = fields.Char("Vendor GSTIN / VAT")
    bill_number = fields.Char("Bill number")
    bill_date = fields.Date("Bill date")
    amount_total = fields.Float("Total on bill")
    currency_code = fields.Char("Currency")
    provider = fields.Selection(PROVIDERS, string="AI provider", readonly=True)
    extracted_json = fields.Text("Data read by AI", readonly=True)
    preview_html = fields.Html("What the AI read", compute="_compute_preview_html", sanitize=True)
    warnings = fields.Text(readonly=True)
    error = fields.Text(readonly=True)

    # ------------------------------------------------------------------ display
    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        """Odoo 18 draws the message history from a <chatter/> tag; Odoo 16 and 17 use the div in the view."""
        arch, view = super()._get_view(view_id, view_type, **options)
        if view_type == "form" and release.version_info[0] >= 18:
            for node in arch.xpath("//div[@class='oe_chatter']"):
                node.getparent().replace(node, etree.Element("chatter"))
        return arch, view

    @api.depends("extracted_json")
    def _compute_preview_html(self):
        for rec in self:
            data = rec._data()
            if not data:
                rec.preview_html = False
                continue
            def fmt(value):
                return "{:,.2f}".format(value) if isinstance(value, (int, float)) else (value or "")
            rows = Markup("").join(
                Markup("<tr><td>%s</td><td>%s</td><td class='text-end'>%s</td><td class='text-end'>%s</td>"
                       "<td class='text-end'>%s</td><td class='text-end'>%s</td></tr>") % (
                    l.get("description") or "", l.get("hsn_code") or "",
                    "%g" % l["quantity"] if isinstance(l.get("quantity"), (int, float)) else "",
                    fmt(l.get("unit_price")), "%g%%" % l["tax_rate_percent"] if isinstance(l.get("tax_rate_percent"), (int, float)) else "",
                    fmt(l.get("line_total")))
                for l in data.get("lines") or [])
            rec.preview_html = Markup(
                "<table class='table table-sm'><thead><tr><th>Description</th><th>HSN / SAC</th>"
                "<th class='text-end'>Qty</th><th class='text-end'>Unit price</th><th class='text-end'>Tax</th>"
                "<th class='text-end'>Taxable value</th></tr></thead><tbody>%s</tbody></table>"
                "<p>Subtotal %s &#8226; Tax %s &#8226; <b>Total %s %s</b></p>") % (
                rows, fmt(data.get("subtotal")) or "-", fmt(data.get("tax_total")) or "-",
                data.get("currency") or "", fmt(data.get("total")) or "-")

    def _data(self):
        try:
            return json.loads(self.extracted_json or "{}")
        except ValueError:
            return {}

    # ------------------------------------------------------------------ scanning
    def _files(self):
        self.ensure_one()
        att = self.attachment_id
        if not att:
            raise UserError(tr(self.env, "Attach the bill (PDF or image) first."))
        mimetype = att.mimetype or ""
        if mimetype == "image/jpg":
            mimetype = "image/jpeg"
        if mimetype != "application/pdf" and mimetype not in IMAGE_TYPES:
            raise UserError(tr(self.env, "%s is not a PDF or image (PNG, JPG, WEBP).", att.name))
        return [(mimetype, base64.b64decode(att.sudo().datas or b""), att.name)]

    def action_scan(self):
        for rec in self:
            try:
                with self.env.cr.savepoint():
                    data = rec.env["ai.bill.provider"]._extract_json(SYSTEM, PROMPT, rec._files(), BILL_SCHEMA)
                    rec._store_data(data)
            except UserError as err:
                rec.write({"state": "error", "error": str(err.args[0] if err.args else err)})
        return True

    def _store_data(self, data):
        vendor = data.get("vendor") or {}
        self.write({
            "state": "scanned",
            "error": False,
            "provider": get_param(self.env, "provider", "anthropic"),
            "extracted_json": json.dumps(data, indent=1, ensure_ascii=False),
            "vendor_name": vendor.get("name"),
            "vendor_gstin": vendor.get("gstin") or vendor.get("tax_id"),
            "bill_number": data.get("invoice_number"),
            "bill_date": self._date(data.get("invoice_date")),
            "amount_total": _num(data.get("total")),
            "currency_code": data.get("currency"),
            "name": " ".join(filter(None, [vendor.get("name"), data.get("invoice_number")])) or self.name,
        })
        if data.get("document_type") == "other":
            self.write({"state": "error", "error": tr(self.env, "This file does not look like a bill or credit note.")})

    @staticmethod
    def _date(value):
        try:
            return fields.Date.to_date(value) if value else False
        except (ValueError, TypeError):
            return False

    # ------------------------------------------------------------------ matching
    def _find_partner(self, vendor, warnings):
        Partner = self.env["res.partner"].with_context(active_test=False)
        company_dom = ["|", ("company_id", "=", False), ("company_id", "=", self.company_id.id)]
        gstin = re.sub(r"\s", "", (vendor.get("gstin") or vendor.get("tax_id") or "")).upper()
        if gstin:
            partner = Partner.search([("vat", "=ilike", gstin)] + company_dom, limit=1)
            if partner:
                return partner.commercial_partner_id
        name = (vendor.get("name") or "").strip()
        if name:
            partner = Partner.search([("name", "=ilike", name), ("is_company", "=", True)] + company_dom, limit=1) \
                or Partner.search([("name", "=ilike", name)] + company_dom, limit=1)
            if partner:
                return partner.commercial_partner_id
        if not name or get_param(self.env, "create_vendors", "1") != "1":
            warnings.append(tr(self.env, "Vendor not found: choose it on the bill."))
            return Partner
        vals = {"name": name, "is_company": True, "street": vendor.get("address"), "city": vendor.get("city"),
                "zip": vendor.get("zip"), "email": vendor.get("email"), "phone": vendor.get("phone"),
                "supplier_rank": 1}
        code = (vendor.get("country_code") or ("IN" if GSTIN_RE.match(gstin) else "")).upper()
        country = code and self.env["res.country"].search([("code", "=", code)], limit=1)
        if country:
            vals["country_id"] = country.id
            state = self._find_state(country, gstin, vendor.get("state"))
            if state:
                vals["state_id"] = state.id
        try:
            with self.env.cr.savepoint():
                partner = Partner.create(dict(vals, vat=gstin or False))
        except (ValidationError, UserError):
            partner = Partner.create(vals)
            warnings.append(tr(self.env, "The tax number %s printed on the bill was not accepted by Odoo; check it on the vendor.", gstin))
        warnings.append(tr(self.env, "New vendor created: %s. Check its details.", name))
        return partner

    def _find_state(self, country, gstin, state_name):
        """State from the GSTIN state code (Indian localisation) or from the printed state name."""
        State = self.env["res.country.state"]
        if GSTIN_RE.match(gstin or "") and "l10n_in_tin" in State._fields:
            state = State.search([("country_id", "=", country.id), ("l10n_in_tin", "=", gstin[:2])], limit=1)
            if state:
                return state
        if state_name:
            return State.search([("country_id", "=", country.id), "|", ("name", "=ilike", state_name.strip()),
                                 ("code", "=ilike", state_name.strip())], limit=1)
        return State

    def _company_gstin(self):
        return (self.company_id.vat or "").strip().upper()

    def _interstate(self, data):
        lines = data.get("lines") or []
        if any(_num(l.get("igst_amount")) for l in lines):
            return True
        if any(_num(l.get("cgst_amount")) or _num(l.get("sgst_amount")) for l in lines):
            return False
        vendor = ((data.get("vendor") or {}).get("gstin") or "").strip().upper()
        ours = self._company_gstin()
        if GSTIN_RE.match(vendor) and GSTIN_RE.match(ours):
            return vendor[:2] != ours[:2]
        return None

    def _purchase_taxes(self):
        Tax = self.env["account.tax"]
        return Tax.search([("type_tax_use", "=", "purchase"), ("company_id", "parent_of", self.company_id.id)])

    @staticmethod
    def _rate(tax):
        if tax.amount_type == "group":
            return sum(t.amount for t in tax.children_tax_ids if t.amount_type == "percent")
        return tax.amount if tax.amount_type == "percent" else None

    def _find_taxes(self, rate, interstate, taxes):
        if rate is None or rate == "":
            return taxes.browse()
        rate = _num(rate)
        if not rate:
            zero = taxes.filtered(lambda t: t.amount_type == "percent" and not t.amount and not getattr(t, "price_include", False))
            return zero[:1]
        cands = taxes.filtered(lambda t: self._rate(t) is not None and abs(self._rate(t) - rate) < 0.01
                               and not getattr(t, "price_include", False))
        if not cands:
            return cands
        normal = cands.filtered(lambda t: not re.search(r"\bRC\b|REVERSE|RCM|CESS", (t.name or "").upper()))
        cands = normal or cands
        igst = cands.filtered(lambda t: "IGST" in (t.name or "").upper())
        local = cands - igst
        if interstate and igst:
            return igst[:1]
        if local:
            return (local.filtered(lambda t: t.amount_type == "group") or local)[:1]
        return cands[:1]

    def _find_product(self, line):
        Product = self.env["product.product"]
        company_dom = ["|", ("company_id", "=", False), ("company_id", "=", self.company_id.id)]
        code = (line.get("product_code") or "").strip()
        if code:
            product = Product.search([("default_code", "=", code)] + company_dom, limit=1)
            if product:
                return product
        name = (line.get("description") or "").strip()
        if name and len(name) < 200:
            return Product.search([("name", "=ilike", name), ("purchase_ok", "=", True)] + company_dom, limit=1)
        return Product

    # ------------------------------------------------------------------ bill values
    def _move_vals(self, move_type=None):
        """Vendor bill values from the extracted data. Returns (vals, warnings)."""
        self.ensure_one()
        data = self._data()
        warnings = []
        partner = self._find_partner(data.get("vendor") or {}, warnings)
        interstate = self._interstate(data)
        taxes = self._purchase_taxes()
        line_fields = self.env["account.move.line"]._fields
        lines = []
        for line in data.get("lines") or []:
            qty = _num(line.get("quantity"), 1.0) or 1.0
            price = line.get("unit_price")
            if price is None:
                price = _num(line.get("line_total")) / qty
            vals = {"name": line.get("description") or "/", "quantity": qty, "price_unit": _num(price),
                    "discount": _num(line.get("discount_percent"))}
            product = self._find_product(line)
            if product:
                vals["product_id"] = product.id
            tax = self._find_taxes(line.get("tax_rate_percent"), interstate, taxes)
            vals["tax_ids"] = [(6, 0, tax.ids)]
            if line.get("tax_rate_percent") and not tax:
                warnings.append(tr(self.env, "No purchase tax of %s%% found for \"%s\"; add the tax on the line.",
                                   line.get("tax_rate_percent"), vals["name"][:60]))
            if line.get("hsn_code") and "l10n_in_hsn_code" in line_fields:
                vals["l10n_in_hsn_code"] = re.sub(r"\s", "", str(line["hsn_code"]))
            lines.append((0, 0, vals))
        if not lines:
            warnings.append(tr(self.env, "No lines were read from the document; add them on the bill."))

        mtype = move_type or ("in_refund" if data.get("document_type") == "credit_note" else "in_invoice")
        vals = {"move_type": mtype, "invoice_line_ids": lines}
        if partner:
            vals["partner_id"] = partner.id
        if data.get("invoice_number"):
            vals["ref"] = data["invoice_number"]
        if self._date(data.get("invoice_date")):
            vals["invoice_date"] = self._date(data.get("invoice_date"))
        if self._date(data.get("due_date")):
            vals["invoice_date_due"] = self._date(data.get("due_date"))
        code = (data.get("currency") or "").upper()
        if code and code != self.company_id.currency_id.name:
            currency = self.env["res.currency"].search([("name", "=", code)], limit=1)
            if currency.active:
                vals["currency_id"] = currency.id
            else:
                warnings.append(tr(self.env, "Currency %s is not active in Odoo; the bill uses the company currency.", code))
        journal_id = int(get_param(self.env, "journal_id", "0") or 0)
        journal = self.env["account.journal"].browse(journal_id).exists()
        if journal and journal.company_id == self.company_id and not move_type:
            vals["journal_id"] = journal.id
        return vals, warnings

    def _duplicate(self, vals):
        if not vals.get("partner_id") or not vals.get("ref"):
            return self.env["account.move"]
        return self.env["account.move"].search([
            ("move_type", "=", vals["move_type"]), ("partner_id", "=", vals["partner_id"]),
            ("ref", "=", vals["ref"]), ("state", "!=", "cancel"), ("company_id", "=", self.company_id.id)], limit=1)

    def _check_totals(self, move, warnings):
        data = self._data()
        total = data.get("total")
        if total is None or not move.invoice_line_ids:
            return
        if abs(abs(move.amount_total) - _num(total)) > 1.0:
            warnings.append(tr(self.env, "Total on the document is %(doc)s but the bill totals %(odoo)s. Check lines and taxes.",
                               doc="{:,.2f}".format(_num(total)), odoo="{:,.2f}".format(move.amount_total)))

    def _attach_to(self, move):
        att = self.attachment_id.sudo()
        if not att:
            return
        if att.res_model != "account.move" or att.res_id != move.id:
            att.write({"res_model": "account.move", "res_id": move.id})
        if "message_main_attachment_id" in move._fields and not move.message_main_attachment_id:
            move.sudo().message_main_attachment_id = att.id

    def _post_summary(self, move, warnings):
        body = Markup("<p>%s</p>") % tr(self.env, "Filled by AI Bill Scan from %s. Review before posting.", self.attachment_id.name or "the document")
        if warnings:
            body += Markup("<ul>%s</ul>") % Markup("").join(Markup("<li>%s</li>") % escape(w) for w in warnings)
        # No attachment_ids here: the file is already linked to the bill, and posting it again makes
        # Odoo try its own import of the attachment.
        move.message_post(body=body)

    # ------------------------------------------------------------------ actions
    def action_create_bill(self):
        for rec in self.filtered(lambda r: r.state in ("scanned", "duplicate") and not r.move_id):
            vals, warnings = rec._move_vals()
            dup = rec._duplicate(vals)
            if dup and not self.env.context.get("ai_bill_force") and get_param(self.env, "block_duplicates", "1") == "1":
                rec.write({"state": "duplicate", "duplicate_move_id": dup.id,
                           "warnings": tr(self.env, "%s already has bill %s.", dup.partner_id.display_name, dup.ref)})
                continue
            move = self.env["account.move"].with_company(rec.company_id).create(vals)
            rec._check_totals(move, warnings)
            rec._attach_to(move)
            rec._post_summary(move, warnings)
            rec.write({"state": "done", "move_id": move.id, "partner_id": move.partner_id.id,
                       "warnings": "\n".join(warnings) or False})
        return self._open_result()

    def action_create_anyway(self):
        return self.with_context(ai_bill_force=True).action_create_bill()

    def action_retry(self):
        self.filtered(lambda r: r.state == "error").write({"state": "draft", "error": False})
        self.action_scan()
        return True

    def _fill_move(self, move):
        """Fill an existing empty draft bill (button on the bill)."""
        self.ensure_one()
        vals, warnings = self._move_vals(move_type=move.move_type)
        vals.pop("move_type", None)
        if move.partner_id:
            vals.pop("partner_id", None)
        move.write(vals)
        self._check_totals(move, warnings)
        self._attach_to(move)
        self._post_summary(move, warnings)
        self.write({"state": "done", "move_id": move.id, "partner_id": move.partner_id.id,
                    "warnings": "\n".join(warnings) or False})

    def _open_result(self):
        moves = self.mapped("move_id")
        if len(self) == 1 and moves:
            return {"type": "ir.actions.act_window", "res_model": "account.move", "res_id": moves.id,
                    "view_mode": "form", "views": [(False, "form")]}
        return True

    def action_open_bill(self):
        self.ensure_one()
        move = self.move_id or self.duplicate_move_id
        return {"type": "ir.actions.act_window", "res_model": "account.move", "res_id": move.id,
                "view_mode": "form", "views": [(False, "form")]}
