"""Container-only execution adapter. No subprocess shell or arbitrary host executable."""
from __future__ import annotations

import asyncio
import os
import json
import re
import tempfile
import uuid
from pathlib import Path

from .common import WorkerError, canonical


async def run_python(script: str, timeout: int = 20, inputs: dict | None = None, configured_image: str | None = None) -> dict:
    image = configured_image or os.getenv("UAP_SANDBOX_IMAGE", "")
    allowed = {x for x in os.getenv("UAP_SANDBOX_ALLOWED_IMAGES", "").split(",") if x}
    if not image or image not in allowed or not re.fullmatch(r'[^\s]+@sha256:[a-f0-9]{64}', image):
        raise WorkerError("SANDBOX_NOT_CONFIGURED", "Sandbox requires an administrator allowlisted image pinned by digest", 503)
    if len(script) > 100_000:
        raise WorkerError("SANDBOX_INPUT_LIMIT", "Script exceeds 100 KB")
    input_json = canonical(inputs or {})
    if len(input_json.encode('utf-8')) > 256000:
        raise WorkerError('SANDBOX_INPUT_LIMIT', 'Sandbox JSON inputs exceed 256 KB', 413)
    root = Path(os.getenv("UAP_SANDBOX_WORK", "D:/CodexRuntime/universal-agent-platform/data/sandbox"))
    root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=root) as temporary:
        script_path = Path(temporary) / "task.py"
        script_path.write_text(script, encoding="utf-8")
        input_path = Path(temporary) / 'input.json'
        input_path.write_text(input_json, encoding='utf-8')
        runner_path = Path(temporary) / 'runner.py'
        runner_path.write_text("import json, runpy\nfrom pathlib import Path\nscope = runpy.run_path('/task.py')\nresult = scope['main'](json.loads(Path('/input.json').read_text(encoding='utf-8')))\nprint(json.dumps({'result': result}, ensure_ascii=False, allow_nan=False))\n", encoding='utf-8')
        container_name = 'uap-sandbox-' + uuid.uuid4().hex
        # No host shell, no network, read-only root, non-root UID, bounded resources.
        command = ["docker", "run", "--name", container_name, "--rm", "--network", "none", "--read-only", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "64", "--memory", "256m", "--cpus", "1", "--user", "65534:65534", "--tmpfs", "/tmp:rw,noexec,nosuid,size=32m"]
        for host_path, target_path in ((script_path, '/task.py'), (input_path, '/input.json'), (runner_path, '/runner.py')):
            command.extend(['--mount', f'type=bind,source={host_path.resolve()},target={target_path},readonly'])
        command.extend([image, 'python', '-I', '/runner.py'])
        try:
            proc = await asyncio.create_subprocess_exec(*command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        except OSError as exc:
            raise WorkerError("SANDBOX_UNAVAILABLE", "Docker CLI is unavailable; no host execution fallback", 503) from exc
        async def bounded_read(stream):
            retained, total = bytearray(), 0
            while chunk := await stream.read(8192):
                total += len(chunk)
                if total > 2_000_000:
                    raise WorkerError('SANDBOX_OUTPUT_LIMIT', 'Sandbox output exceeded its 2 MB stream limit', 413)
                if len(retained) < 100_000:
                    retained.extend(chunk[:100_000-len(retained)])
            return bytes(retained), total
        try:
            values = await asyncio.wait_for(asyncio.gather(bounded_read(proc.stdout), bounded_read(proc.stderr), proc.wait()), timeout=min(max(timeout, 1), 60))
            (out, out_size), (err, err_size), _ = values
        except asyncio.TimeoutError as exc:
            raise WorkerError("SANDBOX_TIMEOUT", "Container task exceeded execution timeout", 504) from exc
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
            # Killing the Docker CLI is insufficient: stop/remove the exact named container.
            cleanup = await asyncio.create_subprocess_exec('docker', 'rm', '-f', container_name, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            try:
                await asyncio.wait_for(cleanup.wait(), timeout=10)
            except asyncio.TimeoutError as exc:
                cleanup.kill()
                await cleanup.wait()
                raise WorkerError('SANDBOX_CLEANUP_UNKNOWN', 'Container cleanup could not be verified; administrator reconciliation required', 503) from exc
            inspection = await asyncio.create_subprocess_exec('docker', 'container', 'ls', '-a', '--filter', f'name=^/{container_name}$', '--format', '{{.Names}}', stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            try:
                remaining, _ = await asyncio.wait_for(inspection.communicate(), timeout=10)
            except asyncio.TimeoutError as exc:
                inspection.kill()
                await inspection.wait()
                raise WorkerError('SANDBOX_CLEANUP_UNKNOWN', 'Container absence could not be verified', 503) from exc
            if inspection.returncode != 0 or remaining.strip():
                raise WorkerError('SANDBOX_CLEANUP_UNKNOWN', 'Exact named container removal is unverified; administrator reconciliation required', 503)
        if proc.returncode:
            raise WorkerError("SANDBOX_EXECUTION_FAILED", "Container runtime or sandboxed task failed; no host fallback", 502)
        return {"stdout": out.decode("utf-8", errors="replace"), "stderr": err.decode("utf-8", errors="replace"), "truncated": out_size > 100_000 or err_size > 100_000, "exitCode": proc.returncode, "image": image, 'containerName': container_name}
