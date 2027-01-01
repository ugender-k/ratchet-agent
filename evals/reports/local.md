# Eval report: ollama_chat/qwen2.5-coder:7b

Tasks: 25 bug-fix tasks over 5 toy repos; success = agent finished, the repo's own tests pass (re-run independently), and no test file was modified. 1 run(s) per task, temperature 0.

## Aggregate

- **Success: 9/25 (36%)**
- Turns to success: median 4, mean 4.0
- Tokens: 1,422,720 total, 56,908 per task
- Cost: $0.0000 total, $0.0000 per task (local model: litellm has no price, so $0 is not 'free of compute')
- Wall time: 10.0 min; safety blocks logged: 0
- Replies cut off by a length limit: 0; largest prompt: 7,944 tokens
- Outcomes: step limit 15, ok 9, gave up 1
- Tool errors seen by the model: EDIT_AMBIGUOUS 50, EDIT_NO_MATCH 44, EDIT_NO_CHANGE 22

| Group | Success |
|---|---|
| difficulty: easy | 5/8 |
| difficulty: hard | 0/4 |
| difficulty: medium | 4/13 |
| repo: billing | 2/5 |
| repo: mathlib | 1/5 |
| repo: shop | 3/5 |
| repo: structs | 1/5 |
| repo: textutils | 2/5 |

## Per task

| Task | Difficulty | Result | Turns | Tokens | Cost | Notes |
|---|---|---|---|---|---|---|
| text-slug-strip | easy | FAIL | 25 | 93,037 | $0.0000 | step limit reached (25/25) |
| text-wordcount-split | easy | PASS | 4 | 5,376 | $0.0000 |  |
| text-truncate-boundary | medium | FAIL | 25 | 71,181 | $0.0000 | step limit reached (25/25) |
| text-palindrome-digits | medium | FAIL | 25 | 87,827 | $0.0000 | step limit reached (25/25) |
| text-caesar-modulus | medium | PASS | 4 | 5,385 | $0.0000 |  |
| math-clamp-order | easy | PASS | 4 | 5,129 | $0.0000 |  |
| math-median-unsorted | medium | FAIL | 25 | 100,786 | $0.0000 | step limit reached (25/25) |
| math-factorial-range | easy | FAIL | 25 | 66,918 | $0.0000 | step limit reached (25/25) |
| math-isprime-boundary | hard | FAIL | 25 | 64,350 | $0.0000 | step limit reached (25/25) |
| math-fib-iterations | easy | FAIL | 25 | 91,741 | $0.0000 | step limit reached (25/25) |
| shop-bulk-inclusive | hard | FAIL | 25 | 113,621 | $0.0000 | step limit reached (25/25) |
| shop-coupon-floor | medium | PASS | 4 | 6,302 | $0.0000 |  |
| shop-coupon-percent | easy | PASS | 4 | 6,461 | $0.0000 |  |
| shop-tax-multiplier | easy | PASS | 4 | 6,293 | $0.0000 |  |
| shop-stock-exact | medium | FAIL | 25 | 97,805 | $0.0000 | step limit reached (25/25) |
| ds-stack-pop-end | easy | PASS | 4 | 5,785 | $0.0000 |  |
| ds-lru-refresh | hard | FAIL | 25 | 95,288 | $0.0000 | step limit reached (25/25) |
| ds-lru-evict-oldest | medium | FAIL | 25 | 93,057 | $0.0000 | step limit reached (25/25) |
| ds-merge-touching | medium | FAIL | 25 | 109,648 | $0.0000 | step limit reached (25/25) |
| ds-chunk-range | medium | FAIL | 4 | 7,277 | $0.0000 | model stopped but the tests still fail |
| bill-rate-multiplier | medium | FAIL | 25 | 104,225 | $0.0000 | step limit reached (25/25) |
| bill-split-remainder | hard | FAIL | 25 | 78,723 | $0.0000 | step limit reached (25/25) |
| bill-line-total | medium | PASS | 4 | 6,340 | $0.0000 |  |
| bill-merge-quantity | medium | FAIL | 25 | 93,741 | $0.0000 | step limit reached (25/25) |
| bill-largest | medium | PASS | 4 | 6,424 | $0.0000 |  |
