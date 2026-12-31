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
          // The Content-Security-Policy is new for every request: proxy.ts
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "no-referrer" },
        ],
      },
    ];
  },
};

export default nextConfig;
