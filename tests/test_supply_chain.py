"""Supply chain and change control for vigilant-engine (Bounded Autonomy Standard A1 and A10).

- The dependency scan (tools/supply-chain/scan.py, the same scanner as hall-monitor's) fails CI
  on a known vulnerability in either lockfile unless governance/vulnerability-exceptions.yaml
  accepts it, with a reason, for 90 days at most. These tests pin its rules offline; the scan
  itself runs only in .github/workflows/supply-chain.yml.
- Every workflow pins its actions to a commit, holds a read-only token and keeps no checkout
  credentials.
- .github/rulesets/main.json is the ruleset main should have (ADR 0013). Whether GitHub holds it
  is a repository setting these tests can't see. GitHub has enforced it on main since 14 December
  2026; the independent verifier checks daily that its pull request, required checks and
  deletion and force-push blocks are in force, and that the review count is the recorded 0.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
import tomllib
from datetime import date
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCAN = ROOT / "tools" / "supply-chain" / "scan.py"
WORKFLOWS = ROOT / ".github" / "workflows"
SUPPLY_CHAIN = WORKFLOWS / "supply-chain.yml"
EXCEPTIONS = ROOT / "governance" / "vulnerability-exceptions.yaml"
RULESET = ROOT / ".github" / "rulesets" / "main.json"
GITHUB_ACTIONS_APP = 15368
PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")


def _scan():
    spec = importlib.util.spec_from_file_location("supply_chain_scan", SCAN)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up here
    spec.loader.exec_module(module)
    return module


def _finding(scan, vuln="PYSEC-1", aliases=("CVE-1",), package="orjson", fix=()):
    return scan.Finding(
        project="vigilant-engine",
        package=package,
        version="1.0",
        vuln_id=vuln,
        aliases=tuple(aliases),
        fix_versions=tuple(fix),
    )


def _exception(scan, vuln="PYSEC-1", added="2026-12-14", expires="2027-01-13", package="orjson"):
    return scan.parse_exceptions(
        {
            "exceptions": [
                {
                    "id": vuln,
                    "package": package,
                    "reason": "No fixed version is released.",
                    "added": added,
                    "expires": expires,
                }
            ]
        }
    )


TODAY = date(2026, 12, 20)


def test_a_vulnerability_with_no_exception_fails():
    scan = _scan()
    failures, _ = scan.evaluate([_finding(scan)], [], TODAY)
    assert len(failures) == 1 and "PYSEC-1" in failures[0]


def test_an_exception_accepts_a_vulnerability_by_its_id_or_an_alias_for_its_package_only():
    scan = _scan()
    for vuln in ("PYSEC-1", "CVE-1"):
        assert scan.evaluate([_finding(scan)], _exception(scan, vuln=vuln), TODAY)[0] == []
    assert scan.evaluate([_finding(scan)], _exception(scan, package="other"), TODAY)[0]


def test_an_expired_exception_fails_even_while_the_vulnerability_is_unfixed():
    scan = _scan()
    failures, _ = scan.evaluate([_finding(scan)], _exception(scan, expires="2026-12-19"), TODAY)
    assert any("expired" in f for f in failures)


def test_an_exception_may_last_ninety_days_at_most_from_when_added_and_from_today():
    scan = _scan()
    with pytest.raises(ValueError, match="90 days"):
        _exception(scan, added="2026-12-14", expires="2027-03-15")
    future = _exception(scan, added="2027-12-01", expires="2028-02-28")
    assert any("90 days" in f for f in scan.evaluate([_finding(scan)], future, TODAY)[0])


def test_a_scan_that_did_not_cover_every_package_fails():
    scan = _scan()
    with pytest.raises(scan.ScanError):
        scan.read_findings("ve", {"deps": []}, expected={"x"})
    with pytest.raises(scan.ScanError):
        scan.read_findings(
            "ve",
            {"dependencies": [{"name": "x", "version": "1", "skip_reason": "?"}]},
            expected={"x"},
        )
    report = {"dependencies": [{"name": "anthropic", "version": "2", "vulns": []}]}
    with pytest.raises(scan.ScanError, match="pywin32"):
        scan.read_findings("ve", report, expected={"anthropic", "pywin32"})


def test_environment_markers_are_dropped_so_every_platform_s_packages_are_audited():
    scan = _scan()
    export = (
        "a==1 \\\n    --hash=sha256:aa\nb==2 ; sys_platform == 'win32' \\\n    --hash=sha256:bb\n"
    )
    text, names = scan.without_markers(export)
    assert ";" not in text and "b==2 \\" in text and names == {"a", "b"}


def test_the_committed_exceptions_are_well_formed():
    scan = _scan()
    assert scan.parse_exceptions(yaml.safe_load(EXCEPTIONS.read_text())) is not None


def test_the_scan_covers_both_lockfiles_on_the_product_s_python():
    scan = _scan()
    assert {p.resolve() for p in scan.PROJECTS} == {ROOT, ROOT / "tools" / "supply-chain"}
    assert all((p / "uv.lock").exists() for p in scan.PROJECTS)
    assert (ROOT / "tools" / "supply-chain" / ".python-version").read_text().strip() == "3.12"
    scanner = tomllib.loads((ROOT / "tools" / "supply-chain" / "pyproject.toml").read_text())
    assert any(s.startswith("pip-audit==") for s in scanner["project"]["dependencies"])
    product = tomllib.loads((ROOT / "pyproject.toml").read_text())
    specs = list(product["project"]["dependencies"])
    for group in product.get("dependency-groups", {}).values():
        specs += group
    assert not any(s.startswith("pip-audit") for s in specs)


def test_the_scan_audits_every_locked_package_extras_included():
    """The engine has an optional extra (bedrock: boto3, botocore and their dependencies); an
    export without --all-extras leaves them out of the scan."""
    source = SCAN.read_text()
    assert '"--all-groups"' in source and '"--all-extras"' in source


def test_pip_audit_output_is_read_into_findings():
    scan = _scan()
    report = {
        "dependencies": [
            {"name": "safe", "version": "1.0", "vulns": []},
            {
                "name": "orjson",
                "version": "3.13.0",
                "vulns": [{"id": "PYSEC-1", "aliases": ["CVE-1"], "fix_versions": []}],
            },
        ]
    }
    findings = scan.read_findings("vigilant-engine", report, expected={"safe", "orjson"})
    assert findings == [_finding(scan)._replace(version="3.13.0")]


@pytest.mark.parametrize("missing", ["id", "package", "reason", "added", "expires"])
def test_an_exception_missing_a_field_is_refused(missing):
    scan = _scan()
    entry = {
        "id": "PYSEC-1",
        "package": "orjson",
        "reason": "r",
        "added": "2026-12-14",
        "expires": "2027-01-13",
    }
    del entry[missing]
    with pytest.raises(ValueError):
        scan.parse_exceptions({"exceptions": [entry]})


def test_an_exception_nothing_matches_is_reported_for_removal_but_does_not_fail():
    scan = _scan()
    failures, warnings = scan.evaluate([], _exception(scan), TODAY)
    assert failures == [] and any("PYSEC-1" in w for w in warnings)


# --- Workflows -------------------------------------------------------------------------------


def _load(path: Path) -> dict:
    data = yaml.safe_load(path.read_text())
    data["on"] = data.pop(True, data.get("on"))
    return data


ALL_WORKFLOWS = sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")])


def test_there_are_workflows_to_check():
    assert {p.name for p in ALL_WORKFLOWS} >= {"ci.yml", "supply-chain.yml"}


@pytest.mark.parametrize("path", ALL_WORKFLOWS, ids=lambda p: p.name)
def test_every_workflow_pins_actions_holds_a_read_only_token_and_keeps_no_credentials(path):
    data = _load(path)
    assert data.get("permissions") == {"contents": "read"}
    triggers = data["on"] if isinstance(data["on"], (dict, list)) else [data["on"]]
    assert "pull_request_target" not in triggers and "workflow_run" not in triggers
    text = path.read_text()
    for job in data["jobs"].values():
        assert "permissions" not in job
        assert "uses" not in job or PINNED.match(job["uses"]), job.get("uses")
        assert isinstance(job.get("timeout-minutes"), int)
        for step in job.get("steps", []):
            assert "${{" not in step.get("run", "")
            uses = step.get("uses")
            if uses:
                assert PINNED.match(uses), uses
                line = next(line for line in text.splitlines() if uses in line)
                assert re.search(r"#\s*v\d+\.\d+\.\d+\s*$", line), line
            if uses and uses.startswith("actions/checkout@"):
                assert step.get("with", {}).get("persist-credentials") is False


def test_the_scan_runs_on_every_pull_request_on_main_and_weekly_and_publishes_the_sbom():
    data = _load(SUPPLY_CHAIN)
    assert "pull_request" in data["on"] and data["on"]["push"]["branches"] == ["main"]
    assert data["on"]["schedule"]
    job = data["jobs"]["scan"]
    assert job["name"] == "Dependency scan and SBOM"
    runs = [s.get("run", "") for s in job["steps"]]
    assert any("tools/supply-chain/scan.py" in r for r in runs)
    syncs = [r for r in runs if "uv sync" in r]
    assert syncs and all("--locked" in r and "--no-build" in r for r in syncs)
    sbom = [r for r in runs if "--format cyclonedx1.5" in r]
    assert sbom and all("--locked" in r and "--no-dev" in r and "--all-extras" in r for r in sbom)
    for r in runs:
        assert not re.search(r"\b(pip3?\s+install|uv\s+pip|uvx\b|uv\s+tool|uv\s+add)", r), r
    uploads = [s for s in job["steps"] if s.get("uses", "").startswith("actions/upload-artifact@")]
    assert uploads and uploads[0]["with"]["if-no-files-found"] == "error"
    setups = [s for s in job["steps"] if s.get("uses", "").startswith("astral-sh/setup-uv@")]
    assert all(re.fullmatch(r"\d+\.\d+\.\d+", s["with"]["version"]) for s in setups)


# --- Ruleset ---------------------------------------------------------------------------------


def _ruleset() -> dict:
    return json.loads(RULESET.read_text())


def _rules() -> dict:
    return {r["type"]: r.get("parameters", {}) for r in _ruleset()["rules"]}


def pull_request_checks(workflows: Path) -> set[str]:
    """The check name of every job that runs on every pull request. Raises AssertionError on a
    workflow shape that would make that set wrong : a matrix (GitHub then reports
    "name (value)"), a pull_request filter (types, paths, branches: the check doesn't run on
    every pull request), a job with no name, or a job-level condition."""
    names = set()
    for path in sorted([*workflows.glob("*.yml"), *workflows.glob("*.yaml")]):
        data = yaml.safe_load(path.read_text())
        triggers = data.get(True, data.get("on"))
        if isinstance(triggers, str):
            triggers = [triggers]
        if "pull_request" not in triggers:
            continue
        pr = triggers["pull_request"] if isinstance(triggers, dict) else None
        assert not pr, (
            f"{path.name}: pull_request is filtered ({pr}), so a required check may not run"
        )
        for key, job in data["jobs"].items():
            assert "name" in job, f"{path.name}: job {key} has no name"
            assert "matrix" not in job.get("strategy", {}), f"{path.name}: {key} has a matrix"
            assert "if" not in job, f"{path.name}: {key} runs only under a condition"
            names.add(job["name"])
    return names


def test_the_ruleset_covers_main_is_active_and_nobody_bypasses_it():
    ruleset = _ruleset()
    assert ruleset["target"] == "branch" and ruleset["enforcement"] == "active"
    assert ruleset["conditions"]["ref_name"]["include"] == ["~DEFAULT_BRANCH"]
    assert ruleset["bypass_actors"] == []


def test_main_can_t_be_deleted_or_force_pushed():
    assert {"deletion", "non_fast_forward"} <= set(_rules())


def test_every_change_comes_through_a_pull_request_merged_with_a_merge_commit():
    pr = _rules()["pull_request"]
    assert pr["allowed_merge_methods"] == ["merge"]
    assert pr["required_review_thread_resolution"] is True
    assert pr["dismiss_stale_reviews_on_push"] is True


def test_the_required_checks_are_ci_jobs_that_run_on_every_pull_request():
    """A required check no workflow produces would block every pull request; one left out
    would let a failing job merge."""
    checks = _rules()["required_status_checks"]
    assert checks["strict_required_status_checks_policy"] is True
    contexts = {c["context"] for c in checks["required_status_checks"]}
    assert all(c["integration_id"] == GITHUB_ACTIONS_APP for c in checks["required_status_checks"])
    assert contexts == pull_request_checks(ROOT / ".github" / "workflows")
    assert {"Lint and tests", "Dependency scan and SBOM"} <= contexts


def test_no_review_required_is_recorded_as_a_governance_exception():
    """One maintainer can't get an independent review, so the ruleset requires none (decision
    D5). That is a governance exception, not independent review: ADR 0013 says so
    exactly while it holds, and a ruleset that requires review requires code-owner review and
    approval of the last push with it ."""
    pr = _rules()["pull_request"]
    register = (ROOT / "docs" / "adr" / "0013-supply-chain-and-rulesets.md").read_text()
    excepted = "Governance exception (single maintainer)" in register
    if pr["required_approving_review_count"] == 0:
        assert excepted
        assert pr["require_code_owner_review"] is False
    else:
        assert not excepted
        assert pr["require_code_owner_review"] is True
        assert pr["require_last_push_approval"] is True


def _workflow(tmp_path: Path, name: str, body: str) -> Path:
    (tmp_path / name).write_text(body)
    return tmp_path


_JOB = "jobs:\n  checks:\n    name: Lint and tests\n    runs-on: ubuntu-latest\n"


@pytest.mark.parametrize(
    "name, body",
    [
        (
            "ci.yml",
            "on: [pull_request]\n" + _JOB + "    strategy:\n      matrix:\n        py: [a]\n",
        ),
        ("ci.yml", "on:\n  pull_request:\n    types: [labeled]\n" + _JOB),
        ("ci.yml", "on:\n  pull_request:\n    paths: [src/**]\n" + _JOB),
        ("ci.yml", "on: [pull_request]\n" + _JOB + "    if: github.actor != 'x'\n"),
        ("ci.yaml", "on: [pull_request]\njobs:\n  checks:\n    runs-on: ubuntu-latest\n"),
    ],
    ids=["matrix", "types-filter", "paths-filter", "job-condition", "unnamed-in-yaml"],
)
def test_a_workflow_shape_that_changes_the_reported_checks_is_refused(tmp_path, name, body):
    with pytest.raises(AssertionError):
        pull_request_checks(_workflow(tmp_path, name, body))


def test_the_check_set_reads_every_pull_request_job(tmp_path):
    _workflow(tmp_path, "a.yml", "on: [pull_request]\n" + _JOB)
    _workflow(
        tmp_path,
        "b.yaml",
        "on: {pull_request: null, push: {branches: [main]}}\n"
        "jobs:\n  s:\n    name: Scan\n    runs-on: x\n",
    )
    _workflow(tmp_path, "c.yml", "on: [workflow_dispatch]\njobs:\n  l:\n    name: Live\n")
    assert pull_request_checks(tmp_path) == {"Lint and tests", "Scan"}
