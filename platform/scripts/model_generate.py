"""Offline entry to the semantic engine's single object-model generator (ModelGenerator, item 1 of phase 4 slice 4).

The offline package generators (examples/generate_examples.py, banking/generate_packages.py) call this instead of
writing their own Turtle and SHACL, so packages built offline and packages edited in Studio get the same TBox, RBox
and shapes. It runs the engine's stdin/stdout worker (ai.uap.semantic.EngineWorker, operation model-generate) from
the built semantic jar; a generation the engine rejects (structure, OWL 2 DL profile, consistency) stops the caller.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

PLATFORM = Path(__file__).resolve().parents[1]
DEFAULT_JAR = PLATFORM / 'semantic/target/semantic-service-1.0.0.jar'
PREFIX = 'UAP_RESULT:'


class GenerationError(RuntimeError):
    pass


def jar_path(explicit: str | None = None) -> Path:
    path = Path(explicit or os.environ.get('UAP_SEMANTIC_JAR') or DEFAULT_JAR)
    if not path.is_file():
        raise GenerationError(f'找不到语义引擎 jar：{path}。请先运行 mvn -B -ntp -f platform/semantic/pom.xml package -DskipTests，'
                              '或用 UAP_SEMANTIC_JAR 指定路径')
    return path


def generate(package_id: str, object_types: list, relationships: list | None = None, turtle: str = '', shapes: str = '',
             jar: str | None = None, timeout: int = 300) -> dict:
    """Return {'turtle', 'shapes', 'relationships', ...}: the hand-written parts kept, the generated block replaced."""
    java = shutil.which('java')
    if not java:
        raise GenerationError('需要 Java 17 以上运行语义引擎')
    request = {'operation': 'model-generate', 'packageId': package_id, 'objectTypes': object_types,
               'relationships': relationships or [], 'turtle': turtle, 'shapes': shapes}
    done = subprocess.run([java, '-cp', str(jar_path(jar)), 'ai.uap.semantic.EngineWorker'], input=json.dumps(request).encode(),
                          capture_output=True, timeout=timeout, check=False)
    lines = [line for line in done.stdout.decode('utf-8').splitlines() if line.startswith(PREFIX)]
    if done.returncode != 0 or not lines:
        raise GenerationError(f'语义引擎没有返回结果（退出码 {done.returncode}）')
    result = json.loads(lines[-1][len(PREFIX):])
    if result.get('workerError'):
        raise GenerationError(f'语义引擎拒绝了输入：{result.get("message")}')
    if not result.get('valid'):
        errors = '; '.join(f'{e.get("code")}: {e.get("message")}' for e in result.get('errors', []))
        raise GenerationError(f'{package_id} 的对象模型生成失败：{errors or "未知原因"}')
    return result


def apply(package: dict, hand_turtle: str, hand_shapes: str = '', jar: str | None = None) -> dict:
    """Set package['ontology'] from the generator; hand_turtle/hand_shapes are the parts the generator does not own."""
    result = generate(package['id'], package['objectTypes'], package.get('relationships'), hand_turtle, hand_shapes, jar)
    package.setdefault('ontology', {})
    package['ontology']['turtle'] = result['turtle']
    package['ontology']['shapes'] = result['shapes']
    return package
