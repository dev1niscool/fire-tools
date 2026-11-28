#!/usr/bin/env python3
"""Reproduce the optional Windows Java launcher reference ZIP from publisher files."""

import argparse
import gzip
import hashlib
import shutil
import tarfile
import tempfile
import urllib.request
import zipfile
import zlib
from pathlib import Path

STUDIO_PATH = '/android/studio/ide-zips/2026.2.2.11/android-studio-rabbit2-patch3-windows.zip'
STUDIO_URL = 'https://dl.google.com' + STUDIO_PATH
STUDIO_SIZE = 1546661371
STUDIO_HASH = '56a077b4a48ae5029fb952962e68aa0139756fc23d83e74053bbe8595bdc9ab7'
SOURCE_REVISION = '246094b862b40951e55083d6757384b26269f37a'
SOURCE_URL = ('https://android.googlesource.com/platform/external/jetbrains/JetBrainsRuntime/'
              '+archive/' + SOURCE_REVISION + '.tar.gz')
SOURCE_DOWNLOAD_LIMIT = 155 * 1024 * 1024
# Verified against Git tree 9cd379dbce3ccc7fa7259efa27fbdcfcc96733f9 at SOURCE_REVISION.
SOURCE_HASH = '8f4f7aff087751657d81a14f80df92a0f464dc3f59139920f9db91d914067d51'
ARCHIVE_HASH = 'f764af32447128735ec013d13fa7e3b6400b634a4e8a35c9d4b77cfb14982a03'

# Member under android-studio/jbr, raw DEFLATE byte offset and length in the
# fixed Studio distribution, size after inflation, SHA-256 after inflation.
MEMBERS = (
    ('bin/java.exe', 5757048, 17034, 33432, '639484f12a34c2942fe7341fd48d3b2ab27e911bb380ad911144f248cbd3dc78'),
    ('legal/java.base/ADDITIONAL_LICENSE_INFO', 13812195, 958, 2114, 'a69bce275ba7a3570af6579cb0f55682cd75fedfcd49e0e8e9022270c447c916'),
    ('legal/java.base/ASSEMBLY_EXCEPTION', 13814067, 741, 1514, '75292f03bf23d3db7c985aecc191029b93883200721ed23ed34a2e601463df33'),
    ('legal/java.base/LICENSE', 13821081, 7191, 19274, '4b9abebc4338048a7c2dc184e9f800deb349366bdf28eb23c2677a77b4c87726'),
    ('legal/java.base/README.JAVASE', 13834152, 204, 329, '924088f1c5c3340acf1470a0f41587f47f3aff91f6ea0f8f791826787e13e708'),
    ('legal/java.base/aes.md', 13813224, 760, 1444, '45c6d4da48325edfbff3dcf71c704e504c057904435ed23c6d57046d551eb69d'),
    ('legal/java.base/c-libutl.md', 13814884, 806, 1556, 'bef40679922d6fdfb7e4ddb223ad6722300f6054ba737bbf6188d60fcec517f9'),
    ('legal/java.base/cldr.md', 13815762, 3639, 8790, '472e341c36efc1136860ed7a6461a2af4a53ae95d55d1126726340f5ba62b06a'),
    ('legal/java.base/icu.md', 13819472, 1537, 4147, 'be23ad20a8231d2241b37fcf401548febd8597de8373f89268882020cb7c8818'),
    ('legal/java.base/public_suffix.md', 13828353, 5721, 17783, '861de1e4992a7d28f1de25c73cd50d26a94779ebd749c0643fecfa56442c3429'),
    ('legal/java.base/siphash.md', 13834431, 3351, 8256, '5a792b5a74ad2a5f3d6a7ad8b7a841116e58a772c18bc6e392320a365b222c76'),
    ('legal/java.base/unicode.md', 13837857, 5209, 15098, '5194d6760f2e7eccc07804196cc619f84e730fa9d10c0529b71416186f4d12dc'),
    ('legal/java.base/wepoll.md', 13843140, 780, 1454, '3ac2992770080453b98c42afa807ba4b2c1738ef756b92a55c645f55e7df48f0'),
    ('legal/java.base/zlib.md', 13843992, 550, 1010, 'c9c70c36a1f0325e8788771906202d42ba6ab4205caca44ec0f665707e83226b'),
    ('release', 3637512, 510, 1054, '94192d3dcee0b0174af62ceb9776fe24e0a1a43c437a80e12c50402b86c8435a'),
)


def download(url, path, max_size, expected=None):
    digest = hashlib.sha256()
    total = 0
    with urllib.request.urlopen(url, timeout=120) as response, path.open('xb') as output:
        while chunk := response.read(1024 * 1024):
            total += len(chunk)
            if total > max_size:
                raise ValueError('Publisher download exceeds the expected size: ' + url)
            digest.update(chunk)
            output.write(chunk)
    if expected and (total != max_size or digest.hexdigest() != expected):
        raise ValueError('Publisher download size or SHA-256 mismatch: ' + url)


