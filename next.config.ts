import type { NextConfig } from "next";

const apiOrigin = process.env.API_ORIGIN;

const nextConfig: NextConfig = {
  cacheComponents: true,
  partialPrefetching: true,
  output: "standalone",
  experimental: {
    // Uploads ingest inside the request (ADR-0008, capped at 600 chunks); the rewrite proxy's
    // 30 s default would cut them off. 120 s matches the fallback proxy cap in ARCHITECTURE.md.
    proxyTimeout: 120_000,
  },
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
  // Same-origin API (ADR-0005). Rewrites are resolved at build time, so API_ORIGIN must be set then.
  async rewrites() {
    return apiOrigin ? [{ source: "/api/:path*", destination: `${apiOrigin}/api/:path*` }] : [];
  },
};

export default nextConfig;
