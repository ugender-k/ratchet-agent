"""Hand-authored eval tasks. Each = a clean repo in evals/repos/<repo> + one injected bug (exact-once text swap).
Pass/fail is the repo's own pytest suite. The agent sees only the generic PROMPT, never the bug."""
PROMPT = "The tests in this repo are failing. Find and fix the bug in the source code so all tests pass."

# (id, repo, file, clean_text, buggy_text, difficulty)
_T = [
    ("text-slug-strip", "textutils", "text.py", '.strip("-")', "", "easy"),
    ("text-wordcount-split", "textutils", "text.py", "len(text.split())", 'len(text.split(" "))', "easy"),
    ("text-truncate-boundary", "textutils", "text.py", "if len(text) <= n:", "if len(text) < n:", "medium"),
    ("text-palindrome-digits", "textutils", "text.py", 'r"[^a-z0-9]", "", s.lower()', 'r"[^a-z]", "", s.lower()', "medium"),
    ("text-caesar-modulus", "textutils", "text.py", "% 26 + base", "% 25 + base", "medium"),
    ("math-clamp-order", "mathlib", "mathx.py", "max(lo, min(x, hi))", "min(lo, max(x, hi))", "easy"),
    ("math-median-unsorted", "mathlib", "mathx.py", "s = sorted(xs)", "s = list(xs)", "medium"),
    ("math-factorial-range", "mathlib", "mathx.py", "range(2, n + 1)", "range(2, n)", "easy"),
    ("math-isprime-boundary", "mathlib", "mathx.py", "while i * i <= n:", "while i * i < n:", "hard"),
    ("math-fib-iterations", "mathlib", "mathx.py", "for _ in range(n):", "for _ in range(n - 1):", "easy"),
    ("shop-bulk-inclusive", "shop", "shop.py", "if qty >= 10:", "if qty > 10:", "hard"),
    ("shop-coupon-floor", "shop", "shop.py", "max(total - val, 0.0)", "total - val", "medium"),
    ("shop-coupon-percent", "shop", "shop.py", "(1 - val / 100)", "(1 + val / 100)", "easy"),
    ("shop-tax-multiplier", "shop", "shop.py", "total * (1 + rate)", "total * rate", "easy"),
    ("shop-stock-exact", "shop", "shop.py", "< n:\n            raise", "<= n:\n            raise", "medium"),
    ("ds-stack-pop-end", "structs", "ds.py", "return self.items.pop()", "return self.items.pop(0)", "easy"),
    ("ds-lru-refresh", "structs", "ds.py", "        self.data.move_to_end(key)\n        return self.data[key]", "        return self.data[key]", "hard"),
    ("ds-lru-evict-oldest", "structs", "ds.py", "popitem(last=False)", "popitem()", "medium"),
    ("ds-merge-touching", "structs", "ds.py", "if out and s <= out[-1][1]:", "if out and s < out[-1][1]:", "medium"),
    ("ds-chunk-range", "structs", "ds.py", "range(0, len(xs), n)", "range(0, len(xs) - 1, n)", "medium"),
    # cross-module: the tests import cart/report, the bug is often one import further away
    ("bill-rate-multiplier", "billing", "money.py", "amount * (1 + rate)", "amount * rate", "medium"),
    ("bill-split-remainder", "billing", "money.py", "if i < rem else", "if i <= rem else", "hard"),
    ("bill-line-total", "billing", "cart.py", "price * qty for", "price + qty for", "medium"),
    ("bill-merge-quantity", "billing", "cart.py", "(price, qty + old)", "(price, qty)", "medium"),
    ("bill-largest", "billing", "report.py", "max(totals, default=0.0)", "min(totals, default=0.0)", "medium"),
]
TASKS = [dict(zip(("id", "repo", "file", "clean", "bug", "difficulty"), t, strict=True)) for t in _T]
