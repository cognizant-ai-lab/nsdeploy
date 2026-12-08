// The browser tests, run with `npm run test:browser`. See "Test Cailville in a browser"
// in the README.

import path from "path";
import { defineConfig } from "@playwright/test";
import { OUT_DIR, SITE_TIMEOUT_MS } from "./support";

export default defineConfig({
  testDir: ".",
  globalSetup: "./global-setup.ts",
  // One at a time: the tests share the example sites, and the link tests change one.
  workers: 1,
  // A test runs one site's query, plus time to open the page and read the trace.
  timeout: SITE_TIMEOUT_MS + 60000,
  outputDir: path.join(OUT_DIR, "results"),
  reporter: [["list"]],
  use: { viewport: { width: 1400, height: 900 } },
});
