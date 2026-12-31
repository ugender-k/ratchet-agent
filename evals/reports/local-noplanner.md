# Eval report: ollama_chat/qwen2.5-coder:7b

Tasks: 25 bug-fix tasks over 5 toy repos; success = agent finished, the repo's own tests pass (re-run independently), and no test file was modified. 1 run(s) per task, temperature 0.

## Aggregate

- **Success: 10/25 (40%)**
- Turns to success: median 4, mean 4.2
- Tokens: 1,270,695 total, 50,827 per task
- Cost: $0.0000 total, $0.0000 per task (local model: litellm has no price, so $0 is not 'free of compute')
- Wall time: 9.3 min; safety blocks logged: 0
- Replies cut off by a length limit: 0; largest prompt: 7,858 tokens
- Outcomes: step limit 13, ok 10, gave up 2
- Tool errors seen by the model: EDIT_AMBIGUOUS 35, EDIT_NO_MATCH 22, EDIT_NO_CHANGE 11, NOT_READ 2

| Group | Success |
|---|---|
| difficulty: easy | 6/8 |
| difficulty: hard | 0/4 |
| difficulty: medium | 4/13 |
| repo: billing | 2/5 |
| repo: mathlib | 2/5 |
| repo: shop | 3/5 |
| repo: structs | 1/5 |
| repo: textutils | 2/5 |

## Per task

| Task | Difficulty | Result | Turns | Tokens | Cost | Notes |
|---|---|---|---|---|---|---|
| text-slug-strip | easy | FAIL | 25 | 78,752 | $0.0000 | step limit reached (25/25) |
| text-wordcount-split | easy | PASS | 4 | 4,957 | $0.0000 |  |
| text-truncate-boundary | medium | FAIL | 25 | 69,817 | $0.0000 | step limit reached (25/25) |
| text-palindrome-digits | medium | FAIL | 25 | 86,463 | $0.0000 | step limit reached (25/25) |
| text-caesar-modulus | medium | PASS | 4 | 4,966 | $0.0000 |  |
| math-clamp-order | easy | PASS | 4 | 4,714 | $0.0000 |  |
| math-median-unsorted | medium | FAIL | 25 | 98,184 | $0.0000 | step limit reached (25/25) |
| math-factorial-range | easy | PASS | 6 | 8,627 | $0.0000 |  |
| math-isprime-boundary | hard | FAIL | 25 | 62,888 | $0.0000 | step limit reached (25/25) |
| math-fib-iterations | easy | FAIL | 25 | 90,399 | $0.0000 | step limit reached (25/25) |
| shop-bulk-inclusive | hard | FAIL | 25 | 111,135 | $0.0000 | step limit reached (25/25) |
| shop-coupon-floor | medium | PASS | 4 | 5,622 | $0.0000 |  |
| shop-coupon-percent | easy | PASS | 4 | 5,781 | $0.0000 |  |
| shop-tax-multiplier | easy | PASS | 4 | 5,613 | $0.0000 |  |
| shop-stock-exact | medium | FAIL | 25 | 99,971 | $0.0000 | step limit reached (25/25) |
| ds-stack-pop-end | easy | PASS | 4 | 5,218 | $0.0000 |  |
| ds-lru-refresh | hard | FAIL | 25 | 90,384 | $0.0000 | step limit reached (25/25) |
| ds-lru-evict-oldest | medium | FAIL | 25 | 90,918 | $0.0000 | step limit reached (25/25) |
| ds-merge-touching | medium | FAIL | 25 | 93,192 | $0.0000 | step limit reached (25/25) |
| ds-chunk-range | medium | FAIL | 4 | 6,635 | $0.0000 | model stopped but the tests still fail |
| bill-rate-multiplier | medium | FAIL | 18 | 65,228 | $0.0000 | model stopped but the tests still fail |
| bill-split-remainder | hard | FAIL | 25 | 76,022 | $0.0000 | step limit reached (25/25) |
| bill-line-total | medium | PASS | 4 | 5,586 | $0.0000 |  |
| bill-merge-quantity | medium | FAIL | 25 | 93,947 | $0.0000 | step limit reached (25/25) |
| bill-largest | medium | PASS | 4 | 5,676 | $0.0000 |  |
