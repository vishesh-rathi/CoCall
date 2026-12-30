# Clerk owns identity; the backend still verifies the session and decides access

Supersedes ADR 0007.

Clerk owns everything about who someone is: sign-up, sign-in, email verification, passwords and Google sign-in. The frontend uses `@clerk/nextjs` with our own sign-in and sign-up pages, and Clerk signs people out there too. Clerk keeps its short-lived session JWT in the `__session` cookie on the frontend's origin. The frontend still reaches the backend same-origin through its `/api/*` rewrite, so that cookie arrives with every request and every live-Transcript websocket upgrade, as the session cookie did before.

The backend does not trust the frontend's word for who is signed in. `app.clerk`, the only module that talks to Clerk, verifies the token itself: RS256 against Clerk's published keys, its time claims, a session id (`sid`, which Clerk's JWT-template tokens lack), an `azp` that must be present and match `FRONTEND_BASE_URL`, and no pending session tasks. A banned or deleted user is refused within the minute an identity is cached, or up to 6 minutes after Clerk's last answer if Clerk can't be reached. It then reads the user from Clerk's Backend API and accepts only a verified primary email. The account in `users` is the Clerk user's (`clerk_user_id`), whatever their email; the latest verified email is kept beside it, and Delegates are still matched by that. Access decisions stay in the backend (ADR 0002): every route and websocket asks `meetings`, as before.

## Considered Options

- Keep our own Google OAuth and session cookie (ADR 0007): rejected because it leaves us building email sign-up, verification and password handling ourselves.
- Trust an identity header set by the Next.js server: rejected because the backend would then depend on the frontend for authentication and lose its own check on websockets.

## Consequences

- `CLERK_SECRET_KEY` is required outside development; the frontend also needs `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`.
- There is no development sign-in shortcut: local work uses a Clerk development instance.
- Signing in depends on Clerk's uptime. Keys and identities outlive their caching by 5 minutes while Clerk is unavailable, so a brief outage affects only people not seen in the last few minutes, who are told to try again rather than that they are signed out.
- The sign-up and sign-in pages mirror the Clerk instance's settings and must change with them: email with a verification code at sign-up, required first and last name, passwords of at least 15 characters with breached passwords refused (no character-class rules), Google, and Device Trust, which asks for an emailed code on a new device.

## Accounts follow the Clerk user (2026-12-23)

Accounts used to be keyed on the email, so changing one's primary email in Clerk opened an empty account, and whoever got the old address next got the old meetings. The Clerk user id is now the key.

- An account from before this has no Clerk user id. Its owner's next sign-in finds it by email and records the id.
- An account whose Clerk user no longer exists (404 from Clerk) goes to whoever has verified its email. This keeps accounts when someone signs up again, or when CoCall moves to another Clerk instance, where every id changes. It also means that deleting a leaver in Clerk and giving their address to someone else hands over the account; delete their meetings first.
- While the account's Clerk user exists, an address that passed to a second Clerk user brings nothing with it: the first account keeps its meetings and has no email until its owner next signs in.
- If Clerk can't say whether the user exists, the sign-in is refused as unavailable (503) rather than guessed.
- When an email changes, Delegate entries move to the new address in the same transaction, removed ones included, so a new address neither loses shared meetings nor undoes a removal.
