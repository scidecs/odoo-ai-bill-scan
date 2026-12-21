#!/usr/bin/env python3
"""Switch the module source to one Odoo series: python scripts/set_series.py 16|17|18

The source is kept in Odoo 17 form. 16 needs attrs= instead of invisible= expressions; 16 and 17
use the classic translation function; 18 renames <tree> to <list>. Run on a clean checkout."""
import pathlib
import re
import sys

MOD = pathlib.Path(__file__).resolve().parent.parent / "scidecs_ai_bill_scan"
ATTRS_16 = {
    "state != 'draft'": "[('state', '!=', 'draft')]",
    "state != 'scanned'": "[('state', '!=', 'scanned')]",
    "state != 'duplicate'": "[('state', '!=', 'duplicate')]",
    "state != 'error'": "[('state', '!=', 'error')]",
    "not move_id and not duplicate_move_id": "[('move_id', '=', False), ('duplicate_move_id', '=', False)]",
    "not error": "[('error', '=', False)]",
    "not warnings": "[('warnings', '=', False)]",
    "not duplicate_move_id": "[('duplicate_move_id', '=', False)]",
    "not test_result": "[('test_result', '=', False)]",
    "not notice": "[('notice', '=', False)]",
    "provider == 'openai_compatible'": "[('provider', '=', 'openai_compatible')]",
    "provider != 'openai_compatible'": "[('provider', '!=', 'openai_compatible')]",
    "provider not in ('openai_compatible', 'openai')": "[('provider', 'not in', ['openai_compatible', 'openai'])]",
    "provider != 'anthropic'": "[('provider', '!=', 'anthropic')]",
    "state != 'draft' or move_type not in ('in_invoice', 'in_refund') or invoice_line_ids":
        "['|', '|', ('state', '!=', 'draft'), ('move_type', 'not in', ['in_invoice', 'in_refund']), ('invoice_line_ids', '!=', [])]",
}


def main(series):
    assert series in ("16", "17", "18"), "series must be 16, 17 or 18"
    man = MOD / "__manifest__.py"
    man.write_text(re.sub(r'"version": "\d+\.0\.', '"version": "%s.0.' % series, man.read_text()))
    for path in MOD.rglob("*.xml"):
        xml = path.read_text()
        if series == "16":
            def repl(m):
                expr = m.group(1)
                if expr in ("1", "0", "True", "False"):
                    return m.group(0)
                if expr not in ATTRS_16:
                    sys.exit("no attrs mapping for %r in %s" % (expr, path))
                return "attrs=\"{'invisible': %s}\"" % ATTRS_16[expr]
            xml = re.sub(r'(?<![-\w])invisible="([^"]+)"', repl, xml)
        if series == "18":
            xml = xml.replace("<tree", "<list").replace("</tree>", "</list>")
            xml = xml.replace('<field name="view_mode">tree,form</field>', '<field name="view_mode">list,form</field>')
        path.write_text(xml)
    if series in ("16", "17"):
        usage = MOD / "models" / "scidecs_usage.py"
        code = usage.read_text().replace("self.env._(", "_(")
        code = code.replace("from odoo import api, fields, models, release", "from odoo import _, api, fields, models, release")
        usage.write_text(code)
    print("set to Odoo", series)


if __name__ == "__main__":
    main(sys.argv[1])
