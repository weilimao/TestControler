"""Targeted unit and security tests for `tco.infra`."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from tco.core.constants import (
    EXPECTED_SM_DIMENSION_COUNT,
    LAYER_EXPECTED_SM_COUNTS,
    LAYER_MATRIX_FILES,
    LAYERS,
    SCHEMA_VERSION,
    Layer,
)
from tco.core.errors import (
    MatrixParseError,
    PathSecurityError,
    RunStateError,
    UnsafeCommandError,
    ValidationError,
)
from tco.core.models import ClosureRun, CommandResult
from tco.core.protocols import (
    ArtifactStore,
    ChangeInspector,
    Clock,
    CommandExecutor,
    MatrixRepository,
)
from tco.infra import (
    FileArtifactStore,
    FixedClock,
    GitChangeInspector,
    MarkdownMatrixRepository,
    SubprocessCommandExecutor,
    SystemClock,
    classify_layers,
    compute_output_sha256,
    detect_scope_drift,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
REAL_SKILL_ROOT = REPO_ROOT / "skills" / "test-closure-orchestrator"


def _make_run(run_id: str = "run-001", schema_version: str = SCHEMA_VERSION) -> ClosureRun:
    return ClosureRun(
        run_id=run_id, task_name="Infra unit test run", created_at="2026-12-29T08:00:00Z",
        updated_at="2026-12-29T08:00:00Z", owner="infra-dev", branch_or_scope="main",
        acceptance_baseline="unit test baseline", workspace=str(REPO_ROOT), schema_version=schema_version,
    )


def _write_matrix(root: Path, layer: Layer, body: str) -> None:
    ref_dir = root / "references"
    ref_dir.mkdir(parents=True, exist_ok=True)
    (ref_dir / LAYER_MATRIX_FILES[layer]).write_text(body, encoding="utf-8")


class TestClock(unittest.TestCase):
    def test_system_and_fixed_clock_protocol(self) -> None:
        sys_clock = SystemClock()
        fixed = FixedClock("2026-05-01T12:34:56+02:00")
        self.assertIsInstance(sys_clock, Clock)
        self.assertIsInstance(fixed, Clock)
        self.assertRegex(sys_clock.now_iso(), r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
        self.assertRegex(sys_clock.today(), r"^\d{4}-\d{2}-\d{2}$")
        self.assertRegex(sys_clock.timestamp_label(), r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")
        self.assertEqual(fixed.now_iso(), "2026-05-01T10:34:56Z")
        self.assertEqual(fixed.today(), "2026-05-01")
        self.assertEqual(fixed.timestamp_label(), "2026-05-01 10:34")

    def test_fixed_clock_advance_and_validation(self) -> None:
        fixed = FixedClock(datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone.utc))
        self.assertEqual(fixed.advance(timedelta(minutes=5)), "2026-01-01T00:05:00Z")
        self.assertEqual(fixed.advance(30), "2026-01-01T00:05:30Z")
        self.assertEqual(fixed.set_time("2026-02-03T04:05:06Z"), "2026-02-03T04:05:06Z")
        with self.assertRaises(ValidationError):
            FixedClock("not-a-timestamp")
        with self.assertRaises(ValidationError):
            fixed.advance(True)  # type: ignore[arg-type]


class TestMarkdownMatrixRepository(unittest.TestCase):
    def test_loads_real_48_dimensions_and_subset_check(self) -> None:
        repo = MarkdownMatrixRepository(REAL_SKILL_ROOT)
        self.assertIsInstance(repo, MatrixRepository)
        all_dims = repo.load_all()
        self.assertEqual(sum(len(v) for v in all_dims.values()), EXPECTED_SM_DIMENSION_COUNT)
        for layer in LAYERS:
            self.assertEqual(len(all_dims[layer.value]), LAYER_EXPECTED_SM_COUNTS[layer])
        e2e_dim = repo.get_dimension("SM-E2E-08")
        self.assertIsNotNone(e2e_dim)
        self.assertEqual(e2e_dim.layer, Layer.E2E)  # type: ignore[union-attr]
        self.assertIsNone(repo.get_dimension("SM-BAD-01"))
        self.assertIsNone(repo.get_dimension("SM-BE-99"))

    def test_rejects_missing_malformed_and_mismatched_matrices(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = MarkdownMatrixRepository(root, enforce_expected_counts=False)
            with self.assertRaises(MatrixParseError):
                repo.load_layer(Layer.BE)
            with self.assertRaises(MatrixParseError):
                repo.load_layer("INVALID")
            hdr = "| 场景编号 | 测试维度 | 具体测试要点 | 最小断言要求 | 常见遗漏盲区 |\n| :--- | :--- | :--- | :--- | :--- |\n"
            bad_docs = [
                "# Header\n### 1.2\n| a |\n",
                "### 2.1 Core\n| A | B | C | D | E |\n| :--- | :--- | :--- | :--- | :--- |\n| `SM-BE-01` | t | p | a | b |\n",
                f"### 2.1 Core\n{hdr}| `SM-FE-01` | t | p | a | b |\n",
                f"### 1.2 Route\n| type | codes |\n| :--- | :--- |\n| x | `SM-BE-02` |\n\n### 2.1 Core\n{hdr}| `SM-BE-01` | t | p | a | b |\n",
                f"### 2.1 Core\n{hdr}| `SM-BE-01` | t | p | a | b |\n| `SM-BE-01` | t2 | p2 | a2 | b2 |\n",
            ]
            for doc in bad_docs:
                _write_matrix(root, Layer.BE, doc)
                with self.assertRaises(MatrixParseError):
                    repo.load_layer(Layer.BE)
            strict_repo = MarkdownMatrixRepository(root, enforce_expected_counts=True)
            _write_matrix(root, Layer.BE, f"### 2.1 Core\n{hdr}| `SM-BE-01` | t | p | a | b |\n")
            with self.assertRaises(MatrixParseError):
                strict_repo.load_layer(Layer.BE)


class TestGitChangeInspector(unittest.TestCase):
    def _git(self, repo_dir: Path, *args: str) -> str:
        proc = subprocess.run(
            ["git", *args], cwd=str(repo_dir), capture_output=True,
            text=True, encoding="utf-8", check=True, shell=False,
        )
        return proc.stdout.strip()

    def _init_repo(self, repo_dir: Path) -> str:
        self._git(repo_dir, "init")
        self._git(repo_dir, "config", "user.email", "test@example.com")
        self._git(repo_dir, "config", "user.name", "Test User")
        self._git(repo_dir, "checkout", "-B", "feature/infra-check")
        (repo_dir / "src").mkdir()
        (repo_dir / "src" / "order_service.py").write_text("x = 1\n", encoding="utf-8")
        self._git(repo_dir, "add", "src/order_service.py")
        self._git(repo_dir, "commit", "-m", "initial")
        return self._git(repo_dir, "rev-parse", "HEAD")

    def test_non_git_and_missing_binary_fallback(self) -> None:
        inspector = GitChangeInspector()
        self.assertIsInstance(inspector, ChangeInspector)
        with tempfile.TemporaryDirectory() as tmp:
            plain = Path(tmp)
            self.assertFalse(inspector.is_repository(plain))
            self.assertIsNone(inspector.current_branch(plain))
            self.assertEqual(inspector.detect_changed_files(plain), ())
        missing_git = GitChangeInspector(git_executable="nonexistent-git-binary-tco")
        self.assertFalse(missing_git.is_repository(REPO_ROOT))
        self.assertIsNone(missing_git.current_branch(REPO_ROOT))
        self.assertEqual(missing_git.detect_changed_files(REPO_ROOT), ())

    def test_real_temp_git_repo_and_base_ref(self) -> None:
        inspector = GitChangeInspector()
        with tempfile.TemporaryDirectory() as tmp:
            repo_dir = Path(tmp)
            base_sha = self._init_repo(repo_dir)
            self.assertTrue(inspector.is_repository(repo_dir))
            self.assertEqual(inspector.current_branch(repo_dir), "feature/infra-check")
            self.assertEqual(inspector.detect_changed_files(repo_dir), ())

            (repo_dir / "src" / "order_service.py").write_text("x = 2\n", encoding="utf-8")
            self._git(repo_dir, "add", "src/order_service.py")
            self._git(repo_dir, "commit", "-m", "update")
            (repo_dir / "src" / "api").mkdir()
            (repo_dir / "src" / "api" / "routes.py").write_text("# route\n", encoding="utf-8")
            self.assertEqual(inspector.detect_changed_files(repo_dir), ("src/api/routes.py",))
            self.assertEqual(
                inspector.detect_changed_files(repo_dir, base_ref=base_sha),
                ("src/api/routes.py", "src/order_service.py"),
            )
            with self.assertRaises(UnsafeCommandError):
                inspector.detect_changed_files(repo_dir, base_ref="--exec=evil")
            with self.assertRaises(RunStateError):
                inspector.detect_changed_files(repo_dir, base_ref="deadbeef00000000")

    def test_classify_layers_and_scope_drift(self) -> None:
        single = classify_layers(["src/backend/order_service.py"])
        self.assertEqual(single[Layer.BE], ("src/backend/order_service.py",))
        self.assertEqual(single[Layer.E2E], ())

        drift = detect_scope_drift(
            ["src/backend/order_service.py"],
            ["src/backend/order_service.py", "migrations/001.sql", "web/src/OrderPage.tsx"],
        )
        self.assertTrue(drift.has_drift)
        self.assertEqual(drift.baseline_layers, (Layer.BE,))
        self.assertIn(Layer.DATA, drift.expanded_layers)
        self.assertIn(Layer.FE, drift.expanded_layers)
        self.assertIn(Layer.E2E, drift.expanded_layers)
        self.assertEqual(drift.added_files, ("migrations/001.sql", "web/src/OrderPage.tsx"))


class TestFileArtifactStore(unittest.TestCase):
    def test_round_trip_list_text_and_delete(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = FileArtifactStore(Path(tmp) / ".tco")
            self.assertIsInstance(store, ArtifactStore)
            self.assertEqual(store.list_runs(), ())
            run = _make_run("alpha-01")
            saved_path = store.save_run(run)
            self.assertTrue(saved_path.is_file())
            self.assertTrue(store.run_exists("alpha-01"))
            self.assertEqual(store.list_runs(), ("alpha-01",))
            loaded = store.load_run("alpha-01")
            self.assertEqual(loaded, run)

            # Verify no leftover .tmp files
            leftover = list((Path(tmp) / ".tco").rglob("*.tmp"))
            self.assertEqual(leftover, [])

            store.write_text("runs/alpha-01/report.md", "# 报告\n内容\n")
            self.assertEqual(store.read_text("runs/alpha-01/report.md"), "# 报告\n内容\n")

            store.delete_run("alpha-01")
            self.assertFalse(store.run_exists("alpha-01"))
            store.delete_run("alpha-01")  # idempotent

    def test_corrupted_and_schema_mismatch_errors(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = FileArtifactStore(Path(tmp) / ".tco")
            run = _make_run("bad-01")
            path = store.save_run(run)

            # Bad JSON
            path.write_text("{broken", encoding="utf-8")
            with self.assertRaises(RunStateError):
                store.load_run("bad-01")

            # Wrong schema version
            raw = run.to_dict()
            raw["schema_version"] = "9.9.9"
            path.write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaises(RunStateError):
                store.load_run("bad-01")

            # Run ID mismatch inside JSON
            raw["schema_version"] = SCHEMA_VERSION
            raw["run_id"] = "other-id"
            path.write_text(json.dumps(raw), encoding="utf-8")
            with self.assertRaises(RunStateError):
                store.load_run("bad-01")

    def test_path_traversal_and_absolute_escapes_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = FileArtifactStore(Path(tmp) / ".tco")
            for bad_path in (
                "../escape.txt", "runs/../../escape.txt", r"runs\..\..\escape.txt",
                "/etc/passwd", r"C:\Windows\win.ini", r"\\server\share\file.txt",
                "C:relative.txt", "bad\x00name.txt", "",
                "foo:stream", "runs/r1/a.txt:evil", "CON", "runs/r1/NUL.txt", "LPT1.md", "con .txt",
            ):
                with self.subTest(bad_path=bad_path):
                    with self.assertRaises(PathSecurityError):
                        store.write_text(bad_path, "nope")
                    with self.assertRaises(PathSecurityError):
                        store.read_text(bad_path)
            for bad_id in ("../evil", "a/b", "run-01\n", "", "CON", "NUL.run"):
                with self.assertRaises(PathSecurityError):
                    store.run_dir(bad_id)

    def test_symlink_escape_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / ".tco"
            outside = Path(tmp) / "outside"
            base.mkdir()
            outside.mkdir()
            store = FileArtifactStore(base)
            link = base / "escape_link"
            try:
                os.symlink(outside, link, target_is_directory=True)
            except OSError:
                # Verify symlink-escape logic deterministically even when OS forbids creating symlinks.
                orig_is_symlink, orig_resolve = Path.is_symlink, Path.resolve
                with (
                    mock.patch.object(Path, "is_symlink", autospec=True, side_effect=lambda p: p == link or orig_is_symlink(p)),
                    mock.patch.object(Path, "resolve", autospec=True, side_effect=lambda p, strict=False: outside if p == link else orig_resolve(p, strict=strict)),
                ):
                    with self.assertRaises(PathSecurityError):
                        store.write_text("escape_link/pwned.txt", "blocked")
                return
            with self.assertRaises(PathSecurityError):
                store.write_text("escape_link/pwned.txt", "blocked")


class TestSubprocessCommandExecutor(unittest.TestCase):
    def test_executes_safe_command_with_sha256_and_protocol(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            executor = SubprocessCommandExecutor(root)
            self.assertIsInstance(executor, CommandExecutor)
            res = executor.run(
                [sys.executable, "-c", "import sys; print('ok'); print('warn', file=sys.stderr)"],
                cwd=root,
                timeout_seconds=15,
            )
            self.assertIsInstance(res, CommandResult)
            self.assertEqual(res.exit_code, 0)
            self.assertFalse(res.timed_out)
            self.assertIn("ok", res.stdout)
            self.assertIn("warn", res.stderr)
            self.assertGreaterEqual(res.duration_ms, 0)
            self.assertEqual(res.output_sha256, compute_output_sha256(res.stdout, res.stderr))
            expected = hashlib.sha256((res.stdout + "\x00" + res.stderr).encode("utf-8")).hexdigest()
            self.assertEqual(res.output_sha256, expected)

    def test_blocks_forbidden_global_and_chained_commands(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            executor = SubprocessCommandExecutor(root)
            blocked = (
                ["pytest"], ["python", "-m", "pytest", "-q"],
                ["python", "-m", "unittest"], ["python", "-m", "unittest", "discover"],
                ["npm", "test"], ["go", "test", "./..."], ["cargo", "test", "--workspace"],
                ["dotnet", "test"], ["sh", "-c", "echo hi && pytest"],
                ["bash", "-lc", "pytest"], ["bash", "-lc", "go test ./..."],
                ["cmd", "/c", "npm", "test"], ["cmd", "/c", '"npm test"'],
                ["powershell", "-Command", "cd src; npm test"],
                ["powershell", "-Command", "go", "test", "./..."],
                ["powershell", "-NoProfile", "-Command", "npm", "test"],
                ["powershell", "-EncodedCommand", "cAB5AHQAZQBzAHQA"],
                ["powershell", "-enc", "cAB5AHQAZQBzAHQA"],
                ["powershell", "-ec", "!!!not-base64!!!"],
                [r"C:\Python313\pytest.exe"],
            )
            for argv in blocked:
                with self.subTest(argv=argv):
                    with self.assertRaises(UnsafeCommandError):
                        executor.run(argv, cwd=root, timeout_seconds=5)
            # Echoing a tool name or targeted bash -c must not false-positive
            self.assertEqual(executor.validate_command(["echo", "pytest"]), ("echo", "pytest"))
            targeted = ["bash", "-lc", "python -m unittest tests.unit.test_infra"]
            self.assertEqual(executor.validate_command(targeted), tuple(targeted))

    def test_cwd_confinement_timeout_missing_binary_and_permission_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            outside = Path(tmp) / "outside"
            root.mkdir()
            outside.mkdir()
            executor = SubprocessCommandExecutor(root)
            with self.assertRaises(PathSecurityError):
                executor.run([sys.executable, "-c", "print(1)"], cwd=outside, timeout_seconds=5)
            timed_out = executor.run([sys.executable, "-c", "import time; time.sleep(5)"], cwd=root, timeout_seconds=1)
            self.assertTrue(timed_out.timed_out)
            self.assertEqual(timed_out.exit_code, 124)
            missing = executor.run(["definitely-missing-binary-tco-xyz"], cwd=root, timeout_seconds=5)
            self.assertEqual(missing.exit_code, 127)
            self.assertIn("not found", missing.stderr.lower())
            with mock.patch("tco.infra.subprocess_executor.subprocess.run", side_effect=PermissionError("denied")):
                denied = executor.run([sys.executable, "-c", "print(1)"], cwd=root, timeout_seconds=5)
            self.assertEqual(denied.exit_code, 126)
            self.assertIn("permission denied", denied.stderr.lower())
            no_dir = executor.run([sys.executable, "-c", "print(1)"], cwd=root / "absent", timeout_seconds=5)
            self.assertNotEqual(no_dir.exit_code, 0)


if __name__ == "__main__":
    unittest.main()
