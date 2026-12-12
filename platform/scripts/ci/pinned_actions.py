"""CI guard: workflows use actions and images pinned to immutable references.

A tag such as `actions/checkout@v4` or `postgres:16` can be moved to other content by whoever controls it, so every
workflow must name:

- actions by a 40-character commit SHA followed by a version comment: `uses: owner/repo@<sha> # v1.2.3`
  (local actions starting with `./` are exempt);
- `docker://` actions, `services.*.image`, `container:` images and the image of each `docker run` by digest:
  `name:tag@sha256:<64 hex>` (keeping the tag documents the version).

To move a pin, resolve the new tag to its commit (`git ls-remote --tags https://github.com/<owner>/<repo>.git`,
taking the `^{}` line for annotated tags) or the image tag to its index digest, and change the SHA or digest and the
comment together.

  python platform/scripts/ci/pinned_actions.py [<workflow dir or file> ...]   (default .github/workflows)
"""
from __future__ import annotations

import re
import shlex
import sys
from pathlib import Path

SHA_REF = re.compile(r'^[A-Za-z0-9._-]+/[A-Za-z0-9._/-]+@[0-9a-f]{40}$')
VERSION_COMMENT = re.compile(r'^v?\d[\w.+-]*$')
DIGEST = re.compile(r'^[a-z0-9][a-z0-9._/:-]*@sha256:[0-9a-f]{64}$')
USES = re.compile(r'^\s*(?:-\s+)?uses:\s*(.*)$')
IMAGE = re.compile(r'^\s*(?:-\s+)?(image|container):\s*(\S.*)$')
DOCKER_RUN = re.compile(r'\bdocker\s+run\b(.*)$')
# docker run options that take a separate value; flags without one are listed in NO_VALUE.
WITH_VALUE = {'-v', '--volume', '-e', '--env', '--env-file', '-w', '--workdir', '--name', '--network', '--entrypoint',
              '-p', '--publish', '-u', '--user', '--mount', '--platform', '-l', '--label', '--add-host', '--cpus',
              '-m', '--memory', '--tmpfs', '--user-agent'}
NO_VALUE = {'--rm', '-i', '-t', '-it', '-ti', '-d', '--detach', '--init', '--read-only', '--privileged', '--interactive',
            '--tty', '-q', '--quiet'}


def logical_lines(text: str):
    """Yield (line number, text) with shell continuations (trailing backslash) joined."""
    buffer, start = '', 0
    for number, line in enumerate(text.splitlines(), 1):
        if not buffer:
            start = number
        if line.rstrip().endswith('\\'):
            buffer += line.rstrip()[:-1] + ' '
            continue
        yield start, buffer + line
        buffer = ''
    if buffer:
        yield start, buffer


def strip_value(value: str) -> str:
    value = value.strip()
    if value[:1] in '"\'' and value[-1:] == value[:1]:
        value = value[1:-1]
    return value


def run_image(arguments: str) -> str | None:
    try:
        tokens = shlex.split(arguments, comments=True)
    except ValueError:
        return None
    index = 0
    while index < len(tokens):
        token = tokens[index]
        if not token.startswith('-'):
            return token
        if '=' in token or token in NO_VALUE:
            index += 1
        elif token in WITH_VALUE:
            index += 2
        else:
            return None
    return None


def problems(path: Path) -> list[str]:
    found = []
    for number, line in logical_lines(path.read_text(encoding='utf-8')):
        where = f'{path}:{number}'
        match = USES.match(line)
        if match:
            reference, _, comment = match.group(1).partition('#')
            value, comment = strip_value(reference), comment.strip()
            if value.startswith('./'):
                continue
            if value.startswith('docker://'):
                if not DIGEST.match(value[len('docker://'):].split()[0]):
                    found.append(f'{where}: docker action not pinned by digest: {value}')
                continue
            if not SHA_REF.match(value) or not VERSION_COMMENT.match(comment):
                found.append(f'{where}: action not pinned to a commit SHA with a version comment: {value}')
            continue
        match = IMAGE.match(line)
        if match:
            value = strip_value(match.group(2).split(' #')[0])
            if match.group(1) == 'container' and not value:
                continue
            if value and not DIGEST.match(value):
                found.append(f'{where}: {match.group(1)} not pinned by digest: {value}')
            continue
        match = DOCKER_RUN.search(line)
        if match:
            image = run_image(match.group(1))
            if image is None:
                found.append(f'{where}: cannot find the image of this docker run; pin it by digest and keep the options simple')
            elif not DIGEST.match(image):
                found.append(f'{where}: docker run image not pinned by digest: {image}')
    return found


def workflow_files(arguments: list[str]) -> list[Path]:
    roots = [Path(argument) for argument in arguments] or [Path('.github/workflows')]
    files = []
    for root in roots:
        files += sorted(root.glob('*.y*ml')) if root.is_dir() else [root]
    return files


def main(arguments: list[str]) -> int:
    files = workflow_files(arguments)
    if not files:
        print('no workflow files found', file=sys.stderr)
        return 2
    found = [problem for path in files for problem in problems(path)]
    for problem in found:
        print(problem, file=sys.stderr)
    if found:
        print(f'{len(found)} unpinned reference(s); see the docstring of {Path(__file__).name} for how to pin', file=sys.stderr)
        return 1
    print(f'{len(files)} workflow file(s): all actions pinned by commit SHA and all images by digest')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
