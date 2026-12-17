// Opens a site, sends its first sample query, answers the prompts, and records what
// happened.

import path from "path";
import type { Browser, Page } from "@playwright/test";
import { OUT_DIR, REAL_LLM, REAL_MCP, SITE_TIMEOUT_MS, fetchManifest } from "./config";
import { mockOutsideMcp } from "./mcp-mock";
import type { Answers, Run, TraceEvent } from "./types";

/** A Run while it is being filled in. */
type RunBuilder = { -readonly [K in keyof Run]: Run[K] extends readonly (infer T)[] ? T[] : Run[K] };

/**
 * Whether a URL is the page asking a router on another host whether it's a published
 * nsdeploy mock. Real providers answer 404, which is expected.
 */
const isMockProbe = (url: string): boolean =>
  url.endsWith("/agent-manifest.json") && URL.canParse(url) && new URL(url).hostname !== "127.0.0.1";

/**
 * Whether an error is expected: the MCP client's optional stream GET, which the sites
 * don't offer, or a mock probe of another host.
 */
const expected = (error: string): boolean =>
  /405 GET .*\/(ext-)?mcp/.test(error) || error.includes("status of 405") || isMockProbe(error.split(" ").pop() || "");

/** The page's execution trace. */
const readTrace = (page: Page): Promise<TraceEvent[]> =>
  page.evaluate(() => (window as any).__nsweb.trace.export().events);

/** Each second, answers whatever the agent is asking, until the run ends. */
const answerPrompts = async (page: Page, answers: Answers, run: RunBuilder): Promise<void> => {
  const consent = page.getByRole("button", { name: answers.consent === "always" ? "Always allow" : "Decline" });
  const linkForm = page.locator(".ns-linker-form:has(button.ghost)");
  const deadline = Date.now() + SITE_TIMEOUT_MS;
  while (Date.now() < deadline) {
    await page.waitForTimeout(1000);
    if (await linkForm.count()) {
      run.links.push(await page.locator(".ns-linker:has(button.ghost) .ns-linker-title").first().innerText());
      if (answers.link && answers.link !== "cancel") {
        await linkForm.first().locator("input").fill(answers.link);
        await linkForm.first().getByRole("button", { name: "Link" }).click().catch(() => {});
      } else {
        await linkForm.first().getByRole("button", { name: "Cancel" }).click().catch(() => {});
      }
      continue;
    }
    if (await consent.count()) {
      await consent.first().click().catch(() => {});
      if (answers.consent === "always") run.approvals += 1;
      else run.declines += 1;
      continue;
    }
    if ((await readTrace(page)).some((event) => event.kind === "run" && event.phase === "end")) {
      run.finished = true;
      return;
    }
  }
};

