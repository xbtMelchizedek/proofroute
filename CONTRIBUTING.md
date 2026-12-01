# Contributing

- `pip install -e ".[dev]" && pytest -q` must pass; `python3 scripts/secret_scan.py` must report 0 findings.
- Conventional commits. Say what you measured in the commit body.
- Board rows come from real signed runs only. Sample or demo data must be labeled and kept out of `data/runs/`.
- New tasks: clean-room code you wrote, a failing baseline, visible and hidden tests, no network.
- Estimated numbers carry `estimated: true` and a method (see aimeter SPEC).
