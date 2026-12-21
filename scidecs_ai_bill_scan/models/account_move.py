# -*- coding: utf-8 -*-
from odoo import models
from odoo.exceptions import UserError

from .ai_provider import IMAGE_TYPES, tr


class AccountMove(models.Model):
    _inherit = "account.move"

    def action_ai_bill_scan(self):
        """Read the bill's PDF or image with AI and fill this empty draft bill."""
        self.ensure_one()
        if self.state != "draft" or self.move_type not in ("in_invoice", "in_refund"):
            raise UserError(tr(self.env, "AI Bill Scan works on draft vendor bills and refunds."))
        if self.invoice_line_ids:
            raise UserError(tr(self.env, "This bill already has lines. Remove them first, or upload the document from Vendors > AI Bill Scan."))
        att = self.message_main_attachment_id if "message_main_attachment_id" in self._fields else False
        if not att:
            att = self.env["ir.attachment"].search([
                ("res_model", "=", self._name), ("res_id", "=", self.id),
                ("mimetype", "in", ("application/pdf",) + IMAGE_TYPES + ("image/jpg",))], order="id desc", limit=1)
        if not att:
            raise UserError(tr(self.env, "Attach the bill PDF or image to this bill first (paperclip icon), then click Scan with AI."))
        scan = self.env["ai.bill.scan"].create({"attachment_id": att.id, "company_id": self.company_id.id,
                                                "name": att.name or "/", "move_id": self.id})
        scan.action_scan()
        if scan.state == "error":
            raise UserError(scan.error)
        scan._fill_move(self)
        return True
