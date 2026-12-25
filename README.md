# AI Bill Scan for Odoo

Free Odoo app by [Scidecs](https://www.scidecs.com) that turns vendor bills (PDF or photo) into
**draft vendor bills** with the AI model you choose, with Indian **GST** handling (GSTIN, HSN,
CGST + SGST or IGST). It also adds **Write with AI** for product sales descriptions and email replies.

- Module: [`scidecs_ai_bill_scan`](scidecs_ai_bill_scan/)
- Odoo 16, 17 and 18, Community and Enterprise (Odoo.sh or on-premise; Odoo Online does not allow third-party apps)
- Branches `16.0`, `17.0`, `18.0`; `main` mirrors `17.0`
- Licence LGPL-3 · support hello@scidecs.com · WhatsApp +91 80951 95951

## How it works

1. **Accounting › Vendors › AI Bill Scan**: upload one or more PDF, PNG, JPG or WEBP files. Or open a
   draft vendor bill with the PDF attached and click **Scan with AI**.
2. The AI model reads the document and returns structured data: document type (bill / credit note),
   vendor name, GSTIN or other tax number, address, bill number, bill and due dates, currency, and
   each line with description, product code, HSN / SAC, quantity, unit price, discount, tax rate and
   the printed CGST / SGST / IGST amounts, plus subtotal, tax and total.
3. The app matches it in Odoo:

| | |
|---|---|
| Vendor | By GSTIN / VAT number, then exact name. Not found: created (with country, and the state from the GSTIN state code when the Indian localisation is installed), or left empty if *Create missing vendors* is off. |
| Taxes | Purchase taxes of the company with the same rate. Indian bills: IGST when the bill shows IGST amounts or the vendor's GSTIN state differs from the company's; otherwise the GST group (CGST + SGST). Reverse-charge and cess taxes are never picked. |
| Products | By internal reference, then exact name. Otherwise the line keeps the printed description. |
| HSN | Written on the bill line where the Indian localisation has that field (Odoo 18). |
| Currency | The bill currency when it is active in Odoo. |
| Duplicates | Same vendor and bill number already in Odoo: the scan stops as *Duplicate* (setting), with *Create Anyway*. |
| Checks | Warning in the scan and on the bill when the total on paper and Odoo's total differ by more than 1, a rate has no tax, or the vendor was created. |

4. A draft bill (or refund) is created with the document attached and a note in the chatter. Nothing is posted.

Every scan is kept under **Vendors › AI Scans** with what the AI read, the outcome and any error, with
*Try Again*.

## AI providers (bring your own key)

**Accounting › Configuration › AI Bill Scan › Settings** (administrators). Plain HTTPS with `requests`; no extra Python packages.

| Provider | Default model | Notes |
|---|---|---|
| Anthropic Claude | `claude-opus-5-5` | Messages API, PDF and image input, JSON-schema output, adaptive effort (low / medium / high). `claude-sonnet-5-5` or `claude-haiku-5-5` cost less. |
| OpenAI | `gpt-4.1-mini` | Chat Completions with PDF / image input and strict JSON schema. Optional custom base address. |
| Google Gemini | `gemini-3.5-flash-lite` | `generateContent` with inline PDF / image, JSON output. |
| Local or other | `llama3.2-vision` | Any OpenAI-compatible server (Ollama `http://localhost:11434/v1`, LM Studio, vLLM, OpenRouter). PDFs are sent as their text layer; scanned PDFs need a photo instead. |

Change the model in the settings at any time. Documents go from Odoo directly to the provider; Scidecs never receives them. AI models make mistakes: review every draft before posting.

## Write with AI

- **Product** form: *Write with AI* drafts a sales description from the product's name, reference, category and existing descriptions. Edit, then *Use This Text*.
- **Email composer** (full composer): type what the reply should say and click *Draft with AI*; the reply is drafted from the last messages of the record. You review and send.

## Usage reporting and update alerts

The app checks once a day for updates and critical fixes and shows them in
**Accounting › Configuration › AI Bill Scan › Updates & Alerts**, where you can register an optional
email and phone for critical bug alerts. From 1.0.2 each administrator also gets one to-do per new
version, removed after the upgrade. From 1.0.3, after an install or upgrade from Apps, an
administrator is asked once for an email or phone number for these alerts. *Skip* sends no contact
details; the daily report still runs unless it is turned off. The daily report contains an install ID, the Odoo address,
company names and country, Odoo and app versions, user counts, the AI provider chosen (not the key)
and the number of scans by outcome. Never bills, vendors, amounts, AI prompts or answers, or the API
key. Turn it off on the same screen.

## Development

The source is written for Odoo 17. `python scripts/set_series.py 16|17|18` switches a checkout to a
series (attrs for 16, `<list>` for 18, manifest version). Tests mock the AI services
(Claude, OpenAI and Gemini). Real calls have been made only to Gemini, on Odoo 17; Claude, OpenAI and
local models have not been tried with the real service yet:

```
odoo -d test -i scidecs_ai_bill_scan --test-enable --test-tags /scidecs_ai_bill_scan --stop-after-init
```

On Odoo 16 also install `l10n_generic_coa` (the accounting test base needs a chart of accounts).
