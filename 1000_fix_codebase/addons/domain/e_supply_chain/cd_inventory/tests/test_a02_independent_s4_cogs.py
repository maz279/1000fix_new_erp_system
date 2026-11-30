"""A02 independent audit (30 Nov 2026), stream S4: the cost of a part on a job.

  M01-N9  the parts cost of a job sits in the JOB's branch unit (its revenue
          is booked there); the stock line keeps the store's unit. Branch
          margins took the head-office store's unit for every job.
  M01-N8  a part used on a WARRANTY job posts to the warranty-cost role once
          Finance names its account (recommended 500229 Warranty Cost
          Expense); unset, it stays on parts cost 600002.

The A06 ledger world (a private company with the D2 accounts, real-time
posting on); journal lines are compared as {(account, OU): balance}.
"""

import pytest

from .test_a06_erp_ledger import World

WARRANTY_PARAM = "cd_inventory.account_code.warranty_cogs"


@pytest.fixture
def live(odoo_env):
    w = World(odoo_env)
    w.summary = w.takeon()
    return w


def _job_on(w, branch, category="standard"):
    job = w.job()
    w.env.cr.execute(
        "UPDATE fix_service_order SET branch_id = %s, order_category = %s WHERE id = %s",
        [branch.id, category, job.id],
    )
    job.invalidate_recordset(["branch_id", "order_category"])
    return job


def test_n9_a_jobs_parts_cost_posts_to_the_jobs_branch_unit(live):
    w = live
    _job_on(w, w.branch2)  # the job is South's; the part comes from North
    issue = w.issue(qty=2.0)
    (row,) = w.rows(ref=issue.name, kind="consumption")
    lines = w.lines(row.move_id)
    print("M01-N9 issue", lines)
    assert lines == {("600002", w.ou2.code): 1000.0, ("100502", w.ou1.code): -1000.0}
    issue.action_return_part("excess_draw")
    back = w.rows(ref=issue.name, kind="return")
    lines = w.lines(back.move_id)
    print("M01-N9 return", lines)
    assert lines == {("100502", w.ou1.code): 1000.0, ("600002", w.ou2.code): -1000.0}


def test_n9_a_job_of_the_stores_own_branch_posts_as_before(live):
    w = live
    _job_on(w, w.branch1)
    issue = w.issue(qty=1.0)
    (row,) = w.rows(ref=issue.name, kind="consumption")
    assert w.lines(row.move_id) == {("600002", w.ou1.code): 500.0, ("100502", w.ou1.code): -500.0}


def test_n8_warranty_parts_post_to_the_warranty_cost_role_once_named(live):
    w = live
    warranty_store = w.env["fix.stock.location"].create(
        {
            "name": "North Warranty",
            "code": "LW-%s" % w.tag,
            "location_type": "central",
            "stock_type": "warranty",
            "operating_unit_id": w.ou1.id,
            "company_id": w.company.id,
            "branch_id": w.branch1.id,
        }
    )
    w.stock(w.part, warranty_store, 4.0, 500.0)
    _job_on(w, w.branch2, category="warranty")
    # unset: parts cost, as before (no account is guessed)
    first = w.issue(location=warranty_store, qty=1.0)
    (row,) = w.rows(ref=first.name, kind="consumption")
    assert w.lines(row.move_id) == {("600002", w.ou2.code): 500.0, ("100502", w.ou1.code): -500.0}
    expense = (
        w.env["account.account"]
        .with_company(w.company)
        .create(
            {
                "code": "500229",
                "name": "LED Warranty Cost Expense",
                "account_type": "expense",
                "company_ids": [(6, 0, w.company.ids)],
            }
        )
    )
    w.env["ir.config_parameter"].sudo().set_param(WARRANTY_PARAM, expense.code)
    second = w.issue(location=warranty_store, qty=1.0)
    (row,) = w.rows(ref=second.name, kind="consumption")
    lines = w.lines(row.move_id)
    print("M01-N8 warranty issue", lines)
    assert lines == {("500229", w.ou2.code): 500.0, ("100502", w.ou1.code): -500.0}
    assert row.counter_account_code == "500229"
