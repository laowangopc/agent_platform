# Integrated Worker runtime dependencies

This module runs inside the original platform Worker. The authoritative dependency declarations and lock are `worker/pyproject.toml` and `worker/uv.lock`; the unified launcher pins the deployed source and uses the private D-drive runtime environment. This module's `requirements.txt` records the pre-merge direct dependency versions for provenance, rather than defining a second installation. Distribution metadata is captured in Skill subprocess environment receipts; an installed distribution is not proof that a Skill imported it.

`packaging==26.3` is required for PEP 508 dependency declarations and version checks. This version is present in the current runtime environment (filesystem distribution metadata inspected during development). No package installation or Skill execution occurred for this inspection. Missing validators or declared dependencies block the relevant Skill instead of silently installing code.

The application also uses FastAPI, uvicorn, httpx, jsonschema, PyYAML and pycryptodome from the inherited locked environment. It does not install packages on a model's request, resolve remote requirement URLs, or treat dependency metadata as a production sandbox.
