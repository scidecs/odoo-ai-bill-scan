# Changelog

## 1.0.2 (24 December 2026)

- **Update to-do:** when a newer version or a critical fix is out, each administrator gets one to-do per
  version in Odoo's activity menu, with the download link and steps. It is removed after the upgrade.
  Turning off alerts in Accounting > Configuration > AI Bill Scan > Updates & Alerts stops it.
- Store page: the release notes name the current version.

## 1.0.1 (December 2026)

- Gemini: the default model is now `gemini-3.5-flash-lite`. Google no longer offers `gemini-2.5-flash` to new API keys, so scans with the old default failed with HTTP 404. Checked with a live Gemini key on Odoo 17: connection test, PDF bill, phone photo, product description and email reply.

## 1.0.0 (December 2026)

First release for Odoo 16, 17 and 18.

- Upload vendor bills and credit notes (PDF, PNG, JPG, WEBP) and create draft bills with AI.
- *Scan with AI* on an empty draft vendor bill that has the PDF attached.
- Providers: Anthropic Claude, OpenAI, Google Gemini and OpenAI-compatible servers (Ollama, LM Studio, OpenRouter ...), with the customer's own key.
- Vendor matching by GSTIN / VAT and name, optional vendor creation with state from the GSTIN.
- Purchase tax matching by rate, CGST + SGST or IGST for Indian bills, reverse-charge and cess excluded.
- Duplicate stop, total mismatch and missing-tax warnings, AI Scans register with retry.
- Write with AI: product sales descriptions and email replies.
- Updates & Alerts with optional usage reporting.
