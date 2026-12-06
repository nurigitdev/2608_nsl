from pathlib import Path
from shutil import copyfile
import subprocess
import tempfile
import unittest

from check_architecture import WORKSPACE, check, crypto_policy_violations, dependency_violations


PACKAGES = ("nsl-core", "nsl-ir", "nsl-compiler", "nsl-runtime", "nsl-source", "nsl-write", "bridge", "nsl-package", "nsl-trust", "nsl-audit", "nsl-replay", "nsl-integration")


class ArchitectureGuardTests(unittest.TestCase):
    def test_integration_can_compose_runtime_without_a_compiler_edge(self):
        self.workspace({"nsl-integration": '[dependencies]\nnsl-runtime = {path = "../nsl-runtime"}\n'})
        self.lock()
        self.assertEqual(check(self.root), [])

    def test_integration_cannot_reach_compiler_through_an_adapter(self):
        self.workspace({
            "nsl-integration": '[dependencies]\nbridge = {path = "../bridge"}\n',
            "bridge": '[dependencies]\nnsl-compiler = {path = "../nsl-compiler"}\n',
        })
        self.lock()
        self.assertEqual(check(self.root), ["forbidden dependency: nsl-integration -> bridge -> nsl-compiler"])

    def test_replay_composes_runtime_without_reversing_the_dependency(self):
        self.workspace({"nsl-runtime": '[dependencies]\nnsl-replay = {path = "../nsl-replay"}\n'})
        self.lock()
        self.assertEqual(check(self.root), ["forbidden dependency: nsl-runtime -> nsl-replay"])

    def test_source_and_compiler_cannot_reach_audit(self):
        owners = ("nsl-source", "nsl-compiler")
        self.workspace({owner: '[dependencies]\nnsl-audit = {path = "../nsl-audit"}\n' for owner in owners})
        self.lock()
        self.assertEqual(check(self.root), sorted(f"forbidden dependency: {owner} -> nsl-audit" for owner in owners))

    def test_audit_cannot_reach_runtime_through_an_adapter(self):
        self.workspace({
            "nsl-audit": '[dependencies]\nbridge = {path = "../bridge"}\n',
            "bridge": '[dependencies]\nnsl-runtime = {path = "../nsl-runtime"}\n',
        })
        self.lock()
        self.assertEqual(check(self.root), ["forbidden dependency: nsl-audit -> bridge -> nsl-runtime"])

    def test_trust_cannot_reach_runtime_through_an_adapter(self):
        self.workspace({
            "nsl-trust": '[dependencies]\nnsl-package = {path = "../nsl-package"}\nbridge = {path = "../bridge"}\n',
            "bridge": '[dependencies]\nnsl-runtime = {path = "../nsl-runtime"}\n',
        })
        self.lock()
        self.assertEqual(check(self.root), ["forbidden dependency: nsl-trust -> bridge -> nsl-runtime"])

    def test_crypto_rejects_unified_legacy_and_hazmat_features(self):
        for name in ("ed25519-dalek", "curve25519-dalek"):
            metadata = {"packages": [{"id": "crypto", "name": name}],
                        "resolve": {"nodes": [{"id": "crypto", "features": ["zeroize"]}]}}
            self.assertEqual(crypto_policy_violations(metadata), [])
            for feature in ("hazmat", "legacy_compatibility"):
                metadata["resolve"]["nodes"][0]["features"] = ["zeroize", feature]
                self.assertEqual(crypto_policy_violations(metadata), [
                    f"forbidden crypto feature: {name} / {feature}",
                ])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / "workspace"
        self.root.mkdir()
        copyfile(WORKSPACE / "rust-toolchain.toml", self.root / "rust-toolchain.toml")

    def workspace(self, additions=None):
        additions = additions or {}
        members = ", ".join(f'"{name}"' for name in PACKAGES)
        (self.root / "Cargo.toml").write_text(
            f'[workspace]\nresolver = "3"\nmembers = [{members}]\n'
            '[workspace.lints.rust]\nunsafe_code = "forbid"\n', encoding="utf-8",
        )
        for name in PACKAGES:
            package = self.root / name
            (package / "src").mkdir(parents=True)
            (package / "src/lib.rs").write_text("", encoding="utf-8")
            (package / "Cargo.toml").write_text(
                f'[package]\nname = "{name}"\nversion = "0.1.0"\nedition = "2024"\n'
                f'[lints]\nworkspace = true\n{additions.get(name, "")}', encoding="utf-8",
            )

    def lock(self):
        subprocess.run(["cargo", "generate-lockfile", "--offline"], cwd=self.root, check=True)

    def test_ir_can_depend_on_core(self):
        self.workspace({"nsl-ir": '[dependencies]\nnsl-core = {path = "../nsl-core"}\n'})
        self.lock()
        self.assertEqual(check(self.root), [])

    def test_ir_reaches_reviewed_decimal_dependencies_only_through_core(self):
        source = "registry+https://github.com/rust-lang/crates.io-index"
        edges = {"nsl-ir": ["nsl-core"], "nsl-core": ["bigdecimal"], "bigdecimal": ["num-traits"]}
        metadata = {
            "packages": [
                {"id": name, "name": name, "source": registry}
                for names, registry in ((PACKAGES, None), (("bigdecimal", "num-traits"), source))
                for name in names
            ],
            "workspace_members": PACKAGES,
            "resolve": {"nodes": [
                {"id": name, "deps": [{"pkg": child} for child in edges.get(name, ())]}
                for name in (*PACKAGES, "bigdecimal", "num-traits")
            ]},
        }
        self.assertEqual(dependency_violations(metadata), [])
        metadata["resolve"]["nodes"][1]["deps"].append({"pkg": "num-traits"})
        self.assertEqual(dependency_violations(metadata), [
            f"forbidden dependency: nsl-ir -> num-traits ({source})",
        ])

    def test_core_rejects_runtime_and_external_path_dependencies(self):
        external = self.root.parent / "sql-driver"
        (external / "src").mkdir(parents=True)
        (external / "src/lib.rs").write_text("", encoding="utf-8")
        (external / "Cargo.toml").write_text(
            '[package]\nname = "sql-driver"\nversion = "0.1.0"\nedition = "2024"\n'
            '[workspace]\n', encoding="utf-8",
        )
        self.workspace({"nsl-core": '[dependencies]\n'
                        'db = {package = "sql-driver", path = "../../sql-driver"}\n'
                        'nsl-runtime = {path = "../nsl-runtime"}\n'})
        self.lock()
        self.assertEqual(check(self.root), [
            "forbidden dependency: nsl-core -> nsl-runtime",
            "forbidden dependency: nsl-core -> sql-driver (non-workspace path)",
        ])

    def test_optional_renamed_target_dependency_is_checked(self):
        self.workspace({"nsl-compiler": "[target.'cfg(target_os = \"none\")'.dependencies]\n"
                        'engine = {package = "nsl-runtime", path = "../nsl-runtime", optional = true}\n'})
        self.lock()
        self.assertEqual(check(self.root), ["forbidden dependency: nsl-compiler -> nsl-runtime"])

    def test_runtime_rejects_transitive_compiler_and_source(self):
        self.workspace({
            "nsl-runtime": '[dependencies]\nbridge = {path = "../bridge"}\n',
            "bridge": '[dependencies]\nnsl-compiler = {path = "../nsl-compiler"}\n',
            "nsl-compiler": '[dependencies]\nnsl-source = {path = "../nsl-source"}\n',
        })
        self.lock()
        self.assertEqual(check(self.root), [
            "forbidden dependency: nsl-runtime -> bridge -> nsl-compiler",
            "forbidden dependency: nsl-runtime -> bridge -> nsl-compiler -> nsl-source",
        ])

    def test_write_rejects_runtime_and_transitive_compiler_source(self):
        self.workspace({
            "nsl-write": '[dependencies]\nnsl-runtime = {path = "../nsl-runtime"}\nbridge = {path = "../bridge"}\n',
            "bridge": '[dependencies]\nnsl-compiler = {path = "../nsl-compiler"}\nnsl-source = {path = "../nsl-source"}\n',
        })
        self.lock()
        self.assertEqual(check(self.root), [
            "forbidden dependency: nsl-write -> bridge -> nsl-compiler",
            "forbidden dependency: nsl-write -> bridge -> nsl-source",
            "forbidden dependency: nsl-write -> nsl-runtime",
        ])

    def test_package_allows_ir_and_rejects_runtime_through_a_bridge(self):
        self.workspace({
            "nsl-package": '[dependencies]\nnsl-ir = {path = "../nsl-ir"}\nbridge = {path = "../bridge"}\n',
            "bridge": '[dependencies]\nnsl-runtime = {path = "../nsl-runtime"}\n',
        })
        self.lock()
        self.assertEqual(check(self.root), ["forbidden dependency: nsl-package -> bridge -> nsl-runtime"])

    def test_ir_rejects_compiler_layer_and_missing_lint_inheritance(self):
        self.workspace({"nsl-ir": '[build-dependencies]\nnsl-compiler = {path = "../nsl-compiler"}\n'})
        manifest = self.root / "nsl-ir/Cargo.toml"
        manifest.write_text(manifest.read_text().replace("[lints]\nworkspace = true\n", ""), encoding="utf-8")
        self.lock()
        self.assertEqual(check(self.root), [
            "forbidden dependency: nsl-ir -> nsl-compiler",
            "nsl-ir must inherit the workspace lints",
        ])

    def test_compiler_rejects_unsafe_in_an_integration_test(self):
        self.workspace()
        tests = self.root / "nsl-core/tests"
        tests.mkdir()
        (tests / "unsafe_code.rs").write_text(
            '#[test]\nfn rejected() { unsafe { std::ptr::read(&0); } }\n', encoding="utf-8",
        )
        self.lock()
        result = subprocess.run(
            ["cargo", "check", "--locked", "--offline", "-p", "nsl-core", "--tests"],
            cwd=self.root, capture_output=True, text=True, encoding="utf-8",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("usage of an `unsafe` block", result.stderr)


if __name__ == "__main__":
    unittest.main()
