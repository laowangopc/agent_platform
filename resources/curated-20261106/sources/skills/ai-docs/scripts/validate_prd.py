#!/usr/bin/env python3
"""Static document checks, with optional source/coverage traceability. No network calls."""
from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import sys

sys.dont_write_bytecode = True
ID_TEXT = r"(?:AC|API|SRC|DEC|FIELD|STATE|F|R|S|E|T)-[A-Z0-9]+(?:-[A-Z0-9]+)*-\d{3,}"
ID = re.compile(r"(?<![A-Za-z0-9_-])" + ID_TEXT + r"(?![A-Za-z0-9_-])")
LEADING_ID = re.compile(r"^(" + ID_TEXT + r")(?=\s|[:：]|$)")
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
REQUIRED_SECTIONS = {
    "文档元信息": r"文档元信息|document (?:metadata|information)",
    "业务背景": r"业务背景|background|problem statement",
    "业务目标": r"业务目标|objectives?|goals?",
    "角色定义": r"角色定义|roles?|personas?",
    "功能清单": r"功能清单|feature (?:list|index)",
    "功能规格": r"功能规格|feature spec|functional (?:spec|requirement)",
    "验收标准": r"验收标准|acceptance criteria",
    "变更记录": r"变更记录|change(?:log| log| history)",
}
LIMITATIONS = [
    "Static structure, ID references and declared traceability only; not business-semantic correctness or approval.",
    "Source hashes prove byte identity, not truth, authority, completeness or correct interpretation.",
    "No BPMN/DMN engine execution, API conformance, model evaluation or independent reader test is performed.",
]


def plain(text):
    return text.replace('**', '').replace('`', '').strip()


def visible_lines(text):
    # Preserve line numbers while excluding examples in fenced code and HTML comments.
    text = re.sub(r'<!--[\s\S]*?-->', lambda m: '\n' * m.group().count('\n'), text)
    result, fence = [], None
    for line in text.splitlines():
        mark = re.match(r'^\s{0,3}(`{3,}|~{3,})', line)
        if fence:
            closing = re.match(r'^\s{0,3}' + re.escape(fence[0]) + '{' + str(fence[1]) + r',}\s*$', line)
            if closing:
                fence = None
            result.append('')
        elif mark:
            fence = (mark[1][0], len(mark[1]))
            result.append('')
        else:
            result.append(line)
    return result


@dataclass
class Definition:
    id: str
    path: Path
    line: int
    end: int
    body: str
    kind: str


class Document:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.text = self.path.read_text(encoding='utf-8-sig')
        self.lines = visible_lines(self.text)
        self.headings = [(i, len(m[1]), plain(m[2])) for i, line in enumerate(self.lines)
                         if (m := HEADING.match(line))]
        self.definitions, self.tables = [], []
        for i, level, title in self.headings:
            title = re.sub(r'^\d+(?:\.\d+)*[.)、]?\s+', '', title)
            if match := LEADING_ID.match(title):
                end = next((j for j, depth, _ in self.headings if j > i and depth <= level), len(self.lines))
                self.definitions.append(Definition(match[1], self.path, i + 1, end, '\n'.join(self.lines[i:end]), 'heading'))
        for i, line in enumerate(self.lines):
            stripped = plain(line)
            if match := re.match(r'^\s*[-*+]\s+(' + ID_TEXT + r')\s*[:：]\s*(.*)', stripped):
                self.definitions.append(Definition(match[1], self.path, i + 1, i + 1, line, 'list'))
            elif stripped.startswith('|'):
                cell = stripped.split('|')[1].strip()
                if ID.fullmatch(cell):
                    self.tables.append(Definition(cell, self.path, i + 1, i + 1, line, 'table'))


