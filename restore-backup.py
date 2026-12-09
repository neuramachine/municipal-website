"""Restore and verify a set of encrypted municipal website backup volumes."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import subprocess
import tarfile
import tempfile

FILE_LIST = '__backup_checks__/files.json'


def extract_data(stream, output):
    written = {}
    expected = None
    with tarfile.open(fileobj=stream, mode='r|') as archive:
        for member in archive:
            relative = PurePosixPath(member.name)
            if not member.isfile() or relative.is_absolute() or '..' in relative.parts:
                raise ValueError(f'Unexpected backup member {member.name}')
            source = archive.extractfile(member)
            if member.name == FILE_LIST:
                if expected is not None or member.size > 50_000_000:
                    raise ValueError('Invalid backup file list')
                expected = json.load(source)
                continue
            path = output / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            digest = hashlib.sha256()
            with path.open('xb') as target:
                for chunk in iter(lambda: source.read(4 * 1024 * 1024), b''):
                    target.write(chunk)
                    digest.update(chunk)
            written[member.name] = {
                'path': member.name, 'bytes': path.stat().st_size, 'sha256': digest.hexdigest(),
            }
    if expected is None or len(expected) != len(written):
        raise ValueError('The backup file list differs from the archive')
    if any(written.get(entry['path']) != entry for entry in expected):
        raise ValueError('A restored file failed checksum verification')
    return len(written)


def restore_volume(volume, identity, output, age, zstd):
    with subprocess.Popen(
        [str(age), '--decrypt', '-i', str(identity), str(volume)], stdout=subprocess.PIPE
    ) as decrypt:
        with subprocess.Popen([str(zstd), '-qdc'], stdin=decrypt.stdout, stdout=subprocess.PIPE) as decompress:
            decrypt.stdout.close()
            try:
                count = extract_data(decompress.stdout, output)
                for _ in iter(lambda: decompress.stdout.read(65536), b''):
                    pass
            except BaseException:
                decompress.terminate()
                decrypt.terminate()
                raise
            if decompress.wait() != 0 or decrypt.wait() != 0:
                raise ValueError(f'Unable to decrypt or decompress {volume.name}')
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('backup', type=Path, help='Downloaded folder with backup-manifest.json')
    parser.add_argument('destination', type=Path, help='New directory for the restored archive')
    parser.add_argument('--identity', required=True, type=Path, help='The separately stored age identity file')
    parser.add_argument('--age', default='age')
    parser.add_argument('--zstd', default='zstd')
    args = parser.parse_args()
    destination = args.destination.expanduser().absolute()
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    manifest = json.loads((args.backup/'backup-manifest.json').read_text())
    if manifest.get('format') != 'municipal-website-age-zstd-v1' or not manifest.get('volumes'):
        raise ValueError('Unknown or empty backup manifest')
    with tempfile.TemporaryDirectory(prefix=f'.{destination.name}-', dir=destination.parent) as temp:
        output = Path(temp) / 'data'
        output.mkdir(mode=0o700)
        for record in manifest['volumes']:
            name = record['name']
            if Path(name).name != name or not name.endswith('.tar.zst.age'):
                raise ValueError(f'Unexpected backup volume name {name}')
            volume = args.backup / name
            with volume.open('rb') as data:
                checksum = hashlib.file_digest(data, 'sha256').hexdigest()
            if checksum != record['sha256'] or volume.stat().st_size != record['bytes']:
                raise ValueError(f'Backup volume failed checksum verification: {name}')
            count = restore_volume(volume, args.identity, output, args.age, args.zstd)
            if count != record['files']:
                raise ValueError(f'Unexpected restored file count: {name}')
            print(f'Verified {count:,} files from {name}.', flush=True)
        output.rename(destination)
    print(f'Restored the municipal archive at {destination}.')


if __name__ == '__main__':
    main()
