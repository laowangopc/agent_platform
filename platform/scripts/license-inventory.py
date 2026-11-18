#!/usr/bin/env python3
"""Collect exact resolved artifacts, hashes, declared licenses and notices; not legal clearance."""
from __future__ import annotations
import argparse
import base64
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import tomllib
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
NS = {'m': 'http://maven.apache.org/POM/4.0.0'}

def sha(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()

def command(argv, cwd, output):
    process = subprocess.run([str(x) for x in argv], cwd=cwd, capture_output=True)
    output.write_bytes(process.stdout + process.stderr)
    return process.returncode == 0

def pom_licenses(path, repo, visited=None):
    visited = set() if visited is None else visited
    if path in visited or not path.is_file():
        return [], 'MISSING_POM'
    visited.add(path)
    element = ET.parse(path).getroot()
    found = []
    for license in element.findall('m:licenses/m:license', NS):
        found.append({'name': license.findtext('m:name', '', NS), 'url': license.findtext('m:url', '', NS), 'sourcePom': str(path)})
    if found:
        return found, 'DECLARED'
    parent = element.find('m:parent', NS)
    if parent is not None:
        group = parent.findtext('m:groupId', '', NS)
        artifact = parent.findtext('m:artifactId', '', NS)
        version = parent.findtext('m:version', '', NS)
        if all((group, artifact, version)) and '$' not in group + artifact + version:
            result, status = pom_licenses(repo / group.replace('.', '/') / artifact / version / (artifact + '-' + version + '.pom'), repo, visited)
            return result, 'INHERITED_' + status
    return [], 'UNDECLARED_PENDING_REVIEW'

def copy_jar_notices(archive, destination):
    files = []
    for index, member in enumerate(archive.infolist()):
        basename = Path(member.filename).name
        if member.file_size <= 2_000_000 and re.match(r'(?i)^(LICENSE|NOTICE|COPYING|COPYRIGHT|DEPENDENCIES)([._-].*)?$', basename):
            filename = str(index) + '-' + re.sub(r'[^a-zA-Z0-9._-]', '_', basename)
            (destination / filename).write_bytes(archive.read(member))
            files.append(filename)
    return files

def cache_coordinate(path, repo):
    """Coordinates come from the exact hash-matched repository path, never a guessed filename."""
    try:
        relative = path.resolve().relative_to(repo.resolve())
    except ValueError:
        return None
    if len(relative.parts) < 4:
        return None
    group, artifact, version = '.'.join(relative.parts[:-3]), relative.parts[-3], relative.parts[-2]
    prefix = artifact + '-' + version
    if path.name == prefix + '.jar':
        classifier = ''
    elif path.name.startswith(prefix + '-') and path.name.endswith('.jar'):
        classifier = path.name[len(prefix) + 1:-4]
    else:
        return None
    return {'group': group, 'name': artifact, 'version': version, 'classifier': classifier, 'cacheFile': str(path.resolve())}

def collect_boot_jar(module, repo, output, selected=None):
    """Inventory shipped runtime bytes if Maven cannot enumerate dependencies offline."""
    candidates = [Path(selected)] if selected else sorted((ROOT / module / 'target').glob('*.jar'))
    boot_jars = []
    for path in candidates:
        if not path.is_file() or not zipfile.is_zipfile(path):
            continue
        with zipfile.ZipFile(path) as archive:
            if any(x.filename.startswith('BOOT-INF/lib/') and x.filename.endswith('.jar') for x in archive.infolist()):
                boot_jars.append(path.resolve())
    if len(boot_jars) != 1:
        return {'status': 'DEPENDENCY_RESOLUTION_FAILED', 'inventorySource': 'BOOT_JAR_UNAVAILABLE_OR_AMBIGUOUS', 'bootJarCandidates': [str(p) for p in boot_jars], 'components': []}
    boot = boot_jars[0]
    embedded = []
    with zipfile.ZipFile(boot) as archive:
        for member in archive.infolist():
            if member.filename.startswith('BOOT-INF/lib/') and member.filename.endswith('.jar'):
                content = archive.read(member)
                embedded.append({'entry': member.filename, 'bytes': len(content), 'sha256': hashlib.sha256(content).hexdigest()})
    sizes = {item['bytes'] for item in embedded}
    wanted = {item['sha256'] for item in embedded}
    matches = {digest: [] for digest in wanted}
    cache_errors = []
    if repo.is_dir():
        for candidate in sorted(repo.rglob('*.jar')):
            try:
                if not candidate.is_file() or candidate.stat().st_size not in sizes:
                    continue
                coordinate = cache_coordinate(candidate, repo)
                if coordinate is None:
                    continue
                digest = sha(candidate)
                if digest in matches:
                    matches[digest].append(coordinate)
            except OSError as exc:
                cache_errors.append({'path': str(candidate), 'error': type(exc).__name__})
    notices = output / 'notices' / module
    notices.mkdir(parents=True, exist_ok=True)
    components = []
    with zipfile.ZipFile(boot) as archive:
        for index, item in enumerate(embedded):
            exact = matches[item['sha256']]
            unique = {(c['group'], c['name'], c['version'], c['classifier']) for c in exact}
            record = {**item, 'inventorySource': 'BOOT_JAR_VERIFIED', 'scope': 'runtime-packaged', 'type': 'jar', 'artifactPresent': True, 'distributionReview': 'PENDING', 'cacheMatches': exact}
            if len(unique) == 1:
                coordinate = exact[0]
                record.update({k: coordinate[k] for k in ('group', 'name', 'version', 'classifier')})
                record['identityStatus'] = 'SHA256_MATCHED_MAVEN_CACHE'
                record['purl'] = 'pkg:maven/' + coordinate['group'] + '/' + coordinate['name'] + '@' + coordinate['version']
                if coordinate['classifier']:
                    record['purl'] += '?classifier=' + coordinate['classifier']
                jar = Path(coordinate['cacheFile'])
                pom = jar.parent / (coordinate['name'] + '-' + coordinate['version'] + '.pom')
                record['pomFile'] = str(pom)
                try:
                    record['licenses'], record['licenseDeclaration'] = pom_licenses(pom, repo)
                except (ET.ParseError, OSError) as exc:
                    record['licenses'], record['licenseDeclaration'] = [], 'POM_UNREADABLE_PENDING_REVIEW'
                    record['pomError'] = type(exc).__name__
                record['source'] = 'https://repo.maven.apache.org/maven2/' + coordinate['group'].replace('.', '/') + '/' + coordinate['name'] + '/' + coordinate['version'] + '/' + jar.name
            else:
                record.update(group='UNKNOWN', name=Path(item['entry']).name, version='UNKNOWN', licenses=[], licenseDeclaration='UNKNOWN_PENDING_REVIEW', identityStatus='UNKNOWN_NO_CACHE_MATCH' if not exact else 'UNKNOWN_AMBIGUOUS_CACHE_MATCH')
                pom = None
            destination = notices / (str(index) + '-' + re.sub(r'[^a-zA-Z0-9._-]', '_', Path(item['entry']).name))
            destination.mkdir()
            if pom is not None and pom.is_file():
                (destination / 'artifact.pom').write_bytes(pom.read_bytes())
                record['pomSha256'] = sha(pom)
            content = archive.read(item['entry'])
            # Recheck the bytes from the same executable artifact before extracting notices.
            if hashlib.sha256(content).hexdigest() != item['sha256']:
                raise RuntimeError('Executable JAR changed while collecting dependency inventory')
            try:
                with zipfile.ZipFile(io.BytesIO(content)) as dependency:
                    record['noticeFiles'] = copy_jar_notices(dependency, destination)
            except zipfile.BadZipFile:
                record['noticeStatus'] = 'INVALID_EMBEDDED_JAR_PENDING_REVIEW'
            record['noticeDirectory'] = destination.relative_to(output).as_posix()
            declaration = json.dumps(record['licenses']).upper()
            record['copyleftReviewRequired'] = any(token in declaration for token in ('GPL', 'LGPL', 'AGPL', 'AFFERO', 'LESSER GENERAL', 'GENERAL PUBLIC'))
            components.append(record)
    unknown = sum(c['group'] == 'UNKNOWN' for c in components)
    return {'status': 'COLLECTED_PENDING_REVIEW' if not unknown else 'COLLECTED_WITH_UNKNOWN_PENDING_REVIEW', 'inventorySource': 'BOOT_JAR_VERIFIED', 'dependencyResolutionStatus': 'FAILED', 'bootJar': str(boot), 'bootJarSha256': sha(boot), 'cache': str(repo.resolve()), 'unknownComponents': unknown, 'cacheReadErrors': cache_errors, 'scope': 'Actual BOOT-INF/lib runtime bytes only; does not claim Maven graph resolution, provided/test dependencies or build-plugin coverage', 'components': components}

def collect_maven(module, args, output):
    repo = Path(getattr(args, module + '_maven_cache', None) or args.maven_cache)
    listing = output / (module + '-dependency-list.txt')
    invocation = [args.maven, '-B', '-ntp'] + (['--offline'] if args.offline else []) + ['-Dmaven.repo.local=' + str(repo), 'org.apache.maven.plugins:maven-dependency-plugin:' + args.dependency_plugin_version + ':list', '-DincludeScope=runtime', '-DoutputAbsoluteArtifactFilename=true', '-DoutputFile=' + str(listing)]
    if not command(invocation, ROOT / module, output / (module + '-inventory-command.log')):
        fallback = collect_boot_jar(module, repo, output, getattr(args, module + '_boot_jar', None))
        fallback['dependencyResolutionStatus'] = 'FAILED'
        fallback['dependencyResolutionLog'] = module + '-inventory-command.log'
        return fallback
    components = []
    notices = output / 'notices' / module
    notices.mkdir(parents=True)
    for line in listing.read_text(encoding='utf-8', errors='replace').splitlines():
        match = re.match(r'^\s*([^:\s]+):([^:\s]+):([^:\s]+):(.+?):(compile|runtime|provided|system|test):(.+)$', line)
        if not match:
            continue
        group, artifact, packaging, variant, scope, filename = match.groups()
        version = variant.split(':')[-1]
        jar = Path(filename.split(' -- ')[0].strip())
        record = {'group': group, 'name': artifact, 'version': version, 'scope': scope, 'type': packaging, 'artifactPresent': jar.is_file(), 'purl': 'pkg:maven/' + group + '/' + artifact + '@' + version}
        pom = repo / group.replace('.', '/') / artifact / version / (artifact + '-' + version + '.pom')
        record['licenses'], record['licenseDeclaration'] = pom_licenses(pom, repo)
        record['source'] = 'https://repo.maven.apache.org/maven2/' + group.replace('.', '/') + '/' + artifact + '/' + version + '/' + jar.name
        if jar.is_file():
            record['sha256'] = sha(jar)
            destination = notices / (group + '.' + artifact + '-' + version)
            destination.mkdir()
            if pom.is_file():
                (destination / 'artifact.pom').write_bytes(pom.read_bytes())
            if zipfile.is_zipfile(jar):
                with zipfile.ZipFile(jar) as archive:
                    for index, member in enumerate(archive.infolist()):
                        basename = Path(member.filename).name
                        if member.file_size <= 2_000_000 and re.match(r'(?i)^(LICENSE|NOTICE|COPYING|COPYRIGHT|DEPENDENCIES)([._-].*)?$', basename):
                            (destination / (str(index) + '-' + re.sub(r'[^a-zA-Z0-9._-]', '_', basename))).write_bytes(archive.read(member))
            record['noticeDirectory'] = destination.relative_to(output).as_posix()
        declaration = json.dumps(record['licenses']).upper()
        record['copyleftReviewRequired'] = any(token in declaration for token in ('GPL', 'LGPL', 'AGPL', 'AFFERO', 'LESSER GENERAL', 'GENERAL PUBLIC'))
        record['distributionReview'] = 'PENDING'
        components.append(record)
    return {'status': 'COLLECTED_PENDING_REVIEW', 'inventorySource': 'MAVEN_DEPENDENCY_PLUGIN', 'dependencyResolutionStatus': 'SUCCEEDED', 'components': components}

def collect_python(args, output):
    lock = ROOT / 'worker' / 'uv.lock'
    locked = tomllib.loads(lock.read_text(encoding='utf-8'))
    (output / 'python-uv.lock').write_bytes(lock.read_bytes())
    script = '''import importlib.metadata as m,json,base64,re
records=[]
for d in m.distributions():
 notices=[]
 for f in d.files or []:
  if re.match(r'(?i)^(LICENSE|NOTICE|COPYING|COPYRIGHT)([._-].*)?$',f.name):
   p=d.locate_file(f)
   if p.is_file() and p.stat().st_size<=2000000:
    notices.append({'path':str(f),'contentBase64':base64.b64encode(p.read_bytes()).decode('ascii')})
 records.append({'name':d.metadata.get('Name'),'version':d.version,'license':d.metadata.get('License'),'licenseExpression':d.metadata.get('License-Expression'),'classifiers':d.metadata.get_all('Classifier') or [],'files':len(d.files or []),'notices':notices})
print(json.dumps(records))'''
    result = subprocess.run([args.python, '-c', script], capture_output=True)
    if result.returncode:
        installed = {'status': 'INTERPRETER_UNAVAILABLE', 'distributions': []}
    else:
        installed = {'status': 'COLLECTED_PENDING_REVIEW', 'distributions': json.loads(result.stdout)}
        for item in installed['distributions']:
            folder = output / 'notices' / 'python' / re.sub(r'[^a-zA-Z0-9._-]', '_', str(item['name']) + '-' + str(item['version']))
            folder.mkdir(parents=True, exist_ok=True)
            filenames = []
            for index, notice in enumerate(item.pop('notices', [])):
                filename = str(index) + '-' + re.sub(r'[^a-zA-Z0-9._-]', '_', Path(notice['path']).name)
                (folder / filename).write_bytes(base64.b64decode(notice['contentBase64'], validate=True))
                filenames.append((folder / filename).relative_to(output).as_posix())
            item['noticeFiles'] = filenames
    return {'lockedPackages': locked.get('package', []), 'lockSha256': sha(lock), 'installedEnvironment': installed, 'scope': 'Runtime and optional/dev lock entries retained; installed environment is inventoried separately'}

def collect_npm(output):
    lock = ROOT / 'studio' / 'package-lock.json'
    data = json.loads(lock.read_text(encoding='utf-8'))
    (output / 'npm-package-lock.json').write_bytes(lock.read_bytes())
    packages = data.get('packages', {})
    for relative, package in packages.items():
        if not relative:
            continue
        base = (ROOT / 'studio' / relative).resolve()
        if not base.is_relative_to((ROOT / 'studio' / 'node_modules').resolve()):
            package['noticeStatus'] = 'PATH_OUTSIDE_NODE_MODULES_PENDING_REVIEW'
            continue
        if not base.is_dir():
            package['noticeStatus'] = 'NOT_INSTALLED_PENDING_REVIEW'
            continue
        folder = output / 'notices' / 'npm' / re.sub(r'[^a-zA-Z0-9._-]', '_', relative + '-' + str(package.get('version', '')))
        folder.mkdir(parents=True, exist_ok=True)
        filenames = []
        for index, source in enumerate(sorted(base.iterdir())):
            if source.is_file() and not source.is_symlink() and source.stat().st_size <= 2_000_000 and re.match(r'(?i)^(LICENSE|NOTICE|COPYING|COPYRIGHT)([._-].*)?$', source.name):
                destination = folder / (str(index) + '-' + re.sub(r'[^a-zA-Z0-9._-]', '_', source.name))
                destination.write_bytes(source.read_bytes())
                filenames.append(destination.relative_to(output).as_posix())
        package['noticeFiles'] = filenames
        package['noticeStatus'] = 'COLLECTED_PENDING_REVIEW' if filenames else 'NO_ROOT_NOTICE_FOUND_PENDING_REVIEW'
    return {'lockSha256': sha(lock), 'packages': packages, 'status': 'LOCK_METADATA_COLLECTED_PENDING_REVIEW', 'notice': 'Lock integrity and installed root LICENSE/NOTICE recorded; nested assets, generated distributions, container/browser binaries and fonts still require review'}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    parser.add_argument('--maven', default='mvn')
    parser.add_argument('--maven-cache', required=True)
    parser.add_argument('--core-maven-cache')
    parser.add_argument('--semantic-maven-cache')
    parser.add_argument('--core-boot-jar', help='Explicit executable Core JAR for byte-verified offline inventory fallback')
    parser.add_argument('--semantic-boot-jar', help='Explicit executable Semantic JAR if it uses Spring Boot packaging')
    parser.add_argument('--offline', action='store_true', help='Never resolve artifacts over the network')
    parser.add_argument('--dependency-plugin-version', default='3.7.0')
    parser.add_argument('--python', default=sys.executable)
    parser.add_argument('--skip-maven-resolution', action='store_true')
    args = parser.parse_args()
    output = Path(args.output).absolute()
    if output.exists() or output.is_symlink():
        raise SystemExit('Output must be a new directory')
    output.mkdir(parents=True, mode=0o700)
    maven = {name: collect_maven(name, args, output) if not args.skip_maven_resolution else {'status': 'NOT_COLLECTED', 'components': []} for name in ('core', 'semantic')}
    inventory = {'generatedAt': datetime.now(timezone.utc).isoformat(), 'legalClearance': False, 'maven': maven, 'python': collect_python(args, output), 'npm': collect_npm(output), 'images': {'status': 'PENDING_ACTUAL_IMAGE_EXPORT', 'note': 'Use deploy_tool images-export on a build host; review OS/base-image notices and source obligations separately'}, 'distributionRequirements': ['HermiT LGPL3: preserve exact license, notices, compliant corresponding source and replacement/relinking rights as applicable; process isolation is not an exemption', 'MinIO server and mc client in the uap/objectstore image are AGPL-3.0: ship or offer the exact corresponding source (module versions recorded in /usr/share/uap/objectstore/*-build.txt) and review network-use obligations; customers may use their own S3-compatible storage instead', 'Retain exact third-party license and NOTICE files, modification notices, and attribution', 'Review inherited/missing/dual declarations and all transitive and container components; an SBOM is not legal approval', 'No external distribution clearance is asserted by this script']}
    (output / 'license-inventory.json').write_text(json.dumps(inventory, ensure_ascii=False, indent=2) + chr(10), encoding='utf-8')
    components = []
    for module, result in maven.items():
        for item in result['components']:
            component = {'type': 'library', 'group': item['group'], 'name': item['name'], 'version': item['version'], 'properties': [{'name': 'uap:module', 'value': module}, {'name': 'uap:license-review', 'value': 'PENDING'}, {'name': 'uap:inventory-source', 'value': item.get('inventorySource', result.get('inventorySource', 'UNKNOWN'))}]}
            if item.get('purl'):
                component['purl'] = item['purl']
            if item.get('identityStatus'):
                component['properties'].append({'name': 'uap:identity-status', 'value': item['identityStatus']})
            if item.get('sha256'):
                component['hashes'] = [{'alg': 'SHA-256', 'content': item['sha256']}]
            if item['licenses']:
                component['licenses'] = [{'license': {'name': l['name'] or l['url']}} for l in item['licenses']]
            components.append(component)
    for item in inventory['python']['lockedPackages']:
        if item.get('source', {}).get('virtual') is not None or not item.get('version'):
            continue
        components.append({'type': 'library', 'name': item['name'], 'version': item['version'], 'purl': 'pkg:pypi/' + item['name'] + '@' + item['version'], 'properties': [{'name': 'uap:module', 'value': 'worker-lock'}, {'name': 'uap:license-review', 'value': 'PENDING'}]})
    for path, item in inventory['npm']['packages'].items():
        if not path or not item.get('version'):
            continue
        name = item.get('name') or path.split('node_modules/')[-1]
        component = {'type': 'library', 'name': name, 'version': item['version'], 'properties': [{'name': 'uap:module', 'value': 'studio-lock'}, {'name': 'uap:license-review', 'value': 'PENDING'}]}
        if item.get('license'):
            component['licenses'] = [{'license': {'name': str(item['license'])}}]
        components.append(component)
    bom = {'bomFormat': 'CycloneDX', 'specVersion': '1.6', 'version': 1, 'metadata': {'timestamp': inventory['generatedAt'], 'component': {'type': 'application', 'name': 'universal-agent-platform', 'version': '1.0.0'}, 'properties': [{'name': 'uap:scope', 'value': 'Maven runtime via dependency plugin or byte-verified BOOT-INF/lib fallback as individually labeled; Python/NPM lock entries incl optional/dev; image OS packages pending actual image export'}]}, 'components': components}
    (output / 'sbom.cdx.json').write_text(json.dumps(bom, ensure_ascii=False, indent=2) + chr(10), encoding='utf-8')
    hashes = {path.relative_to(output).as_posix(): sha(path) for path in sorted(output.rglob('*')) if path.is_file()}
    (output / 'SHA256.json').write_text(json.dumps(hashes, indent=2) + chr(10), encoding='utf-8')
    print('Inventory generated. Declared licenses, missing evidence, source obligations and image review remain explicit; no legal clearance asserted.')

if __name__ == '__main__':
    main()
