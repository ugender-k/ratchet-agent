import os
import sys
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.prompt import Confirm
from rich.syntax import Syntax

from . import sandbox as docker_sandbox
from .config import load_model_config
from .graph import APPROVAL_CLASSES, Limits
from .llm import LLM
from .runner import ALL_SCOPES, Runtime
from .tools.toolbox import TEST_TIMEOUT

app = typer.Typer(help="ratchet: a checkpointed, resumable coding agent. It reads and edits code, runs your tests, and "
                       "never loses progress.", no_args_is_help=True, add_completion=False)
console = Console()


def _echo(verbose: bool):
    def echo(node: str, upd: dict) -> None:
        if node == "plan":
            console.print(f"[dim]plan[/dim] {upd.get('plan', '').strip()[:300] if verbose else ''}")
        elif node == "code":
            p = upd.get("pending")
            console.print(f"[dim]step {upd.get('step')}[/dim] " + (f"[cyan]{p['name']}[/cyan] {p['args'] if verbose else ''}" if p else "[green]model finished[/green]"))
        elif node == "observe" and verbose:
            console.print(f"  [dim]{upd['messages'][0]['content'][:600]}[/dim]")
        elif node in ("gate", "act") and (upd.get("result") or {}).get("error"):
            e = upd["result"]["error"]
            console.print(f"  [red]{e['error_code']}[/red] {e['message'][:200]}")
        elif node == "verify":
            console.print(f"[dim]verify[/dim] tests {'pass' if upd.get('tests_passed') else 'FAIL'}")
    return echo


def _approver(info: dict) -> bool:
    console.print(f"\n[bold yellow]approval needed[/bold yellow]: {info['action']} via {info['tool']}")
    if info.get("diff"):
        console.print(Syntax(info["diff"], "diff", theme="ansi_dark"))
    if info.get("detail") or info["tool"] == "run_shell":
        console.print(f"{info['args']}  ({info.get('detail', '')})")
    return Confirm.ask("Approve?", console=console, default=False)


def _report(rt: Runtime, out) -> None:
    v = out.state
    if out.status == "paused":
        console.print(f"\n[yellow]PAUSED[/yellow] waiting for approval of {out.interrupt['action']} ({out.interrupt['tool']}).")
        console.print(f"Continue with: ratchet resume {out.task_id} --approve   (or --reject)")
        raise typer.Exit(3)
    colour = "green" if out.ok else "red"
    console.print(f"\n[{colour}]{out.status.upper()}[/{colour}] {out.reason[:300]}\n"
                  f"steps={v.get('step')} tokens={v.get('tokens')} cost=${v.get('cost', 0):.4f} elapsed={v.get('elapsed', 0):.1f}s "
                  f"tests_passed={v.get('tests_passed')} blocked_actions={v.get('blocks', 0)}\ntask: {out.task_id}")
    if out.status != "done":
        console.print(f"Raise the limits and continue with: ratchet resume {out.task_id} --max-steps N")
    raise typer.Exit(0 if out.ok else 1)


def _runtime(repo: Path, model: str | None, limits: Limits, via_mcp: bool = False, planner: bool = True,
             allow_test_edits: bool = False,
             test_cmd: str | None = None, test_timeout: float = TEST_TIMEOUT,
             sandbox_image: str | None = None) -> Runtime:
    env = {**os.environ, **({"RATCHET_MODEL": model} if model else {})}
    llm = LLM(load_model_config(env=env))
    factory = None
    if via_mcp:
        from .mcp_client import McpToolClient

        factory = lambda tb: McpToolClient(tb.root, allow_test_edits=tb.allow_test_edits, test_cmd=tb.test_cmd,  # noqa: E731
                                           test_timeout=tb.test_timeout, sandbox_image=tb.sandbox_image).call
    return Runtime(llm, repo, limits, call_tool_factory=factory, planner=planner, allow_test_edits=allow_test_edits,
                   test_cmd=test_cmd, test_timeout=test_timeout, sandbox_image=sandbox_image)


def _sandbox(kind: str | None, image: str) -> str | None:
    """The sandbox image to use, or None. Exits rather than run on the host when a sandbox was asked for and cannot start."""
    if kind is None:
        return None
    problem = f"unknown sandbox {kind!r}; only 'docker' is supported" if kind != "docker" else docker_sandbox.check(image)
    if problem:
        console.print(f"error: {problem}", style="red", markup=False, soft_wrap=True)
        raise typer.Exit(2)
    return image


