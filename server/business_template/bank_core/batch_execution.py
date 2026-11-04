"""Local bounded case scheduling; independent of platform capacity or rules."""
import asyncio
import json

DEFAULT_CONCURRENCY = 3
MAX_CONCURRENCY = 10
MAX_ATTEMPTS = 3


def retry_mode(job):
    """Retry failed execution only; successful business rejection is not a failure."""
    if not job or job['state'] != 'FAILED':
        return None
    result = json.loads(job.get('result') or '{}')
    status = str(result.get('status', result.get('state', ''))).upper()
    if status in ('CANCELLED', 'CANCELED') or str(job.get('error', '')).endswith(('：CANCELLED', '：CANCELED')):
        return None
    protocol = json.loads(job['binding']).get('protocol')
    if protocol == 'agent-chat' and isinstance(result.get('reportFiles'), list) and result['reportFiles']:
        return 'DOWNLOAD'
    return 'RESUBMIT'


def validate_concurrency(value):
    if type(value) is not int or not 1 <= value <= MAX_CONCURRENCY:
        raise ValueError(f'并发数必须为1至{MAX_CONCURRENCY}的整数')
    return value


async def run_cases(items, concurrency, execute, *, max_attempts=1, should_retry=None):
    """Stop dequeuing on unknown outcomes/errors, but drain all started work."""
    validate_concurrency(concurrency)
    if type(max_attempts) is not int or not 1 <= max_attempts <= MAX_ATTEMPTS:
        raise ValueError('执行次数须为1至3的整数（含首次）')
    pending = iter(items)
    interrupted = False
    errors = []

    async def worker():
        nonlocal interrupted
        while not interrupted:
            try:
                item = next(pending)
            except StopIteration:
                return
            # No await between checking the stop flag and claiming one item.
            try:
                for attempt in range(max_attempts):
                    state = await execute(item)
                    if state == 'UNKNOWN':
                        interrupted = True
                    if (interrupted or state != 'FAILED' or attempt + 1 == max_attempts
                            or (should_retry is not None and not should_retry(item))):
                        break
            except Exception as exc:
                interrupted = True
                errors.append({'applicationId':item['id'], 'exception':type(exc).__name__})

    await asyncio.gather(*(worker() for _ in range(min(concurrency, len(items)))))
    return {'interrupted':interrupted, 'errors':errors}
