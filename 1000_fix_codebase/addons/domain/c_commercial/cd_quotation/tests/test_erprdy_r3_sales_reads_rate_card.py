# ERP readiness round-3 journeys (2 Dec 2026), SCM N-2 (P2, role holder).
#
# A sales user (cd_quotation.group_quotation_user) quotes from the M11 rate
# card, yet the ORM and the P03 Rate Card register refused them ("You are not
# allowed to access 'Rate Card'"). Quotation users and managers now READ the
# rate card models they quote from; changing a price stays the Pricing
# Officer's.
# ruff: noqa: F811 - the fixtures are imported so pytest registers them here.
import itertools

import pytest
from odoo.addons.cd_p03_portal.tests.test_erprdy_acl_write_scope import call  # noqa: F401
from odoo.exceptions import AccessError

_SEQ = itertools.count(1)
QUOTED_FROM = (
    "fix.rate.card",
    "fix.price.book",
    "fix.price.version",
    "fix.price.break",
    "fix.promotion",
    "fix.discount.policy",
    "fix.parts.price.scheme",
    "fix.parts.price.band",
    "fix.channel.differential",
)


def _user(env, label, *xmlids):
    n = next(_SEQ)
    groups = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R3 sales %s %d" % (label, n),
                "login": "r3.sales.%s.%d@rate.test" % (label, n),
                "group_ids": [(6, 0, groups)],
            }
        )
    )


@pytest.fixture
def card(odoo_env):
    env = odoo_env
    code = "R3-SALES-%d" % next(_SEQ)
    env["product.product"].create({"name": "Item " + code, "default_code": code})
    rec = env["fix.rate.card"].create(
        {"product_code": code, "unit_price": 2500.0, "line_type": "part"}
    )
    rec._guarded().write({"state": "released"})
    return rec


@pytest.mark.parametrize(
    "group", ["cd_quotation.group_quotation_user", "cd_quotation.group_quotation_manager"]
)
def test_sales_reads_the_rate_card_it_quotes_from(odoo_env, card, call, group):
    env = odoo_env
    seller = _user(env, "seller", group)
    for model in QUOTED_FROM:
        env[model].with_user(seller).check_access("read")
    row = card.with_user(seller).read(["unit_price", "state"])[0]
    assert (row["unit_price"], row["state"]) == (2500.0, "released")
    res = call(env(user=seller.id), "model_records", model="fix.rate.card", cols=["unit_price"])
    assert "error" not in res, res
    assert card.id in {r["id"] for r in res["rows"]}
    # reading is not pricing: the change stays the Pricing Officer's
    with pytest.raises(AccessError):
        card.with_user(seller).write({"unit_price": 1.0})


def test_a_plain_employee_still_reads_no_rate_card(odoo_env, card):
    plain = _user(odoo_env, "plain")
    with pytest.raises(AccessError):
        card.with_user(plain).read(["unit_price"])
