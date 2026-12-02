# ERP readiness round-3 journeys (2 Dec 2026), CX3-4 (P3).
#
# A second enrolment of the same customer in the same loyalty programme came
# back as a raw database error (UniqueViolation on
# fix_loyalty_account_partner_prog_unique). The loyalty officer now gets a
# clear refusal naming the existing account, before any SQL runs.
# ruff: noqa: F811 - the fixtures are imported so pytest registers them here.
import pytest
from odoo.addons.cd_loyalty.tests.test_a03_p2_loyalty import (  # noqa: F401
    customer,
    env,
    make_user,
    program,
)
from odoo.exceptions import UserError


def test_a_second_enrolment_is_refused_cleanly(env, make_user, program, customer):
    officer = make_user()
    Account = env["fix.loyalty.account"].with_user(officer)
    first = Account.create({"partner_id": customer.id, "program_id": program.id})
    with pytest.raises(UserError, match="already enrolled") as refused, env.cr.savepoint():
        Account.create({"partner_id": customer.id, "program_id": program.id})
    assert first.name in str(refused.value)
    # the same customer twice in one batch is refused too
    other = env["res.partner"].create({"name": "R3 loyalty twin"})
    with pytest.raises(UserError, match="already enrolled"), env.cr.savepoint():
        Account.create(
            [
                {"partner_id": other.id, "program_id": program.id},
                {"partner_id": other.id, "program_id": program.id},
            ]
        )
    assert env["fix.loyalty.account"].search_count([("partner_id", "=", customer.id)]) == 1
