# ERP readiness round-3 item 24 (owner: "try another font", 2 Dec 2026).
#
# wkhtmltopdf's old shaper applies the legacy 'beng' OpenType tables, not
# Noto Sans Bengali's 'bng2' ones: reph and ya-phala printed decomposed in
# the payslip and the M19 / M21 report PDFs (কমর্ী for কর্মী). Lohit Bengali
# (OFL, cd_payroll_bd/static/fonts) is embedded first, Noto stays the
# fallback; the workspace report PDFs draw every Bengali run in it. The
# shaping itself was checked on rendered PDFs (scratch PNG crops).
from odoo.addons.cd_p03_portal.controllers import report_pdf
from odoo.addons.cd_payroll_bd.models import fix_payroll
from odoo.tools.misc import file_open


def test_lohit_bengali_ships_with_its_licence():
    with file_open("cd_payroll_bd/static/fonts/Lohit-Bengali.ttf", "rb") as handle:
        assert len(handle.read()) == 131568
    with file_open("cd_payroll_bd/static/fonts/OFL-Lohit-Bengali.txt") as handle:
        text = handle.read()
    assert "Modular Infotech" in text and "SIL OPEN FONT LICENSE Version 1.1" in text


def test_the_payslip_embeds_lohit_first_and_keeps_noto():
    css = fix_payroll.payslip_font_css()
    assert css.count("@font-face{font-family:'FiX Lohit Bengali'") == 2  # normal, bold
    assert "font-family:'FiX Noto Sans Bengali'" in css
    stack = fix_payroll.PAYSLIP_FONT_STACK
    assert stack.startswith("'FiX Lohit Bengali'")
    assert stack.index("Lohit") < stack.index("Noto Sans Bengali")


def test_the_report_pdfs_draw_bengali_in_lohit(odoo_env):
    cell = report_pdf._esc("Name / কর্মী প্রদত্ত")
    assert cell == 'Name / <span class="fix-bn">কর্মী প্রদত্ত</span>'
    assert report_pdf._esc("<b>") == "&lt;b&gt;"
    css = report_pdf._base_css(False)
    assert "font-family:'FiX Lohit Bengali'" in css and ".fix-bn" in css
    assert report_pdf.BENGALI_STACK.startswith('"FiX Lohit Bengali"')
