"""One call to the signed-in Claude subscription. Needs only the standard library."""
import json
import os
import shutil
import subprocess
from tempfile import TemporaryDirectory


def ask(text, system, tools="", model=None):
    """Run `claude -p` on the signed-in subscription, with no tools unless named. Never the paid API."""
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    extra = (["--allowedTools", tools] if tools else []) + (["--model", model] if model else [])
    with TemporaryDirectory() as folder:
        done = subprocess.run([shutil.which("claude") or "claude", "-p", "--output-format", "json", "--tools", tools,
                               "--strict-mcp-config", "--no-session-persistence", "--system-prompt", system, *extra],
                              input=text, capture_output=True, text=True, encoding="utf8", timeout=900,
                              cwd=folder, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        out = json.loads(done.stdout)
        if done.returncode or out.get("is_error"):
            raise ValueError
        return out["result"]
    except (ValueError, KeyError, TypeError):
        raise RuntimeError("claude -p failed. Run `claude` once to sign in, and check your plan's usage limits.") from None
