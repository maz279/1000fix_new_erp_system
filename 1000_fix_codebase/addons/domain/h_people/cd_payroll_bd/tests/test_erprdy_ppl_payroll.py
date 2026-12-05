# ruff: noqa: F811 - the shared pytest fixtures are imported by name and taken as arguments
# ERP readiness wave (30 Nov 2026), stream ppl - payroll defects, each proved
# through the real methods as the role that meets it (fixture: the A09 round 2
# company `w`, its non-admin payroll officer, two Payroll Managers and a
# releaser).
#
#   D1  the in-force statutory pack drives tax, the overtime base and the
#       separation bands (its helpers had no callers)
#   D2  an approved pack with no company (the seeded enacted packs) is
#       estate-wide: approving it puts it in force
#   D4  a branch outside the employee's cost unit is refused BEFORE approval,
#       by name, and again at release - never first at GL posting
#   D5  the Bengali payslip declares and embeds a Bengali font and prints words
#       and formatted amounts
#   D9  the net payable names the employee; the settlement label prints days
#       as people write them; gratuity / leave encashment have their own roles
#   owner decision 4: payroll release, bonus and off-cycle are tiered by a
#       ruled DOFA ladder (and the readiness check says when none is ruled)
from datetime import date
from decimal import Decimal

import pytest
from odoo import Command
from odoo.addons.cd_payroll_bd.models.fix_payroll_statutory import separation_figures
from odoo.addons.cd_payroll_bd.tests.test_a09_m56_r2 import (  # noqa: F401
    FILE,
    _account,
    approved,
    calculated,
    decide,
    paid,
    routed_to,
    slip_of,
    w,
)
from odoo.exceptions import UserError

pytestmark = [pytest.mark.financial]

# October 2026: a fully past month (attendance locks only a past period)
NS, NE = date(2026, 10, 1), date(2026, 10, 31)


def _lock(w, start, end, name):
    rec = w.env["fix.attendance.lock"].create(
        {"name": name, "period_start": start, "period_end": end}
    )
    rec.action_lock()
    return rec


def _approve_pack(w, pack, requester=None, approver=None):
    """Request a pack as one Payroll Manager and decide it as the other."""
    w.as_(requester or w.manager)["fix.statutory.pack"].browse(pack.id).action_request_approval()
    pack.invalidate_recordset()
    decide(w, pack, approver or w.manager2)
    pack.invalidate_recordset()
    assert pack.state == "approved"
    return pack


def _enacted_v2(w):
    """The seeded enacted FY 2026-27 pack (company-less), given its evidence
    file so it can be routed (a sourced pack carries its gazette)."""
    v2 = w.env.ref("cd_payroll_bd.statutory_pack_fy2026_27_enacted")
    assert not v2.company_id and v2.state == "draft"
    w.as_(w.manager)["fix.statutory.pack"].browse(v2.id).write(
        {"source_file": FILE, "source_filename": "pwc-bd-2026.pdf"}
    )
    return v2


def _nov(w):
    _lock(w, NS, NE, "Oct 2026")
    return calculated(w, "2026-10", NS, NE)


# ================================================================ D1 + D2: tax by the pack
def test_the_approved_enacted_pack_is_in_force_and_drives_the_slip_tax(w):
    """Nasrin earns 60,000 basic, no PF, no allowances. Annual employment
    income 720,000; Para 27 exemption min(720,000 / 3, 450,000) = 240,000;
    taxable 480,000.
      v1 (as coded):   threshold 375,000 -> 105,000 @ 10% = 10,500 -> 875.00 / month
      v2 (enacted):    threshold 400,000 ->  80,000 @ 10% =  8,000 -> 666.67 / month
    Karim earns 30,000: taxable 240,000, under both thresholds -> 0."""
    baseline = w.env.ref("cd_payroll_bd.statutory_pack_fa2026_baseline")
    v2 = _enacted_v2(w)
    # before the approval the baseline is in force (round 7: the Finance Act
    # 2026 baseline, no longer the as-coded v1)
    assert w.env["fix.statutory.pack"]._pack_for(w.co, NS) == baseline
    _approve_pack(w, v2)
    # D2: approving the company-less pack puts it in force for this company
    assert w.env["fix.statutory.pack"]._pack_for(w.co, NS) == v2
    p = _nov(w)
    nasrin, karim = slip_of(p, w.nasrin), slip_of(p, w.karim)
    assert nasrin.statutory_pack_id == v2 and karim.statutory_pack_id == v2
    # D1: the slip withholds by the pack's enacted table, not the code constant
    assert nasrin.tax_withheld == pytest.approx(666.67, abs=0.005)
    assert karim.tax_withheld == 0.0
    assert nasrin.net == pytest.approx(60000.0 - 666.67, abs=0.005)


