# -*- coding: utf-8 -*-
from odoo import fields, models
from odoo.exceptions import UserError

from ..models.ai_provider import tr


class AiBillUpload(models.TransientModel):
    _name = "ai.bill.upload"
    _description = "AI Bill Scan: upload bills"

    attachment_ids = fields.Many2many("ir.attachment", string="Bills (PDF or images)")
    create_bills = fields.Boolean("Create draft bills", default=True,
                                  help="Untick to only read the documents and review them under AI Scans first.")

    def action_scan(self):
        self.ensure_one()
        if not self.attachment_ids:
            raise UserError(tr(self.env, "Add at least one PDF or image."))
        Scan = self.env["ai.bill.scan"]
        scans = Scan.browse()
        for att in self.attachment_ids:
            scans |= Scan.create({"attachment_id": att.id, "name": att.name or "/", "company_id": self.env.company.id})
        scans.action_scan()
        if self.create_bills:
            scans.filtered(lambda s: s.state == "scanned").action_create_bill()
        if len(scans) == 1 and scans.move_id:
            return scans._open_result()
        action = self.env["ir.actions.act_window"]._for_xml_id("scidecs_ai_bill_scan.action_ai_bill_scan")
        action["domain"] = [("id", "in", scans.ids)]
        return action
