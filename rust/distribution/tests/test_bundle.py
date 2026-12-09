from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import build_bundle as b

def linux_fixture():
    p = b.linux_abi.policy()
    environment = dict(kind="pinned-oci", os="Ubuntu 20.04.6 LTS", policy_sha256=b.sha(b.linux_abi.POLICY.read_bytes()),
        build_image=p["build_image"], smoke_image=p["smoke_image"])
    abi = dict(os="linux", libc="glibc", minimum_supported="2.31", maximum_required="2.31",
        symbol_versions=["2.2.5", "2.31"], needed=["libc.so.6"], interpreter="/lib64/ld-linux-x86-64.so.2")
    return abi, environment


class BundleProtocol(unittest.TestCase):
    def members(self, target="x86_64-unknown-linux-gnu", binary=b"synthetic binary"):
        corpus = b.canonical(dict(schema_version="1.0", corpus_version="1.1.0", oracle_commit=b.ORACLE, cases=[]))
        abi, environment = linux_fixture() if target == b.linux_abi.TARGET else (dict(os="windows", environment="msvc"), dict(kind="native", os="Windows"))
        return b.payload(binary, corpus, dict(repository=b.REPOSITORY, commit="1" * 40, tree="2" * 40),
            dict(host=target, release=b.TOOLCHAIN), "cargo 1.99.1", b"locked", b"oracle lock", 315532800,
            dict(compiler="3" * 64, runtime="4" * 64, security="5" * 64), abi, environment)

    def rewrite(self, root, mutate):
        m = b.parse((root / "runtime-manifest.json").read_bytes())
        mutate(m)
        raw = b.canonical(m)
        (root / "runtime-manifest.json").write_bytes(raw)
        (root / "runtime-manifest.sha256").write_bytes((b.sha(raw) + "  runtime-manifest.json\n").encode())
        return b.sha(raw)

    def test_version_fields_are_separate_on_both_native_targets(self):
        for target, filename in b.TARGETS.items():
            with self.subTest(target=target), tempfile.TemporaryDirectory() as t:
                members = self.members(target)
                root = Path(t) / "bundle"
                b.publish(root, members)
                m = b.inspect(root, b.sha(members["runtime-manifest.json"]))
                self.assertEqual(len(list(root.iterdir())), 4)
                self.assertEqual(m["binary"]["filename"], filename)
                self.assertEqual(m["runtime"]["implementation_version"], "0.2.1")
                self.assertEqual(m["runtime"]["language_versions"], ["0.1", "0.2"])
                self.assertEqual(m["runtime"]["ir_versions"], ["1.0", "1.1"])
                self.assertEqual(m["runtime"]["profiles"], ["NSL-0.2-STRICT"])
                self.assertEqual(m["runtime"]["wire_versions"], dict(execution_job="1.0", runtime_result="1.0", progress_event="1.0"))
                self.assertEqual(m["runtime"]["host_profiles"], ["DEVELOPMENT_MOCK"])
                self.assertFalse(m["runtime"]["live_write_provider"])

    def test_two_publications_of_identical_inputs_have_identical_bytes_and_hashes(self):
        with tempfile.TemporaryDirectory() as t:
            roots = [Path(t) / name for name in ("a", "b")]
            for root in roots:
                b.publish(root, self.members())
            self.assertEqual({p.name: p.read_bytes() for p in roots[0].iterdir()},
                             {p.name: p.read_bytes() for p in roots[1].iterdir()})

    def test_existing_entry_is_never_overwritten_even_when_identical(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "bundle"; members = self.members(); b.publish(root, members)
            before = {p.name: p.read_bytes() for p in root.iterdir()}
            with self.assertRaises(FileExistsError): b.publish(root, members)
            self.assertEqual(before, {p.name: p.read_bytes() for p in root.iterdir()})

    def test_binary_size_zero_one_max_minus_one_max_and_over(self):
        with patch.object(b, "MAX_BINARY", 8):
            for size in (0, 1, 7, 8, 9):
                with self.subTest(size=size):
                    if size in (0, 9):
                        with self.assertRaises(b.BundleError): self.members(binary=b"x" * size)
                    else: self.members(binary=b"x" * size)

    def test_manifest_empty_max_minus_one_max_over_and_duplicate_keys(self):
        with patch.object(b, "MAX_MANIFEST", 8):
            for raw in (b"", b"{}" + b" " * 7):
                with self.assertRaises(b.BundleError): b.parse(raw)
            for size in (1, 7, 8):
                self.assertEqual(b.parse(b"0" + b" " * (size - 1)), 0)
        with self.assertRaises(b.BundleError): b.parse(b'{"x":1,"x":2}')
        for raw in (b'NaN', b'Infinity', b'-Infinity'):
            with self.assertRaises(b.BundleError): b.parse(raw)

    def test_member_tampering_missing_extra_checksum_and_empty_binary_are_rejected(self):
        for kind in ("binary", "corpus", "checksum", "missing", "extra", "empty"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as t:
                root = Path(t) / "bundle"; members = self.members(); b.publish(root, members)
                if kind == "binary": (root / "nsl-rs-runner").write_bytes(b"changed")
                elif kind == "corpus": (root / "compatibility-manifest.json").write_bytes(b"{}")
                elif kind == "checksum": (root / "runtime-manifest.sha256").write_bytes(b"0" * 64)
                elif kind == "missing": (root / "compatibility-manifest.json").unlink()
                elif kind == "extra": (root / "extra").write_bytes(b"extra")
                else: (root / "nsl-rs-runner").write_bytes(b"")
                with self.assertRaises(b.BundleError): b.inspect(root, b.sha(members["runtime-manifest.json"]))

    def test_rehashing_an_altered_manifest_does_not_change_the_external_trust_anchor(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "bundle"; members = self.members(); b.publish(root, members)
            trusted = b.sha(members["runtime-manifest.json"])
            self.rewrite(root, lambda m: m["binary"].update(sha256="0" * 64))
            with self.assertRaisesRegex(b.BundleError, "trusted"): b.inspect(root, trusted)
            for invalid in ("", "A" * 64, "0" * 63, "0" * 65):
                with self.assertRaises(b.BundleError): b.inspect(root, invalid)

    def test_invalid_runtime_source_target_toolchain_and_feature_claims_are_rejected(self):
        mutations = [lambda m: m.update(target_triple="../../outside"),
            lambda m: m["source"].update(commit="short"), lambda m: m["source"].update(tree="f" * 39),
            lambda m: m["source"].update(repository="https://invalid.invalid/repo"),
            lambda m: m["runtime"].update(implementation_version="0.2"),
            lambda m: m["rust_toolchain"].update(channel="stable"),
            lambda m: m["build"].update(features=["bridge-smoke"]),
            lambda m: m["build"].update(default_features=True),
            lambda m: m["build"].update(locked=False),
            lambda m: m["build"].update(offline=False),
            lambda m: m["build"].update(incremental=True),
            lambda m: m["runtime"].update(live_write_provider=0),
            lambda m: m["binary"].update(filename="../outside"),
            lambda m: m["compatibility"].update(oracle_commit="f" * 40)]
        for index, mutation in enumerate(mutations):
            with self.subTest(index=index), tempfile.TemporaryDirectory() as t:
                root = Path(t) / "bundle"; b.publish(root, self.members())
                trusted = self.rewrite(root, mutation)
                with self.assertRaises(b.BundleError): b.inspect(root, trusted)

    def test_nonregular_member_is_rejected_without_following_it(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "bundle"; members = self.members(); b.publish(root, members)
            path = root / "nsl-rs-runner"; path.unlink(); path.mkdir()
            with self.assertRaises(b.BundleError): b.inspect(root, b.sha(members["runtime-manifest.json"]))
            # Deterministic link control also runs without Windows symlink privilege.
            with patch.object(Path, "is_symlink", return_value=True):
                with self.assertRaises(b.BundleError): b.read_regular(path, b.MAX_BINARY)

    def test_invalid_publication_cleans_only_its_new_entry(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "bundle"; members = self.members(); members["extra"] = b"extra"
            with self.assertRaises(b.BundleError): b.publish(root, members)
            self.assertFalse(root.exists())

    def test_transport_is_deterministic_and_preserves_executable_mode(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "bundle"; members = self.members(); b.publish(root, members)
            archives = [Path(t) / name for name in ("a.tar", "b.tar")]
            for path in archives: b.archive_bundle(root, path, b.sha(members["runtime-manifest.json"]), 315532800)
            self.assertEqual(archives[0].read_bytes(), archives[1].read_bytes())
            before = archives[0].read_bytes()
            with self.assertRaises(FileExistsError): b.archive_bundle(root, archives[0], b.sha(members["runtime-manifest.json"]), 315532800)
            self.assertEqual(archives[0].read_bytes(), before)
            with tarfile.open(archives[0]) as tar:
                self.assertEqual(len(tar.getmembers()), 5)
                for entry in tar.getmembers():
                    self.assertEqual((entry.uid, entry.gid, entry.mtime), (0, 0, 315532800))
                self.assertEqual(tar.getmember("nsl-rs-runtime-bundle/nsl-rs-runner").mode, 0o755)
                tar.extractall(Path(t) / "extracted", filter="data")
            b.inspect(Path(t) / "extracted/nsl-rs-runtime-bundle", b.sha(members["runtime-manifest.json"]))

    def test_report_and_transport_cannot_add_members_to_the_bundle(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t) / "bundle"; members = self.members(); b.publish(root, members)
            with self.assertRaises(b.BundleError): b.archive_bundle(root, root / "extra.tar", b.sha(members["runtime-manifest.json"]), 315532800)
            self.assertEqual(len(list(root.iterdir())), 4)
            argv = ["builder", "build", "--commit", "1" * 40, "--target", "x86_64-unknown-linux-gnu",
                    "--output", str(root), "--archive", str(Path(t) / "bundle.tar"), "--report", str(root / "report.json")]
            with patch.object(sys, "argv", argv), patch.object(b, "build") as build:
                with self.assertRaises(b.BundleError): b.main()
                build.assert_not_called()

    def test_source_identity_requires_full_commit_and_ignores_uncommitted_files(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            b.git(root, "init", "-q")
            (root / "source").write_bytes(b"original")
            b.git(root, "add", "source")
            b.git(root, "-c", "user.name=NSL fixture", "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false", "commit", "-qm", "fixture")
            commit = b.git(root, "rev-parse", "HEAD").decode().strip()
            expected = b.source_identity(root, commit)
            (root / "source").write_bytes(b"dirty")
            self.assertEqual(b.source_identity(root, commit), expected)
            for invalid in ("HEAD", commit[:7], commit + "0", "A" * 40):
                with self.assertRaises(b.BundleError): b.source_identity(root, invalid)

    def test_smoke_rejects_failure_stderr_and_changed_result(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t); example = root / "rust/crates/nsl-cli/examples/runner"; example.mkdir(parents=True)
            (example / "job.json").write_bytes(b"job"); (example / "result.json").write_bytes(b"result")
            for status, out, err in ((1, b"result", b""), (0, b"result", b"error"), (0, b"changed", b"")):
                with patch.object(b.subprocess, "run", return_value=subprocess.CompletedProcess([], status, out, err)):
                    with self.assertRaises(b.BundleError): b.smoke(root / "runner", root)

    def test_complete_build_keeps_source_tar_and_output_tar_paths_distinct(self):
        real_command = b.command
        real_run = b.subprocess.run
        commit = b.git(b.ROOT, "rev-parse", "HEAD").decode().strip()
        target = "x86_64-unknown-linux-gnu"
        def compiler(args, **kwargs):
            if args[0] == "rustc" and "--print" in args: return b'/synthetic/sysroot\n'
            if args[0] == "rustc": return b'rustc 1.99.1\nhost: x86_64-unknown-linux-gnu\nrelease: 1.99.1\n'
            if args[0] == "cargo": return b'cargo 1.99.1\n'
            return real_command(args, **kwargs)
        def process(args, **kwargs):
            if args[0] == "git": return real_run(args, **kwargs)
            if args[0] == "cargo":
                binary = Path(kwargs["env"]["CARGO_TARGET_DIR"]) / target / "release/nsl-rs-runner"
                binary.parent.mkdir(parents=True); binary.write_bytes(b"synthetic compiled runner")
            return subprocess.CompletedProcess(args, 0)
        def compile_runner(environment, source, build, cargo_home, sysroot, epoch):
            binary = build / target / "release/nsl-rs-runner"
            binary.parent.mkdir(parents=True); binary.write_bytes(b"synthetic compiled runner")
        abi, environment = linux_fixture()
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            with patch.object(b, "command", side_effect=compiler), patch.object(b.subprocess, "run", side_effect=process), patch.object(b, "smoke", return_value=dict(status="PASS")) as smoke, patch.object(b.linux_abi, "prepare", return_value=environment), patch.object(b.linux_abi, "compile_runner", side_effect=compile_runner), patch.object(b.linux_abi, "analyze", return_value=abi), patch.object(b.linux_abi, "smoke", return_value=dict(status="PASS")) as minimum:
                report = b.build(b.ROOT, commit, target, root / "bundle", root / "transport.tar")
            self.assertEqual(report["status"], "PASS")
            self.assertEqual(smoke.call_count, 3)
            self.assertEqual(minimum.call_count, 2)
            self.assertEqual(report["bundle_tar_sha256"], b.sha((root / "transport.tar").read_bytes()))
            b.inspect(root / "bundle", report["manifest_sha256"])

    def test_wrong_repository_is_rejected_before_build(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            with patch.object(b, "source_identity", return_value={}), patch.object(b, "git", return_value=b'https://invalid.invalid/other.git\n'):
                with self.assertRaisesRegex(b.BundleError, "repository"):
                    b.build(root, "1" * 40, "x86_64-unknown-linux-gnu", root / "bundle", root / "transport.tar")


if __name__ == "__main__": unittest.main()
