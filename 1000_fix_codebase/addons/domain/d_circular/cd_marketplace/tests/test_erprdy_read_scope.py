# ERP readiness wave (30 Nov 2026), owner decision 2: read scope is role-based.
# Every employee could read every marketplace seller (KYC), order, dispute,
# chargeback and seller sanction. They are now read by the marketplace roles
# that work them, finance for the settlement records, and sellers through
# their own record rules.
import itertools

import pytest
from odoo.exceptions import AccessError

_SEQ = itertools.count(1)
OPERATOR = "cd_marketplace.group_marketplace_operator"
COMPLIANCE = "cd_marketplace.group_marketplace_compliance"
FINANCE = "account.group_account_user"
WORKED_BY_OPERATORS = (
    "fix.marketplace.seller",
    "fix.marketplace.order",
    "fix.seller.quote",
    "fix.seller.score",
    "fix.marketplace.dispute",
    "fix.marketplace.listing",
    "fix.marketplace.chargeback",
    "fix.seller.stock",
    "fix.seller.standard",
    "fix.seller.certification",
    "fix.seller.consequence",
    "fix.marketplace.job.evidence",
    "fix.seller.review",
    "fix.trust.signal",
)
SETTLEMENT = (
    "fix.marketplace.seller",
    "fix.marketplace.order",
    "fix.seller.quote",
    "fix.marketplace.dispute",
    "fix.marketplace.chargeback",
)


def _user(env, login, groups=()):
    n = next(_SEQ)
    ids = [env.ref("base.group_user").id] + [env.ref(g).id for g in groups]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "ERPRDY MKT %s %d" % (login, n),
                "login": "erprdy.mkt.%s.%d@test.local" % (login, n),
                "group_ids": [(6, 0, ids)],
            }
        )
    )


@pytest.mark.parametrize("model", WORKED_BY_OPERATORS)
def test_a_plain_employee_reads_no_marketplace_record(odoo_env, model):
    plain = _user(odoo_env, "plain")
    with pytest.raises(AccessError):
        odoo_env[model].with_user(plain).check_access("read")
    # seller standards are maintained by the compliance reviewers (an operator
    # role implied by compliance); every other record by the operators
    role = COMPLIANCE if model == "fix.seller.standard" else OPERATOR
    odoo_env[model].with_user(_user(odoo_env, "op", [role])).check_access("read")


@pytest.mark.parametrize("model", SETTLEMENT)
def test_finance_reads_what_the_settlement_needs(odoo_env, model):
    odoo_env[model].with_user(_user(odoo_env, "fin", [FINANCE])).check_access("read")
