from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock
from zipfile import ZipFile, ZipInfo
import sys
import zlib

from scripts import prepare_windows_tools as setup


class Reply(BytesIO):
    def __init__(self, data, status, headers):
        super().__init__(data)
        self.status = status
        self.headers = headers


class PortableToolTests(TestCase):
    def test_range_validation_and_bounded_reads(self):
        raw = b'abcde'
        with mock.patch.object(setup, 'request', return_value=Reply(raw, 206, {'Content-Range': 'bytes 1-5/7'})):
            self.assertEqual(setup.fetch_range('https://example.com/a', 1, 5, 7, ''), raw)
        for data, header in [(b'abcd', 'bytes 1-5/7'), (b'abcdef', 'bytes 1-5/7'), (raw, 'bytes 0-4/7')]:
            with self.subTest(data=data, header=header), mock.patch.object(
                setup, 'request', return_value=Reply(data, 206, {'Content-Range': header})
            ), self.assertRaises(ValueError):
                setup.fetch_range('https://example.com/a', 1, 5, 7, '')

    def test_whole_archive_fallback_requires_pin(self):
        raw = b'1234567'
        for pin in [sha256(raw).hexdigest(), '0' * 64]:
            with mock.patch.object(setup, 'request', return_value=Reply(raw, 200, {})):
                if pin.startswith('000'):
                    with self.assertRaises(ValueError):
                        setup.fetch_range('https://example.com/a', 1, 5, 7, pin)
                else:
                    self.assertEqual(setup.fetch_range('https://example.com/a', 1, 5, 7, pin), b'23456')

    def test_range_entries_require_exact_inflated_size_hash_and_end(self):
        data = b'publisher bytes'
        compressor = zlib.compressobj(wbits=-15)
        raw = compressor.compress(data) + compressor.flush()
        digest = sha256(data).hexdigest()
        self.assertEqual(setup.inflate(raw, len(data), digest), data)
        for payload, size, expected in [(raw, 2, digest), (raw, len(data), 'f'*64), (raw+b'?', len(data), digest)]:
            with self.subTest(size=size, expected=expected), self.assertRaises(ValueError):
                setup.inflate(payload, size, expected)

    def test_refuses_archive_path_or_link(self):
        for name, attrs in [('jre/../escape', 0), ('jre/C:/escape', 0), ('jre/evil\\name', 0),
                            ('jre/NUL.txt', 0), ('jre/file\x00hidden', 0), ('jre/mylink', 0o120777 << 16)]:
            with self.subTest(name=name), TemporaryDirectory() as tmp:
                root = Path(tmp)
                archive = BytesIO()
                # ZipInfo normalizes input on Windows. Inject the actual member
                # name in both ZIP headers to exercise the reader on every host.
                marker = 'x' * len(name)
                with ZipFile(archive, 'w') as z:
                    info = ZipInfo(marker)
                    info.external_attr = attrs
                    z.writestr(info, 'hello')
                raw = archive.getvalue()
                self.assertEqual(raw.count(marker.encode()), 2)
                input_zip = BytesIO(raw.replace(marker.encode(), name.encode()))
                with ZipFile(input_zip) as z, self.assertRaises(ValueError):
                    setup.extract_runtime(z, root, 'jre')
                self.assertEqual(list(root.iterdir()), [])

    def test_prepare_stages_and_skips_verified_repeat_and_refuses_dirty(self):
        files = {'adb.exe': b'adb', 'bin/java.exe': b'java'}
        def populate(target, name):
            file = target / name
            file.parent.mkdir(exist_ok=True)
            file.write_bytes(files[name])
        def digest(name):
            return sha256(name.encode() + b'\0' + sha256(files[name]).digest()).hexdigest()

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            adb = mock.Mock(side_effect=lambda path: populate(path, 'adb.exe'))
            java = mock.Mock(side_effect=ValueError('download failed'))
            tasks = [('platform-tools', digest('adb.exe'), adb), ('runtime', digest('bin/java.exe'), java)]
            with self.assertRaises(ValueError):
                setup.prepare(root, tasks)
            self.assertEqual(list(root.iterdir()), [])
            java.side_effect = lambda path: populate(path, 'bin/java.exe')
            setup.prepare(root, tasks)
            setup.prepare(root, tasks)
            self.assertEqual((adb.call_count, java.call_count), (2, 2))
            (root / 'runtime' / 'bin' / 'java.exe').write_bytes(b'changed')
            with self.assertRaises(ValueError):
                setup.prepare(root, tasks)
            self.assertEqual((adb.call_count, java.call_count), (2, 2))
            self.assertEqual((root / 'runtime' / 'bin' / 'java.exe').read_bytes(), b'changed')

    def test_pack_checks_both_binaries_and_rejects_extra_files_before_setup(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            lib = root / 'build-tools' / 'lib'
            lib.mkdir(parents=True)
            exe = lib.parent / 'aapt.exe'
            jar = lib / 'apksigner.jar'
            exe.write_bytes(b'aapt')
            jar.write_bytes(b'jar')
            digest = setup.tree_digest(lib.parent)
            with (mock.patch.object(setup, '__file__', str(root / 'prepare_windows_tools.py')),
                  mock.patch.object(setup, 'BUILD_TOOLS_TREE', digest),
                  mock.patch.object(sys, 'argv', ['prepare_windows_tools.py', '--yes']),
                  mock.patch.object(setup, 'prepare') as prepare):
                setup.main()
                prepare.assert_called_once()
                prepare.reset_mock()
                exe.write_bytes(b'changed')
                with self.assertRaises(ValueError):
                    setup.main()
                exe.write_bytes(b'aapt')
                extra = lib.parent / 'extra.dll'
                extra.write_bytes(b'other')
                with self.assertRaises(ValueError):
                    setup.main()
                extra.unlink()
                jar.unlink()
                with self.assertRaises(ValueError):
                    setup.main()
                prepare.assert_not_called()

    def test_stops_for_linked_tool_directory(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside = root / 'other'
            outside.mkdir()
            try:
                (root / 'runtime').symlink_to(outside, target_is_directory=True)
            except OSError as error:
                self.skipTest(str(error))
            fetch = mock.Mock()
            with self.assertRaises(ValueError):
                setup.prepare(root, [('runtime', '', fetch)])
            fetch.assert_not_called()
