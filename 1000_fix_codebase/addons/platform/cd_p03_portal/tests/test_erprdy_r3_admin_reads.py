# ERP readiness round-3 journeys (2 Dec 2026), D6 (P3): the administrator
# (base.group_system) got an AccessError on 96 screens (M27 contact centre,
# M33 party master, M34 CX, M32, M10 loyalty), though the read scope says an
# administrator reads every register. The registers behind those screens now
# carry a read row for base.group_system.
# ruff: noqa: F811 - the fixtures are imported so pytest registers them here.
import pytest
from odoo.addons.cd_p03_portal.tests.test_erprdy_acl_write_scope import _user, call  # noqa: F401

ADMIN_READS = (
    "fix.cc.agent.state",
    "fix.cc.callback",
    "fix.cc.qa.evaluation",
    "fix.cc.voicemail",
    "fix.conversation",
    "fix.routing.workitem",
    "fix.complaint",
    "fix.survey",
    "fix.cx.review",
    "fix.party.quality",
    "fix.party.duplicate",
    "fix.identity.document",
    "fix.processing.record",
    "fix.loyalty.card",
    "fix.loyalty.referral.code",
    "fix.ewaste.settlement",
    "fix.assistant.ask",
)


def test_the_administrator_reads_the_registers_behind_those_screens(odoo_env, call):
    admin = _user(odoo_env, "D6 admin", "base.group_system")
    env = odoo_env(user=admin.id)
    for model in ADMIN_READS:
        env[model].check_access("read")
    for model in ("fix.complaint", "fix.conversation", "fix.party.quality"):
        res = call(env, "model_records", model=model, cols=["id"])
        assert "error" not in res, (model, res)


def test_a_plain_employee_still_reads_none_of_them(odoo_env):
    from odoo.exceptions import AccessError

    plain = _user(odoo_env, "D6 plain")
    for model in ("fix.conversation", "fix.party.quality", "fix.cx.review"):
        with pytest.raises(AccessError):
            odoo_env[model].with_user(plain).check_access("read")
