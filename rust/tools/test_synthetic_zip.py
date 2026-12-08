"""Fixture metadata determinism without changing Oracle/stdlib globals."""
from io import BytesIO
import ast
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile
import synthetic_zip as s

ROOT = Path(__file__).resolve().parents[2]


class SyntheticZipTests(unittest.TestCase):
    def test_package_fixture_calls_are_qualified_against_wildcard_import_shadowing(self):
        path = ROOT / "rust/crates/nsl-package/tests/fixtures/collect_package_unix_zip.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        calls = [node.func for node in ast.walk(tree) if isinstance(node, ast.Call)]
        self.assertFalse(any(isinstance(f, ast.Name) and f.id in ("ZipInfo", "append_member") for f in calls))
        qualified = [f.attr for f in calls if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id == "_fixture_zip"]
        self.assertEqual(qualified.count("unix_zip_info"), 5)
        self.assertEqual(qualified.count("append_member"), 5)

    def test_native_creator_defaults_cannot_change_fixture_bytes_or_global_class(self):
        native_class = zipfile.ZipInfo
        observed = []
        for native in (0, 3):
            def native_info(*args, **kwargs):
                info = native_class(*args, **kwargs)
                info.create_system = native
                return info
            with patch.object(s, "ZipInfo", side_effect=native_info):
                out = BytesIO()
                with zipfile.ZipFile(out, "w") as archive:
                    archive.writestr(s.unix_zip_info("가😀.txt"), b"payload\\bytes\x00")
                observed.append(out.getvalue())
            self.assertIs(zipfile.ZipInfo, native_class)
        self.assertEqual(observed[0], observed[1])
        with zipfile.ZipFile(BytesIO(observed[0])) as archive:
            self.assertEqual(archive.infolist()[0].create_system, 3)
            self.assertEqual(archive.read("가😀.txt"), b"payload\\bytes\x00")

    def test_explicit_timestamp_and_mode_payload_fields_are_preserved(self):
        for name in ("", "a", "skills/한글.nso", "literal\\name"):
            for when in ((1980, 1, 1, 0, 0, 0), (2026, 12, 9, 1, 2, 4)):
                info = s.unix_zip_info(name, when)
                reference = zipfile.ZipInfo(name, date_time=when)
                self.assertEqual(info.filename, name.split("\x00", 1)[0])
                for field in ("date_time", "compress_type", "flag_bits", "internal_attr", "external_attr"):
                    self.assertEqual(getattr(info, field), getattr(reference, field))
                self.assertEqual(info.create_system, 3)
        with self.assertRaises(ValueError):
            s.unix_zip_info("bad", (1979, 1, 1, 0, 0, 0))

    def test_intentionally_invalid_raw_member_names_survive_native_sanitization(self):
        native_class = zipfile.ZipInfo
        def windows_info(filename, **kwargs):
            info = native_class(filename, **kwargs)
            info.filename = filename.split("\x00", 1)[0].replace("\\", "/")
            info.create_system = 0
            return info
        for raw in ("skills\\x", "\\absolute", "a\\..\\x", "a\x00suffix"):
            with patch.object(s, "ZipInfo", side_effect=windows_info):
                info = s.unix_zip_info(raw)
            self.assertEqual(info.orig_filename, raw)
            self.assertEqual(info.filename, raw.split("\x00", 1)[0])
            self.assertEqual(info.create_system, 3)
            self.assertIs(zipfile.ZipInfo, native_class)

    def test_append_empty_single_multiple_archives_preserves_original_members(self):
        for count in (0, 1, 2, 8):
            out = BytesIO()
            with zipfile.ZipFile(out, "w") as archive:
                for i in range(count):
                    archive.writestr(s.unix_zip_info(str(i)), bytes([i]))
            original = out.getvalue()
            for compression in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                for mode in (None, 0o100644 << 16, 0o120777 << 16):
                    result = s.append_member(original, "added", b"new\x00\\payload", compression=compression, external_attr=mode)
                    self.assertEqual(out.getvalue(), original)
                    with zipfile.ZipFile(BytesIO(result)) as archive:
                        self.assertEqual(archive.namelist(), [str(i) for i in range(count)] + ["added"])
                        for i in range(count):
                            self.assertEqual(archive.read(str(i)), bytes([i]))
                        info = archive.getinfo("added")
                        self.assertEqual(info.create_system, 3)
                        self.assertEqual(info.compress_type, compression)
                        if mode is not None:
                            self.assertEqual(info.external_attr, mode)
                        self.assertEqual(archive.read("added"), b"new\x00\\payload")

    def test_existing_append_prefix_behavior_and_write_errors_are_preserved(self):
        # ZipFile append mode permits a prefix (e.g. a self-extracting archive),
        # as does the original Oracle test helper; do not invent a new rejection.
        result = s.append_member(b"not a zip", "member")
        self.assertTrue(result.startswith(b"not a zip"))
        with zipfile.ZipFile(BytesIO(result)) as archive:
            self.assertEqual(archive.read("member"), b"x")
        out = BytesIO()
        with zipfile.ZipFile(out, "w"):
            pass
        with self.assertRaises(NotImplementedError):
            s.append_member(out.getvalue(), "member", compression=99)

    def test_static_collectors_have_only_reviewed_fixture_construction_changes(self):
        for kind in ("trust", "package"):
            base = ROOT / f"rust/crates/nsl-{kind}/tests/fixtures"
            original = base / f"generate_{kind}.py"
            collector = base / f"collect_{kind}_unix_zip.py"
            s.verify_collector(original, collector, kind)
            with tempfile.TemporaryDirectory() as t:
                changed = Path(t) / "changed.py"
                changed.write_text(collector.read_text(encoding="utf-8") + "\n# unreviewed\n", encoding="utf-8")
                with self.assertRaises(ValueError):
                    s.verify_collector(original, changed, kind)
            with self.assertRaises(ValueError):
                s.approved_collector_source("", kind)
        with self.assertRaises(ValueError):
            s.approved_collector_source("", "unknown")
