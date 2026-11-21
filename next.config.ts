import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  /* config options here */
  cacheComponents: true,
  // Always define the mock-API switch so it is inlined as a constant and the
  // in-browser mock (src/lib/client/mock-api.ts) is dropped from normal builds.
  env: { NEXT_PUBLIC_MOCK_API: process.env.NEXT_PUBLIC_MOCK_API === "1" ? "1" : "0" },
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
