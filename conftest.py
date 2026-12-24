import os
import sys

# Make `import src.*` work when running pytest from the project root.
sys.path.insert(0, os.path.dirname(__file__))

# E2E tests need a live app + a browser (Playwright); exclude from the default run.
# Run them explicitly with: pytest tests/e2e
collect_ignore = ["tests/e2e"]
