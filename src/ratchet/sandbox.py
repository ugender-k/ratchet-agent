"""`--sandbox docker`: run_tests and run_shell inside a throwaway container. Read, write and git tools stay on the host.

The container gets the repo (read-write), no network, and none of the host environment. Anything host-side git might
execute (.git) and the host virtualenv are mounted read-only."""
import os
import subprocess
import uuid
from pathlib import Path

IMAGE = "ratchet-sandbox"
BUILD = f"docker build --target cli -t {IMAGE} ."  # from a ratchet checkout


def check(image: str) -> str | None:
    """Why the sandbox cannot be used, or None if it can."""
    try:
        r = subprocess.run(["docker", "image", "inspect", image], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"cannot run docker: {e}"
    if r.returncode == 0:
        return None
    return f"docker image {image!r} is not available ({r.stderr.strip()[:200]}). Start Docker, then build it: {BUILD}"


def command(root: Path, image: str, argv: list[str]) -> tuple[str, list[str]]:
    """(container name, `docker run` command) for one tool execution."""
    name = f"ratchet-sbx-{uuid.uuid4().hex[:12]}"
    readonly = [*root.rglob(".git"), root / ".venv", root / "venv"]
    # p.resolve() == p: never follow a link, or code in the repo could have any host directory mounted on the next run
    mounts = [f"{p}:/work/{p.relative_to(root)}:ro" for p in readonly if p.exists() and p.resolve() == p]
    return name, ["docker", "run", "--rm", "--init", "--name", name, "--pull", "never", "--network", "none",
                  "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "512",
                  "--user", f"{os.getuid()}:{os.getgid()}",
                  "-e", "HOME=/tmp", "-e", "LANG=C.UTF-8", "-e", "PYTHONDONTWRITEBYTECODE=1",
                  *(a for m in [f"{root}:/work", *mounts] for a in ("-v", m)),
                  "-w", "/work", "--entrypoint", argv[0], image, *argv[1:]]


def remove(name: str) -> None:
    """Killing the docker client does not stop the container."""
    try:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        pass
