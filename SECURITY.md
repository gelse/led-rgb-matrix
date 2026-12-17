# Security policy

## Supported versions

Only the latest commit on the default branch is supported; bug fixes are
applied there. There are no tagged releases yet.

## Reporting a vulnerability

Please **do not** open a public issue for security problems. Report them
privately via a GitHub Security Advisory on this repository. Include:

- A description of the issue and its impact.
- Steps to reproduce.
- Affected version/commit.

You can expect an acknowledgement within a reasonable time and a fix or
mitigation before public disclosure.

## Trust boundary

This is a single-user, secured-homelab tool, not a public-facing service:

- **No authentication is added to Home Assistant** (per project policy).
  Home Assistant is accessed via its REST API with a long-lived access
  token supplied by the operator.
- The HA token lives only in `config/global.json`, which is gitignored.
  Never commit it.
- The display itself has no authentication; it is intended to run on a
  trusted local network (or the operator's LAN) only.
- `config/display.json` is treated as **trusted input**. The alert widget
  evaluates condition expressions by parsing them into an AST, rejecting any
  node type outside a strict allowlist (literals, comparisons, boolean and
  arithmetic operators), compiling the validated tree, and executing it with
  empty builtins; the only allowed variable is `x`. Config operators control
  these expressions; do not load untrusted config files.

## Secrets handling

- Keep `config/global.json` and `config/display.json` out of version control
  (they are gitignored).
- If you suspect a token has leaked, rotate it in Home Assistant
  (Profile → Long-Lived Access Tokens) and update `config/global.json`.
