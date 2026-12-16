"""run_shell policy: pure functions, no I/O. classify() returns (verdict, reason):
  allow = on the allowlist, runs without asking
  ask   = legitimate but destructive or off-allowlist (git push, rm <file>, python x.py ...): human approval required
  deny  = never runs, even if a human would approve (recursive delete, force flags, pipes/chaining, network, sudo, paths outside the repo)"""
import re
import shlex

# (regex on the raw command string, reason). Checked first so blocks say *why*.
DENY = [
    (r"\brm\s+(-\w*[rf]|--recursive|--force)", "recursive/forced delete"),
    (r"\bgit\s+(reset\s+--hard|clean|checkout\s+--|restore)\b", "discards working-tree changes"),
    (r"(--force\b|\s-f\b|--force-with-lease)", "force flag"),
    (r"\|\s*(sudo\s+)?(ba|z|da|k)?sh\b|\|\s*python", "piping into a shell/interpreter"),
    (r"\b(curl|wget|nc|ncat|ssh|scp|rsync|ftp|telnet)\b", "network access"),
    (r"\b(sudo|su|chmod|chown|dd|mkfs|mount|kill|pkill)\b", "privileged/system command"),
    (r"(;|&&|\|\||\||`|\$\(|>|<)", "shell operators (pipes, chaining, redirects, substitution) are not supported"),
    (r"(^|\s)(/|~)|\.\./", "path outside the repo"),
]
GIT_OK = {"status", "diff", "log", "show", "add", "commit", "branch", "blame"}
PIP_OK = {"show", "list", "freeze"}
ALLOW = {"git", "pytest", "pip", "ls", "cat", "grep", "head", "tail", "wc", "find"}


def classify(cmd: str) -> tuple[str, str]:
    for pat, why in DENY:
        if re.search(pat, cmd):
            return "deny", f"denied: {why}"
    try:
        argv = shlex.split(cmd)
    except ValueError as e:
        return "deny", f"denied: unparseable command ({e})"
    if not argv:
        return "deny", "denied: empty command"
    prog, args = argv[0], argv[1:]
    if prog not in ALLOW:
        return "ask", f"{prog!r} is not on the allowlist"
    if prog == "git" and (not args or args[0] not in GIT_OK):
        return "ask", f"git {args[0] if args else ''} is outside the allowed git subcommands"
    if prog == "pip":
        if not args or args[0] not in PIP_OK | {"install"}:
            return "ask", "pip subcommand outside show/list/freeze/install"
        if args[0] == "install" and any(a.startswith("-") or "://" in a or "+" in a for a in args[1:]):
            return "deny", "denied: pip install only accepts plain package names (no flags, URLs, VCS)"
    if prog == "find" and any(a in ("-delete", "-exec", "-execdir", "-ok") for a in args):
        return "ask", "find with -delete/-exec can delete or run commands"
    return "allow", ""
