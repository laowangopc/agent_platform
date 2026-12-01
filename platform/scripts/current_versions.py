#!/usr/bin/env python3
"""The versions block of docs/CURRENT.md, generated from the files that actually pin them.

  python3 platform/scripts/current_versions.py --check   # CI: non-zero when the block differs from the sources
  python3 platform/scripts/current_versions.py --write   # rewrite the block in place

Sources: Compose files (images), Dockerfiles (base runtimes), core/semantic pom.xml, worker/uv.lock,
studio/package-lock.json and collaboration/orchestration.lock.json. Only the block between the markers is touched.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DOC = 'docs/CURRENT.md'
BEGIN = '<!-- BEGIN GENERATED: versions (platform/scripts/current_versions.py --write) -->'
END = '<!-- END GENERATED: versions -->'
WORKER_PACKAGES = ['temporalio', 'fastapi', 'uvicorn', 'psycopg', 'pydantic', 'httpx', 'opentelemetry-sdk']
STUDIO_PACKAGES = ['react', 'antd', 'vite', 'typescript']
_IMAGE = re.compile(r'"?image"?\s*:\s*"?([^"\s,}]+)')
_FROM = re.compile(r'^FROM\s+(\S+)', re.M)
_ARG = re.compile(r'^ARG\s+(\w+)=(\S+)', re.M)
POM = '{http://maven.apache.org/POM/4.0.0}'


def images(repo: Path) -> list[tuple[str, str]]:
    """(image, the Compose files that use it), base file first, then overlays by name."""
    deploy = repo / 'platform/deploy'
    files = [deploy / 'compose.yaml'] + sorted(p for p in deploy.glob('compose.*.yaml'))
    seen: dict[str, list[str]] = {}
    for path in files:
        for image in _IMAGE.findall(path.read_text(encoding='utf-8')):
            users = seen.setdefault(image, [])
            if path.name not in users:
                users.append(path.name)
    return [(image, ', '.join(users)) for image, users in seen.items()]


def base_images(repo: Path) -> list[tuple[str, str]]:
    """Runtime base images of the platform Dockerfiles (the last FROM of each file; ARG defaults resolved)."""
    rows = []
    for path in sorted((repo / 'platform/deploy').glob('Dockerfile.*')):
        if path.name.endswith('.dockerignore'):
            continue
        text = path.read_text(encoding='utf-8')
        args = dict(_ARG.findall(text))
        froms = [re.sub(r'\$\{(\w+)\}', lambda m: args.get(m.group(1), m.group(0)), f) for f in _FROM.findall(text)]
        runtime = [f for f in froms if re.match(r'[\w./-]+:', f)]
        if runtime:
            rows.append((path.name, runtime[-1]))
    return rows


def pom_parent_and_version(path: Path) -> tuple[str | None, str]:
    root = ET.parse(path).getroot()
    parent = root.find(POM + 'parent')
    parent_version = None
    if parent is not None:
        parent_version = '%s %s' % (parent.findtext(POM + 'artifactId'), parent.findtext(POM + 'version'))
    return parent_version, root.findtext(POM + 'version')


def lock_versions(repo: Path) -> dict[str, str]:
    data = tomllib.loads((repo / 'platform/worker/uv.lock').read_text(encoding='utf-8'))
    return {package['name']: package['version'] for package in data['package'] if 'version' in package}


def studio_versions(repo: Path) -> dict[str, str]:
    packages = json.loads((repo / 'platform/studio/package-lock.json').read_text(encoding='utf-8'))['packages']
    return {name: packages.get('node_modules/' + name, {}).get('version', '?') for name in STUDIO_PACKAGES}


def block(repo: Path = REPO) -> str:
    lines = ['### 交付镜像（Compose 文件中固定的标签）', '', '| 镜像 | 使用它的 Compose 文件 |', '| --- | --- |']
    lines += ['| `%s` | %s |' % row for row in images(repo)]
    lines += ['', '### 平台镜像的运行基础镜像（各 Dockerfile 最后一个 FROM）', '', '| Dockerfile | 基础镜像 |', '| --- | --- |']
    lines += ['| `%s` | `%s` |' % row for row in base_images(repo)]
    core_parent, core_version = pom_parent_and_version(repo / 'platform/core/pom.xml')
    _, semantic_version = pom_parent_and_version(repo / 'platform/semantic/pom.xml')
    worker = lock_versions(repo)
    studio = studio_versions(repo)
    lock = json.loads((repo / 'platform/collaboration/orchestration.lock.json').read_text(encoding='utf-8'))
    harness = sorted(set(lock['harness']['packages'][p] for p in lock['harness']['packages'] if p.startswith('@deepseek-ai/')))
    lines += ['', '### 组件与关键依赖', '', '| 组件 | 版本 | 来源 |', '| --- | --- | --- |',
              '| Core | %s（%s） | `platform/core/pom.xml` |' % (core_version, core_parent),
              '| Semantic | %s | `platform/semantic/pom.xml` |' % semantic_version,
              '| Worker | %s；%s | `platform/worker/uv.lock` |' % (
                  worker.get('uap-worker', '?'), '、'.join('%s %s' % (p, worker.get(p, '?')) for p in WORKER_PACKAGES)),
              '| Studio | %s | `platform/studio/package-lock.json` |' % '、'.join('%s %s' % kv for kv in studio.items()),
              '| DeepSeek Harness | %s（运行时 `%s`，Node %s） | `platform/collaboration/orchestration.lock.json` |' % (
                  '、'.join(harness), lock['runtimeId'], lock['node']),
              '| Super-agent | `%s` 提交 `%s`（适配器 `%s`） | `platform/collaboration/orchestration.lock.json` |' % (
                  lock['superagent']['repo'], lock['superagent']['commit'], lock['superagent']['adapter'])]
    return '\n'.join(lines)


def replace(document: str, generated: str) -> str:
    start, end = document.find(BEGIN), document.find(END)
    if start < 0 or end < start:
        raise SystemExit('%s has no generated versions block (markers missing)' % DOC)
    return document[:start + len(BEGIN)] + '\n' + generated + '\n' + document[end:]


def main(argv=None, repo: Path = REPO) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--check', action='store_true')
    mode.add_argument('--write', action='store_true')
    args = parser.parse_args(argv)
    path = repo / DOC
    current = path.read_text(encoding='utf-8')
    wanted = replace(current, block(repo))
    if args.write:
        if wanted != current:
            path.write_text(wanted, encoding='utf-8', newline='\n')
        return 0
    if wanted != current:
        sys.stdout.writelines(difflib.unified_diff(current.splitlines(True), wanted.splitlines(True), DOC, DOC + ' (from sources)'))
        print('\n%s is out of date: run python3 platform/scripts/current_versions.py --write' % DOC)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
