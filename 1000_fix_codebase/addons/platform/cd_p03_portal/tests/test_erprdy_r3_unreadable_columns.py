# ERP readiness round-3 journeys (2 Dec 2026), D4 (P2).
#
# The Employee Directory and the Employee form failed as a whole for the
# non-HR roles that work A09 (branch managers, DOFA holders, the training
# officer): "You do not have enough rights to access the field version_id",
# raised by one column, job_title, which computes from the HR-only contract
# version. The unreadable column is left out (list) or empty (form); the
# rest of the screen is served.
# ruff: noqa: F811 - the fixtures are imported so pytest registers them here.
import pytest
from odoo.addons.cd_p03_portal.tests.test_erprdy_acl_write_scope import _user, call  # noqa: F401
from odoo.exceptions import AccessError


@pytest.mark.parametrize(
    "role", ["cd_entity_config.group_dofa_tier_1", "cd_front_desk.group_fd_branch_manager"]
)
def test_the_employee_screens_open_without_the_unreadable_column(odoo_env, call, role):
    env = odoo_env
    user = _user(env, "D4", role)
    employee = env["hr.employee"].create({"name": "R3 D4 employee", "user_id": user.id})
    uenv = env(user=user.id)
    with pytest.raises(AccessError):
        employee.with_user(user).read(["job_title"])
    res = call(uenv, "model_records", model="hr.employee", cols=["name", "job_title"])
    assert "error" not in res, res
    row = next(r for r in res["rows"] if r["id"] == employee.id)
    assert row["name"] == "R3 D4 employee" and "job_title" not in row
    form = call(
        uenv,
        "model_form",
        model="hr.employee",
        fields=[{"name": "name"}, {"name": "job_title"}],
        record_id=employee.id,
    )
    assert "error" not in form, form
    assert form["record"]["name"] == "R3 D4 employee" and not form["record"]["job_title"]