def test_a_company_pack_wins_over_an_estate_pack_of_the_same_date(w):
    v2 = _approve_pack(w, _enacted_v2(w))
    own = w.as_(w.manager)["fix.statutory.pack"].create(
        {
            "effective_from": v2.effective_from,
            "ot_divisor_hours": 208.0,
            "exemption_ceiling": 450000.0,
            "tax_table_rule": "engine_fy2026_27",
        }
    )
    assert own.company_id == w.co
    _approve_pack(w, own)
    assert w.env["fix.statutory.pack"]._pack_for(w.co, NS) == own
    # and its table (the legacy one here) is what the slip withholds by
    p = _nov(w)
    assert slip_of(p, w.nasrin).tax_withheld == pytest.approx(875.0, abs=0.005)


def test_the_pack_s_overtime_base_is_the_slip_s_overtime_base(w):
    """A pack that rules the base as basic + house rent pays overtime on both
    (the engine's default base is basic + dearness + ad hoc)."""
    rahim = w.emp("ERP Rahim", 20000.0, "5151515151", "060274689", operating_unit_id=w.ou.id)
    rahim.sudo().overtime_eligible = True
    contract = w.env["fix.employment.contract"].search([("employee_id", "=", rahim.id)])
    contract.sudo().write({"house_rent": 10400.0})
    pack = w.as_(w.manager)["fix.statutory.pack"].create(
        {
            "effective_from": NS,
            "ot_divisor_hours": 208.0,
            "exemption_ceiling": 450000.0,
            "ot_base_components": ["basic", "house_rent"],
        }
    )
    _approve_pack(w, pack)
    p = _nov(w)
    slip = slip_of(p, rahim)
    assert slip.statutory_pack_id == pack
    slip.sudo()._guarded().write({"ot_hours": 10.0})
    # (20,000 + 10,400) / 208 x 2 x 10 = 2,923.08
    assert slip.overtime == pytest.approx(2923.08, abs=0.005)


def test_the_pack_s_gratuity_bands_drive_the_separation(w):
    """Karim joined 2020-01-01: 6 completed years and 10 months at 31 Oct 2026
    - 7 years under BLA 2006 s.2(10). A pack whose policy cliff is 7 years
    no longer takes the gratuity away (round 7, SETUP-2: the statute is the
    floor); a richer policy (60 days a year) is paid."""
    p = _nov(w)
    slip = slip_of(p, w.karim)
    before = slip.sudo().action_compute_separation(separation_date=NE)
    assert before["gratuity"] == 7 * 30000.0  # 30 days x 7 years at basic / 30
    pack = w.as_(w.manager)["fix.statutory.pack"].create(
        {
            "effective_from": NS,
            "ot_divisor_hours": 208.0,
            "exemption_ceiling": 450000.0,
            "gratuity_bands": {"min_years": 7, "days_upto_12": 30, "days_above_12": 45},
            "resignation_bands": [[0, 7], [5, 15], [10, 30]],
        }
    )
    _approve_pack(w, pack)
    after = slip.sudo().action_compute_separation(separation_date=NE)
    assert after["gratuity"] == 7 * 30000.0  # the statutory floor stands
    # a richer policy pays more: 6 completed years x 60 days
    rich = w.as_(w.manager)["fix.statutory.pack"].create(
        {
            "effective_from": date(2026, 10, 15),
            "ot_divisor_hours": 208.0,
            "exemption_ceiling": 450000.0,
            "gratuity_bands": {"min_years": 5, "days_upto_12": 60, "days_above_12": 60},
            "resignation_bands": [[0, 7], [5, 15], [10, 30]],
        }
    )
    _approve_pack(w, rich)
    assert slip.sudo().action_compute_separation(separation_date=NE)["gratuity"] == 12 * 30000.0
    # and the settlement lines read the same bands
    _years, lines = separation_figures(
        30000.0,
        date(2020, 1, 1),
        NE,
        "retirement",
        pack_bands=rich._engine_separation_kwargs(),
    )
    assert [a for key, _l, a in lines if key == "gratuity"] == [Decimal("360000.00")]


