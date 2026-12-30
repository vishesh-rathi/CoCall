# The backend owns authentication; the Panel is a thin client

**Superseded by ADR 0009** (Clerk owns identity; the backend verifies its session token).

The FastAPI backend runs Google sign-in (OAuth through Authlib) and issues an httpOnly session cookie. The Next.js Companion Panel holds no auth logic. It reaches the backend through same-origin rewrites (`/api/*`), so the cookie works for both HTTP and websockets. Access decisions (Owner and Delegate, ADR 0002) are needed by REST routes, the Panel websocket and exports. Keeping identity in one place lets every one of those checks go through `meetings` instead of being split between Next.js middleware and Python. A development-only sign-in shortcut exists for local work without Google credentials. It is enabled only when `APP_ENV=development`, and a test proves it is disabled otherwise.

## Considered Options

- Auth.js in Next.js with the backend verifying a shared JWT: rejected because it puts identity in two runtimes and makes every backend check depend on the Panel's token format.
