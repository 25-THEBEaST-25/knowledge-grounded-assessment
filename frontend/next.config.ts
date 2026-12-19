import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // The app does not use next/image. This switches off the /_next/image endpoint, the target of several
  // remote-code-execution and SSRF advisories in Next.js.
  images: { unoptimized: true },
  poweredByHeader: false,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          // No script-src: Next.js inlines scripts, so a useful one needs per-request nonces.
          { key: "Content-Security-Policy", value: "frame-ancestors 'none'; base-uri 'self'; object-src 'none'; form-action 'self'" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "no-referrer" },
        ],
      },
    ];
  },
};

export default nextConfig;