# ================================================================ D4 branch / unit
def _branch(w, ou, code):
    entity = w.env["fix.entity"].search([("company_id", "=", w.co.id)], limit=1) or w.env[
        "fix.entity"
    ].create({"code": "ERPE%d" % w.co.id, "legal_name": "ERP Entity", "company_id": w.co.id})
    return w.env["fix.branch"].create(
        {
            "name": "ERP %s" % code,
            "code": "%s%d" % (code, w.co.id),
            "entity_id": entity.id,
            "operating_unit_id": ou.id,
        }
    )


def test_a_branch_outside_the_cost_unit_is_refused_before_approval_by_name(w):
    wrong = _branch(w, w.ou, "ERPB1")  # a Dhaka branch
    w.nasrin.sudo().branch_id = wrong.id  # Nasrin sits in the Chattogram unit
    p = calculated(w)
    issues = p._payroll_prevalidation_issues()
    hit = [i for i in issues if "branch outside their cost operating unit" in i]
    assert hit and "R2 Nasrin" in hit[0] and "R2 Karim" not in hit[0]
    with pytest.raises(UserError, match="R2 Nasrin \\(branch ERP ERPB1"), w.env.cr.savepoint():
        p.action_request_approval()


def test_a_run_that_could_not_post_is_never_released(w):
    p = approved(w)
    # a database row the approval did not see (played by the superuser): the
    # release re-validates and refuses, before any bank file exists
    slip_of(p, w.nasrin).sudo()._guarded().write({"cost_branch_id": _branch(w, w.ou, "ERPB2").id})
    with pytest.raises(UserError, match="branch outside their cost operating unit"):
        w.as_(w.releaser)["fix.payroll.period"].browse(p.id).action_pay()
    p.invalidate_recordset()
    assert p.state == "approved" and not p.beftn_batch_id


# ================================================================ D9 posting detail
def test_the_net_salary_payable_names_each_employee(w):
    p = paid(w)
    w.as_(w.manager2)["fix.payroll.period"].browse(p.id).action_post()
    p.invalidate_recordset()
    payable = p.gl_move_id.line_ids.filtered(lambda line: line.account_id.code == "2101")
    by_partner = {line.partner_id: line.credit for line in payable}
    assert by_partner == {
        w.karim.work_contact_id: slip_of(p, w.karim).net,
        w.nasrin.work_contact_id: slip_of(p, w.nasrin).net,
    }


def test_the_settlement_leave_line_prints_whole_days():
    _years, lines = separation_figures(
        30000.0, date(2020, 1, 1), date(2026, 11, 30), "retirement", unused_leave_days=40
    )
    label = {k: lbl for k, lbl, _a in lines}["leave_encashment"]
    assert "40 day(s)" in label and "E+" not in label


