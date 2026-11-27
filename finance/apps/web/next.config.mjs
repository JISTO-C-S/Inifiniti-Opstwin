/** @type {import('next').NextConfig} */
const nextConfig = {
  output: 'export',
  basePath: '/operations',
  trailingSlash: true,
  reactStrictMode: true,
  experimental: { cpus: 2 },
};

export default nextConfig;
