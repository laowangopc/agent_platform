/** W3C trace context for the collaboration host (ADR 0007). No tracing SDK: calls to Core carry a child traceparent of
 * the request that created the task, so Core's server spans for the task join that trace. */
import {randomBytes} from 'node:crypto';

const TRACEPARENT = /^00-([0-9a-f]{32})-[0-9a-f]{16}-(0[01])$/;

/** A new span id under the same trace and sampling flag, or undefined when `parent` is not a valid traceparent. */
export function childTraceparent(parent) {
  const match = TRACEPARENT.exec(parent || '');
  if (!match) return undefined;
  return '00-' + match[1] + '-' + randomBytes(8).toString('hex') + '-' + match[2];
}
