"""ERP readiness round 2 (1 Dec 2026), N1 - owner decision 2 on QC templates.

Every employee could rewrite a QC checklist template, its items, and the QC
gate that makes a template mandatory at Ready (base.group_user held write and
create). The templates and gates stay readable by everyone (the workshop and
the order checklist read them); the Quality Manager keeps them, and the QMS
Auditor keeps the checklists it executes. ``odoo_env`` rolls back.
"""

import itertools

import pytest
from odoo.exceptions import AccessError

_SEQ = itertools.count(1)
QM = "cd_qms_process.group_qms_quality_manager"
AUDITOR = "cd_qms_process.group_qms_auditor"


def _user(env, tag, *groups):
    n = next(_SEQ)
    ids = [env.ref("base.group_user").id] + [env.ref(g).id for g in groups]
    return (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "SVC2 QMS %s %d" % (tag, n),
                "login": "svc2.qms.%s.%d@svc2.test" % (tag, n),
                "group_ids": [(6, 0, ids)],
            }
        )
    )


@pytest.mark.parametrize("model", ["fix.qms.checklist", "fix.qms.checklist.item", "fix.qms.gate"])
def test_a_plain_employee_reads_but_cannot_change_qc_templates_or_gates(odoo_env, model):
    plain = _user(odoo_env, "plain")
    Model = odoo_env[model].with_user(plain)
    Model.check_access("read")
    for operation in ("write", "create", "unlink"):
        with pytest.raises(AccessError):
            Model.check_access(operation)
    qm = _user(odoo_env, "qm", QM)
    odoo_env[model].with_user(qm).check_access("write")
    odoo_env[model].with_user(qm).check_access("create")


def test_a_plain_employee_cannot_edit_a_template(odoo_env):
    template = odoo_env["fix.qms.checklist"].create({"name": "SVC2 QC", "checklist_type": "qc"})
    plain = _user(odoo_env, "plain")
    with pytest.raises(AccessError):
        template.with_user(plain).write({"name": "rewritten by a plain employee"})
    with pytest.raises(AccessError):
        odoo_env["fix.qms.checklist"].with_user(plain).create(
            {"name": "plain template", "checklist_type": "qc"}
        )
    template.with_user(_user(odoo_env, "qm", QM)).write({"name": "SVC2 QC (QM)"})
    assert template.name == "SVC2 QC (QM)"


def test_the_auditor_keeps_the_checklists_it_executes(odoo_env):
    auditor = _user(odoo_env, "auditor", AUDITOR)
    for model in ("fix.qms.checklist", "fix.qms.checklist.item"):
        odoo_env[model].with_user(auditor).check_access("write")
    with pytest.raises(AccessError):
        odoo_env["fix.qms.gate"].with_user(auditor).check_access("write")
