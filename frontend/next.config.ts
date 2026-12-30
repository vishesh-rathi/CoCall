import type { NextConfig } from "next";

// Proxying /api/* keeps Clerk's session cookie same-origin, so the backend can verify it (ADR 0009).
const backendUrl = process.env.COCALL_BACKEND_URL ?? "http://localhost:8000";

// No other site may frame the Panel (clickjacking its delete confirmations) or read our referrers.
const SECURITY_HEADERS = [
  { key: "Content-Security-Policy", value: "frame-ancestors 'none'" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
];

// The backend decides how large an upload and how long an export may be. These must allow more:
// past its own limits Next.js silently cuts the body short, or answers 500 mid-request.
const nextConfig: NextConfig = {
  experimental: { proxyClientMaxBodySize: "101mb", proxyTimeout: 600_000 },
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backendUrl}/api/:path*` }];
  },
  async headers() {
    return [{ source: "/:path*", headers: SECURITY_HEADERS }];
  },
};

export default nextConfig;