def load_json(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate JSON key: ' + key)
            result[key] = value
        return result
    return json.loads(Path(path).read_text(encoding='utf-8-sig'), object_pairs_hook=unique)


def validate(paths, profile='prd', trace=None):
    documents = [Document(p) for p in paths]
    findings = []
    protected = {d.path for d in documents}

    def add(severity, code, message, path=None, line=None, identifier=None):
        findings.append({'severity': severity, 'code': code, 'message': message,
                         'path': str(path) if path else None, 'line': line, 'id': identifier})

    definitions = [entry for doc in documents for entry in doc.definitions]
    primary_ids = {e.id for e in definitions}
    definitions += [entry for doc in documents for entry in doc.tables if entry.id not in primary_ids]
    by_id = defaultdict(list)
    for entry in definitions:
        by_id[entry.id].append(entry)
    for identifier, entries in by_id.items():
        if len(entries) > 1:
            add('error', 'DUPLICATE_ID', 'Multiple definitions: ' + '; '.join(f'{e.path}:{e.line}' for e in entries),
                entries[1].path, entries[1].line, identifier)

    if profile == 'prd':
        titles = '\n'.join(h[2] for doc in documents for h in doc.headings)
        for section, pattern in REQUIRED_SECTIONS.items():
            if not re.search(pattern, titles, re.IGNORECASE):
                add('error', 'MISSING_SECTION', 'Missing document section: ' + section, documents[0].path)
    features = [e for e in definitions if e.id.startswith('F-')]
    if profile in {'prd', 'feature'} and not features:
        add('error', 'NO_FEATURE', 'No feature definition found; use headings such as ### F-DEMO-001 Name.', documents[0].path)

    for doc in documents:
        for i, line in enumerate(doc.lines, 1):
            if re.search(r'\b(?:TODO|TBD)\b|待确认', line, re.IGNORECASE):
                add('warning', 'UNRESOLVED_ITEM', 'Unresolved item; keep draft status or identify its effect on delivery.', doc.path, i)
    for entry in definitions:
        if entry.id.startswith('S-'):
            steps = []
            for offset, line in enumerate(entry.body.splitlines()):
                match = re.match(r'^\s*(?:[-*+]\s*)?(GIVEN|WHEN|THEN)\b\s*[:：]?\s*(.*)', plain(line), re.IGNORECASE)
                if match is None:
                    match = re.match(r'^\s*(?:[-*+]\s*)?(假如|当|那么)(?:\s+|[:：])\s*(.*)', plain(line))
                if match:
                    keyword = {'假如': 'GIVEN', '当': 'WHEN', '那么': 'THEN'}.get(match[1], match[1].upper())
                    steps.append((keyword, entry.line + offset, match[2].strip()))
            positions = {}
            for key in ['GIVEN', 'WHEN', 'THEN']:
                candidates = [(line, value) for word, line, value in steps if word == key]
                if not candidates or not any(value for _, value in candidates):
                    add('error', 'SCENARIO_STEP', 'Scenario needs a nonempty ' + key + ' step inside its own definition.', entry.path, entry.line, entry.id)
                else:
                    positions[key] = next(line for line, value in candidates if value)
            if len(positions) == 3 and not positions['GIVEN'] < positions['WHEN'] < positions['THEN']:
                add('error', 'SCENARIO_ORDER', 'Expected GIVEN, WHEN, THEN in that order.', entry.path, entry.line, entry.id)
        elif entry.id.startswith('R-') and not re.search(r'\b(?:MUST|SHALL|SHOULD|MAY)\b|必须|不得|应当|禁止', entry.body, re.IGNORECASE):
            add('warning', 'RULE_LANGUAGE', 'Review whether the rule states an enforceable behavior.', entry.path, entry.line, entry.id)
        elif entry.id.startswith('AC-'):
            body = ID.sub('', plain(entry.body)).strip(' -:*|：\n')
            if not body or re.search(r'\{[^}]+\}', body):
                add('error', 'EMPTY_ACCEPTANCE', 'Acceptance criterion is empty or still a template placeholder.', entry.path, entry.line, entry.id)

    for entry in features:
        refs = {m.group() for m in ID.finditer(entry.body)}
        for prefix, code in [('S-', 'FEATURE_SCENARIO'), ('AC-', 'FEATURE_ACCEPTANCE')]:
            if not any(ref.startswith(prefix) and ref in by_id for ref in refs):
                add('error', code, 'Feature needs its own or explicitly referenced ' + ('scenario.' if prefix == 'S-' else 'acceptance criterion.'), entry.path, entry.line, entry.id)
        if not any(ref.startswith('R-') and ref in by_id for ref in refs):
            add('warning', 'FEATURE_RULE', 'No linked business rule; state why it is inapplicable when appropriate.', entry.path, entry.line, entry.id)
        if not re.search(r'适用角色|角色[:：]|applicable roles?|actor[:：]|persona[:：]', entry.body, re.IGNORECASE):
            add('warning', 'FEATURE_ROLE', 'Feature role/applicability is not explicit.', entry.path, entry.line, entry.id)

    known = set(by_id)
    source_ids, external_ids = set(), set()
    if trace:
        trace = Path(trace).resolve()
        protected.add(trace)
        data = load_json(trace)
        if not isinstance(data, dict) or data.get('schema_version') != 1:
            raise ValueError('Trace file must be an object with schema_version: 1')

        def array(obj, key):
            value = obj.get(key, [])
            if not isinstance(value, list):
                raise ValueError('Trace field must be a list: ' + key)
            return value

        for source in array(data, 'sources'):
            if not isinstance(source, dict) or not isinstance(source.get('id'), str) or not ID.fullmatch(source['id']) or not source['id'].startswith('SRC-'):
                raise ValueError('Each source needs an SRC-MODULE-001 style id')
            identifier = source['id']
            if identifier in source_ids:
                add('error', 'DUPLICATE_SOURCE', 'Duplicate source in trace file.', trace, identifier=identifier)
            source_ids.add(identifier)
            if not isinstance(source.get('locator'), str) or not source['locator'].strip():
                add('error', 'SOURCE_LOCATOR', 'Source needs a page, section, line range or message locator.', trace, identifier=identifier)
            if not isinstance(source.get('authority'), str) or not source['authority'].strip():
                add('warning', 'SOURCE_AUTHORITY', 'Source authority/status is not described; hash cannot supply it.', trace, identifier=identifier)
            if bool(source.get('path')) == bool(source.get('uri')):
                add('error', 'SOURCE_LOCATION', 'Specify exactly one source path or uri.', trace, identifier=identifier)
            elif source.get('path'):
                if not isinstance(source['path'], str):
                    raise ValueError('Source path must be text')
                p = (trace.parent / source['path']).resolve()
                protected.add(p)
                if not p.is_file():
                    add('error', 'SOURCE_MISSING', 'Local source file does not exist: ' + str(p), trace, identifier=identifier)
                elif not source.get('sha256'):
                    add('warning', 'SOURCE_UNHASHED', 'Local source exists but its snapshot has no SHA-256.', trace, identifier=identifier)
                elif hashlib.sha256(p.read_bytes()).hexdigest() != source['sha256']:
                    add('error', 'SOURCE_HASH', 'Local source differs from the declared snapshot.', trace, identifier=identifier)
            else:
                if not isinstance(source['uri'], str):
                    raise ValueError('Source uri must be text')
                add('warning', 'SOURCE_NOT_FETCHED', 'Remote/message source recorded only; this checker did not fetch or verify it.', trace, identifier=identifier)
        for external in array(data, 'external_ids'):
            if not isinstance(external, dict) or not isinstance(external.get('id'), str) or not ID.fullmatch(external['id']) or not isinstance(external.get('reason'), str) or not external['reason'].strip():
                raise ValueError('Each external id needs a valid id and a nonempty reason/location')
            external_ids.add(external['id'])
        known |= source_ids | external_ids
        items = {}
        for item in array(data, 'items'):
            if not isinstance(item, dict) or not isinstance(item.get('id'), str):
                raise ValueError('Each trace item needs an id')
            identifier = item['id']
            if identifier in items:
                add('error', 'DUPLICATE_TRACE', 'Duplicate traceability row.', trace, identifier=identifier)
            items[identifier] = item
            if identifier not in by_id:
                add('error', 'TRACE_UNKNOWN_ID', 'Trace item has no definition in the supplied documents.', trace, identifier=identifier)
            status = item.get('status')
            if not isinstance(status, str):
                raise ValueError('Trace status must be text')
            if status not in {'confirmed', 'decision', 'assumption', 'tbd'}:
                add('error', 'TRACE_STATUS', 'Use confirmed, decision, assumption, or tbd.', trace, identifier=identifier)
            sources = array(item, 'sources')
            if status in {'confirmed', 'decision'} and not sources:
                add('error', 'UNSUPPORTED_CLAIM', 'Confirmed facts and decisions need recorded sources.', trace, identifier=identifier)
            if status in {'assumption', 'tbd'}:
                add('warning', 'TENTATIVE_CLAIM', 'This row is not a confirmed requirement/decision.', trace, identifier=identifier)
            for source in sources:
                if not isinstance(source, str) or source not in source_ids:
                    add('error', 'TRACE_SOURCE_REF', 'Unknown source id: ' + str(source), trace, identifier=identifier)
            for field, prefix in [('scenarios', 'S-'), ('acceptance', 'AC-')]:
                refs = array(item, field)
                if identifier.startswith(('F-', 'R-')) and not refs:
                    add('error', 'TRACE_TEST_COVERAGE', 'Missing ' + field + ' mapping.', trace, identifier=identifier)
                for ref in refs:
                    if not isinstance(ref, str) or not ref.startswith(prefix) or ref not in by_id:
                        add('error', 'TRACE_TEST_REF', 'Unknown or wrong-type ' + field + ' id: ' + str(ref), trace, identifier=identifier)
        for identifier in by_id:
            if identifier.startswith(('F-', 'R-')) and identifier not in items:
                entry = by_id[identifier][0]
                add('error', 'TRACE_MISSING_ITEM', 'Requirement/rule has no provenance and test mapping.', entry.path, entry.line, identifier)
    else:
        add('warning', 'TRACE_NOT_CHECKED', 'No --trace file: source integrity and source-to-test coverage were not checked.')

    for doc in documents:
        seen = set()
        for line, content in enumerate(doc.lines, 1):
            for match in ID.finditer(content):
                identifier = match.group()
                if identifier not in known and identifier not in seen:
                    add('error', 'UNRESOLVED_ID', 'Referenced id has no definition in this document set or declared external references.', doc.path, line, identifier)
                    seen.add(identifier)
    errors = sum(f['severity'] == 'error' for f in findings)
    warnings = sum(f['severity'] == 'warning' for f in findings)
    result = {'scope': 'static_document_checks', 'profile': profile, 'documents': [str(d.path) for d in documents],
              'result': 'FAIL' if errors else ('PASS_WITH_WARNINGS' if warnings else 'PASS'),
              'errors': errors, 'warnings': warnings, 'definitions': len(definitions),
              'features': len(features), 'source_count': len(source_ids), 'findings': findings, 'limitations': LIMITATIONS}
    return result, protected


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('documents', nargs='+', type=Path)
    parser.add_argument('--profile', choices=['prd', 'feature', 'document'], default='prd')
    parser.add_argument('--trace', type=Path, help='Optional source and requirement-to-test mapping JSON')
    parser.add_argument('--format', choices=['text', 'json'], default='text')
    parser.add_argument('--report', type=Path, help='Save JSON report to a separate output path')
    parser.add_argument('--strict', action='store_true', help='Also return nonzero for warnings; never implies semantic correctness')
    args = parser.parse_args(argv)
    try:
        result, protected = validate(args.documents, args.profile, args.trace)
        if args.report:
            if args.report.resolve() in protected:
                raise ValueError('Report path must not overwrite a document, trace file or source')
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    except (OSError, ValueError, UnicodeError) as exc:
        print(json.dumps({'result': 'INPUT_ERROR', 'error': str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
    if args.format == 'json':
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"{result['result']}: {result['errors']} errors, {result['warnings']} warnings (static checks only)")
        for finding in result['findings']:
            location = f"{finding['path'] or ''}:{finding['line'] or ''}"
            print(f"{finding['severity'].upper()} {finding['code']} {finding['id'] or ''} {location} {finding['message']}")
        print('Not checked: business meaning, source authority, independent readers, engines or live APIs.')
    return 1 if result['errors'] or (args.strict and result['warnings']) else 0


if __name__ == '__main__':
    raise SystemExit(main())
