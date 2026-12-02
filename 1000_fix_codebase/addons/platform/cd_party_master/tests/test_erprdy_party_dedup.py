# ERP readiness wave (30 Nov 2026), stream cx: D1 (duplicate check at party
# creation, FR-CPM-026 / BRU-CPM-03), D6 (Bangladesh phone on the party) and
# D10 (a data steward's dedup sweep). Run as a Contact-creating clerk and a
# data steward, never as the superuser. Rolled back per test.
import pytest
from odoo.exceptions import UserError, ValidationError

STEWARD = "cd_party_master.group_party_data_steward"


@pytest.fixture
def make_user(odoo_env):
    def _make(login, *groups):
        xmlids = ("base.group_user", "base.group_partner_manager", *groups)
        return (
            odoo_env["res.users"]
            .with_context(no_reset_password=True)
            .create(
                {
                    "name": "ERPRDY cx %s" % login,
                    "login": "erprdy-cx-%s" % login,
                    "email": "%s@erprdy-cx.invalid" % login,
                    "group_ids": [(6, 0, [odoo_env.ref(x).id for x in xmlids])],
                }
            )
        )

    return _make


@pytest.fixture
def clerk(make_user):
    # int5 E (personal fields by role): the party desk keeps a party's phone
    return make_user("clerk", "cd_rbac_ext.group_ws_party_master")


@pytest.fixture
def steward(make_user):
    return make_user("steward", STEWARD)


# --- D6 -------------------------------------------------------------------------
@pytest.mark.parametrize("bad", ["12345", "01211000001", "abc-not-a-phone", "0171100000123"])
def test_d6_a_party_phone_that_is_not_a_bd_mobile_is_refused(odoo_env, clerk, bad):
    with pytest.raises(ValidationError, match="not a Bangladesh"):
        odoo_env["res.partner"].with_user(clerk).create({"name": "D6 Bad %s" % bad, "phone": bad})


@pytest.mark.parametrize(
    "typed", ["+8801719000123", "8801719000123", "01719000123", "+880 1719-000123"]
)
def test_d6_bd_mobile_forms_are_stored_normalised(odoo_env, clerk, typed):
    party = odoo_env["res.partner"].with_user(clerk).create({"name": "D6 Ok", "phone": typed})
    assert party.phone == "01719000123"
    party.with_user(clerk).write({"phone": "+8801719000124"})
    assert party.phone == "01719000124"
    with pytest.raises(ValidationError):
        party.with_user(clerk).write({"phone": "999"})


def test_d6_an_organisation_may_hold_a_fixed_line_an_individual_may_not(odoo_env, clerk):
    Partner = odoo_env["res.partner"].with_user(clerk)
    org = Partner.create({"name": "D6 Org Ltd", "is_company": True, "phone": "+880 2 9876543"})
    assert org.phone == "029876543"
    with pytest.raises(ValidationError, match="mobile"):
        Partner.create({"name": "D6 Person", "phone": "029876543"})


def test_d6_a_full_form_save_repeating_a_legacy_phone_is_not_refused(odoo_env, clerk):
    legacy = odoo_env["res.partner"].create({"name": "D6 Legacy", "phone": "12345"})  # migrated
    legacy.with_user(clerk).write({"phone": "12345", "comment": "edited"})
    assert legacy.phone == "12345"


# --- D1 -------------------------------------------------------------------------
def test_d1_exact_duplicate_is_refused_with_the_candidates(odoo_env, clerk):
    first = (
        odoo_env["res.partner"]
        .with_user(clerk)
        .create({"name": "D1 Rahim Uddin", "phone": "01711000771"})
    )
    with pytest.raises(UserError, match="already exists") as err:
        odoo_env["res.partner"].with_user(clerk).create(
            {"name": "D1 Rahim Uddin", "phone": "01711000771"}
        )
    assert "id %s" % first.id in str(err.value)


def test_d1_plus880_and_reordered_name_is_still_caught(odoo_env, clerk):
    odoo_env["res.partner"].with_user(clerk).create(
        {"name": "D1 Karim Ahmed", "phone": "01711000772"}
    )
    with pytest.raises(UserError, match="already exists"):
        odoo_env["res.partner"].with_user(clerk).create(
            {"name": "Ahmed Karim D1", "phone": "+8801711000772"}
        )
    # a migrated party stored in the +880 form is matched too
    odoo_env["res.partner"].create({"name": "D1 Legacy", "phone": "+880 1711-000773"})
    with pytest.raises(UserError, match="D1 Legacy"):
        odoo_env["res.partner"].with_user(clerk).create(
            {"name": "D1 Someone", "phone": "01711000773"}
        )


def test_d1_changing_a_phone_to_another_partys_number_is_refused(odoo_env, clerk):
    Partner = odoo_env["res.partner"].with_user(clerk)
    Partner.create({"name": "D1 Owner", "phone": "01711000774"})
    other = Partner.create({"name": "D1 Other", "phone": "01711000775"})
    with pytest.raises(UserError, match="already exists"):
        other.write({"phone": "01711000774"})


def test_d1_override_needs_a_steward_and_a_reason_and_queues_the_pair(odoo_env, clerk, steward):
    first = (
        odoo_env["res.partner"].with_user(clerk).create({"name": "D1 Twin", "phone": "01711000776"})
    )
    vals = {"name": "D1 Twin", "phone": "01711000776", "dedup_override_reason": "twin brother"}
    with pytest.raises(UserError, match="data steward"):
        odoo_env["res.partner"].with_user(clerk).create(dict(vals))
    second = odoo_env["res.partner"].with_user(steward).create(dict(vals))
    assert second.dedup_override_by_id == steward
    pair = odoo_env["fix.party.duplicate"].search(
        [("party_a", "in", [first.id, second.id]), ("party_b", "in", [first.id, second.id])]
    )
    assert pair and pair.state == "new"


def test_d1_a_contact_person_may_share_the_company_number(odoo_env, clerk):
    Partner = odoo_env["res.partner"].with_user(clerk)
    company = Partner.create({"name": "D1 Co Ltd", "is_company": True, "phone": "01711000777"})
    contact = Partner.create(
        {"name": "D1 Co Contact", "parent_id": company.id, "phone": "01711000777"}
    )
    assert contact.commercial_partner_id == company


# --- D10 + D1 batch normalisation -------------------------------------------------
def test_d10_steward_sweep_runs_and_flags_the_plus880_copy(odoo_env, steward):
    a = odoo_env["res.partner"].create({"name": "D10 Same", "phone": "01711000778"})
    b = odoo_env["res.partner"].create({"name": "D10 Same Copy", "phone": "+8801711000778"})
    rule = odoo_env.ref("cd_party_master.dedup_rule_phone_exact")
    job = (
        odoo_env["fix.dedup.job"]
        .with_user(steward)
        .create({"name": "D10 sweep", "rule_ids": [(6, 0, rule.ids)]})
    )
    job.with_user(steward).action_run()
    assert job.state == "done", job.error_text
    pair = odoo_env["fix.party.duplicate"].search(
        [("party_a", "in", [a.id, b.id]), ("party_b", "in", [a.id, b.id])]
    )
    assert pair
