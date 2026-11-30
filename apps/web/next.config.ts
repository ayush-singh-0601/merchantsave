import type { NextConfig } from 'next';
import path from 'node:path';

const config: NextConfig = {
  poweredByHeader: false,
  devIndicators: false,
  output: 'standalone',
  outputFileTracingRoot: path.join(__dirname, '../..'),
  // Keep production builds from replacing files used by a running dev server.
  distDir: process.env.NEXT_BUILD_DIR || '.next',
};
export default config;