@app.command()
def run(task: str = typer.Argument(..., help="What to do, e.g. 'the tests fail, fix the bug'"),
        repo: Path = typer.Option(Path("."), help="Git repo with a pytest suite"),
        model: str = typer.Option(None, help="Profile (local|groq|anthropic|openai) or any litellm model string"),
        auto_approve: str = typer.Option("", help=f"Comma list of action types to pre-approve: {','.join(APPROVAL_CLASSES)}. No 'all'."),
        read_only: bool = typer.Option(False, "--read-only", help="Grant only the read scope (review tasks)"),
        max_steps: int = typer.Option(25), max_seconds: float = typer.Option(300.0), max_tokens: int = typer.Option(200_000),
        via_mcp: bool = typer.Option(False, "--via-mcp", help="Call tools through the MCP server over stdio"),
        planner: bool = typer.Option(True, "--planner/--no-planner", help="Run the separate planner role first"),
        allow_test_edits: bool = typer.Option(False, "--allow-test-edits", help="Let the agent write test files and pytest config (including pyproject.toml and setup.cfg)"),
        test_cmd: str = typer.Option(None, help="Command that runs the tests (default: pytest, in the repo's .venv if present)"),
        test_timeout: float = typer.Option(TEST_TIMEOUT, help="Seconds one test run may take"),
        sandbox: str = typer.Option(None, help="'docker': run tests and shell commands in a container with no network"),
        sandbox_image: str = typer.Option(docker_sandbox.IMAGE, help="Image for --sandbox; needs git and the project's test dependencies"),
        interactive: bool = typer.Option(None, help="Prompt for approvals (default: when stdin is a terminal)"),
        verbose: bool = typer.Option(False, "--verbose", "-v")):
    """Run the agent on a task."""
    repo = repo.resolve()
    if not repo.is_dir():
        console.print(f"[red]error:[/red] {repo} is not a directory")
        raise typer.Exit(2)
    image = _sandbox(sandbox, sandbox_image)
    try:
        settings: dict[str, Any] = {"model": model or os.environ.get("RATCHET_MODEL"), "max_steps": max_steps, "max_seconds": max_seconds,
                    "max_tokens": max_tokens, "via_mcp": via_mcp, "planner": planner, "allow_test_edits": allow_test_edits,
                    "test_cmd": test_cmd, "test_timeout": test_timeout, "sandbox_image": image}
        rt = _runtime(repo, settings["model"], Limits(max_steps, max_seconds, max_tokens), via_mcp, planner, allow_test_edits,
                      test_cmd, test_timeout, image)
        console.print(f"[bold]model[/bold] {rt.llm.cfg.model}  [bold]repo[/bold] {repo}")
        out = rt.start(task, scopes=["read"] if read_only else ALL_SCOPES,
                       auto_approve=[a for a in auto_approve.split(",") if a], on_event=_echo(verbose),
                       approver=_approver if (sys.stdin.isatty() if interactive is None else interactive) else None,
                       settings=settings)
    except ValueError as e:
        console.print(f"[red]error:[/red] {e}")
        raise typer.Exit(2) from None
    except Exception as e:  # provider/connection errors: the checkpoint is already saved
        console.print(f"[red]error:[/red] {type(e).__name__}: {str(e)[:300]}")
        raise typer.Exit(2) from None
    _report(rt, out)


@app.command()
def resume(task_id: str = typer.Argument(..., help="Task id (see `ratchet tasks`)"),
           approve: bool = typer.Option(None, "--approve/--reject", help="Answer a pending approval"),
           repo: Path = typer.Option(None, help="Defaults to the repo recorded in the checkpoint"),
           model: str = typer.Option(None),
           max_steps: int = typer.Option(None, help="Defaults to the original run's limit"),
           max_seconds: float = typer.Option(None), max_tokens: int = typer.Option(None),
           interactive: bool = typer.Option(None), verbose: bool = typer.Option(False, "--verbose", "-v")):
    """Resume from the last checkpoint: after a crash/kill, a pending approval, or a limit stop (raise the limits)."""
    probe = Runtime(None, ".", Limits())
    try:
        tid = _find(probe, task_id)
        saved = probe.values(tid)
    finally:
        probe.close()
    s = saved.get("settings") or {}
    given: dict[str, Any] = {"max_steps": max_steps, "max_seconds": max_seconds, "max_tokens": max_tokens}
    limits = Limits(**{k: v if v is not None else s.get(k, getattr(Limits, k)) for k, v in given.items()})
    image = _sandbox("docker" if s.get("sandbox_image") else None, s.get("sandbox_image", ""))
    rt = _runtime(Path(repo or saved["repo"]).resolve(), model or s.get("model"), limits, s.get("via_mcp", False),
                  s.get("planner", True), s.get("allow_test_edits", False),
                  s.get("test_cmd"), s.get("test_timeout", TEST_TIMEOUT), image)
    try:
        out = rt.resume(tid, decision=approve, on_event=_echo(verbose),
                        approver=_approver if (sys.stdin.isatty() if interactive is None else interactive) else None)
    except Exception as e:
        console.print(f"[red]error:[/red] {type(e).__name__}: {str(e)[:300]}")
        raise typer.Exit(2) from None
    _report(rt, out)


