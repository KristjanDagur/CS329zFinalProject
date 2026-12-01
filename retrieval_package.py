"""Package the frozen follow-up's traces and verify every archived member."""
import hashlib
import io
import os
import re
import tarfile

import intent_probe as intent
import retrieval_probe as retrieval


def filing_paths():
    root = intent.ROOT
    paths = {
        p.relative_to(root).as_posix(): p for p in retrieval.RUNS.rglob('*')
        if p.is_file() and p.suffix == '.json' and not p.name.startswith('allowance-')
    }
    return dict(sorted(paths.items()))


def package():
    root = intent.ROOT
    evidence = root / 'retrieval_evidence.json'
    if not evidence.exists():
        raise RuntimeError('Run the complete offline analysis before packaging.')
    archive_path = root / 'retrieval_runs.tar.xz'
    paths = filing_paths()
    if not paths:
        raise RuntimeError('No run records found.')
    key = os.environ.get('OPENROUTER_API_KEY', '').encode()
    credential_pattern = re.compile(rb'sk-or-v1-[a-zA-Z0-9]{32,}')

    def checked(path):
        data = path.read_bytes()
        if (key and key in data) or credential_pattern.search(data):
            raise RuntimeError(f'Credential pattern found in {path.name}.')
        return data

    if not archive_path.exists():
        staging = archive_path.with_suffix('.tmp')
        with tarfile.open(staging, 'w:xz', preset=3) as archive:
            for name, path in paths.items():
                data = checked(path)
                header = tarfile.TarInfo(name)
                header.size = len(data)
                header.mode = 0o644
                archive.addfile(header, io.BytesIO(data))
        staging.rename(archive_path)

    seen = set()
    with tarfile.open(archive_path, 'r:xz') as archive:
        for item in archive:
            if not item.isfile() or item.name not in paths or item.name in seen:
                raise RuntimeError(f'Unexpected archive member {item.name}.')
            if archive.extractfile(item).read() != checked(paths[item.name]):
                raise RuntimeError(f'Archive bytes differ for {item.name}.')
            seen.add(item.name)
    if seen != set(paths):
        raise RuntimeError('Archive is missing records.')
    with archive_path.open('rb') as stream:
        sha256 = hashlib.file_digest(stream, 'sha256').hexdigest()
    manifest = dict(file=archive_path.name, bytes=archive_path.stat().st_size, sha256=sha256,
                    files=len(seen), evidence_sha256=intent.digest(evidence.read_bytes()))
    intent.dump(root / 'retrieval_archive.json', manifest)
    print(manifest)


if __name__ == '__main__':
    package()
