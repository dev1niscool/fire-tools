"""Fetch the pinned Windows x64 ADB tools and portable Java runtime beside Fire Tools' tool pack."""

import argparse
import hashlib
import io
import ntpath
import os
from pathlib import Path, PureWindowsPath
import platform
import shutil
import stat
import sys
import tempfile
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zipfile import BadZipFile, ZipFile
import zlib


# Exact contents of the released build-tools directory (see file_set_digest).
BUILD_TOOLS_TREE = 'e3daed5b729aedc0abcd4f9fa1e69c1681e809203b771932384b6fd09382a54f'
GOOGLE_URL = 'https://dl.google.com/android/repository/platform-tools_r37.0.3-win.zip'
GOOGLE_SIZE = 8_188_601
GOOGLE_SHA256 = '89d108360a3bf2924d3bea837239edaccc22fd6ff5befd3787c4348a9fe4f09d'
# Name, offset of raw DEFLATE data, compressed bytes, extracted bytes, SHA-256.
ADB_FILES = (
    ('adb.exe', 97, 4_105_525, 8_659_608, 'bae5ce98846b19caa74a34900850caa8b21d01976932b2ad83baeb5de5651aee'),
    ('AdbWinApi.dll', 4_105_680, 57_212, 108_184, 'ed20abfb8b423029a2278d3947c1a1235774afd1b0e0e08405591e6f1d237a49'),
    ('AdbWinUsbApi.dll', 4_162_953, 40_278, 73_368, 'ac658211ac7991ce581f4f2efff86358abdca8eb1bc0f38d7686cbf4215f7c1f'),
)
JAVA_URL = ('https://github.com/adoptium/temurin21-binaries/releases/download/jdk-21.0.13.1%2B2/'
            'OpenJDK21U-jre_x64_windows_hotspot_21.0.13.1_2.zip')
JAVA_SIZE = 49_108_427
JAVA_SHA256 = 'e15ee1e54a5a3b38027a09cedfa87bc3348d7dd3ce50866dd3d9671d7fffc6c1'
JAVA_ROOT = 'jdk-21.0.13.1+2-jre'
JAVA_TREE = '7d9c64319a8ddf1c08856b7758271cf89c41dd9d45665b2851812035d302f4a3'


class PublisherRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parts = urlsplit(newurl)
        trusted = {'dl.google.com', 'github.com', 'release-assets.githubusercontent.com', 'objects.githubusercontent.com'}
        if parts.scheme != 'https' or parts.hostname not in trusted or parts.username or parts.port not in (None, 443):
            raise ValueError('Publisher download redirected outside its approved HTTPS hosts.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def request(url, headers):
    return build_opener(PublisherRedirect()).open(Request(url, headers=headers), timeout=45)


def read_exact(response, size):
    data = response.read(size + 1)
    if len(data) != size:
        raise ValueError('The download length differs from the published file.')
    return data


def check_hash(data, expected):
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('Download SHA-256 verification failed.')


def fetch_range(url, start, end, size, sha256):
    with request(url, {'Range': f'bytes={start}-{end}', 'Accept-Encoding': 'identity'}) as response:
        if response.status == 206 and response.headers.get('Content-Range') == f'bytes {start}-{end}/{size}':
            return read_exact(response, end - start + 1)
        if response.status == 200:
            data = read_exact(response, size)
            check_hash(data, sha256)
            return data[start:end + 1]
        raise ValueError('Google returned an unexpected archive range.')


def inflate(raw, size, expected):
    decoder = zlib.decompressobj(-15)
    data = decoder.decompress(raw, size + 1)
    if len(data) != size or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
        raise ValueError('The compressed ADB member did not match its published size or structure.')
    check_hash(data, expected)
    return data


def fetch_adb(target):
    start = ADB_FILES[0][1]
    end = ADB_FILES[-1][1] + ADB_FILES[-1][2] - 1
    data = fetch_range(GOOGLE_URL, start, end, GOOGLE_SIZE, GOOGLE_SHA256)
    for name, offset, length, size, digest in ADB_FILES:
        index = offset - start
        (target / name).write_bytes(inflate(data[index:index+length], size, digest))


def reserved_windows_name(name):
    # Python 3.13 added ntpath.isreserved and deprecated PureWindowsPath.is_reserved.
    if hasattr(ntpath, 'isreserved'):
        return ntpath.isreserved(name)
    return PureWindowsPath(name).is_reserved()


def extract_runtime(archive, target, root):
    for entry in archive.infolist():
        if entry.orig_filename != entry.filename:
            raise ValueError('Unexpected normalized member name in the Java archive.')
        parts = entry.filename.rstrip('/').split('/')
        if parts == [root] and entry.is_dir():
            continue
        mode = stat.S_IFMT(entry.external_attr >> 16)
        if (parts[0] != root or len(parts) < 2 or mode not in (0, stat.S_IFREG, stat.S_IFDIR)
                or any(part in ('', '.', '..') or part.endswith((' ', '.')) or reserved_windows_name(part)
                       or any(ch in part for ch in '\\:<>"|?*') for part in parts[1:])):
            raise ValueError('Unexpected file or path in the Java archive.')
        path = target.joinpath(*parts[1:])
        if entry.is_dir():
            path.mkdir(parents=True, exist_ok=True)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(entry) as source, path.open('xb') as out:
            shutil.copyfileobj(source, out)


def fetch_java(target):
    with request(JAVA_URL, {'Accept-Encoding': 'identity'}) as response:
        if response.status != 200:
            raise ValueError('Java runtime download failed.')
        data = read_exact(response, JAVA_SIZE)
    check_hash(data, JAVA_SHA256)
    with ZipFile(io.BytesIO(data)) as archive:
        extract_runtime(archive, target, JAVA_ROOT)


def linked(path):
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def file_set_digest(files):
    result = hashlib.sha256()
    for name, digest in sorted(files):
        result.update(name.encode('utf-8') + b'\0' + digest)
    return result.hexdigest()


def tree_digest(root):
    if linked(root) or not root.is_dir():
        raise ValueError(f'Expected an ordinary directory for {root.name}.')
    entries = []

    def raise_error(error):
        raise error

    for directory, directories, files in os.walk(root, onerror=raise_error):
        for name in directories + files:
            member = Path(directory) / name
            if linked(member):
                raise ValueError(f'Unexpected link inside {root.name}.')
        for name in files:
            member = Path(directory) / name
            if not member.is_file():
                raise ValueError(f'Unexpected special file inside {root.name}.')
            with member.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').digest()
            entries.append((member.relative_to(root).as_posix(), digest))
    return file_set_digest(entries)


def prepare(root, tasks):
    if '..' in root.parts or not root.is_dir() or any(linked(p) for p in (root, *root.parents)):
        raise ValueError('Choose an existing plain folder without links or junctions.')
    missing = []
    for name, expected, fetch in tasks:
        target = root / name
        if os.path.lexists(target):
            if tree_digest(target) != expected:
                raise ValueError(f'{name} already exists with different files. Choose a fresh tool-pack folder.')
        else:
            missing.append((name, expected, fetch))
    if not missing:
        return
    with tempfile.TemporaryDirectory(prefix='.fire-tools-', dir=root) as temp:
        for name, expected, fetch in missing:
            print(f'Preparing {name}...', flush=True)
            stage = Path(temp) / name
            stage.mkdir()
            fetch(stage)
            if tree_digest(stage) != expected:
                raise ValueError(f'Extracted {name} did not pass SHA-256 verification.')
        for name, expected, _ in missing:
            target = root / name
            if os.path.lexists(target):
                if tree_digest(target) == expected:
                    continue
                raise ValueError(f'{name} appeared during setup. Review the folder and retry.')
            (Path(temp) / name).rename(target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, help='Existing tool-pack directory (required when running from source)')
    parser.add_argument('--yes', action='store_true', help='Download without the interactive prompt')
    args = parser.parse_args()
    script_dir = Path(__file__).absolute().parent
    from_source = script_dir.name == 'scripts' and (script_dir.parent / 'open_fire_toolkit/__init__.py').is_file()
    root = args.output.absolute() if args.output else script_dir
    if from_source and not args.output:
        parser.error('Specify --output when running from the source tree.')
    if not from_source and root != script_dir:
        parser.error('Extract the complete pack into the destination folder and run setup there.')
    if not from_source or os.path.lexists(root / 'build-tools'):
        tools = root / 'build-tools'
        if not os.path.lexists(tools) or tree_digest(tools) != BUILD_TOOLS_TREE:
            raise ValueError('The packaged Build-Tools files are missing or changed. Extract a fresh verified copy.')
    if os.name == 'nt' and platform.machine().upper() not in ('AMD64', 'X86_64'):
        parser.error('This portable tool pack targets Windows x64.')
    print('This setup downloads three Google ADB files and the Eclipse Temurin 21 Windows x64 runtime.\n'
          f'Destination: {root}\nGoogle SDK terms: https://developer.android.com/studio/terms\n'
          'Temurin licenses: https://adoptium.net/about/faq/')
    if not args.yes and input('Continue? [y/N] ').strip().lower() not in ('y', 'yes'):
        return
    adb_tree = file_set_digest((row[0], bytes.fromhex(row[4])) for row in ADB_FILES)
    prepare(root, [('platform-tools', adb_tree, fetch_adb), ('runtime', JAVA_TREE, fetch_java)])
    print('Verified ADB and Java.')
    if not from_source or (root / 'build-tools').is_dir():
        print('In Fire Tools, open Connection > Choose Windows tools folder and select this folder.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, BadZipFile, zlib.error, EOFError, URLError) as error:
        sys.exit(f'Setup stopped: {error}')
