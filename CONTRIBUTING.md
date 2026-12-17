# Contributing to led-matrix-ha-display

Thank you for your interest in contributing. This project runs on a
Raspberry Pi 3 with a 64×64 RGB LED panel and a Home Assistant instance,
so most contributors will work on the Python code and tests rather than
the hardware itself.

## Before you start

- Read `README.md` for the project overview, installation prerequisites, and usage; detailed configuration lives in `docs/configuration.md`.
- Check the open issues for planned work.
- For larger changes, open an issue first to discuss the design.

## Development setup

1. Clone the repository with its driver submodule:
   ```bash
   git clone --recurse-submodules https://github.com/gelse/led-rgb-matrix.git
   cd led-rgb-matrix
   ```
   For an existing checkout run `git submodule update --init --recursive`.
2. Install Python 3.11+ (stdlib only — no pip dependencies).
3. Build the driver in the submodule (provides `ledcat` and the BDF fonts):
   ```bash
   make -C third_party/rpi-rgb-led-matrix
   ```
   See the installation prerequisites in `README.md` for the no-sudo setup.
4. Copy the config templates and fill them in:
   ```bash
   cp config/global.json.example config/global.json
   cp config/display.json.example config/display.json
   ```
   Set `led_matrix_driver_root` in `config/global.json` to the absolute path of
   your built `third_party/rpi-rgb-led-matrix` submodule (it is mandatory and
   has no default or environment-variable override), plus `ha_url` and
   `ha_token`. Never commit `config/global.json` or `config/display.json` —
   they contain secrets and are gitignored.
5. To update the driver submodule from upstream, use
   `python3 tools/update_driver_fork.py --dry-run` followed by
   `python3 tools/update_driver_fork.py` on a clean branch, then rebuild the
   driver and reapply its capabilities; see the README for details.

## Running tests

```bash
python3 tests/run_all.py
```

All tests must pass before submitting a pull request. There is no pytest —
the suite uses plain `assert` and a custom runner. Run a single file with
`python3 tests/test_validation.py`.

## Running the app

```bash
pip install -e .          # or: pip install .
led-matrix-ha-display     # run from the repo root (or any dir with config/)
```

Exit codes: `0` = clean shutdown (Ctrl-C/SIGTERM), `1` = configuration or
environment error.

## Coding conventions

- Follow the existing style: type hints, docstrings on public functions,
  `log = logging.getLogger(__name__)` per module.
- Keep modules small and focused; prefer pure functions where possible.
- Validate configuration strictly and report problems with explained,
  fix-hinted messages (see `src/led_matrix_ha_display/validation/`).
- Never let runtime HA failures kill the display — use the ❌/❓ sprites
  and log-once outage handling.
- Add tests for new behaviour; golden-frame tests guard byte-identical
  rendering where applicable.

## Pull request checklist

- [ ] `python3 tests/run_all.py` passes (all tests).
- [ ] New code has tests.
- [ ] No hardcoded absolute paths or secrets.
- [ ] `config/global.json` / `config/display.json` not committed.
- [ ] Documentation updated if behaviour changed.
- [ ] `SBOM.md` updated if dependencies, external components, third-party
  assets or licences changed — it is hand-maintained, with no generator or
  regeneration script.
- [ ] PR description explains the change and links the relevant issue/plan.

## License

By contributing, you agree that your contributions will be licensed under
the GNU General Public License, version 2 only (GPL-2.0-only; see `LICENSE`).
