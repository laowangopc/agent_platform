"""Archive an unchanged former checkout after the unified deployment has passed."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import zipfile

PROJECT = Path(__file__).resolve().parents[2]
VARIANT = PROJECT / 'variants/integration-mvp-20261102'
SOURCE = VARIANT / 'src'
EVIDENCE = PROJECT / 'development/unification-20261103'
EXCLUDED = {'.git', 'node_modules', 'target', 'dist', '__pycache__', '.pytest_cache', '.venv', 'venv'}


def main():
    gate = json.loads((EVIDENCE / 'UNIFIED_GATE.json').read_text(encoding='utf-8'))
    final = json.loads((EVIDENCE / 'RUNTIME_ACCEPTANCE.json').read_text(encoding='utf-8'))
    if not (gate.get('sourceComplete') is True and gate.get('testsPassed') is True and final.get('passed') is True
            and final.get('sourceSha256') == gate.get('sourceSha256')):
        raise ValueError('Retirement requires completed regression and deployed runtime acceptance')
    if not SOURCE.is_dir() or SOURCE.is_symlink() or SOURCE.resolve().parent != VARIANT.resolve():
        raise ValueError('Unexpected old checkout path')
    if SOURCE.resolve() == (PROJECT / 'platform').resolve():
        raise ValueError('Cannot retire the canonical source')
    state = subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=no'], cwd=SOURCE)
    if state.strip():
        raise ValueError('Old tracked edits need preservation before retirement')
    if not (EVIDENCE / 'integration-mvp-history.bundle').is_file():
        raise ValueError('Missing old Git history bundle')
    archive = EVIDENCE / 'retired-mvp-source.zip'
    if archive.exists():
        raise FileExistsError('Keep prior archive; never overwrite')
    files = []
    for parent, dirs, names in os.walk(SOURCE, followlinks=False):
        dirs[:] = sorted(name for name in dirs if name not in EXCLUDED)
        for file in [Path(parent), *(Path(parent) / name for name in dirs)]:
            if file.is_symlink() or getattr(file.lstat(), 'st_file_attributes', 0) & 0x400:
                raise ValueError('Linked checkout input requires review')
        for name in sorted(names):
            path = Path(parent) / name
            if path.suffix in {'.pyc', '.log', '.partial', '.tsbuildinfo'}:
                continue
            if path.is_symlink() or getattr(path.lstat(), 'st_file_attributes', 0) & 0x400:
                raise ValueError('Linked source input requires review')
            files.append((path, path.relative_to(SOURCE).as_posix(), hashlib.sha256(path.read_bytes()).hexdigest()))
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as output:
        for path, relative, _ in files:
            output.write(path, relative)
    with zipfile.ZipFile(archive) as saved:
        if saved.testzip() is not None or set(saved.namelist()) != {item[1] for item in files}:
            raise ValueError('Archive integrity check failed')
        for _, relative, checksum in files:
            if hashlib.sha256(saved.read(relative)).hexdigest() != checksum:
                raise ValueError('Archive file differs from old source')
    record = {'oldSource': str(SOURCE.resolve()), 'canonicalSource': str((PROJECT / 'platform').resolve()),
              'archive': str(archive), 'archiveSha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
              'fileCount': len(files), 'files': [{'path': relative, 'sha256': checksum} for _, relative, checksum in files],
              'archiveVerified': True, 'sourceRemovalAuthorized': True, 'sourceRemoved': False}
    (EVIDENCE / 'RETIRED_SOURCE.json').write_text(json.dumps(record, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps({key: value for key, value in record.items() if key != 'files'}, ensure_ascii=False))
    # Deliberately leave removal to a resolved-path native PowerShell operation.


if __name__ == '__main__':
    main()
