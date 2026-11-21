import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  /* config options here */
  cacheComponents: true,
  partialPrefetching: true,
  // The API reads the question bank and universe from disk at request time
  // (src/lib/bank.ts); bundle them into the serverless functions.
  outputFileTracingIncludes: {
    "/api/**": [
      "./data/bank/**/*.json",
      "./data/universe/**/*.json",
      "./data/fixtures/bank/**/*.json",
      "./data/fixtures/universe/**/*.json",
    ],
  },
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
