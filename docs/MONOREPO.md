# Monorepo layout — decision & safe migration

## Recommendation: keep `src/` as-is
The original build charter imagined `apps/` + `packages/core`. In practice, `src/`
**already functions as the core package** — the API, worker, CLI, and scripts all
import from it cleanly, and `web/` is already a separate app. The physical move buys
no runtime benefit and rewrites imports across ~40 files, so the pragmatic call is to
**leave it** unless you specifically want the multi-package folder shape.

Current (works today):
```
agent/
├── src/            # the core: agent, tools, memory, knowledge, api, worker, ...
├── web/            # Next.js frontend (already a separate app)
├── infra/k8s/      # deploy
├── scripts/ tests/ docs/ migrations/
```

## If you do want the monorepo shape
Do it as a verified, reversible step (never blind). On a branch:

```bash
git checkout -b monorepo
mkdir -p packages/core
git mv src packages/core/src           # keep the package name 'src' -> no import churn
# point tooling at the new path:
#   - conftest.py: sys.path.insert(0, "packages/core")
#   - alembic 'migrations/env.py' + Dockerfile COPY paths
#   - pytest rootdir / CI working-dir
python -m pytest -q                    # MUST stay green before committing
```
Keeping the inner package named `src` means `import src.*` keeps working — you only
adjust a few path references, not every import. Rename `src` -> `hiro` only if you
also do a project-wide find/replace of `src.` -> `hiro.` and re-run the full suite.

## Verdict
Not worth the churn for a solo/portfolio project. Revisit only if multiple deployable
packages need to be versioned independently.
