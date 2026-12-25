# -*- coding: utf-8 -*-
{
    "name": "AI Bill Scan",
    "summary": "Free AI vendor bill scanning for Odoo Community and Enterprise: a PDF or photo becomes a "
               "draft bill with vendor, GSTIN, HSN, quantities, prices and GST taxes. Bring your own "
               "Claude, OpenAI, Gemini or local (Ollama) model.",
    "description": """
Upload vendor bills (PDF, PNG, JPG, WEBP) or run the AI on a draft bill's attachment. The model
reads the document; the app finds the vendor by GSTIN / VAT number or name, the purchase taxes by
rate (CGST + SGST or IGST for Indian bills), the products by internal reference or exact name, warns about
duplicates and totals that do not match, and creates a draft vendor bill or credit note with the
original attached. Nothing is posted automatically.
""",
    "version": "16.0.1.0.5",
    "category": "Accounting/Accounting",
    "author": "Scidecs",
    "maintainer": "Scidecs",
    "website": "https://www.scidecs.com/contact?source=odoo-store-ai-bill-scan",
    "license": "LGPL-3",
    "depends": ["account", "mail", "product"],
    "data": [
        "security/ai_bill_scan_security.xml",
        "security/ir.model.access.csv",
        "views/ai_bill_scan_views.xml",
        "wizard/ai_bill_upload_views.xml",
        "views/ai_bill_settings_views.xml",
        "views/account_move_views.xml",
        "views/ai_write_views.xml",
        "views/menus.xml",
        "data/scidecs_usage_data.xml",
    ],
    "images": ["static/description/cover.png"],
    "application": True,
    "installable": True,
}
