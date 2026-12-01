// ADR 0007: the collaboration host continues the creating request's trace on its calls to Core. No network.
import test from 'node:test';
import assert from 'node:assert/strict';
import {childTraceparent} from '../trace-context.mjs';

test('a child traceparent keeps the trace id and sampling flag with a new span id', () => {
  const parent = '00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01';
  const child = childTraceparent(parent);
  assert.match(child, /^00-4bf92f3577b34da6a3ce929d0e0e4736-[0-9a-f]{16}-01$/);
  assert.notEqual(child.split('-')[2], '00f067aa0ba902b7');
});

test('missing or malformed context sends no traceparent', () => {
  for (const value of [undefined, '', 'nonsense', '00-short-00f067aa0ba902b7-01', '01-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01']) {
    assert.equal(childTraceparent(value), undefined);
  }
});