def test_a_settlement_debits_gratuity_and_encashment_to_their_own_roles(w):
    co = w.co.sudo()
    co.write(
        {
            "payroll_gratuity_settlement_account_id": _account(
                w.env, co, "2201", "Gratuity Provision", "liability_non_current"
            ).id,
            "payroll_leave_encashment_account_id": _account(
                w.env, co, "6105", "Leave Encashment", "expense"
            ).id,
        }
    )
    oc = (
        w.env["fix.payroll.offcycle"]
        .sudo()
        .create(
            {
                "employee_id": w.karim.id,
                "company_id": co.id,
                "payment_type": "settlement",
                "amount": 190000.0,
                "payment_date": date(2026, 11, 30),
            }
        )
    )
    exit_rec = (
        w.env["fix.hr.exit"]
        .sudo()
        .create(
            {
                "employee_id": w.karim.id,
                "company_id": co.id,
                "exit_type": "resignation",
                "last_working_day": date(2026, 11, 30),
            }
        )
    )
    oc._guarded().write({"exit_id": exit_rec.id})
    keyed = [
        ("gratuity", "Gratuity", 180000.0),
        ("leave_encashment", "Unused earned leave, 10 day(s)", 10000.0),
    ]
    Exit = type(w.env["fix.hr.exit"])
    from unittest import mock

    with mock.patch.object(
        Exit, "_fix_settlement_breakdown", lambda self: {"keyed": keyed, "net": 190000.0}
    ):
        rows = oc._debit_rows("Final settlement")
    assert {(f, a) for f, _l, _n, a in rows} == {
        ("payroll_gratuity_settlement_account_id", 180000.0),
        ("payroll_leave_encashment_account_id", 10000.0),
    }
    # and the readiness check names the roles while finance has not chosen them
    co.write(
        {
            "payroll_gratuity_settlement_account_id": False,
            "payroll_leave_encashment_account_id": False,
        }
    )
    p = calculated(w)
    accounts = " ".join(p._payroll_readiness()["accounts"])
    assert "Gratuity Paid at Separation" in accounts and "Leave Encashment" in accounts


# ================================================================ D5 Bengali payslip
def test_the_bengali_payslip_embeds_a_bengali_font_and_prints_words_and_amounts(w):
    p = paid(w)
    slip = slip_of(p, w.nasrin)
    slip.sudo().write({"taxpayer_category": "female_senior"})
    html = (
        w.env["ir.actions.report"]
        .sudo()
        ._render_qweb_html("cd_payroll_bd.action_report_payslip_bn", slip.ids)[0]
        .decode()
    )
    assert "@font-face" in html and "font/ttf;base64," in html
    assert "Noto Sans Bengali" in html and "SolaimanLipi" in html and "Kalpurush" in html
    # the category in words, never the raw key; the total deductions formatted
    assert "female_senior" not in html
    assert "নারী / ৬৫ বছরোর্ধ্ব প্রবীণ / Female / Senior 65+" in html
    total = (slip.pf_employee or 0.0) + (slip.tax_withheld or 0.0)
    assert f"৳ {total:,.2f}" in html


# ================================================================ owner decision 4: tiers
def test_payroll_release_is_tiered_once_a_ladder_is_ruled(w):
    ladder_ok = w.env["fix.dofa.ladder"]._fields  # the ladder model is installed
    assert ladder_ok
    p = calculated(w)
    # no ladder ruled: the readiness check says so, the role approver decides
    warn = " ".join(p._payroll_readiness()["warnings"])
    assert "No DOFA ladder is in force for the payroll release" in warn
    assert p._approval_tier() is False
    # a ladder for the payroll period can now be ruled (it reads the ladder)
    ladder = (
        w.env["fix.dofa.ladder"]
        .sudo()
        .create(
            {
                "name": "ERP payroll release ladder (test bands)",
                "target_model": "fix.payroll.period",
                "basis": "ruling",
                "company_id": w.co.id,
                "threshold_ids": [
                    Command.create({"upper_bound": 10.0, "tier": "tier_0"}),
                    Command.create({"upper_bound": 1e12, "tier": "tier_4"}),
                ],
            }
        )
    )
    ladder.action_put_in_force(reference="TEST-RULING-2026-11")
    p.invalidate_recordset()
    assert p._approval_tier() == "tier_4"
    assert Decimal(str(p.net_total)) > 10
