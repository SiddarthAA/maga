import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // .next/standalone gets a minimal server.js and only the node_modules it needs (for a container image).
  // `next start` still works, with a warning; the standalone server is `node .next/standalone/server.js`.
  output: "standalone",
  cacheComponents: true,
  partialPrefetching: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
