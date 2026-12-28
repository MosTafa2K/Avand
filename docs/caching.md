# Caching the analytics endpoints

> Note: the load-test numbers below were measured before order payment was added. A sale is now an order with status `paid`.

This document explains how Avand caches its heavy statistics endpoints with Redis, and shows the load-test results measured before and after adding the cache.

## Which endpoints are cached

| Endpoint | Who can use it |
|---|---|
| `GET /api/v1/booths/{booth_id}/analytics/sales` | Booth owner |
| `GET /api/v1/analytics/platform` | Admin |
| `GET /api/v1/analytics/top-products` | Admin |
| `GET /api/v1/analytics/sales-by-category` | Admin |

These queries join and aggregate the `orders`, `order_items`, and `products` tables, so their cost grows with the number of orders. Everything else (login, booths, products, orders) is not cached.

## How it works

Avand uses the **Cache-Aside** (lazy loading) pattern:

1. The request is authenticated and authorized first.
2. Avand looks for the result in Redis under a key built from the endpoint and its parameters.
3. **Hit:** the stored JSON is returned directly.
4. **Miss:** the SQL query runs, the JSON result is stored in Redis, and then returned.

Example keys:

```text
analytics:platform:all:all
analytics:platform:2026-11-01:2026-11-30
analytics:top:10:all:all
analytics:category:all:all
analytics:booth:<booth-id>:all:all
```

The response header `X-Cache` shows what happened: `HIT`, `MISS`, or `BYPASS` (cache off).
`GET /analytics/cache-stats` (admin) returns the counters:
`hits`, `coalesced`, `misses`, `errors`, and `hit_ratio`.
`POST /analytics/cache/reset` (admin) clears the analytics keys and the counters.

## The two caching models

### `CACHE_MODE=ttl` (expiry)

Every entry expires after `CACHE_TTL_SECONDS` (60 by default). Nothing else touches the cache, so when an order is placed the statistics keep showing the old numbers until the entry expires.

- Simple and fast.
- Numbers can be up to one TTL out of date.

### `CACHE_MODE=invalidate` (no expiry, delete on change)

Entries have no expiry (`CACHE_INVALIDATE_TTL_SECONDS=0`). Instead, writes that change the numbers delete the affected keys:

| Event | Keys deleted |
|---|---|
| A new order is placed | All platform, top-products, and sales-by-category keys, plus the booth keys of every booth that has an item in the order |
| A product's name or category is changed | All top-products and sales-by-category keys |

The next read recomputes the value, so the statistics are fresh immediately after a change.

- Always up to date.
- Slower under heavy write traffic, because each order removes entries and causes new misses.
- A tiny race is possible: a request that read the old data just before an order may store it just after the delete. Setting `CACHE_INVALIDATE_TTL_SECONDS` to a large value (for example 3600) gives a safety net.

`CACHE_MODE=off` disables the cache and is the default.

## Other protections

- **Cache stampede:** when a key is missing and many requests ask for it at once, only one request runs the SQL query and the others wait and read the stored result (`CACHE_SINGLE_FLIGHT=true`). This works inside one server process. With several processes, a distributed lock in Redis would be needed.
- **Fault tolerance:** if Redis is down or slow, the request is answered from the database and the error is counted in `cache-stats` (`errors`).
- **Eviction:** configure Redis with a memory limit and `maxmemory-policy allkeys-lru`, so that when memory is full the least recently used entries are removed first.

Why Redis and not a dictionary in the application's memory? With more than one worker process, each process would have its own copy of the cache. They would disagree with each other, and deleting a key in one process would not affect the others. Redis is shared by all workers.

## Load-test method

- **Data:** about 100,000 orders (about 340,000 order items), about 2,000 products, 12 categories, 20 booths.
- **Traffic:** the four endpoints are requested in equal proportion, with 4 date ranges and 3 `limit` values (about 40 distinct requests).
- **Users:** 10, 50, and 100 concurrent users, 90 seconds per level, after a 20-second warm-up.
- **Cache state:** the analytics cache is cleared before each run, so every run starts cold.
- **Writes:** one new order is placed every 5 seconds during each run, so cached data really becomes outdated.
- **Server:** one uvicorn worker with `LOG_LEVEL=WARNING`. Locust, the application, PostgreSQL, and Redis run on the same machine.
- Runs that contained errors were discarded and repeated; the table below contains runs with 0 failures.

## Results

| Users | Scenario | RPS | Avg (ms) | Median (ms) | p95 (ms) | p99 (ms) | Requests | Failures | Hit ratio |
|---|---|---|---|---|---|---|---|---|---|
| 10 | No cache | 9.9 | 862 | 590 | 2800 | 3600 | 865 | 0 | - |
| 10 | Cache (TTL 60 s) | 68.3 | 16 | 11 | 25 | 110 | 5955 | 0 | 98.7% |
| 10 | Cache (invalidate) | 53.6 | 56 | 12 | 330 | 920 | 4671 | 0 | 92.1% |
| 50 | No cache | 13.0 | 3631 | 2400 | 8900 | 17000 | 1080 | 0 | - |
| 50 | Cache (TTL 60 s) | 179.3 | 152 | 130 | 290 | 420 | 14869 | 0 | 99.5% |
| 50 | Cache (invalidate) | 146.3 | 215 | 130 | 790 | 1800 | 12169 | 0 | 97.2% |
| 100 | No cache | 12.1 | 7894 | 6700 | 16000 | 22000 | 944 | 0 | - |
| 100 | Cache (TTL 60 s) | 188.8 | 402 | 260 | 1000 | 1600 | 14706 | 0 | 99.5% |
| 100 | Cache (invalidate) | 160.3 | 490 | 330 | 1400 | 2000 | 12507 | 0 | 97.5% |

