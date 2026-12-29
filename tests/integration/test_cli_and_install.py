"""Subprocess CLI integration tests for `python -m tco` and Skill installer."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tco.core.constants import (
    EXPECTED_CRITICAL_RUB_COUNT,
    EXPECTED_SM_DIMENSION_COUNT,
    EXPECTED_STANDARD_RUB_COUNT,
    REQUIRED_SKILL_INTERNAL_FILES,
    SKILL_REL_DIR,
    AuditVerdict,
    ExitCode,
    OverallVerdict,
)
from tco.services.installer import SkillInstallerService

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SRC_DIR = _REPO_ROOT / "src"
_SKILL_DIR = _REPO_ROOT / SKILL_REL_DIR


def _run_tco(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(_SRC_DIR)
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-m", "tco", *args],
        cwd=str(cwd or _REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


class CliAndInstallIntegrationTests(unittest.TestCase):
    """End-to-end subprocess checks covering meta commands, lifecycle, and install."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="tco-cli-int-")
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()
        self.assertFalse(self.root.exists())

    def test_audit_skill_and_check_matrices_live(self) -> None:
        audit_proc = _run_tco("--json", "audit-skill")
        self.assertEqual(audit_proc.returncode, int(ExitCode.OK), msg=audit_proc.stderr)
        audit_data = json.loads(audit_proc.stdout)
        self.assertEqual(audit_data["verdict"], AuditVerdict.ACCEPT.value)
        self.assertEqual(audit_data["critical_passed"], EXPECTED_CRITICAL_RUB_COUNT)
        self.assertEqual(audit_data["standard_passed"], EXPECTED_STANDARD_RUB_COUNT)

        matrix_proc = _run_tco("check-matrices", "--json")
        self.assertEqual(matrix_proc.returncode, int(ExitCode.OK), msg=matrix_proc.stderr)
        matrix_data = json.loads(matrix_proc.stdout)
        self.assertEqual(matrix_data["total_dimensions"], EXPECTED_SM_DIMENSION_COUNT)
        self.assertEqual(matrix_data["per_layer_counts"], {"BE": 10, "FE": 10, "API": 10, "DATA": 10, "E2E": 8})

    def test_inspect_diff_detects_git_change_and_drift(self) -> None:
        repo = self.root / "git_ws"
        repo.mkdir()
        subprocess.run(["git", "init"], cwd=str(repo), capture_output=True, check=True)
        subprocess.run(["git", "config", "user.email", "tco@example.invalid"], cwd=str(repo), capture_output=True, check=True)
        subprocess.run(["git", "config", "user.name", "TCO"], cwd=str(repo), capture_output=True, check=True)
        api_file = repo / "src/api/orders.py"
        api_file.parent.mkdir(parents=True)
        api_file.write_text("x = 1\n", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=str(repo), capture_output=True, check=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=str(repo), capture_output=True, check=True)
        db_file = repo / "src/db/schema.sql"
        db_file.parent.mkdir(parents=True)
        db_file.write_text("SELECT 1;\n", encoding="utf-8")

        proc = _run_tco(
            "inspect-diff", "--workspace", str(repo),
            "--baseline", "src/api/orders.py", "--json",
        )
        self.assertEqual(proc.returncode, int(ExitCode.OK), msg=proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["is_repository"])
        self.assertIn("src/db/schema.sql", data["changed_files"])
        self.assertTrue(data["drift"]["has_drift"])
        self.assertIn("DATA", data["drift"]["expanded_layers"])

    def test_full_cli_lifecycle_and_unsafe_command_exit_code(self) -> None:
        ws = self.root / "ws"
        ws.mkdir()
        store = self.root / ".tco"
        common = ("--workspace", str(ws), "--store-dir", str(store), "--json")
        run_id = "cli-life-01"

        self.assertEqual(_run_tco("init", *common, "--run-id", run_id, "--task", "CLI 生命周期", "--owner", "cli-test", "--baseline", "spec-v1", "--files", "src/service/item.py,src/api/item_api.py", "--no-detect-changes", "--e2e-hit", "true").returncode, int(ExitCode.OK))
        self.assertEqual(_run_tco("add-req", *common, "--run-id", run_id, "--req-id", "REQ-01", "--description", "新增条目接口", "--acceptance", "BE 与 API 断言通过").returncode, int(ExitCode.OK))
        self.assertEqual(_run_tco("add-chg", *common, "--run-id", run_id, "--chg-id", "CHG-01", "--files", "src/service/item.py,src/api/item_api.py", "--type", "新增", "--summary", "条目服务与接口", "--req-ids", "REQ-01").returncode, int(ExitCode.OK))
        self.assertEqual(_run_tco("set-layers", *common, "--run-id", run_id, "--auto", "--e2e-hit", "true").returncode, int(ExitCode.OK))
        self.assertEqual(_run_tco("set-scope", *common, "--run-id", run_id, "--loc-id", "LOC-01", "--layer", "BE", "--selector", "item svc", "--command", "python -c BE", "--excluded-scope", "全局套件", "--exclusion-reason", "局部验证足够").returncode, int(ExitCode.OK))
        self.assertEqual(_run_tco("validate", *common, "--run-id", run_id, "--advance").returncode, int(ExitCode.OK))

        self.assertEqual(_run_tco("add-case", *common, "--run-id", run_id, "--case-id", "TC-BE-001", "--req-ids", "REQ-01", "--chg-ids", "CHG-01", "--sm-id", "SM-BE-01", "--loop-nodes", "LOOP-01-S1", "--layer", "BE", "--preconditions", "就绪", "--steps", "执行脚本", "--expected", "FLAG_OK", "--cleanup", "无残留", "--local-scope-id", "LOC-01").returncode, int(ExitCode.OK))
        self.assertEqual(_run_tco("add-case", *common, "--run-id", run_id, "--case-id", "TC-API-001", "--req-ids", "REQ-01", "--chg-ids", "CHG-01", "--sm-id", "SM-API-01", "--loop-nodes", "LOOP-01-S2", "--layer", "API", "--preconditions", "就绪", "--steps", "执行脚本", "--expected", "API_OK", "--cleanup", "无残留").returncode, int(ExitCode.OK))
        for nid, cid in (("LOOP-01-S1", "TC-BE-001"), ("LOOP-01-S2", "TC-API-001")):
            self.assertEqual(_run_tco("add-loop", *common, "--run-id", run_id, "--node-id", nid, "--loop-id", "LOOP-01", "--loop-name", "条目闭环", "--action", "核验", "--case-ids", cid, "--bp-input", "已核验", "--bp-writeback", "已核验", "--bp-downstream", "已核验", "--bp-cleanup", "已核验").returncode, int(ExitCode.OK))
        self.assertEqual(_run_tco("validate", *common, "--run-id", run_id, "--advance").returncode, int(ExitCode.OK))
        self.assertEqual(_run_tco("validate", *common, "--run-id", run_id, "--advance").returncode, int(ExitCode.OK))

        unsafe = _run_tco("run-case", *common, "--run-id", run_id, "--case-id", "TC-BE-001", "--", "pytest")
        self.assertEqual(unsafe.returncode, int(ExitCode.SECURITY_ERROR))
        self.assertEqual(json.loads(unsafe.stderr)["error"], "UNSAFE_COMMAND")

        be_run = _run_tco(
            "run-case", *common, "--run-id", run_id, "--case-id", "TC-BE-001",
            "--expect", "FLAG_OK", "--",
            sys.executable, "-c", "import sys; print(' '.join(sys.argv[1:]))", "--alpha", "FLAG_OK",
        )
        self.assertEqual(be_run.returncode, int(ExitCode.OK), msg=be_run.stderr)
        self.assertIn("--alpha", json.loads(be_run.stdout)["observed_output"])
        api_run = _run_tco(
            "run-case", *common, "--run-id", run_id, "--case-id", "TC-API-001",
            "--expect", "API_OK", "--", sys.executable, "-c", "print('API_OK')",
        )
        self.assertEqual(api_run.returncode, int(ExitCode.OK), msg=api_run.stderr)

        # Gate blocks before TD-01..08 are cleared (verifies ExitCode.GATE_BLOCKED = 1).
        blocked_gate = _run_tco("gate", *common, "--run-id", run_id)
        self.assertEqual(blocked_gate.returncode, int(ExitCode.GATE_BLOCKED), msg=blocked_gate.stdout + blocked_gate.stderr)
        self.assertEqual(json.loads(blocked_gate.stdout)["overall_verdict"], OverallVerdict.BLOCKED_REJECTED.value)

        for idx in range(1, 9):
            td_id = f"TD-0{idx}"
            if td_id == "TD-03":
                proc = _run_tco("teardown", *common, "--run-id", run_id, "--td-id", td_id, "--status", "PASS", "--action", "无残留文件", "--verify", "复核目录为空")
            else:
                proc = _run_tco("teardown", *common, "--run-id", run_id, "--td-id", td_id, "--status", "N/A", "--na-reason", "纯 CLI 内存演示无此资源")
            self.assertEqual(proc.returncode, int(ExitCode.OK), msg=proc.stderr)

        gate_ok = _run_tco("gate", *common, "--run-id", run_id)
        self.assertEqual(gate_ok.returncode, int(ExitCode.OK), msg=gate_ok.stdout + gate_ok.stderr)
        self.assertEqual(json.loads(gate_ok.stdout)["overall_verdict"], OverallVerdict.APPROVED.value)

        render_proc = _run_tco("render", *common, "--run-id", run_id, "--kind", "all")
        self.assertEqual(render_proc.returncode, int(ExitCode.OK), msg=render_proc.stderr)
        self.assertEqual(len(json.loads(render_proc.stdout)["written_files"]), 5)

        status_proc = _run_tco("status", *common, "--run-id", run_id)
        self.assertEqual(status_proc.returncode, int(ExitCode.OK), msg=status_proc.stderr)
        self.assertEqual(json.loads(status_proc.stdout)["counts"]["pass"], 2)

    def test_demo_cleans_up_automatically_and_supports_keep_dir(self) -> None:
        proc = _run_tco("demo", "--json")
        self.assertEqual(proc.returncode, int(ExitCode.OK), msg=proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["verdict"], OverallVerdict.APPROVED.value)
        self.assertTrue(data["cleaned_up"])
        self.assertTrue(data["temp_artifact_removed"])

        keep_dir = self.root / "demo_kept"
        kept_proc = _run_tco("demo", "--keep-dir", str(keep_dir), "--json")
        self.assertEqual(kept_proc.returncode, int(ExitCode.OK), msg=kept_proc.stderr)
        kept_data = json.loads(kept_proc.stdout)
        self.assertFalse(kept_data["cleaned_up"])
        self.assertTrue((keep_dir / ".tco/runs/demo-order-closure/closure-signoff-report.md").is_file())

    def test_install_dry_run_sha256_conflict_and_force_overwrite(self) -> None:
        dest = self.root / "installed_skill"
        dry = _run_tco("install", "--dest", str(dest), "--dry-run", "--json")
        self.assertEqual(dry.returncode, int(ExitCode.OK), msg=dry.stderr)
        dry_data = json.loads(dry.stdout)
        self.assertTrue(dry_data["dry_run"])
        self.assertEqual(dry_data["file_count"], len(REQUIRED_SKILL_INTERNAL_FILES))
        self.assertFalse(dest.exists())

        inst = _run_tco("install", "--dest", str(dest), "--json")
        self.assertEqual(inst.returncode, int(ExitCode.OK), msg=inst.stderr)
        inst_data = json.loads(inst.stdout)
        self.assertEqual(inst_data["verified_file_count"], len(REQUIRED_SKILL_INTERNAL_FILES))
        installer = SkillInstallerService()
        src_manifest = installer.compute_manifest(_SKILL_DIR, REQUIRED_SKILL_INTERNAL_FILES)
        self.assertEqual(inst_data["sha256_manifest"], src_manifest)

        conflict = _run_tco("install", "--dest", str(dest), "--json")
        self.assertEqual(conflict.returncode, int(ExitCode.IO_OR_RUNTIME_ERROR))
        self.assertEqual(json.loads(conflict.stderr)["error"], "INSTALL_ERROR")

        forced = _run_tco("install", "--dest", str(dest), "--force", "--json")
        self.assertEqual(forced.returncode, int(ExitCode.OK), msg=forced.stderr)
        self.assertEqual(json.loads(forced.stdout)["verified_file_count"], len(REQUIRED_SKILL_INTERNAL_FILES))


if __name__ == "__main__":
    unittest.main()
