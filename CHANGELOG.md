# Changelog

## 1.0.5 (December 2026)

- **Security fix:** each AI provider now has its own saved key. Before, one key was shared, so after switching
  provider without clearing the key, the old provider's key was sent to the new one, including a local or
  other server.
- Your saved key stays with the provider that is selected now. Switch provider in Settings and the key field
  shows the key saved for that one, or is empty.
- If you ever switched provider without changing the key, replace that key in the account of the provider it
  came from.

## 1.0.4 (December 2026)

- **Security fix for OpenAI users:** the *Server address* saved for a local or other server was also used
  after switching to OpenAI, so the OpenAI key and the bills went to that old address. OpenAI is now always
  called at api.openai.com, and the address field only shows for *Local or other*.
- If you switched to OpenAI after using another server and did not trust that server with your key, replace
  the key in your OpenAI account.
- If you chose OpenAI on purpose with the address of a gateway or proxy, choose *Local or other* instead.

## 1.0.3 (December 2026)

- New store page that describes every feature, says which AI providers have been tried with the real
  service and lists the limits.
- Odoo 18: scans show their message history again. Before, a raw list of followers was shown instead.
- Accounting > Configuration > AI Bill Scan > Updates & Alerts now shows the installed version and the
  update notice when it opens. Both were empty before.
- Clearer AI Scans screens: *Status* and *AI provider* labels, the full status in the list, and
  thousands separators in the warning about different totals. GSTIN and currency are optional columns,
  hidden at first.
- The email window keeps its title after *Draft with AI*, and the settings say which purchase journal is
  used when none is chosen.
- After an install or upgrade from Apps, an administrator is asked once for an email or phone number
  for update alerts. *Skip* sends no contact details and the question is not asked again. The daily
  usage report is separate and can be turned off in Updates & Alerts.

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
