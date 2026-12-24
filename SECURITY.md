# HIRO — Security

## Before any public/shared deployment, run a security pass

HIRO handles auth, per-user data, untrusted tool inputs, and (optionally) code
execution — so review it before exposing it beyond your own machine.

### 1. Automated pentest (strix)
Use the `strix` tooling to scan the running app for vulnerabilities:
```bash
# point strix at a running instance (staging), e.g.
strix scan http://localhost:8000
# or the repo, for a code-level pass
strix scan .
```
Triage findings and apply the fix-vulnerabilities workflow before shipping.

### 2. Manual pre-deploy checklist
- [ ] `JWT_SECRET` is a long random value (32+ chars), not the default.
- [ ] `LOCAL_MODE=false` for any multi-user/public deployment (it disables auth).
- [ ] Managed Postgres + Redis (not the in-container dev ones); backups on.
- [ ] Rate limits reviewed (`RL_*` in config) for your expected load.
- [ ] Secrets come from a secret store / env, never committed (`.env` is gitignored).
- [ ] TLS in front (ingress + cert-manager, or a reverse proxy).
- [ ] `run_python` code sandbox: keep it disabled in shared deploys unless running
      under a hardened runtime (gVisor / Kata / microVM). It is auto-disabled where
      no Docker daemon is available.
- [ ] Uploaded documents & web-search results are treated as untrusted content;
      the agent grounds answers but never executes instructions found in them.

## Trust model of autonomous learning
Self-learned facts are stored at low confidence and are reviewable/prunable in the
Learning Journal (🧠 Brain). Contradiction detection flags conflicting facts. Treat
autonomously-acquired knowledge as lower-trust than what the user explicitly teaches.

## Reporting
Found an issue? Open a private security advisory rather than a public issue.
