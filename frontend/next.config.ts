import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  /* Every page in this dashboard renders live data behind an API key — there is
   * no static content worth prerendering, so Cache Components' static-by-default
   * model only adds friction here.
   */
  cacheComponents: false,
  // Minimal production image (Dockerfile copies only `.next/standalone`), not a
  // full `node_modules` install.
  output: "standalone",
};

export default nextConfig;
