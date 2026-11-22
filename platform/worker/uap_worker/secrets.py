"""Docker secret files (/run/secrets/<NAME>) as the Worker's credential source.

The Compose delivery hands credentials to the container as files instead of environment variables, so they do not
appear in `docker inspect`. Loading them into this process's environment keeps every existing os.getenv() read
working; subprocesses still receive only their explicit allowlisted environments. A variable that is already set
(local development, tests) is not overwritten.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

SECRETS_DIR = Path(os.getenv('UAP_SECRETS_DIR', '/run/secrets'))


def load(directory: Path = SECRETS_DIR) -> list[str]:
    loaded = []
    if not directory.is_dir():
        return loaded
    for item in sorted(directory.iterdir()):
        name = item.name
        if not name.isidentifier() or not name.isupper() or not item.is_file() or name in os.environ:
            continue
        os.environ[name] = item.read_text(encoding='utf-8').rstrip('\r\n')
        loaded.append(name)
    return loaded



def _in_workflow_sandbox() -> bool:
    """Temporal re-imports workflow modules in a sandbox that forbids file access; the host process already loaded."""
    module = sys.modules.get('temporalio.workflow')
    return bool(module is not None and module.unsafe.in_sandbox())


LOADED = [] if _in_workflow_sandbox() else load()
