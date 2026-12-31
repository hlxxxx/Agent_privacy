import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./tests",
  workers: 1,
  timeout: 90000,
  use: {
    channel: "chrome",
    baseURL: process.env.YINJIAN_TEST_URL || "http://127.0.0.1:8765",
    viewport: { width: 1440, height: 980 },
    headless: true,
  },
});
