"""Build the optional Windows tools ZIP from verified Google Build-Tools and project sources."""
import argparse
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
COMPANION = ROOT / "companion/windows-tools"
GOOGLE_ARCHIVE_SHA256 = "aa1095cb14d83e483818a748a2c06faaeb8e601561b06a356a119a1b2ca280d3"
UPSTREAM_FILES = {
    "android-16/aapt.exe": "build-tools/aapt.exe",
    "android-16/lib/apksigner.jar": "build-tools/lib/apksigner.jar",
    "android-16/NOTICE.txt": "licenses/google-build-tools-NOTICE.txt",
}
LICENSE_FILES = (
    "licenses/aapt-NOTICE.txt",
    "licenses/apksig-LICENSE.txt",
    "licenses/conscrypt/LICENSE.txt",
    "licenses/conscrypt/NOTICE.txt",
    "licenses/conscrypt/licenses/LICENSE.harmony.txt",
    "licenses/conscrypt/licenses/LICENSE.netty.txt",
)


def write_archive(output, files):
    sums = "".join(f"{hashlib.sha256(files[name]).hexdigest()}  {name}\n" for name in sorted(files))
    entries = {**files, "SHA256SUMS": sums.encode("ascii")}
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temp:
        staged = Path(temp, "pack.zip")
        with ZipFile(staged, "w") as target:
            for name in sorted(entries):
                info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.create_system = 3
                info.external_attr = 0o100644 << 16
                target.writestr(info, entries[name], compress_type=ZIP_DEFLATED, compresslevel=9)
        os.replace(staged, output)


def build(source, output):
    with source.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != GOOGLE_ARCHIVE_SHA256:
            raise ValueError("Build-Tools ZIP SHA-256 does not match Google's Windows 36.0.0 archive.")
        stream.seek(0)
        with ZipFile(stream) as archive:
            files = {name: archive.read(original) for original, name in UPSTREAM_FILES.items()}
    for name in (*LICENSE_FILES, "README.txt", "prepare-windows-tools.cmd"):
        content = (COMPANION / name).read_text(encoding="utf-8")
        if name.endswith(".cmd"):
            content = content.replace("\n", "\r\n")
        files[name] = content.encode("utf-8")
    files["prepare_windows_tools.py"] = (ROOT / "scripts/prepare_windows_tools.py").read_text(encoding="utf-8").encode("utf-8")
    files["licenses/fire-tools-LICENSE.txt"] = (ROOT / "LICENSE").read_text(encoding="utf-8").encode("utf-8")
    write_archive(output, files)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build_tools_zip", type=Path, help="Original build-tools_r36_windows.zip from Google")
    parser.add_argument("output", type=Path, help="Destination for the optional tools ZIP")
    args = parser.parse_args()
    build(args.build_tools_zip, args.output)
