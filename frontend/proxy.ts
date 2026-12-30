import { clerkMiddleware } from "@clerk/nextjs/server";
import { NextResponse } from "next/server";

// Pages anyone may open. The backend checks every /api request itself, so this is only the
// optimistic redirect that spares a signed-out visitor an empty app (and a signed-in one the forms).
const AUTH_PAGES = ["/sign-in", "/sign-up", "/forgot-password"];
const OPEN_PAGES = ["/sso-callback"];

const startsWithAny = (path: string, prefixes: string[]) =>
  prefixes.some((prefix) => path === prefix || path.startsWith(`${prefix}/`));

export default clerkMiddleware(async (auth, request) => {
  const path = request.nextUrl.pathname;
  if (path.startsWith("/api/") || startsWithAny(path, OPEN_PAGES)) return;

  const { isAuthenticated } = await auth();
  if (isAuthenticated && startsWithAny(path, AUTH_PAGES)) {
    return NextResponse.redirect(new URL("/", request.url));
  }
  if (!isAuthenticated && !startsWithAny(path, AUTH_PAGES)) {
    const signIn = new URL("/sign-in", request.url);
    if (path !== "/") signIn.searchParams.set("redirect_url", path);
    return NextResponse.redirect(signIn);
  }
});

export const config = {
  matcher: [
    "/((?!_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)",
    "/(api|trpc)(.*)",
    "/__clerk/(.*)",
  ],
};
