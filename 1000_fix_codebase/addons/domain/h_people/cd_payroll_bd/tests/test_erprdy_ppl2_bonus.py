# ruff: noqa: F811 - the shared pytest fixtures are imported by name and taken as arguments
# ERP readiness round 2 (1 Dec 2026), the festival bonus:
#
#   N2  bonus TDS 'marginal' takes the rate from the statutory pack the rate
#       slip is pinned to (it read the legacy 375,000 table whatever the pack)
#   N4  the bonus net payable is owed to each employee: one credit per bonus
#       line on the employee's partner, as the salary run posts it (it was one
#       partnerless line)
from datetime import date
from decimal import Decimal

import pytest
from odoo.addons.cd_payroll_bd.models.fix_payroll_statutory import marginal_rate
from odoo.addons.cd_payroll_bd.tests.test_a09_m56_r2 import (  # noqa: F401
    approved,
    decide,
    slip_of,
    w,
)
from odoo.addons.cd_payroll_bd.tests.test_erprdy_ppl_payroll import (
    NE,
    NS,
    _approve_pack,
    _enacted_v2,
    _lock,
)

pytestmark = [pytest.mark.financial]


def _october_on_v2(w):
    """October 2026 approved under the enacted v2 pack, with Rafiq on 48,000."""
    rafiq = w.emp("PPL2 Rafiq", 48000.0, "3131313131", "060274689", operating_unit_id=w.ou.id)
    v2 = _approve_pack(w, _enacted_v2(w))
    _lock(w, NS, NE, "Oct 2026")
    p = approved(w, "2026-10", NS, NE)
    return p, rafiq, v2


def _paid_bonus(w, bonus_date=date(2026, 11, 10)):
    run = w.as_(w.officer)["fix.payroll.bonus.run"].create(
        {"festival": "eid_ul_adha", "bonus_date": bonus_date}
    )
    run.action_compute()
    run.action_request_approval()
    decide(w, run, w.manager)
    rel = w.as_(w.releaser)["fix.payroll.bonus.run"].browse(run.id)
    rel.action_pay()
    return rel


def _payable_by_partner(run):
    lines = run.sudo().gl_move_id.line_ids.filtered(lambda ln: ln.account_id.code == "2101")
    return {ln.partner_id: ln.credit for ln in lines}


# ================================================================ N2
def test_bonus_tds_follows_the_pack_the_rate_slip_is_pinned_to(w):
    """Rafiq: 48,000 basic, no PF, no allowances. Annual employment income
    576,000; exemption min(576,000 / 3, 450,000) = 192,000; taxable 384,000.
      legacy table (375,000 threshold): 9,000 above it -> 10% on the bonus
      enacted v2   (400,000 threshold): under it       -> 0%, nothing withheld
    Nasrin: 60,000 basic -> taxable 480,000, 80,000 above v2's threshold, in
    its first (10%) band: 10% of a 60,000 bonus = 6,000."""
    p, rafiq, v2 = _october_on_v2(w)
    slip = slip_of(p, rafiq)
    assert slip.statutory_pack_id == v2
    assert slip.annual_taxable == pytest.approx(384000.0, abs=0.005)
    assert slip.tax_withheld == 0.0  # the salary TDS already follows v2
    # the defect: the legacy table the bonus read puts 384,000 in the 10% band
    assert marginal_rate(384000.0, "general") == Decimal("0.10")
    w.co.sudo().payroll_bonus_tds = "marginal"
    run = _paid_bonus(w)
    line = run.line_ids.filtered(lambda ln: ln.employee_id == rafiq)
    assert (line.amount, line.marginal_rate, line.tax_withheld, line.net_amount) == (
        48000.0,
        0.0,
        0.0,
        48000.0,
    )
    nasrin = run.line_ids.filtered(lambda ln: ln.employee_id == w.nasrin)
    assert (nasrin.amount, nasrin.marginal_rate, nasrin.tax_withheld, nasrin.net_amount) == (
        60000.0,
        10.0,
        6000.0,
        54000.0,
    )
    # N4 on the TDS path: each employee's net on their partner, TDS on 2102
    run.action_post()
    assert _payable_by_partner(run) == {
        ln.employee_id.work_contact_id: ln.net_amount for ln in run.line_ids
    }
    move = run.sudo().gl_move_id
    tds = move.line_ids.filtered(lambda ln: ln.account_id.code == "2102")
    assert (
        tds.credit
        == run.total_tax
        == 6000.0
        + sum(run.line_ids.filtered(lambda ln: ln.employee_id == w.karim).mapped("tax_withheld"))
    )
    assert sum(move.line_ids.mapped("debit")) == pytest.approx(sum(move.line_ids.mapped("credit")))


# ================================================================ N4
def test_the_bonus_net_payable_names_each_employee(w):
    """No TDS ruled (the default): Dr salary expense 90,000; Cr net payable
    30,000 on Karim's partner and 60,000 on Nasrin's."""
    run = _paid_bonus(w, bonus_date=date(2026, 3, 20))
    assert run.total_tax == 0.0
    run.action_post()
    assert _payable_by_partner(run) == {
        w.karim.work_contact_id: 30000.0,
        w.nasrin.work_contact_id: 60000.0,
    }
    move = run.sudo().gl_move_id
    expense = move.line_ids.filtered(lambda ln: ln.account_id.code == "6101")
    assert (expense.debit, expense.credit) == (90000.0, 0.0)
    assert all(
        ln.partner_id for ln in move.line_ids.filtered(lambda ln: ln.account_id.code == "2101")
    )
