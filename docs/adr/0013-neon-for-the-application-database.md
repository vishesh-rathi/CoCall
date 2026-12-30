# The application database is Neon, not Postgres in Docker

Running Postgres through Docker Compose in `dev.sh` adds local overhead for no particular advantage. Dev and production use Neon Postgres instead, with one Neon branch per developer. Neon has no Mumbai region, so the database lives in `ap-southeast-1` (Singapore), the nearest one.

## Consequences

- Tests keep their throwaway local Postgres container (testcontainers), so they stay fast and run offline.
- `dev.sh` no longer starts Postgres; `DATABASE_URL` points at the developer's Neon branch.
- On the free plan, compute sleeps after 5 minutes idle and takes a few hundred milliseconds to wake; the first request after a pause is slower.
