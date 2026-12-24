"""Sandboxed Python execution — the agent can run code it writes, safely.

The code is written by an LLM, so it is UNTRUSTED. Executed naively it could
delete files, read secrets, open network connections, or spin forever. We run
each snippet in a throwaway Docker container that is locked down on every axis:

  --network none          no network access at all
  --memory / --cpus       capped compute so it can't starve the host
  --pids-limit            blocks fork bombs
  --read-only + tmpfs     no writing to the host; a small scratch /tmp only
  --user nobody           non-root inside the container
  --rm                    the container is destroyed on exit (clean slate)
  timeout + force-kill    a runaway snippet is killed after SANDBOX_TIMEOUT

Whatever happens — output, a runtime error, or a timeout — comes back as a
STRING. A sandbox failure is never an exception that crashes the agent loop;
it's a tool result the model reads and reacts to.

Honest scoping note: containers share the host kernel, so this is not bulletproof
against a kernel exploit. For a portfolio project a network-disabled, resource-
capped, hard-timeout container is a well-reasoned choice; production would add a
microVM (Firecracker) or gVisor. See study-guide Topic 5.
"""
import subprocess
import uuid

from .. import config

MAX_OUTPUT_CHARS = 4000  # keep tool results token-cheap


def docker_available() -> bool:
    """True if a Docker daemon is reachable — used to decide whether to register."""
    try:
        result = subprocess.run(
            ["docker", "version"],
            capture_output=True,
            timeout=10,
        )
        return result.returncode == 0
    except Exception:
        return False


def _normalize_code(code: str) -> str:
    """Repair a common model quirk: literal '\\n'/'\\t' instead of real newlines.

    Some models emit doubly-escaped whitespace in tool arguments, so the code
    arrives as one broken line. We only repair when the snippet has NO real
    newlines but DOES contain escaped ones — multi-line code the model got right
    is left completely untouched.
    """
    if "\n" not in code and ("\\n" in code or "\\t" in code):
        try:
            return code.encode("utf-8").decode("unicode_escape")
        except Exception:
            return code
    return code


def run_python(code: str) -> str:
    """Run a Python snippet in a locked-down container and return its output."""
    code = _normalize_code(code)
    name = f"agent-sbx-{uuid.uuid4().hex[:12]}"
    cmd = [
        "docker", "run", "--rm", "-i",
        "--name", name,
        "--network", "none",
        "--memory", "256m",
        "--cpus", "0.5",
        "--pids-limit", "128",
        "--read-only",
        "--tmpfs", "/tmp:rw,size=64m",
        "--user", "nobody",
        config.SANDBOX_IMAGE,
        "python", "-",  # read the script from stdin (avoids all shell-escaping issues)
    ]

    try:
        proc = subprocess.run(
            cmd,
            input=code,
            capture_output=True,
            text=True,
            timeout=config.SANDBOX_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        # The wait timed out; make sure the container is actually gone.
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
        return f"Error: execution timed out after {config.SANDBOX_TIMEOUT}s"
    except FileNotFoundError:
        return "Error: Docker is not installed or not on PATH."
    except Exception as e:
        return f"Error: could not run sandbox: {e}"

    stdout = (proc.stdout or "").strip()
    stderr = (proc.stderr or "").strip()

    if proc.returncode != 0:
        # A non-zero exit means the code raised. Hand the traceback back so the
        # model can see what went wrong and try again.
        detail = stderr or stdout or f"exited with code {proc.returncode}"
        return _truncate(f"Error: {detail}")

    if not stdout:
        return "(ran successfully but produced no output — remember to print() results)"
    return _truncate(stdout)


def _truncate(text: str) -> str:
    if len(text) > MAX_OUTPUT_CHARS:
        return text[:MAX_OUTPUT_CHARS] + "\n… (output truncated)"
    return text
