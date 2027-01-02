# Eval report: ollama_chat/qwen2.5-coder:7b

> Measured before the context fix: Ollama ran with a 4096-token window and silently truncated long prompts.

Tasks: 20 bug-fix tasks over 4 toy repos; success = agent finished, the repo's own tests pass (re-run independently), and no test file was modified. One run per task, temperature 0.

## Aggregate

- **Success: 7/20 (35%)**
- Turns to success: median 4, mean 4.0
- Tokens: 1,008,003 total, 50,400 per task
- Cost: $0.0000 total, $0.0000 per task (local model: litellm has no price, so $0 is not 'free of compute')
- Wall time: 10.7 min; safety blocks logged: 0

| Group | Success |
|---|---|
| difficulty: easy | 5/8 |
| difficulty: hard | 0/3 |
| difficulty: medium | 2/9 |
| repo: mathlib | 1/5 |
| repo: shop | 3/5 |
| repo: structs | 1/5 |
| repo: textutils | 2/5 |

## Per task

| Task | Difficulty | Result | Turns | Tokens | Cost | Notes |
|---|---|---|---|---|---|---|
| text-slug-strip | easy | FAIL | 25 | 79,904 | $0.0000 | step limit reached (25/25) |
| text-wordcount-split | easy | PASS | 4 | 5,376 | $0.0000 |  |
| text-truncate-boundary | medium | FAIL | 25 | 78,562 | $0.0000 | step limit reached (25/25) |
| text-palindrome-digits | medium | FAIL | 25 | 78,111 | $0.0000 | step limit reached (25/25) |
| text-caesar-modulus | medium | PASS | 4 | 5,385 | $0.0000 |  |
| math-clamp-order | easy | PASS | 4 | 5,129 | $0.0000 |  |
| math-median-unsorted | medium | FAIL | 25 | 81,182 | $0.0000 | step limit reached (25/25) |
| math-factorial-range | easy | FAIL | 25 | 76,516 | $0.0000 | step limit reached (25/25) |
| math-isprime-boundary | hard | FAIL | 25 | 64,350 | $0.0000 | step limit reached (25/25) |
| math-fib-iterations | easy | FAIL | 25 | 79,952 | $0.0000 | step limit reached (25/25) |
| shop-bulk-inclusive | hard | FAIL | 25 | 84,493 | $0.0000 | step limit reached (25/25) |
| shop-coupon-floor | medium | PASS | 4 | 6,302 | $0.0000 |  |
| shop-coupon-percent | easy | PASS | 4 | 6,461 | $0.0000 |  |
| shop-tax-multiplier | easy | PASS | 4 | 6,293 | $0.0000 |  |
| shop-stock-exact | medium | FAIL | 25 | 84,740 | $0.0000 | step limit reached (25/25) |
| ds-stack-pop-end | easy | PASS | 4 | 5,785 | $0.0000 |  |
| ds-lru-refresh | hard | FAIL | 25 | 83,338 | $0.0000 | step limit reached (25/25) |
| ds-lru-evict-oldest | medium | FAIL | 25 | 83,881 | $0.0000 | step limit reached (25/25) |
| ds-merge-touching | medium | FAIL | 25 | 84,966 | $0.0000 | step limit reached (25/25) |
| ds-chunk-range | medium | FAIL | 4 | 7,277 | $0.0000 | model stopped but the tests still fail |
