"""Isolated, bounded workers for Scout. Public text is never executable."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from . import scout, scout_local

ROOT = Path(__file__).resolve().parents[2]


def _worker(code, payload, timeout):
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LANG") if k in os.environ}
    with TemporaryDirectory(prefix="mnq-scout-") as folder:
        script = Path(folder, "strategy.py")
        script.write_text(code, encoding="utf-8")
        done = subprocess.run([sys.executable, "-I", "-B", str(script)], cwd=folder, env=env,
                              input=json.dumps(payload).encode(), capture_output=True, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode:
        raise ValueError("Isolated worker failed. Check the local runtime and development archive.")
    return json.loads(done.stdout)


def evaluate(card, *, attempts, directory):
    # Only normalized, finite numeric rules and allowlisted enums enter the generated strategy.
    # Keep website prose, URLs and the rest of the proposal outside Python source.
    normalized, _ = scout.normalize(card)
    rules = {key: normalized.pop(key) for key in ("entry", "stop", "exit")}
    code = f"""import sys, json
from pathlib import Path
sys.path.insert(0, {str(ROOT)!r})
from trading_research.futures import scout_test
def offline(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo', 'subprocess.Popen', 'os.system'):
        raise PermissionError(event)
sys.addaudithook(offline)
item = json.load(sys.stdin)
item['card'].update({rules!r})
result = scout_test.evaluate(item['card'], attempts=item['attempts'], directory=Path(item['directory']))
print(json.dumps(result, allow_nan=False))
"""
    return _worker(code, dict(card=normalized, attempts=attempts, directory=str(Path(directory).resolve())), 900)


def variant(card, model):
    """A user-installed local GGUF may suggest one bounded change before any results are seen."""
    code = """import json, sys
from llama_cpp import Llama
item = json.load(sys.stdin)
llm = Llama(model_path=item['path'], n_ctx=2048, seed=17, verbose=False)
prompt = ('Suggest one fixed stop in whole MNQ ticks for a robustness variation of the following '
          'entry and exit. Change the source stop by 10 to 25 percent. Reply as JSON {"ticks": integer}. '
          + json.dumps(item['rules']))
answer = llm.create_chat_completion(messages=[dict(role='user', content=prompt)],
    response_format={'type':'json_object'}, temperature=0, max_tokens=40)
print(answer['choices'][0]['message']['content'])
"""
    rules = {k: card[k] for k in ("entry", "stop", "exit")}
    if Path(model).resolve() == scout_local.MODEL and scout_local.installed():
        ticks = scout_local.ask("Suggest one alternate positive integer stop distance in ticks. "
                                "Change the original by 10 to 25 percent. Four ticks equal one point.",
                                rules, dict(ticks=dict(type="integer")))["ticks"]
    else:
        ticks = _worker(code, dict(path=str(Path(model).resolve()), rules=rules), 120).get("ticks")
    old = card["stop"]["value"] * (4 if card["stop"]["unit"] == "points" else 1)
    if type(ticks) is not int or not .10 * old <= abs(ticks - old) <= .25 * old:
        raise ValueError("Local model returned an invalid stop variation.")
    return dict(card, stop=dict(type="fixed", value=ticks, unit="ticks"),
                source_title="Local AI variation · " + card["source_title"][:960],
                mechanism=f"Local AI stop variation from {old} to {ticks} ticks. " + card["mechanism"][:900])
