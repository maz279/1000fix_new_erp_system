# ERP readiness 30 Nov 2026 (registry P3): the M67 registry names a 'Project
# Record' screen (M67-record, a form) that no fragment served, so its nav link
# opened nothing. Evaluated as the browser evaluates it: node imports the real
# fragments through p03_modules_meta.js and resolves every screen the nav
# registry (contracts/nav/registry.json) names against P03_DATA_SCREENS.
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1] / "static" / "src"
REGISTRY = Path(__file__).resolve().parents[4] / "contracts" / "nav" / "registry.json"
IMPORT = re.compile(r'from\s+"(\./a\d\d/\w+)"')
PROBE = """
import * as M from './meta.mjs';
import { readFileSync } from 'node:fs';
const wanted = JSON.parse(readFileSync('./wanted.json', 'utf-8'));
const out = {};
for (const [mid, ids] of Object.entries(wanted)) {
  out[mid] = ids.map(([id, t]) => {
    const cfg = M.P03_DATA_SCREENS[id];
    return { id, t, kind: cfg ? cfg.kind : null, model: cfg ? cfg.model || null : null };
  });
}
console.log(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def screens(tmp_path_factory):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not available to evaluate the ES-module registry")
    tmp = tmp_path_factory.mktemp("p03_registry_screens")
    for area in sorted(d for d in SRC.iterdir() if re.fullmatch(r"a\d\d", d.name)):
        (tmp / area.name).mkdir()
        for js in area.glob("*.js"):
            (tmp / area.name / (js.stem + ".mjs")).write_text(
                js.read_text(encoding="utf-8"), "utf-8"
            )
    meta = (SRC / "p03_modules_meta.js").read_text(encoding="utf-8")
    (tmp / "meta.mjs").write_text(IMPORT.sub(r'from "\1.mjs"', meta), "utf-8")
    # the screens the NAV registry (the frozen contract the menus are built
    # from) names per module - what a user can click
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    wanted = {
        m["id"]: [[s["id"], s.get("t")] for g in m.get("groups", []) for s in g.get("screens", [])]
        for m in registry["modules"]
    }
    (tmp / "wanted.json").write_text(json.dumps(wanted), "utf-8")
    probe = tmp / "probe.mjs"
    probe.write_text(PROBE, "utf-8")
    out = subprocess.run(  # noqa: S603 - fixed argv: the node binary and our own probe file
        [node, str(probe)],
        capture_output=True,
        encoding="utf-8",
        check=True,
        timeout=120,
        cwd=str(tmp),
    )
    return json.loads(out.stdout)


def test_m67_project_record_opens_the_project_form(screens):
    record = next(s for s in screens["M67"] if s["id"] == "M67-record")
    assert record["kind"] == "model_form" and record["model"] == "fix.project"
    assert record["t"] == "f"  # the registry badges it as a form, and it is one


def test_every_m67_screen_in_the_registry_is_served(screens):
    assert not [s["id"] for s in screens["M67"] if not s["kind"]]
