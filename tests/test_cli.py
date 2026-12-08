"""Testes do ponto de entrada (linha de comando)."""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_server_starts_with_non_utf8_redirected_output(tmp_path):
    """Regressão: a bandeja inicia o servidor com a saída descartada; no Windows a codificação
    padrão é cp1252, sem o caractere "→" da mensagem inicial, o que derrubava o servidor."""
    port = _free_port()
    env = {**os.environ, "LUMICONTROL_HOME": str(tmp_path), "LUMICONTROL_SIMULATION": "1",
           "LUMICONTROL_NO_UPDATE_CHECK": "1", "PYTHONIOENCODING": "cp1252", "PYTHONPATH": str(ROOT)}
    env.pop("PYTHONUTF8", None)
    proc = subprocess.Popen([sys.executable, "-m", "lumicontrol", "run", "--no-browser", "--port", str(port)],
                            cwd=tmp_path, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.PIPE)
    try:
        deadline = time.time() + 30
        health = None
        while time.time() < deadline and proc.poll() is None:
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as r:
                    health = json.load(r)
                break
            except OSError:
                time.sleep(0.3)
        assert proc.poll() is None, proc.stderr.read().decode("utf-8", "replace")[-2000:]
        assert health and health["ok"]
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
