# WrenAI governed-query spike (2026-11-20)

TEST_ONLY experiment, not part of the delivery package. Report: `docs/WrenAI受控问数试接-20261119.md`.

    python3 -m venv venv && venv/bin/pip install "wrenai[postgres]==0.18.0"   # versions actually used: requirements.lock.txt
    psql -h 127.0.0.1 -p 55433 -U <admin> -d wren_spike -f setup.sql        # synthetic two-tenant data
    venv/bin/python -B spike.py --output results.json

* `mdl.py` derives a Wren MDL manifest from a UAP domain package's object types, with a tenant row-level rule on every model.
* `spike.py` runs hand-written SQL in place of model output (no model is called) and records each check.
* `results-20261120.json` is the recorded run: 19 of 19 checks passed.
