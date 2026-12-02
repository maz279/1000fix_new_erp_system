# M01-N12 guard (2 Dec 2026): the 0.0.0 migration makes a standard SO sequence
# gap-free on any upgrade and keeps its next number. Found when a database built
# on the 30 Nov readiness branch (module already at 2.4.2) skipped the 2.4.2
# switch and kept a gappy reference.
import importlib.util
from pathlib import Path

import pytest

_GUARD = Path(__file__).resolve().parents[1] / "migrations" / "0.0.0" / "post-migrate.py"


def _guard():
    spec = importlib.util.spec_from_file_location("cd_service_order_n12_guard", _GUARD)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def seq(odoo_env):
    return odoo_env.ref("cd_service_order.seq_fix_service_order")


def test_the_guard_makes_a_standard_sequence_gap_free_and_keeps_its_number(odoo_env, seq):
    seq.write({"implementation": "standard", "number_next": 4711})
    assert seq.implementation == "standard"
    nxt = seq.number_next_actual
    _guard().migrate(odoo_env.cr, "19.0.2.4.2")
    seq.invalidate_recordset()
    assert seq.implementation == "no_gap"
    assert seq.number_next_actual == nxt
    # and the next order reference is that number
    assert seq.next_by_id() == "%s%s" % (seq.prefix or "", str(nxt).zfill(seq.padding))


def test_the_guard_leaves_a_gap_free_sequence_alone(odoo_env, seq):
    seq.write({"implementation": "no_gap", "number_next": 812})
    _guard().migrate(odoo_env.cr, "19.0.2.4.6")
    seq.invalidate_recordset()
    assert seq.implementation == "no_gap" and seq.number_next_actual == 812


def test_the_guard_does_nothing_on_a_fresh_install(odoo_env, seq):
    seq.write({"implementation": "standard"})
    _guard().migrate(odoo_env.cr, None)
    seq.invalidate_recordset()
    assert seq.implementation == "standard"
