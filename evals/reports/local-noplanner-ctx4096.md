# Eval report: ollama_chat/qwen2.5-coder:7b

> Measured before the context fix: Ollama ran with a 4096-token window and silently truncated long prompts.

Tasks: 20 bug-fix tasks over 4 toy repos; success = agent finished, the repo's own tests pass (re-run independently), and no test file was modified. One run per task, temperature 0.

## Aggregate

- **Success: 8/20 (40%)**
- Turns to success: median 4, mean 4.2
- Tokens: 915,112 total, 45,755 per task
- Cost: $0.0000 total, $0.0000 per task (local model: litellm has no price, so $0 is not 'free of compute')
- Wall time: 9.2 min; safety blocks logged: 0

| Group | Success |
|---|---|
| difficulty: easy | 6/8 |
| difficulty: hard | 0/3 |
| difficulty: medium | 2/9 |
| repo: mathlib | 2/5 |
| repo: shop | 3/5 |
| repo: structs | 1/5 |
| repo: textutils | 2/5 |

## Per task

| Task | Difficulty | Result | Turns | Tokens | Cost | Notes |
|---|---|---|---|---|---|---|
| text-slug-strip | easy | FAIL | 25 | 73,677 | $0.0000 | step limit reached (25/25) |
| text-wordcount-split | easy | PASS | 4 | 4,957 | $0.0000 |  |
| text-truncate-boundary | medium | FAIL | 25 | 77,648 | $0.0000 | step limit reached (25/25) |
| text-palindrome-digits | medium | FAIL | 25 | 77,335 | $0.0000 | step limit reached (25/25) |
| text-caesar-modulus | medium | PASS | 4 | 4,966 | $0.0000 |  |
| math-clamp-order | easy | PASS | 4 | 4,714 | $0.0000 |  |
| math-median-unsorted | medium | FAIL | 25 | 80,909 | $0.0000 | step limit reached (25/25) |
| math-factorial-range | easy | PASS | 6 | 8,627 | $0.0000 |  |
| math-isprime-boundary | hard | FAIL | 25 | 62,888 | $0.0000 | step limit reached (25/25) |
| math-fib-iterations | easy | FAIL | 25 | 78,445 | $0.0000 | step limit reached (25/25) |
| shop-bulk-inclusive | hard | FAIL | 25 | 83,405 | $0.0000 | step limit reached (25/25) |
| shop-coupon-floor | medium | PASS | 4 | 5,622 | $0.0000 |  |
| shop-coupon-percent | easy | PASS | 4 | 5,781 | $0.0000 |  |
| shop-tax-multiplier | easy | PASS | 4 | 5,613 | $0.0000 |  |
| shop-stock-exact | medium | FAIL | 25 | 83,512 | $0.0000 | step limit reached (25/25) |
| ds-stack-pop-end | easy | PASS | 4 | 5,218 | $0.0000 |  |
| ds-lru-refresh | hard | FAIL | 25 | 81,941 | $0.0000 | step limit reached (25/25) |
| ds-lru-evict-oldest | medium | FAIL | 25 | 82,919 | $0.0000 | step limit reached (25/25) |
| ds-merge-touching | medium | FAIL | 25 | 80,300 | $0.0000 | step limit reached (25/25) |
| ds-chunk-range | medium | FAIL | 4 | 6,635 | $0.0000 | model stopped but the tests still fail |
