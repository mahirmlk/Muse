import type { NextConfig } from "next";

// Browser calls same-origin /api/v1/*; Next proxies to the API service.
const apiOrigin = process.env.API_ORIGIN ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  // No standalone output: `next start` runs in Docker so Windows local
  // builds (no symlink privilege) verify the same artifact Linux ships.
  rewrites: async () => [
    { source: "/api/v1/:path*", destination: `${apiOrigin}/api/v1/:path*` },
  ],
};

export default nextConfig;
