# Avand (آوند)

**Avand** is the backend API for a multi-vendor marketplace where users can create their own booths and manage products. It is built with FastAPI and uses PostgreSQL to store its data and, optionally, Redis to cache heavy sales statistics.

This project is designed as a foundation for a marketplace: it currently covers accounts, authentication, booths, products, categories, orders, and sales analytics, and can be extended.

## What can Avand do?

- Create an account and log in.
- Authenticate requests using JWT access tokens and single-use, revocable refresh tokens.
- Throttle repeated login and registration attempts.
- Manage user profiles.
- Create a vendor profile automatically when needed.
- Create and manage booths.
- Add, edit, and remove products from booths, and organize them into categories.
- Browse active booths and products without logging in.
- Search products by name or description and browse paginated results.
- Place orders (stock is reserved until payment), pay, cancel, refund, and view your order history.
- Review products you have bought.
- Show sales statistics to booth owners (orders, items sold, revenue, average order value).
- Show platform-wide statistics to admins (overall sales, top-selling products, sales per category).
- Cache the heavy statistics in Redis, with a choice between time-based expiry and invalidation on new orders (see [Caching](#caching-redis)).
- Restrict booth and product management to their owners.
- Keep product data consistent using database constraints.

## Built with

| Tool | What it's used for |
|---|---|
| Python 3.12+ | The language used to build the project |
| FastAPI | Building the REST API |
| PostgreSQL | Storing application data |
| SQLAlchemy 2.x | Database access using an async ORM |
| asyncpg | Async PostgreSQL driver |
| Alembic | Managing database migrations |
| Redis (redis-py) | Caching the analytics endpoints |
| Pydantic v2 | Validating and serializing data |
| Pydantic Settings | Loading application configuration |
| PyJWT | Creating and validating JWTs |
| pwdlib / Argon2 | Secure password hashing |
| Locust | Load testing |
| pytest | Automated tests |
| uv | Managing dependencies and the Python environment |
| Ruff | Linting and formatting |

## Getting started

Follow these steps to run Avand locally.

### 1. Requirements

Make sure you have installed:

- Python 3.12 or newer
- PostgreSQL
- [uv](https://docs.astral.sh/uv/)
- Redis (only needed if you turn caching on; Avand works without it)

### 2. Get the project

```bash
git clone <repository-url>
cd Avand
```

### 3. Set up your environment

Create your local `.env` file using the example:

**Windows PowerShell:**
```powershell
Copy-Item .env.example .env
```

**Linux/macOS:**
```bash
cp .env.example .env
```

Open `.env` and configure the database URL and secret key, along with any other settings you need.

### 4. Install dependencies

```bash
uv sync
```

### 5. Prepare the database

Apply the migrations:

```bash
uv run alembic upgrade head
```

### 6. Run Avand

```bash
uv run uvicorn app.main:app --reload
```

The server will be available at `http://localhost:8000`.

To run with caching enabled, make sure Redis is reachable at `REDIS_URL` and set `CACHE_MODE` (see [Caching](#caching-redis)):

```bash
CACHE_MODE=ttl uv run uvicorn app.main:app
```

<details>
<summary>Useful links after starting the server</summary>

- **Swagger UI:** http://localhost:8000/docs — try the API interactively.
- **ReDoc:** http://localhost:8000/redoc — browse the API documentation.
- **OpenAPI schema:** http://localhost:8000/openapi.json — view or download the API schema.

</details>

## Configuration

Avand loads its configuration from environment variables and the `.env` file.

| Variable | Description | Example |
|---|---|---|
| `APP_NAME` | Name shown in API documentation | `Avand` |
| `ENVIRONMENT` | Current environment | `development` |
| `DEBUG` | Enable debug mode | `true` |
| `API_V1_PREFIX` | Prefix for API routes | `/api/v1` |
| `SECRET_KEY` | Key used to sign JWTs | Use a strong, private value |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Access token lifetime | `30` |
| `REFRESH_TOKEN_EXPIRE_DAYS` | Refresh token lifetime | `7` |
| `ENABLE_DOCS` | Enable the interactive API docs at `/docs` and `/redoc` | `true` |
| `DATABASE_URL` | PostgreSQL connection URL | `postgresql+asyncpg://...` |
| `DB_POOL_SIZE` | Persistent database connections per application process | `20` |
| `DB_MAX_OVERFLOW` | Extra connections allowed above the pool size | `20` |
| `DB_POOL_TIMEOUT` | Seconds to wait for a database connection | `30` |
| `DB_POOL_RECYCLE` | Recycle connections after this many seconds (`0` disables recycling) | `1800` |
| `ALLOWED_ORIGINS` | Allowed origins for CORS | `http://localhost:3000` |
| `LOG_LEVEL` | Logging level | `INFO` |
| `REDIS_URL` | Redis connection URL (used only when caching is on) | `redis://localhost:6379/0` |
| `CACHE_MODE` | `off`, `ttl`, or `invalidate` | `off` |
| `CACHE_TTL_SECONDS` | Cache lifetime in `ttl` mode | `60` |
| `CACHE_INVALIDATE_TTL_SECONDS` | Safety expiry in `invalidate` mode (`0` = never expire) | `0` |
| `CACHE_SINGLE_FLIGHT` | Let only one request rebuild a missing cache entry | `true` |
| `RATE_LIMIT_ENABLED` | Throttle login and registration | `true` |
| `RATE_LIMIT_BACKEND` | Shared `redis` limits or per-process in-memory limits (`memory`) | `redis` |
| `LOGIN_MAX_ATTEMPTS` | Failed logins per IP and account in one window | `5` |
| `LOGIN_MAX_ATTEMPTS_PER_IP` | Failed logins allowed per IP in one window | `30` |
| `LOGIN_MAX_ATTEMPTS_PER_ACCOUNT` | Failed logins allowed per account in one window | `100` |
| `LOGIN_WINDOW_SECONDS` | Login rate-limit window | `900` |
| `REGISTER_MAX_PER_IP` | Registrations allowed per IP in one window | `20` |
| `REGISTER_WINDOW_SECONDS` | Registration rate-limit window | `3600` |
| `PAYMENT_PROVIDER` | `fake` (development only) or `none` (checkout disabled) | `fake` |
| `PAYMENT_WEBHOOK_SECRET` | HMAC key for payment callbacks | a long random value |
| `PAYMENT_TIMEOUT_MINUTES` | How long an unpaid order holds stock | `15` |
| `ORDER_EXPIRY_CHECK_SECONDS` | How often the app cancels expired unpaid orders (`0` disables the background check) | `60` |

Rate limits use Redis by default and fall back to in-process memory if Redis is unavailable. Set `RATE_LIMIT_BACKEND=memory` to use memory directly; in a multi-process deployment, Redis is needed to share limits between processes.

With `ENVIRONMENT=production` the application refuses to start if the settings are unsafe.

Example database URL:

```text
postgresql+asyncpg://postgres:postgres@localhost:5432/avand
```

## API at a glance

All API routes use the `/api/v1` prefix by default. Protected endpoints require a Bearer access token.

### Health checks

| Method | Endpoint | Login required? | What it does |
|---|---|---|---|
| `GET` | `/health` | No | Checks that the application is running. |
| `GET` | `/ready` | No | Checks database connectivity. |

### Authentication

| Method | Endpoint | Login required? | What it does |
|---|---|---|---|
| `POST` | `/auth/register` | No | Creates a user account. |
| `POST` | `/auth/login` | No | Logs in and returns tokens. |
| `POST` | `/auth/change-password` | Yes | Changes your password after verifying the current password. |
| `POST` | `/auth/refresh` | No | Exchanges a refresh token for a new pair. Each refresh token works once; reusing one ends that session. |
| `POST` | `/auth/logout` | No | Revokes the session of the given refresh token. |
| `POST` | `/auth/logout-all` | Yes | Invalidates all your tokens. |
| `POST` | `/auth/token` | No | Provides an OAuth2-compatible token endpoint. |

### Users

| Method | Endpoint | Login required? | What it does |
|---|---|---|---|
| `GET` | `/users/me` | Yes | Shows your profile. |
| `GET` | `/users` | Admin | Lists users with pagination and optional search. |
| `GET` | `/users/{user_id}` | Yes | Gets your own account (admins: any account). |
| `PATCH` | `/users/{user_id}` | Yes | Updates a user, subject to authorization rules. |

### Booths

| Method | Endpoint | Login required? | What it does |
|---|---|---|---|
| `GET` | `/booths` | No | Browses active booths. |
| `POST` | `/booths` | Yes | Creates a booth for you. A vendor profile is created if needed. |
| `GET` | `/booths/me` | Yes | Lists your booths (a vendor can have several). |
| `GET` | `/booths/{booth_id}` | No | Views an active booth. |
| `GET` | `/booths/{booth_id}/products` | No | Lists active products in an active booth, with pagination. |
| `PATCH` | `/booths/{booth_id}` | Yes | Updates a booth you own, including its `is_active` status (send `{"is_active": false}` to deactivate it). |
| `DELETE` | `/booths/{booth_id}` | Yes | Deletes a booth you own. A booth whose products appear in orders cannot be deleted (`409`); deactivate it instead. |

### Categories

| Method | Endpoint | Login required? | What it does |
|---|---|---|---|
| `GET` | `/categories` | No | Lists all categories. |
| `POST` | `/categories` | Admin | Creates a category. |

A product can be assigned to a category with `category_id` when it is created or updated.

### Products

| Method | Endpoint | Login required? | What it does |
|---|---|---|---|
| `GET` | `/products` | No | Browses active products, with pagination, search, and optional `min_rating` filter (1–5). |
| `POST` | `/products/booths/{booth_id}` | Yes | Adds a product to a booth you own. |
| `GET` | `/products/me/booths/{booth_id}` | Yes | Lists your booth's products, including inactive ones. |
| `GET` | `/products/{product_id}` | No | Views an active product. |
| `PATCH` | `/products/{product_id}` | Yes | Updates a product you own. A name that already exists in the booth returns `409`. |
| `POST` | `/products/{product_id}/stock` | Yes | Adds or removes stock (`{"delta": 5}`) without overwriting concurrent orders. |
| `GET` | `/products/{product_id}/reviews` | No | Lists reviews. |
| `POST` | `/products/{product_id}/reviews` | Yes | Reviews a product you have paid for (once). |
| `DELETE` | `/products/{product_id}` | Yes | Deletes a product you own. If the product appears in orders it is deactivated instead, so order history stays intact. |

Supported `/products` query parameters include `search`, `min_price`, `max_price`, `min_rating`,
`city`, `sort_by=price|sales|created_at`, and `sort_order=asc|desc`.

### Orders

| Method | Endpoint | Login required? | What it does |
|---|---|---|---|
| `POST` | `/orders` | Yes | Reserves stock and creates a `pending_payment` order. Send an `Idempotency-Key` header (8–100 characters) so retries do not create duplicates. |
| `GET` | `/orders` | Yes | Lists your orders, with optional `product_search`. |
| `GET` | `/orders/{order_id}` | Yes | Shows one of your orders. |
| `POST` | `/orders/{order_id}/pay` | Yes | Starts a payment and returns `payment_url`. |
| `POST` | `/orders/{order_id}/cancel` | Yes | Cancels an unpaid order and returns the stock. |
| `POST` | `/orders/{order_id}/refund` | Admin | Refunds a paid order (`{"restock": true}` if the goods are back). |

Request body for `POST /orders`:

```json
{
  "items": [
    { "product_id": "<product-uuid>", "quantity": 2 }
  ]
}
```

Order states:

```text
pending_payment ──paid──> paid ──admin refund──> refunded
       └── cancelled by the user, or not paid in time ──> cancelled
```

Only `paid` orders count as sales.

### Payments

| Method | Endpoint | Who can use it | What it does |
|---|---|---|---|
| `POST` | `/payments/webhook` | Payment provider | Signed callback (`X-Signature`: HMAC-SHA256 of the body). Safe to repeat. |
| `POST` | `/payments/fake/{reference}/complete` | Development only | Simulates a payment. |
| `GET` | `/payments` | Admin | Lists payments; `status=refund_required` shows money received for orders that could not be paid. |
| `POST` | `/payments/{payment_id}/refund` | Admin | Refunds such a payment. |

**No real payment gateway is connected yet.** To sell for real, implement the provider interface in `app/services/payments.py` for your gateway and verify each callback with it.

### Analytics

| Method | Endpoint | Who can use it | What it does |
|---|---|---|---|
| `GET` | `/booths/{booth_id}/analytics/sales` | Booth owner | Number of orders, items sold, revenue, and average order value for the booth. |
| `GET` | `/analytics/platform` | Admin | The same numbers for the whole platform. |
| `GET` | `/analytics/top-products` | Admin | Best-selling products (`limit`, 1–100, default 10). |
| `GET` | `/analytics/sales-by-category` | Admin | Orders, items sold, and revenue for each category. |
| `GET` | `/analytics/cache-stats` | Admin | Cache hit and miss counters. |
| `POST` | `/analytics/cache/reset` | Admin | Clears the analytics cache and the counters. |

The statistics endpoints accept optional `start_date` and `end_date` (format `YYYY-MM-DD`). They must be sent together, and `end_date` is included in the range, so using the same date for both gives a single day.

Admin endpoints require a user whose `role` is `admin`. There is no public way to become an admin: set the role in the database, or use the demo-data script described in [docs/caching.md](docs/caching.md#reproducing-the-results).

## Caching (Redis)

The four statistics endpoints are heavy because they aggregate over all orders. Avand can cache their results in Redis using the **Cache-Aside** pattern: look in Redis first, and on a miss run the SQL query and store the result. Permissions are always checked before the cache is used, so caching never lets someone see data they should not.

Every statistics response includes an `X-Cache` header: `HIT` (served from Redis), `MISS` (computed and stored), or `BYPASS` (caching is off).

| `CACHE_MODE` | Behaviour |
|---|---|
| `off` | No caching (default). |
| `ttl` | Entries expire after `CACHE_TTL_SECONDS`. Orders do not touch the cache, so numbers can be up to that many seconds old. |
| `invalidate` | Entries do not expire. Placing an order (or changing a product's name or category) deletes the affected entries, so the next read is always fresh. |

Other behaviour:

- On a cache miss, concurrent requests for the same entry wait for a single database query instead of all running it (`CACHE_SINGLE_FLIGHT`). This protects against a cache stampede within one server process.
- If Redis is unavailable, requests fall back to the database instead of failing.
- For production, configure Redis with a memory limit and the `volatile-lru` eviction policy so that the least recently used entries are removed when memory is full.

### Load test summary

With about 100,000 orders in the database and 100 concurrent users, caching made the statistics endpoints roughly 13–16 times faster in throughput and cut the average response time by about 94–95%:

| Scenario | Requests/s | Avg (ms) | p95 (ms) | Failures | Hit ratio |
|---|---|---|---|---|---|
| No cache | 12.1 | 7894 | 16000 | 0 | - |
| Cache, TTL 60 s | 188.8 | 402 | 1000 | 0 | 99.5% |
| Cache, invalidate on order | 160.3 | 490 | 1400 | 0 | 97.5% |

The full results, charts, method, and limitations are in [docs/caching.md](docs/caching.md).

## Using the API

### Register an account

```bash
curl -X POST http://localhost:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{"email":"you@example.com","full_name":"Your Name","password":"your-strong-password"}'
```

### Log in

```bash
curl -X POST http://localhost:8000/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"you@example.com","password":"your-strong-password"}'
```

The response includes your tokens. For protected endpoints, send the access token in the `Authorization` header.

### Make an authenticated request

```bash
curl http://localhost:8000/api/v1/users/me \
  -H "Authorization: Bearer <access_token>"
```

You can also try these requests directly through Swagger UI at `/docs`.

## Pagination and search

List endpoints that support pagination accept `page` and `size` query parameters. Product listing also supports a `search` parameter.

| Parameter | Description | Default / limits |
|---|---|---|
| `page` | Page to retrieve | `1` or higher |
| `size` | Items per page | Default: `20`, maximum: `100` |
| `search` | Search by product name or description (where supported) | Optional |

Example:

```http
GET /api/v1/products?page=1&size=20&search=keyboard
```

Paginated responses look like this:

```json
{
  "items": [],
  "total": 0,
  "page": 1,
  "size": 20
}
```

## How the project is organized

Avand uses separate layers so each part of the application has a focused responsibility.

```text
.
├── app/
│   ├── api/
│   │   ├── routes/          # Endpoints and HTTP handling
│   │   ├── deps.py          # Shared dependencies
│   │   └── router.py        # Route registration
│   ├── core/                # Settings, security utilities, and the Redis cache
│   ├── models/              # SQLAlchemy database models
│   ├── repositories/        # Database queries
│   ├── schemas/             # Request and response schemas
│   ├── services/            # Business rules and operations
│   ├── db.py                # Database engine and sessions
│   ├── middleware.py        # Request middleware
│   └── main.py              # Application entry point
├── deploy/                  # Service, proxy, backup and alert files
├── docs/                    # Deployment, caching and load-test results
├── migrations/              # Alembic migrations
├── scripts/                 # Demo data, load-test runner, and cache checks
├── tests/                   # Automated tests and Locust load tests
├── .env.example             # Example configuration
├── alembic.ini              # Alembic configuration
├── pyproject.toml           # Project configuration and dependencies
└── uv.lock                  # Locked dependency versions
```

In a typical request, the router receives the request, the schema validates the data, the service applies business rules, and the repository handles database operations.

## Database migrations

When you change a database model, create a migration and review it before applying it.

Create a migration:

```bash
uv run alembic revision --autogenerate -m "describe change"
```

Apply migrations:

```bash
uv run alembic upgrade head
```

Check the current revision or migration history:

```bash
uv run alembic current
uv run alembic history
```

Undo the most recent migration:

```bash
uv run alembic downgrade -1
```

## Tests

The tests need a separate PostgreSQL database whose name ends in `_test`. **It is wiped on every run.**

```bash
createdb avand_test
TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/avand_test uv run pytest
```

## Deployment

The repository includes a Docker Compose stack for the API, PostgreSQL, Redis, migrations, and nginx. After creating `.env` from `.env.example`, set `DATABASE_URL` to use the Compose database hostname (for example `postgresql+asyncpg://your_database_user:your_database_password@db:5432/your_database_name`), then start the stack:

```bash
docker compose up --build -d
```

The API is exposed through nginx on port `80`. For a single Linux server deployment with systemd, releases, and backups, see [docs/deployment.md](docs/deployment.md).

## Security notes

- Passwords are hashed instead of being stored as plaintext.
- Protected endpoints use JWT authentication.
- Booth and product management includes ownership checks.
- Cached statistics are only returned after the permission check has passed.
- Database constraints help prevent invalid product data.
- The demo-data scripts create accounts with well-known passwords. Use them only for development and load testing.
- Keep `.env` and secret keys out of version control.
- Use a strong, unique secret key.
- Configure CORS for the origins your application actually needs.
- Disable debug mode in production.
- Only admins can list users.

Email verification, account recovery and audit logging are not implemented yet.

## License

This project is released under the [MIT License](LICENSE).
