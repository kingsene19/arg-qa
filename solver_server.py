"""Expose mu-toksia using one JSON request and response per TCP connection."""
import json
import os
import socket
import socketserver
import sys
import subprocess
import tempfile

PORT = int(os.environ.get("PORT", "8019"))
TASK_TIMEOUT = int(os.environ.get("TASK_TIMEOUT", "20"))
SOLVER_BIN = os.environ.get("MU_TOKSIA", "/app/mu-toksia")
ALLOWED_TASKS = {"SE-GR", "EE-CO", "EE-PR", "EE-ST", "SE-ID"}
MAX_REQUEST = 1 << 20


def solve(task, tgf):
    with tempfile.NamedTemporaryFile(mode="w", suffix=".tgf") as framework:
        framework.write(tgf)
        framework.flush()
        try:
            proc = subprocess.run(
                [SOLVER_BIN, "-p", task, "-f", framework.name, "-fo", "tgf"],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                universal_newlines=True, timeout=TASK_TIMEOUT,
            )
            return {"rc": proc.returncode, "out": proc.stdout, "err": proc.stderr}
        except subprocess.TimeoutExpired:
            return {"rc": -1, "out": "", "err": "Solver time limit exceeded."}


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(30)
        try:
            line = self.rfile.readline(MAX_REQUEST + 1)
            if len(line) > MAX_REQUEST or not line.endswith(b"\n"):
                raise ValueError("Request too large or incomplete.")
            request = json.loads(line)
            task, tgf = request["task"], request["tgf"]
            if task not in ALLOWED_TASKS or not isinstance(tgf, str) or not tgf:
                raise ValueError("Invalid solver request.")
            response = solve(task, tgf)
        except (ValueError, KeyError, TypeError, OSError) as error:
            response = {"rc": -1, "out": "", "err": str(error)}
        self.wfile.write((json.dumps(response) + "\n").encode())


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    if "--healthcheck" in sys.argv:
        with socket.create_connection(("127.0.0.1", PORT), timeout=5) as connection:
            connection.sendall((json.dumps({"task": "SE-GR", "tgf": "1\n#\n"}) + "\n").encode())
            with connection.makefile() as stream:
                response = json.loads(stream.readline(MAX_REQUEST))
        sys.exit(0 if response.get("rc") == 0 and response.get("out", "").strip() == "[1]" else 1)
    else:
        with Server(("0.0.0.0", PORT), Handler) as server:
            server.serve_forever()
