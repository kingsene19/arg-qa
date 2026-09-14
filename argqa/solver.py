from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
from functools import lru_cache

TASKS = {"SE-GR", "EE-CO", "EE-PR", "EE-ST", "SE-ID"}
MAX_RESPONSE = 16 << 20


class SolverError(RuntimeError):
    """The configured solver could not return an exact result."""


def backend_info():
    if os.environ.get("ARGQA_SEMANTICS_BACKEND", "solver") == "python":
        return {"backend": "python", "configured": True}
    host = os.environ.get("SOLVER_HOST")
    binary = shutil.which(os.environ.get("MU_TOKSIA", "mu-toksia"))
    return {"backend": "mu-toksia", "transport": "tcp" if host else "local",
            "configured": bool(host or binary)}


def parse_extensions(output, task, originals):
    # ICCMA EE output is [\n[1,2]\n[3]\n], WITHOUT commas between sets.
    compact = re.sub(r"\s+", "", output)
    member_list = r"\[(?:[0-9]+(?:,[0-9]+)*)?\]"
    if task.startswith("SE-"):
        if not re.fullmatch(member_list, compact):
            raise ValueError("invalid single-extension output")
        groups = [compact[1:-1]]
    else:
        if not re.fullmatch(r"\[(?:" + member_list + r"(?:,?" + member_list + r")*)?\]", compact):
            raise ValueError("invalid extension-list output")
        groups = re.findall(r"\[([^\[\]]*)\]", compact[1:-1])
    result = set()
    for group in groups:
        aliases = group.split(",") if group else []
        if any(alias not in originals for alias in aliases) or len(set(aliases)) != len(aliases):
            raise ValueError("invalid argument in solver output")
        result.add(frozenset(originals[alias] for alias in aliases))
        if len(result) > 20_000:
            raise SolverError("The solver returned more than 20,000 extensions.")
    if task != "EE-ST" and not result:
        raise ValueError("solver returned no extensions")
    return tuple(sorted(result, key=lambda ext: (len(ext), sorted(ext))))


@lru_cache(maxsize=32)
def _solve_cached(arguments, attacks, task, host, port, binary, timeout):
    aliases = {arg: str(i + 1) for i, arg in enumerate(arguments)}
    originals = {alias: arg for arg, alias in aliases.items()}
    tgf = "\n".join([*aliases.values(), "#", *(
        f"{aliases[source]} {aliases[target]}" for source, target in attacks
    )]) + "\n"
    try:
        if host:
            request = (json.dumps({"task": task, "tgf": tgf}) + "\n").encode()
            if len(request) > 1 << 20:
                raise SolverError("The framework exceeds the solver's 1 MiB request limit.")
            with socket.create_connection((host, port), timeout=timeout) as connection:
                connection.sendall(request)
                with connection.makefile("rb") as stream:
                    line = stream.readline(MAX_RESPONSE + 1)
            if len(line) > MAX_RESPONSE or not line.endswith(b"\n"):
                raise ValueError("incomplete or oversized response")
            response = json.loads(line)
        else:
            executable = shutil.which(binary)
            if not executable:
                raise SolverError("mu-toksia is unavailable. Start the app with docker compose up --build, "
                                  "or configure SOLVER_HOST or MU_TOKSIA for local development.")
            with tempfile.NamedTemporaryFile("w", suffix=".tgf") as framework:
                framework.write(tgf)
                framework.flush()
                process = subprocess.run(
                    [executable, "-p", task, "-f", framework.name, "-fo", "tgf"],
                    capture_output=True, text=True, timeout=timeout,
                )
            response = {"rc": process.returncode, "out": process.stdout}
        if response["rc"] != 0:
            raise SolverError("mu-toksia could not complete the requested semantics (failure or time limit).")
        if len(response["out"]) > MAX_RESPONSE:
            raise SolverError("Solver output exceeded 16 MiB.")
        return parse_extensions(response["out"], task, originals)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        raise SolverError("Could not compute extensions with mu-toksia: " + str(error)) from error


def solve(arguments, attackers, task):
    if task not in TASKS:
        raise SolverError("Unsupported solver task.")
    # mu-toksia 2019 can hang on a zero-argument TGF. Its unique extension
    # under every supported semantics is the empty set.
    if not arguments:
        return [frozenset()]
    try:
        timeout = float(os.environ.get("SOLVER_TIMEOUT", "25"))
        port = int(os.environ.get("SOLVER_PORT", "8019"))
        if timeout <= 0 or not 1 <= port <= 65535:
            raise ValueError()
    except ValueError:
        raise SolverError("Invalid SOLVER_TIMEOUT or SOLVER_PORT configuration.") from None
    return list(_solve_cached(
        tuple(arguments), tuple(sorted((a, b) for b in arguments for a in attackers[b])), task,
        os.environ.get("SOLVER_HOST", ""), port, os.environ.get("MU_TOKSIA", "mu-toksia"), timeout,
    ))
