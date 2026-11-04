"""Export a hash-verified source bundle without runtime credentials or caches."""
from __future__ import annotations
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import stat
import zipfile

ROOT = Path(__file__).resolve().parents[1]
EXCLUDE = {'.git', 'target', 'node_modules', 'dist', '.venv', 'venv', '__pycache__',
           '.pytest_cache', '.playwright-cli', 'output', 'cache', 'data', 'evidence'}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def normal(path):
    info = path.lstat()
    if path.is_symlink() or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError('Linked/reparse input requires explicit review: ' + str(path))
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(ROOT):
        raise ValueError('Source input escapes the verified root')
    return resolved


def inputs():
    for directory, names, files in os.walk(ROOT, followlinks=False):
        normal(Path(directory))
        names[:] = sorted(n for n in names if n.casefold() not in EXCLUDE)
        for name in sorted(files):
            folded = name.casefold()
            stem, extension = os.path.splitext(folded)
            if (folded in {'credentials', 'secrets', '.netrc', 'id_rsa', 'id_dsa', 'id_ecdsa', 'id_ed25519', 'id_ecdsa_sk', 'id_ed25519_sk'} or
                stem in {'local-launch', 'credentials', 'credential', 'secrets', 'secret'} and
                extension in {'.json', '.json5', '.yaml', '.yml', '.toml', '.ini', '.conf', '.properties', '.xml', '.txt'}):
                raise ValueError('Runtime credential file cannot enter source release: ' + str(Path(directory, name)))
            if (folded.startswith('.env') and folded != '.env.example' or
                folded.endswith(('.pyc', '.tsbuildinfo', '.log', '.partial', '.pem', '.key', '.pfx', '.p12', '.p8', '.jks', '.keystore'))):
                continue
            path = normal(Path(directory, name))
            yield path.relative_to(ROOT).as_posix(), path.read_bytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, help='A new zip outside the source root')
    parser.add_argument('--version', default='1.0.0')
    args = parser.parse_args()
    destination = Path(args.output).expanduser().absolute()
    if destination.exists() or destination.is_symlink() or destination.resolve().is_relative_to(ROOT):
        parser.error('Output must be a new file outside source')
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.parent.resolve() != destination.parent:
        parser.error('Review linked output parent before export')
    manifest = {'version': args.version, 'kind': 'SOURCE_RELEASE', 'createdAt': datetime.now(timezone.utc).isoformat(),
                'classification': 'IMPLEMENTATION_NOT_CUSTOMER_ACCEPTANCE', 'files': {},
                'runtimeIncluded': False, 'imagesIncluded': False, 'legalClearance': False,
                'dependencyDefinitions': ['core/pom.xml', 'semantic/pom.xml', 'worker/uv.lock', 'worker/requirements.lock', 'studio/package-lock.json']}
    with destination.open('xb') as target:
        with zipfile.ZipFile(target, 'w', zipfile.ZIP_DEFLATED) as archive:
            for relative, data in inputs():
                if (relative.lower().endswith(('.md', '.json', '.yaml', '.yml', '.py', '.ts', '.tsx', '.html', '.xml', '.css', '.sh', '.toml', '.lock', '.txt', '.java', '.sql', '.properties', '.ps1', '.conf', '.ini', '.svg', '.ttl', '.owl', '.rq', '.sparql', '.dmn'))
                        or relative.lower().endswith(('.rego', '.template'))
                        or Path(relative).name.lower() in {'dockerfile', '.gitignore', '.dockerignore', '.env.example'}):
                    data.decode('utf-8-sig', errors='strict')
                archive.writestr(relative, data)
                manifest['files'][relative] = {'sha256': sha(data), 'size': len(data)}
            archive.writestr('release-manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2).encode('utf-8'))
    with zipfile.ZipFile(destination) as archive:
        if archive.testzip():
            raise ValueError('Archive CRC validation failed')
        for relative, record in manifest['files'].items():
            if sha(archive.read(relative)) != record['sha256']:
                raise ValueError('Archive readback digest mismatch: ' + relative)
    with destination.open('rb') as stream:
        checksum = hashlib.file_digest(stream, 'sha256').hexdigest()
    receipt = {'file': str(destination), 'sha256': checksum, 'size': destination.stat().st_size,
               'sourceFiles': len(manifest['files']), 'archiveReadback': 'VERIFIED', 'formalArchive': 'PENDING'}
    destination.with_suffix('.receipt.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(receipt, ensure_ascii=False))


if __name__ == '__main__':
    main()
