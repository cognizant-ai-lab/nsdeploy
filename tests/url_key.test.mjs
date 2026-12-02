// A page opened with an API key in its URL refuses to start, rather than running with
// a key that is already in the browser history and any server logs.
import assert from "node:assert/strict";
import { test } from "node:test";

test("a page with a key in its URL refuses to start", async () => {
  globalThis.document = { querySelector: () => ({ setAttribute() {} }) };
  globalThis.location = { search: "?key=sk-test-not-a-real-key", origin: "http://127.0.0.1", pathname: "/", hash: "" };
  const { boot } = await import("../nsdeploy/runtime/ts-package/index.js");
  await assert.rejects(boot("#app"), /API keys are not allowed in the page URL/);
});
