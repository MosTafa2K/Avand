# Analytics endpoints: load test comparison (before vs after cache)

Each run: fixed number of users, cache cleared before the run, background order every few seconds, single uvicorn worker.

## Overall results

| Users | Scenario | RPS | Avg (ms) | Median (ms) | p95 (ms) | p99 (ms) | Requests | Failures | Cache hit ratio |
|---|---|---|---|---|---|---|---|---|---|
| 10 | No cache | 9.9 | 862 | 590 | 2800 | 3600 | 865 | 0 | - |
| 10 | Cache (TTL 60s) | 68.3 | 16 | 11 | 25 | 110 | 5955 | 0 | 98.7% |
| 10 | Cache (invalidate on order) | 53.6 | 56 | 12 | 330 | 920 | 4671 | 0 | 92.1% |
| 50 | No cache | 13.0 | 3631 | 2400 | 8900 | 17000 | 1080 | 0 | - |
| 50 | Cache (TTL 60s) | 179.3 | 152 | 130 | 290 | 420 | 14869 | 0 | 99.5% |
| 50 | Cache (invalidate on order) | 146.3 | 215 | 130 | 790 | 1800 | 12169 | 0 | 97.2% |
| 100 | No cache | 12.1 | 7894 | 6700 | 16000 | 22000 | 944 | 0 | - |
| 100 | Cache (TTL 60s) | 188.8 | 402 | 260 | 1000 | 1600 | 14706 | 0 | 99.5% |
| 100 | Cache (invalidate on order) | 160.3 | 490 | 330 | 1400 | 2000 | 12507 | 0 | 97.5% |

## Improvement vs. no cache

| Users | Scenario | RPS | Avg response time | p95 response time |
|---|---|---|---|---|
| 10 | Cache (TTL 60s) | x6.9 | -98% | -99% |
| 10 | Cache (invalidate on order) | x5.4 | -94% | -88% |
| 50 | Cache (TTL 60s) | x13.8 | -96% | -97% |
| 50 | Cache (invalidate on order) | x11.3 | -94% | -91% |
| 100 | Cache (TTL 60s) | x15.6 | -95% | -94% |
| 100 | Cache (invalidate on order) | x13.3 | -94% | -91% |

## Per endpoint at 100 users (avg / p95, ms)

| Endpoint | No cache | Cache (TTL 60s) | Cache (invalidate on order) |
|---|---|---|---|
| `GET /analytics/platform` | 7863 / 13000 | 401 / 1000 | 496 / 1400 |
| `GET /analytics/top-products` | 7543 / 17000 | 398 / 1100 | 487 / 1300 |
| `GET /analytics/sales-by-category` | 10488 / 22000 | 391 / 1000 | 538 / 1700 |
| `GET /booths/{id}/analytics/sales` | 5839 / 9600 | 418 / 1100 | 441 / 1100 |
