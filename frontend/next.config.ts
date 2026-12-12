import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Self-contained server in .next/standalone for the production Docker image
  // (frontend/Dockerfile, target prod). No effect on `next dev`.
  output: "standalone",
};

export default nextConfig;
