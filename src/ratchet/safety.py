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
GIT_OK = {"status", "diff", "log", "show", "branch", "blame"}
BRANCH_LIST = {"-a", "-r", "-v", "-vv", "--all", "--list", "--show-current"}  # anything else creates, renames or deletes
PIP_OK = {"show", "list", "freeze"}
ALLOW = {"git", "pytest", "pip", "ls", "cat", "grep", "head", "tail", "wc", "find"}


def _outside(arg: str) -> bool:
    """Does this argument (or the value glued to an option) name something outside the repo?"""
    if arg.startswith("--"):
        arg = arg.partition("=")[2]
    elif arg.startswith("-"):
        arg = arg[2:]
    return arg.startswith(("/", "~")) or ".." in arg.split("/")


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
    if any(_outside(a) for a in argv):  # after unquoting, so "/etc/passwd" is seen for what it is
        return "deny", "denied: path outside the repo"
    prog, args = argv[0], argv[1:]
    if prog not in ALLOW:
        return "ask", f"{prog!r} is not on the allowlist"
    if prog == "git" and (not args or args[0] not in GIT_OK):
        return "ask", f"git {args[0] if args else ''} is outside the allowed git subcommands"
    if prog == "git" and args[0] == "branch" and not set(args[1:]) <= BRANCH_LIST:
        return "ask", "git branch would change branches"
    if prog == "git" and any(a == "--output" or a.startswith("--output=") for a in args):
        return "ask", "git --output writes a file"
    if prog == "pip":
        if not args or args[0] not in PIP_OK:
            if args[:1] == ["install"] and any(a.startswith("-") or "://" in a or "+" in a for a in args[1:]):
                return "deny", "denied: pip install only accepts plain package names (no flags, URLs, VCS)"
            return "ask", "pip can only show/list/freeze without approval (install downloads and runs code)"
    if prog == "find" and any(a in ("-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprintf", "-fls") for a in args):
        return "ask", "find with -delete/-exec can delete or run commands"
    return "allow", ""
