import type { NextConfig } from "next";

// The backend owns auth (ADR 0007). Proxying /api/* keeps its session cookie same-origin.
const backendUrl = process.env.COCALL_BACKEND_URL ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  async rewrites() {
    return [{ source: "/api/:path*", destination: `${backendUrl}/api/:path*` }];
  },
};

export default nextConfig;
