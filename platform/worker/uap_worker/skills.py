"""Bounded declarative SKILL.md importer. Markdown is instruction data, never executable code."""
from __future__ import annotations

import re
import yaml
from jsonschema import Draft202012Validator

from .common import WorkerError, digest
from .schemas import check_schema


class SkillLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        keys = []
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in keys:
                raise WorkerError('SKILL_YAML_KEY_INVALID', 'Frontmatter keys must be unique strings', 422)
            keys.append(key)
        return super().construct_mapping(node, deep=deep)

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            raise WorkerError('SKILL_YAML_ALIAS_DENIED', 'YAML aliases are not supported', 422)
        return super().compose_node(parent, index)


def parse_skill(source: str, allowed_tool_ids: list[str], available_skill_ids: list[str] | None = None) -> dict:
    if not isinstance(source, str) or len(source.encode('utf-8')) > 200_000:
        raise WorkerError('SKILL_SIZE_LIMIT', 'SKILL.md must be at most 200 KB', 413)
    match = re.match(r'\A---\s*\r?\n(.*?)\r?\n---[ \t]*\r?\n(.*)\Z', source.lstrip('\ufeff'), re.S)
    if not match:
        raise WorkerError('SKILL_FRONTMATTER_REQUIRED', 'SKILL.md requires YAML frontmatter followed by Markdown instructions', 422)
    if len(match[1]) > 32_000:
        raise WorkerError('SKILL_FRONTMATTER_LIMIT', 'Frontmatter exceeds 32 KB', 413)
    try:
        metadata = yaml.load(match[1], Loader=SkillLoader)
    except (yaml.YAMLError, RecursionError) as exc:
        raise WorkerError('SKILL_YAML_INVALID', 'Skill frontmatter is invalid safe YAML', 422) from exc
    if not isinstance(metadata, dict):
        raise WorkerError('SKILL_METADATA_INVALID', 'Skill metadata must be an object', 422)
    allowed = {'id', 'name', 'description', 'version', 'inputSchema', 'outputSchema', 'toolIds', 'allowed-tools', 'dependencies', 'metadata', 'license', 'compatibility', 'skillSpec'}
    if set(metadata) - allowed:
        raise WorkerError('SKILL_METADATA_UNSUPPORTED', 'Unsupported frontmatter fields; scripts and hooks cannot be imported', 422)
    if any(key in metadata and not isinstance(metadata[key], str) for key in ('id', 'name', 'description', 'version')):
        raise WorkerError('SKILL_METADATA_INVALID', 'Skill identity, description and version must be strings', 422)
    if metadata.get('version') and not re.fullmatch(r'(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)', metadata['version']):
        raise WorkerError('SKILL_VERSION_INVALID', 'Skill version must be numeric semantic version', 422)
    skill_id = metadata.get('id') or metadata.get('name')
    if not isinstance(skill_id, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}', skill_id):
        raise WorkerError('SKILL_ID_INVALID', 'Skill id/name must be a stable ASCII identifier', 422)
    tools = metadata.get('toolIds', metadata.get('allowed-tools', []))
    if isinstance(tools, str):
        tools = tools.split()
    dependencies = metadata.get('dependencies', [])
    if not isinstance(tools, list) or any(not isinstance(x, str) or x not in allowed_tool_ids for x in tools):
        raise WorkerError('SKILL_TOOL_DENIED', 'Skill references a tool outside the administrator allowlist', 403)
    if not isinstance(dependencies, list) or any(not isinstance(x, str) or x not in (available_skill_ids or []) or x == skill_id for x in dependencies):
        raise WorkerError('SKILL_DEPENDENCY_INVALID', 'Dependencies must reference other imported skills', 422)
    for field in ('inputSchema', 'outputSchema'):
        try:
            check_schema(metadata.get(field, {'type': 'object'}), field)
        except Exception as exc:
            raise WorkerError('SKILL_SCHEMA_INVALID', f'{field} is not a valid JSON Schema', 422) from exc
    instructions = match[2].strip()
    if not instructions or len(instructions) > 100_000:
        raise WorkerError('SKILL_INSTRUCTIONS_INVALID', 'Markdown instructions are required and limited to 100 KB', 422)
    for field, maximum in (('license', 2048), ('compatibility', 500)):
        if field in metadata and (not isinstance(metadata[field], str) or len(metadata[field]) > maximum):
            raise WorkerError('SKILL_METADATA_INVALID', f'{field} must be a bounded string', 422)
    if 'metadata' in metadata and (not isinstance(metadata['metadata'], dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in metadata['metadata'].items())):
        raise WorkerError('SKILL_METADATA_INVALID', 'Open Skill metadata must be a string map', 422)
    result = {'id': skill_id, 'name': metadata.get('name', skill_id), 'description': str(metadata.get('description', ''))[:4000], 'version': str(metadata.get('version', '1.0.0')), 'inputSchema': metadata.get('inputSchema', {'type': 'object'}), 'outputSchema': metadata.get('outputSchema', {}), 'toolIds': tools, 'dependencies': dependencies, 'instructions': instructions, 'sourceDigest': digest(source), 'sourceDocument': source, 'executionPolicy': 'declarative-tools-only; no imported scripts, hooks, package installs or shell execution'}
    for field in ('license', 'compatibility', 'metadata', 'skillSpec'):
        if field in metadata:
            result[field] = metadata[field]
    if 'skillSpec' in result and not isinstance(result['skillSpec'], dict):
        raise WorkerError('SKILL_SPEC_INVALID', 'Executable Skill specification must be an object', 422)
    return result