The hit ratio counts requests that waited for another request's recomputation (`coalesced`) as hits.

### Improvement compared with no cache

Throughput is shown as a multiple; response times as a change (negative means faster).

| Users | Scenario | RPS | Avg response time | p95 response time |
|---|---|---|---|---|
| 10 | Cache (TTL 60 s) | x6.9 | -98% | -99% |
| 10 | Cache (invalidate) | x5.4 | -94% | -88% |
| 50 | Cache (TTL 60 s) | x13.8 | -96% | -97% |
| 50 | Cache (invalidate) | x11.3 | -94% | -91% |
| 100 | Cache (TTL 60 s) | x15.6 | -95% | -94% |
| 100 | Cache (invalidate) | x13.3 | -94% | -91% |

### Per endpoint at 100 users (average / p95, ms)

| Endpoint | No cache | Cache (TTL 60 s) | Cache (invalidate) |
|---|---|---|---|
| `GET /analytics/platform` | 7863 / 13000 | 401 / 1000 | 496 / 1400 |
| `GET /analytics/top-products` | 7543 / 17000 | 398 / 1100 | 487 / 1300 |
| `GET /analytics/sales-by-category` | 10488 / 22000 | 391 / 1000 | 538 / 1700 |
| `GET /booths/{id}/analytics/sales` | 5839 / 9600 | 418 / 1100 | 441 / 1100 |

### Charts

![Requests per second](chart-rps.png)

![Average response time](chart-avg-response.png)

![p95 response time](chart-p95-response.png)

![Average response time per endpoint at 100 users](chart-per-endpoint.png)

![Cache hit ratio](chart-hit-ratio.png)

## What the results show

- **Without a cache** the throughput stays at about 10–13 requests per second no matter how many users there are, while the response time grows almost in step with the number of users (0.9 s, 3.6 s, 7.9 s). The database is already saturated at 10 users, and extra users only wait in a longer queue.
- **With a cache** the same hardware serves 13–16 times more requests at 100 users, and the average response time drops by about 94–95%. Each endpoint went from 6–10 seconds to about 0.4–0.5 seconds.
- **TTL vs. invalidate:** TTL is the fastest (higher hit ratio), but can show numbers up to 60 seconds old. Invalidate costs a little speed because each new order removes entries and causes more misses, but the numbers are fresh right after every order. The difference between the two (about 4–15% in most rows) is small compared with their difference from no cache.
- With the cache on, throughput barely changes from 50 to 100 users (179 and 189 RPS). The limit is then the application process and the test machine itself, not the database.

## Limitations

- Each configuration was measured once for 90 seconds, so small differences between the two cache modes may be noise. The difference between cache and no cache is far larger than any noise.
- Locust, the application, PostgreSQL, and Redis shared one machine and compete for the same CPU.
- The application ran with one worker.
- The data is synthetic and the requests repeat from a small set, which makes the hit ratio high. Real traffic with many different date ranges would have a lower hit ratio.
- The numbers show the relative gain from caching, not the absolute performance of a production deployment.

## Reproducing the results

Redis must be running and reachable at `REDIS_URL`, and the application must be configured with a working `DATABASE_URL`.

```bash
# 1. Install dependencies (matplotlib is used for the charts)
uv sync
uv add --dev matplotlib

# 2. Apply the migrations
uv run alembic upgrade head

# 3. Create demo data (development only: creates an admin and seed accounts
#    with well-known passwords; about 100,000 orders by default)
uv run python scripts/seed_load_data.py

# 4. Check that each cache mode behaves correctly
uv run python scripts/verify_cache.py --skip-fault

# 5. Run the whole benchmark (about 20-25 minutes) and build the report
uv run python scripts/run_benchmark.py
```

`run_benchmark.py` starts its own server for each scenario, so do not start one yourself on the same port. It writes the Locust CSV/HTML files, the cache counters, `COMPARISON.md`, and the `chart-*.png` files into `tests/load/results/`.

Useful options:

```bash
uv run python scripts/run_benchmark.py --scenarios no-cache ttl-60s
uv run python scripts/run_benchmark.py --levels 10 --time 30s       # quick trial
uv run python scripts/run_benchmark.py --order-interval 0           # no background orders
uv run python scripts/make_report.py                                # rebuild report only
```

The files involved:

| File | Purpose |
|---|---|
| `app/core/cache.py` | The cache (Cache-Aside, single-flight, invalidation) |
| `app/api/routes/analytics.py` | The cached endpoints |
| `scripts/seed_load_data.py` | Creates the large demo dataset |
| `tests/load/locustfile_analytics.py` | The Locust scenario |
| `scripts/run_benchmark.py` | Runs every scenario |
| `scripts/make_report.py` | Builds the tables and charts |
| `scripts/verify_cache.py` | Automatic checks for each cache mode |
