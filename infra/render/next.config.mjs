export default {
  output: "standalone",
  experimental: { cpus: 1 },
  async redirects() {
    return ["/", "/register"].map(source => ({ source, destination: "/login", permanent: false }));
  },
};
