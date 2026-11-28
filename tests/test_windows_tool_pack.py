import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from scripts import package_windows_tools as pack


class WindowsToolPackTests(TestCase):
    def test_unknown_build_tools_never_replaces_output(self):
        with TemporaryDirectory() as temp:
            source = Path(temp, "upstream.zip")
            target = Path(temp, "pack.zip")
            source.write_bytes(b"unverified input")
            target.write_bytes(b"existing")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                pack.build(source, target)
            self.assertEqual(target.read_bytes(), b"existing")

    def test_zip_contains_only_named_files_and_reproducible_hashes(self):
        with TemporaryDirectory() as temp:
            archive = Path(temp, "pack.zip")
            files = {"licenses/NOTICE.txt": b"attribution", "build-tools/aapt.exe": b"sample"}
            pack.write_archive(archive, files)
            first = archive.read_bytes()
            pack.write_archive(archive, dict(reversed(list(files.items()))))
            self.assertEqual(archive.read_bytes(), first)
            with ZipFile(archive) as z:
                self.assertEqual(sorted(z.namelist()), sorted([*files, "SHA256SUMS"]))
                for name, data in files.items():
                    self.assertEqual(z.read(name), data)
                    self.assertIn(f"{hashlib.sha256(data).hexdigest()}  {name}\n",
                                  z.read("SHA256SUMS").decode())