def studio_members(directory):
    result = {}
    try:
        # Three short ranges cover the launcher, runtime metadata and clustered notices.
        for prefix in ('bin/', 'legal/', 'release'):
            group = [row for row in MEMBERS if row[0].startswith(prefix)]
            start = min(offset for _, offset, _, _, _ in group)
            end = max(offset + length for _, offset, length, _, _ in group) - 1
            span = f'{start}-{end}'
            request = urllib.request.Request(
                STUDIO_URL + '?range=' + span,
                headers={'Range': 'bytes=' + span, 'Accept-Encoding': 'identity'},
            )
            with urllib.request.urlopen(request, timeout=60) as response:
                if response.status != 206 or response.headers.get('Content-Range') != f'bytes {span}/{STUDIO_SIZE}':
                    raise OSError('Publisher did not return the requested Studio archive byte range.')
                compressed = response.read(end - start + 2)
                if len(compressed) != end - start + 1:
                    raise OSError('Incomplete Studio archive byte range.')
            for name, offset, length, size, _ in group:
                pos = offset - start
                inflater = zlib.decompressobj(-zlib.MAX_WBITS)
                result[name] = inflater.decompress(compressed[pos:pos + length], size + 1)
                if not inflater.eof or inflater.unused_data:
                    raise ValueError('Invalid Studio member stream: ' + name)
    except OSError:
        # Some CDNs or proxies do not serve ranges. Use the release feed's other
        # publisher URL, verify the complete ZIP, and still check every member below.
        archive = directory / 'android-studio.zip'
        download('https://edgedl.me.gvt1.com' + STUDIO_PATH, archive, STUDIO_SIZE, STUDIO_HASH)
        with zipfile.ZipFile(archive) as studio:
            result = {name: studio.read('android-studio/jbr/' + name) for name, *_ in MEMBERS}
    for name, _, _, size, expected in MEMBERS:
        if len(result[name]) != size or hashlib.sha256(result[name]).hexdigest() != expected:
            raise ValueError('Studio member size or SHA-256 mismatch: ' + name)
    return result


def normalize_source(raw, destination):
    # Gitiles includes a different time for each requested tar entry. Git
    # records only file contents, executable bits, symlink targets and paths.
    # Preserve those in the publisher's Git tree order for a reproducible ZIP.
    count = 0
    size = 0
    with tarfile.open(raw, 'r|gz') as inputs, destination.open('xb') as output:
        with gzip.GzipFile(filename='', fileobj=output, mode='wb', compresslevel=6, mtime=0) as gzip_stream:
            with tarfile.open(fileobj=gzip_stream, mode='w|', format=tarfile.PAX_FORMAT) as archive:
                for original in inputs:
                    if original.isdir():
                        continue
                    if not original.isfile() and not original.issym():
                        raise ValueError('Unexpected entry in the OpenJDK source archive.')
                    count += 1
                    size += original.size
                    if count > 70859 or size > 2 * 1024**3:
                        raise ValueError('OpenJDK source tree exceeds expected limits.')
                    if original.name.startswith('/') or '..' in original.name.split('/'):
                        raise ValueError('Unsafe path in the OpenJDK source tree.')
                    item = tarfile.TarInfo(original.name)
                    if original.issym():
                        item.type = tarfile.SYMTYPE
                        item.mode = 0o777
                        item.linkname = original.linkname
                        archive.addfile(item)
                    else:
                        item.size = original.size
                        item.mode = 0o755 if original.mode & 0o111 else 0o644
                        archive.addfile(item, inputs.extractfile(original))
    if count != 70859:
        raise ValueError('Incomplete OpenJDK source tree.')


def entry(name, compression=zipfile.ZIP_DEFLATED):
    member = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
    member.create_system = 3
    member.external_attr = 0o100644 << 16
    member.compress_type = compression
    return member


def build(destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        work = Path(temp)
        members = studio_members(work)
        readme = Path(__file__).resolve().parents[1] / 'companion/windows-tools/java-reference-README.md'
        members['README.md'] = readme.read_text(encoding='utf-8').encode('utf-8')
        source_name = 'jbr-' + SOURCE_REVISION[:12] + '-source.tar.gz'
        source = work / source_name
        raw_source = work / 'gitiles.tar.gz'
        download(SOURCE_URL, raw_source, SOURCE_DOWNLOAD_LIMIT)
        normalize_source(raw_source, source)
        with source.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != SOURCE_HASH:
                raise ValueError('Normalized JBR source differs from the verified publisher tree.')
        staged = work / 'reference.zip'
        with zipfile.ZipFile(staged, 'w') as archive:
            sums = []
            for name, data in sorted(members.items()):
                archive.writestr(entry(name), data)
                sums.append(hashlib.sha256(data).hexdigest() + '  ' + name)
            name = 'source/' + source_name
            with source.open('rb') as stream, archive.open(entry(name, zipfile.ZIP_STORED), 'w') as out:
                shutil.copyfileobj(stream, out, length=1024 * 1024)
            sums.append(SOURCE_HASH + '  ' + name)
            archive.writestr(entry('SHA256SUMS'), ('\n'.join(sums) + '\n').encode('ascii'))
        with staged.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != ARCHIVE_HASH:
                raise ValueError('Generated reference ZIP does not match its published SHA-256.')
        staged.replace(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    build(args.destination)
    print(ARCHIVE_HASH, args.destination, sep='  ')


if __name__ == '__main__':
    main()
