"""ERP readiness round 6 (PPL4 NEW-4, P3): an ESS user could not read their
own training enrolment or certification (AccessError). An employee now reads
their OWN rows of both registers - never a colleague's - and the roles that
work them read every row as before.
"""

import itertools
from datetime import date, timedelta

import pytest
from odoo.exceptions import AccessError

_SEQ = itertools.count(1)


def _user(env, *xmlids):
    n = next(_SEQ)
    ids = [env.ref("base.group_user").id] + [env.ref(x).id for x in xmlids]
    user = (
        env["res.users"]
        .with_context(no_reset_password=True)
        .create(
            {
                "name": "R6 ESS %d" % n,
                "login": "r6.ess.%d@r6.test" % n,
                "group_ids": [(6, 0, ids)],
            }
        )
    )
    employee = env["hr.employee"].create({"name": user.name, "user_id": user.id})
    return user, employee


@pytest.fixture
def t(odoo_env):
    env = odoo_env
    x = type("T", (), {})()
    x.env = env
    x.me, x.me_emp = _user(env)
    x.colleague, x.colleague_emp = _user(env)
    x.trainer, _ = _user(env, "cd_competency.group_training")
    competency = (
        env["fix.competency"]
        .sudo()
        .create({"code": "R6C%d" % next(_SEQ), "name": "R6 Laptop Repair"})
    )
    course = (
        env["fix.training.course"]
        .sudo()
        .create({"code": "R6T%d" % next(_SEQ), "name": "R6 Laptop Course"})
    )
    Enrol = env["fix.training.enrollment"].sudo().with_context(fix_guard_open=True)
    x.my_enrol = Enrol.create({"course_id": course.id, "employee_id": x.me_emp.id})
    x.their_enrol = Enrol.create({"course_id": course.id, "employee_id": x.colleague_emp.id})
    Cert = env["fix.certification"].sudo()
    vals = {"competency_id": competency.id, "issued_on": date.today()}
    if "expires_on" in Cert._fields:
        vals["expires_on"] = date.today() + timedelta(days=365)
    x.mine = Cert.with_context(fix_guard_open=True).create(dict(vals, employee_id=x.me_emp.id))
    x.theirs = Cert.with_context(fix_guard_open=True).create(
        dict(vals, employee_id=x.colleague_emp.id)
    )
    return x


def test_an_employee_reads_their_own_certification_only(t):
    Cert = t.env["fix.certification"].with_user(t.me)
    assert Cert.search([("id", "in", (t.mine | t.theirs).ids)]) == t.mine
    assert t.mine.with_user(t.me).read(["employee_id"])
    with pytest.raises(AccessError):
        t.theirs.with_user(t.me).read(["employee_id"])
    with pytest.raises(AccessError):
        t.mine.with_user(t.me).write({"issued_on": date.today()})


def test_the_training_manager_reads_every_certification(t):
    found = (
        t.env["fix.certification"]
        .with_user(t.trainer)
        .search([("id", "in", (t.mine | t.theirs).ids)])
    )
    assert found == t.mine | t.theirs


def test_an_employee_reads_their_own_enrolments_only(t):
    Enrol = t.env["fix.training.enrollment"].with_user(t.me)
    both = (t.my_enrol | t.their_enrol).ids
    assert Enrol.search([("id", "in", both)]) == t.my_enrol
    assert t.my_enrol.with_user(t.me).read(["course_id"])
    with pytest.raises(AccessError):
        t.their_enrol.with_user(t.me).read(["course_id"])
    # the training manager reads both
    assert t.env["fix.training.enrollment"].with_user(t.trainer).search([("id", "in", both)]) == (
        t.my_enrol | t.their_enrol
    )
