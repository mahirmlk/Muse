import type { NextConfig } from "next";

// Browser calls same-origin /api/v1/*; Next proxies to the API service.
const apiOrigin = process.env.API_ORIGIN ?? "http://localhost:8000";

const nextConfig: NextConfig = {
  // No standalone output: `next start` runs in Docker so Windows local
  // builds (no symlink privilege) verify the same artifact Linux ships.
  rewrites: async () => [
    { source: "/api/v1/:path*", destination: `${apiOrigin}/api/v1/:path*` },
  ],
  // Browser hardening headers. The CSP deliberately omits script-src:
  // Next injects inline hydration scripts without nonces in this setup,
  // so a script-src policy would need nonce plumbing first. The
  // directives below (framing, base URI, form targets) are safe to send
  // as-is and stop clickjacking and base-tag/form hijacks.
  headers: async () => [
    {
      source: "/:path*",
      headers: [
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "X-Frame-Options", value: "DENY" },
        { key: "Referrer-Policy", value: "same-origin" },
        { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
        {
          key: "Content-Security-Policy",
          value: "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
        },
      ],
    },
  ],
};

export default nextConfig;
