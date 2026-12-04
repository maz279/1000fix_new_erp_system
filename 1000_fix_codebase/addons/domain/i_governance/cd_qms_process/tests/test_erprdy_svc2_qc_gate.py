"""ERP readiness round 2 (1 Dec 2026), N1 - owner decision 2 on QC gates.

Every employee could rewrite the QC gate that makes a checklist template
mandatory at Ready (which template, whether it blocks): base.group_user held
write and create on fix.qms.gate. The gate stays readable by everyone (the
workshop bench and the order's Ready gate read it); the Quality Manager keeps
it, as it already alone retires one.

QC checklist TEMPLATES keep their M23 workflow (FR-QMS-011/016, BRU-QMS-03):
staff draft them, the Quality Manager publishes and versions, and a published
version is frozen - so they are not narrowed here. ``odoo_env`` rolls back.
"""

import itertools

import pytest
from odoo.exceptions import AccessError, UserError

_SEQ = itertools.count(1)
QM = "cd_qms_process.group_qms_quality_manager"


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


def _gate(env):
    template = env["fix.qms.checklist"].create({"name": "SVC2 QC", "checklist_type": "qc"})
    return env["fix.qms.gate"].create(
        {
            "name": "SVC2 gate",
            "code": "SVC2-QG-%d" % next(_SEQ),
            "checkpoint": "qc_pass",
            "mandatory_checklist_id": template.id,
            "blocking": True,
            "state": "active",
        }
    )


def test_a_plain_employee_neither_reads_nor_changes_a_qc_gate(odoo_env):
    """ERP readiness round 5 (owner decision 2): the gate register is the
    Quality Manager's; the workshop bench and the order's Ready gate read it
    as a system step (fix.service.order._m23_release_gates), so a plain
    employee no longer reads it at all."""
    gate = _gate(odoo_env)
    plain = _user(odoo_env, "plain")
    with pytest.raises(AccessError):
        gate.with_user(plain).read(["blocking", "mandatory_checklist_id"])
    with pytest.raises(AccessError):
        gate.with_user(plain).write({"blocking": False})
    with pytest.raises(AccessError):
        gate.with_user(plain).write({"mandatory_checklist_id": False})
    with pytest.raises(AccessError):
        odoo_env["fix.qms.gate"].with_user(plain).create(
            {"name": "plain gate", "code": "SVC2-PLAIN", "checkpoint": "qc_pass"}
        )
    with pytest.raises((AccessError, UserError)):
        gate.with_user(plain).action_retire()
    gate.invalidate_recordset()
    assert gate.blocking and gate.mandatory_checklist_id and gate.state == "active"


def test_the_quality_manager_keeps_the_gate(odoo_env):
    gate = _gate(odoo_env)
    qm = _user(odoo_env, "qm", QM)
    gate.with_user(qm).write({"blocking": False})
    assert not gate.blocking
    odoo_env["fix.qms.gate"].with_user(qm).check_access("create")