def _find(rt: Runtime, task_id: str) -> str:
    match = [t for t in rt.threads() if t.startswith(task_id)]
    if len(match) != 1:
        console.print(f"[red]error:[/red] {'no' if not match else 'ambiguous'} task {task_id!r}. See: ratchet tasks")
        raise typer.Exit(2)
    return match[0]


@app.command()
def show(task_id: str = typer.Argument(..., help="Task id or unique prefix")):
    """What a task did: every tool call, its outcome, and the final diff."""
    rt = Runtime(None, ".", Limits())
    tid = _find(rt, task_id)
    v = rt.values(tid)
    console.print(f"{tid}  {v.get('status')}  {v.get('reason', '')[:200]}\ngoal: {v.get('goal')}\nrepo: {v.get('repo')}\n"
                  f"steps={v.get('step')} tokens={v.get('tokens')} tests_passed={v.get('tests_passed')}", markup=False)
    for m in v.get("messages", [])[2:]:
        text = str(m.get("content") or "").strip()
        if m.get("role") == "assistant":
            calls = [f"{c['function']['name']} {c['function']['arguments']}" for c in m.get("tool_calls") or []]
            for line in calls or [" ".join(text.split())]:  # small models send the call as JSON text
                console.print(f"> {line[:200]}", markup=False)
        else:
            if text.startswith("Result of "):
                text = text.partition("\n")[2].strip()
            console.print(f"    {text.partition(chr(10))[0][:200]}", markup=False)
    if v.get("final_diff"):
        console.print(Syntax(v["final_diff"], "diff", theme="ansi_dark"))


@app.command()
def undo(task_id: str = typer.Argument(..., help="Task id or unique prefix"),
         force: bool = typer.Option(False, "--force", help="Also restore files you have changed since")):
    """Restore the files a task wrote. Commits and shell side effects stay."""
    probe = Runtime(None, ".", Limits())
    tid = _find(probe, task_id)
    repo = probe.values(tid)["repo"]
    probe.close()
    restored, skipped = Runtime(None, repo, Limits()).undo(tid, force)
    console.print(f"restored: {', '.join(restored) or 'nothing'}", markup=False)
    if skipped:
        console.print(f"left alone, changed since the task (use --force): {', '.join(skipped)}", markup=False)
        raise typer.Exit(1)


@app.command()
def tasks():
    """List recorded tasks, newest first."""
    rt = Runtime(None, ".", Limits())
    for t in rt.threads()[:20]:
        v = rt.values(t)
        console.print(f"{t}  {v.get('status', '?'):8} step={v.get('step')} {str(v.get('goal', ''))[:60]}")


@app.command()
def mcp(repo: Path = typer.Option(Path("."), help="Repo the tools operate on"),
        scopes: str = typer.Option("read,write,exec", help="Comma list of scopes this server exposes"),
        test_cmd: str = typer.Option(None, help="Command that runs the tests"),
        test_timeout: float = typer.Option(TEST_TIMEOUT, help="Seconds one test run may take"),
        allow_test_edits: bool = typer.Option(False, "--allow-test-edits", help="Allow writing test files and pytest config (including pyproject.toml and setup.cfg)"),
        sandbox: str = typer.Option(None, help="'docker': run tests and shell commands in a container"),
        sandbox_image: str = typer.Option(docker_sandbox.IMAGE, help="Image for --sandbox")):
    """Run the MCP tool server (stdio)."""
    from .mcp_server import serve

    serve(repo.resolve(), set(scopes.split(",")), allow_test_edits, test_cmd, test_timeout, _sandbox(sandbox, sandbox_image))
