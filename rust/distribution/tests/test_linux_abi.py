from copy import deepcopy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import linux_abi as a
from test_bundle import linux_fixture


class MinimumAbi(unittest.TestCase):
    def test_classic_and_containerd_ids_resolve_to_the_same_pinned_oci_chain(self):
        p = a.policy()
        for key, prefix in (('build_image', 'build'), ('smoke_image', 'smoke')):
            image = p[key]; manifest = a.chain_from_files(image, prefix)
            for value in (image['image_id'], image['reference'].split('@')[1], manifest):
                a.validate_image(dict(Id=value, Architecture='amd64', Os='linux'), image, manifest)
            for value, arch, os_name in (('sha256:'+'0'*64, 'amd64', 'linux'), (image['image_id'], 'arm64', 'linux'), (image['image_id'], 'amd64', 'windows')):
                with self.assertRaises(a.AbiError): a.validate_image(dict(Id=value, Architecture=arch, Os=os_name), image, manifest)

    def test_oci_index_manifest_and_configuration_tampering_is_rejected(self):
        image = a.policy()['build_image']
        index = (a.DIRECTORY/'images/build-index.oci').read_bytes()
        manifest = (a.DIRECTORY/'images/build-manifest.oci').read_bytes()
        for bad_index, bad_manifest, expected in ((index+b' ', manifest, image), (index, manifest+b' ', image),
                (index, manifest, dict(image, image_id='sha256:'+'0'*64))):
            with self.assertRaises(a.AbiError): a.image_chain(expected, bad_index, bad_manifest)

    def test_numeric_symbol_order_and_minimum_boundaries(self):
        values = a.symbols('Name: GLIBC_2.31\nName: GLIBC_2.9\nName: GLIBC_2.30\nName: GLIBC_2.2.5\nName: GLIBC_2.9')
        self.assertEqual(values, ['2.2.5', '2.9', '2.30', '2.31'])
        for value in ('2.30', '2.31', '2.31.0'):
            self.assertEqual(a.symbols('Name: GLIBC_' + value), [value])
        for value in ('2.31.1', '2.32', '2.33', '2.34'):
            with self.assertRaisesRegex(a.AbiError, 'exceeds'): a.symbols('Name: GLIBC_' + value)

    def test_missing_private_and_unknown_symbol_requirements_fail_closed(self):
        for text in ('', 'Name: GCC_4.2.0', 'Name: GLIBC_PRIVATE', 'Name: GLIBC_ABI_DT_RELR', 'Name: GLIBC_2.x'):
            with self.assertRaises(a.AbiError): a.symbols(text)

    def test_manifest_cannot_lie_about_floor_maximum_loader_or_build_environment(self):
        abi, environment = linux_fixture()
        a.validate_claims(abi, environment)
        for field, value in (('minimum_supported', '2.34'), ('maximum_required', '2.30'), ('symbol_versions', []),
                ('symbol_versions', ['2.2.5', '2.34']), ('symbol_versions', ['2.31', '2.2.5']),
                ('interpreter', '/unapproved/loader'), ('needed', ['libcustom.so']), ('needed', ['libc.so.6', 'libc.so.6'])):
            bad = deepcopy(abi); bad[field] = value
            with self.subTest(field=field, value=value), self.assertRaises(a.AbiError): a.validate_claims(bad, environment)
        for field, value in (('kind', 'native'), ('policy_sha256', '0' * 64), ('build_image', {}), ('smoke_image', {})):
            bad = deepcopy(environment); bad[field] = value
            with self.assertRaises(a.AbiError): a.validate_claims(abi, bad)

    def test_wrong_image_id_is_rejected_before_any_compilation(self):
        with patch.object(a.subprocess, 'run'), patch.object(a, 'run', return_value=json.dumps([dict(Id='wrong', Architecture='amd64', Os='linux')]).encode()) as execute:
            with self.assertRaisesRegex(a.AbiError, 'content identity'): a.prepare()
            self.assertEqual(execute.call_count, 1)

    def test_wrong_installed_package_inventory_is_rejected(self):
        p = a.policy()
        outputs = []
        for name in ('build_image', 'smoke_image'):
            outputs += [json.dumps([dict(Id=p[name]['image_id'], Architecture='amd64', Os='linux')]).encode(), b'glibc 2.31\n']
        outputs.append(b'changed-package\t1.0\n')
        with patch.object(a.subprocess, 'run'), patch.object(a, 'run', side_effect=outputs), patch.object(a.os, 'getuid', return_value=1000, create=True), patch.object(a.os, 'getgid', return_value=1000, create=True):
            with self.assertRaisesRegex(a.AbiError, 'packages mismatch'): a.prepare()

    def test_compilation_has_no_network_and_receives_only_private_registry_and_readonly_source_toolchain(self):
        _, environment = linux_fixture()
        with tempfile.TemporaryDirectory() as t:
            root = Path(t); registry = root/'cargo/registry'; registry.mkdir(parents=True)
            (registry/'synthetic').write_bytes(b'cache')
            with patch.object(a.subprocess, 'run') as execute, patch.object(a.os, 'getuid', return_value=1000, create=True), patch.object(a.os, 'getgid', return_value=1000, create=True):
                a.compile_runner(environment, root/'source', root/'build', root/'cargo', root/'sysroot', 123)
            args = execute.call_args.args[0]
            self.assertIn('--read-only', args); self.assertIn('--cap-drop=ALL', args)
            self.assertEqual(args[args.index('--network')+1], 'none')
            self.assertIn('--locked', args); self.assertIn('--offline', args); self.assertIn('--no-default-features', args)
            self.assertIn('CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER=/usr/bin/gcc', args)
            self.assertIn(f'type=bind,src={root / "source"},dst=/nsl-source,readonly', args)
            self.assertIn(f'type=bind,src={root / "sysroot"},dst=/nsl-rust,readonly', args)
            self.assertEqual((root/'container-cargo/registry/synthetic').read_bytes(), b'cache')
            self.assertEqual(sorted(p.name for p in (root/'container-cargo').iterdir()), ['registry'])

    def test_actual_analysis_controls_interpreter_and_shared_libraries(self):
        _, environment = linux_fixture()
        for dynamic, program, expected in (
                ('(NEEDED) Shared library: [libc.so.6]', '[Requesting program interpreter: /lib64/ld-linux-x86-64.so.2]', True),
                ('(NEEDED) Shared library: [libcustom.so]', '[Requesting program interpreter: /lib64/ld-linux-x86-64.so.2]', False),
                ('(NEEDED) Shared library: [libc.so.6]', '[Requesting program interpreter: /custom/loader]', False)):
            outputs = [b'Name: GLIBC_2.31', dynamic.encode(), program.encode()]
            with patch.object(a, 'run', side_effect=outputs), patch.object(a.os, 'getuid', return_value=1000, create=True), patch.object(a.os, 'getgid', return_value=1000, create=True):
                if expected: self.assertEqual(a.analyze(environment, Path('binary'))['maximum_required'], '2.31')
                else:
                    with self.assertRaises(a.AbiError): a.analyze(environment, Path('binary'))


if __name__ == '__main__': unittest.main()