/** Opens a site, sends its first sample query, answers the prompts and returns what happened. */
export const runPage = async (browser: Browser, port: string, answers: Answers, label = ""): Promise<Run> => {
  const base = `http://127.0.0.1:${port}`;
  const manifest = await fetchManifest(port);
  const network = manifest.networks[0];
  const query = (network.sample_queries || [])[0] || "What can you help me with?";

  const page = await browser.newPage({ viewport: { width: 1400, height: 900 } });
  // Partner sites run in this page too, each through its own /ext-mcp proxy.
  if (!REAL_MCP) await page.route((url) => url.hostname === "127.0.0.1" && url.pathname.startsWith("/ext-mcp/"), mockOutsideMcp);
  // The page reads key, router and model from the settings in this tab, never the URL.
  if (answers.tab) {
    await page.addInitScript((tab) => {
      sessionStorage.setItem("nsweb-byok-tab-key", tab.key);
      sessionStorage.setItem("nsweb-byok-router", tab.router);
      sessionStorage.setItem("nsweb-byok-model", tab.model);
    }, answers.tab);
  }
  if (answers.agentLimit != null) {
    await page.addInitScript((limit) => { (window as any).__nsdeployMaxAgentCalls = limit; }, answers.agentLimit);
  }
  if (answers.prepare) await answers.prepare(page);
  const run: RunBuilder = {
    seconds: 0, events: [], errors: [], links: [], approvals: 0, declines: 0, finished: false, routerRequests: 0, mcpRequests: 0,
    outsideMcpRequests: 0, statusTexts: [], statusLeft: false, steered: false, steeringMessages: 0, steeredRequests: 0,
    keyPrompt: false,
  };
  // Every text the status line shows, however briefly.
  await page.addInitScript(() => {
    const seen: string[] = [];
    (window as any).__statusTexts = seen;
    new MutationObserver(() => {
      const text = document.querySelector(".ns-turn-status-text")?.textContent || "";
      if (text && seen[seen.length - 1] !== text) seen.push(text);
    }).observe(document, { subtree: true, childList: true, characterData: true });
  });
  // With answers.steer, the router holds the first model call until the guidance is
  // sent, so it arrives while that call runs.
  let held: () => void = () => {};
  const firstCall = new Promise<void>((resolve) => { held = resolve; });
  let release: () => void = () => {};
  const steeringSent = new Promise<void>((resolve) => { release = resolve; });
  if (answers.steer) {
    const steer = answers.steer;
    // With a real key the page uses the site's BYOK router instead of the mock.
    const router = new URL((REAL_LLM ? manifest.llm_router?.byok_router : manifest.llm_router?.base_url) || `${base}/v1`, base);
    let calls = 0;
    await page.route(`${router.origin}${router.pathname.replace(/\/$/, "")}/responses`, async (route) => {
      if ((route.request().postData() || "").includes(steer)) run.steeredRequests += 1;
      if (++calls === 1) {
        held();
        await steeringSent;
      }
      // The held call is cancelled by the steering, so continuing it can fail.
      await route.continue().catch(() => {});
    });
  }
  page.on("pageerror", (error) => run.errors.push(String(error)));
  page.on("console", (message) => {
    // A visible browser also asks for /favicon.ico, which the sites don't have.
    const from = message.location().url;
    if (message.type() === "error" && !from.endsWith("/favicon.ico") && !isMockProbe(from)) {
      run.errors.push("console: " + message.text());
    }
  });
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname.includes("/byok/")) run.routerRequests += 1;
    if (url.pathname.endsWith("/mcp")) {
      run.mcpRequests += 1;
      if (url.origin !== base || url.pathname.startsWith("/ext-mcp/")) run.outsideMcpRequests += 1;
    }
  });
  page.on("response", (response) => {
    if (response.status() >= 400) {
      run.errors.push(`${response.status()} ${response.request().method()} ${response.url()}`);
    }
    if (response.status() === 402 && new URL(response.url()).pathname.startsWith("/ext-mcp/")) {
      run.errors.push("An outside MCP server answered 402 Payment Required. You.com sends that when its free quota " +
                      "is used up. Run without TEST_REAL_MCP to use the mock.");
    }
  });

  const started = Date.now();
  try {
    await page.goto(`${base}/`);
    await page.waitForSelector("#ns-input", { timeout: 30000 });
    await page.fill("#ns-input", query);
    await page.click("#ns-send");
    if (answers.steer) {
      await Promise.race([firstCall, page.waitForTimeout(30000)]);
      // While the turn runs, the same input and button send guidance to it.
      await page.fill("#ns-input", answers.steer);
      await page.click("#ns-send");
      run.steered = true;
      release();
    }
    if (answers.expectKeyPrompt) {
      const prompt = page.locator(".ns-msg.bot", { hasText: "add an AI provider key" }).last();
      run.keyPrompt = await prompt.waitFor({ timeout: 10000 }).then(() => true, () => false);
      await page.waitForTimeout(2000);
      run.finished = true;
    } else {
      await answerPrompts(page, answers, run);
    }
    run.events = await readTrace(page);
    run.statusTexts = await page.evaluate(() => (window as any).__statusTexts || []);
    run.statusLeft = (await page.locator(".ns-turn-status").count()) > 0;
    run.steeringMessages = await page.locator('.ns-steering-message[data-input-kind="steering"]').count();
  } catch (error) {
    run.errors.push(String(error).split("\n")[0]);
  }
  await page.screenshot({ path: path.join(OUT_DIR, `${network.name}${label ? "-" + label : ""}.png`) });
  await page.close();
  run.seconds = Math.round((Date.now() - started) / 1000);
  run.errors = run.errors.filter((error) => !expected(error));
  return run;
};
