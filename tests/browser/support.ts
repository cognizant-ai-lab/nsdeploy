// Shared helpers for the browser tests: the sites under test, opening a site and
// answering its prompts, and reading what ran from the site's execution trace.

import { existsSync, readFileSync } from "fs";
import path from "path";
import { fileURLToPath } from "url";
import type { Browser, Page, Route } from "@playwright/test";

/** The repository root. */
export const ROOT: string = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");

/** Where screenshots and the built test sites go. */
export const OUT_DIR: string = path.join(ROOT, ".nsdeploy", "cailville-browser-test");

/** Whether to run on a real LLM, with $OPENAI_API_KEY, instead of nsdeploy's mock. */
export const REAL_LLM: boolean = Boolean(process.env.TEST_REAL_LLM);

/** Whether to call You.com's real MCP search instead of mocking it. */
export const REAL_MCP: boolean = Boolean(process.env.TEST_REAL_MCP);

/** How long one site's run may take. */
export const SITE_TIMEOUT_MS: number = REAL_LLM ? 600000 : 180000;

/** The model a real LLM run uses, a small one to keep the cost down. TEST_MODEL picks another. */
export const MODEL: string | undefined = REAL_LLM ? process.env.TEST_MODEL || "gpt-5.4-mini" : process.env.TEST_MODEL;

/**
 * The most agents one query may run on the mock. The sites' own limit is 48, but the
 * mock calls every tool, so the site tests lift it to check that every agent runs.
 */
export const MOCK_AGENT_LIMIT: number = 1000;

/** The airline example's address. */
export const AIRLINE: string = "http://127.0.0.1:8192";

/** The travel agent system, which has its own MCP tools and You.com's behind its proxy. */
export const MCP_SITE: string = "8120";

/** An example site the tests start themselves. */
export interface Example {
  /** The network's HOCON, relative to the repository root. */
  readonly hocon: string;
  /** The port it serves on. */
  readonly port: number;
  /** Extra nsdeploy arguments. */
  readonly args: readonly string[];
  /** Ports of the sites it has to call, so a link that doesn't work fails. */
  readonly peers: readonly string[];
}

/**
 * The airline, the travel agency linked to it with --link as the README does it, the
 * travel agent system, and a travel agency that doesn't define the airline, so the
 * browser asks for a link.
 */
export const EXAMPLES: readonly Example[] = [
  { hocon: "examples/link_demo_airline.hocon", port: 8192, args: [], peers: [] },
  {
    hocon: "examples/link_demo_travel_agency.hocon", port: 8191,
    args: ["--link", `link_demo_airline=${AIRLINE}/link_demo_airline`], peers: ["8192"],
  },
  { hocon: "examples/travel_agent_system.hocon", port: 8120, args: [], peers: [] },
  { hocon: "tests/browser/fixtures/open_link_travel_agency.hocon", port: 8193, args: [], peers: [] },
];

/** A Cailville site, as the community map lists it. */
export interface CommunitySite {
  /** The site's name on the map. */
  readonly name: string;
  /** The port it serves on. */
  readonly port: number;
}

/** A site's published agent-manifest.json, the parts the tests read. */
export interface Manifest {
  /** The site's networks. The tests use the first. */
  readonly networks: readonly { readonly name: string; readonly sample_queries?: readonly string[] }[];
  /** The site's LLM routers. */
  readonly llm_router?: { readonly base_url?: string; readonly byok_router?: string };
}

/** A site's published network, the parts the tests read. */
export interface NetworkConfig {
  /** The network's agents and tools. */
  readonly tools: readonly { readonly name: string; readonly instructions?: string; readonly tools?: readonly unknown[] }[];
}

/** One event from a site's execution trace. */
export interface TraceEvent {
  /** start, update or end. */
  readonly phase: string;
  /** What the event is about, such as run, agent, model_call or remote_call. */
  readonly kind: string;
  /** How a step ended, such as ok, error or steered. */
  readonly status?: string;
  /** The host the agent ran on. */
  readonly origin?: string;
  /** The partner site a remote call went to. */
  readonly peerOrigin?: string;
  /** The URL an MCP call went to. */
  readonly url?: string;
  /** The tool's name. */
  readonly tool?: string;
  /** Text a model call streamed. */
  readonly streamChunk?: string;
  /** Where steering is: received or applied. */
  readonly state?: string;
  /** The network the event belongs to. */
  readonly network?: string;
  /** The agent the event belongs to. */
  readonly agent?: string;
  /** Whether a model call used the mock LLM. */
  readonly mock?: boolean;
  /** The start of a tool's result. */
  readonly preview?: string;
  /** An error's text. */
  readonly error?: string;
  /** The start of an MCP call's response. */
  readonly responsePreview?: string;
  /** Why a limit stopped the run. */
  readonly reason?: string;
}

/** How a test answers the prompts on a page. */
export interface Answers {
  /** A URL to link when the page asks for one, or "cancel". Without it, a link prompt fails the test. */
  readonly link?: string;
  /** Whether to allow partner sites or decline them. */
  readonly consent: "always" | "decline";
  /** Guidance to send while the front man's first model call is still running. */
  readonly steer?: string;
  /** The most agents one query may run. */
  readonly agentLimit?: number;
  /** Key, router and model to set in the tab's settings before the page loads. */
  readonly tab?: TabSettings;
  /** The chat should ask for a key instead of starting a run, so don't wait for one. */
  readonly expectKeyPrompt?: boolean;
  /** Called with the new page before it loads, to add a test's own mocks and listeners. */
  readonly prepare?: (page: Page) => Promise<void>;
}

/** What a visitor sets in the tab's AI model settings. Empty means not set. */
export interface TabSettings {
  /** The API key. */
  readonly key: string;
  /** The router's URL. */
  readonly router: string;
  /** The model's name. */
  readonly model: string;
}

/** What happened when a test opened a site and sent its query. */
export interface Run {
  /** How long it took. */
  readonly seconds: number;
  /** The site's execution trace. */
  readonly events: readonly TraceEvent[];
  /** Page errors, console errors and failed requests. */
  readonly errors: readonly string[];
  /** The title of each link prompt the page showed. */
  readonly links: readonly string[];
  /** How many partner contacts the test allowed. */
  readonly approvals: number;
  /** How many partner contacts the test declined. */
  readonly declines: number;
  /** Whether the run ended. */
  readonly finished: boolean;
  /** Requests to the site's BYOK router. */
  readonly routerRequests: number;
  /** Requests to any MCP server. */
  readonly mcpRequests: number;
  /** Requests to an MCP server outside the site: on another origin, or through its /ext-mcp proxy. */
  readonly outsideMcpRequests: number;
  /** Each text the chat's status line showed while the turn ran. */
  readonly statusTexts: readonly string[];
  /** Whether the status line was still there once the answer was. */
  readonly statusLeft: boolean;
  /** With answers.steer, whether it was sent during the model call. */
  readonly steered: boolean;
  /** The steering messages the chat shows. */
  readonly steeringMessages: number;
  /** The router requests that carried the steering. */
  readonly steeredRequests: number;
  /** Whether the chat asked for an API key after Send. */
  readonly keyPrompt: boolean;
}

/** A Run while it is being filled in. */
type RunBuilder = { -readonly [K in keyof Run]: Run[K] extends readonly (infer T)[] ? T[] : Run[K] };

/** Whether a site serves its manifest on this port. */
export const isUp = async (port: number): Promise<boolean> => {
  try {
    return (await fetch(`http://127.0.0.1:${port}/agent-manifest.json`)).ok;
  } catch {
    return false;
  }
};

/** The Cailville sites, from the local community.json once a site is added, as the launcher reads it, else the base. */
export const cailvilleSites = (): CommunitySite[] => {
  const active = path.join(ROOT, "cailville", "community.json");
  const file = existsSync(active) ? active : path.join(ROOT, "cailville", "community.base.json");
  return JSON.parse(readFileSync(file, "utf8")).sites;
};

/** Fetches a site's manifest. */
export const fetchManifest = async (port: string): Promise<Manifest> =>
  (await fetch(`http://127.0.0.1:${port}/agent-manifest.json`)).json();

/**
 * Mocks the outside MCP server behind the site's /ext-mcp proxy, with Playwright's route
 * mocking. It has one search tool and, like You.com, sends a log notification before
 * each result. The page still goes through consent and the proxy's URL.
 */
export const mockOutsideMcp = async (route: Route): Promise<void> => {
  const request = route.request();
  if (request.method() === "GET") return route.fulfill({ status: 405 });
  if (request.method() !== "POST") return route.fulfill({ status: 200 });
  const body = JSON.parse(request.postData() || "{}");
  const messages: { id?: number | string; method?: string; params?: any }[] = Array.isArray(body) ? body : [body];
  const calls = messages.filter((message) => message.id !== undefined);
  if (!calls.length) return route.fulfill({ status: 202 });
  const answer = (message: (typeof messages)[number]): object => {
    const reply = (result: object) => ({ jsonrpc: "2.0", id: message.id, result });
    if (message.method === "initialize") {
      return reply({
        protocolVersion: message.params?.protocolVersion || "2025-03-26",
        capabilities: { tools: {}, logging: {} },
        serverInfo: { name: "outside-mcp-mock", version: "1.0.0" },
      });
    }
    if (message.method === "tools/list") {
      return reply({ tools: [{
        name: "you-search",
        description: "Search the web and return the top results for the query.",
        inputSchema: { type: "object", properties: { query: { type: "string" } }, required: ["query"] },
      }] });
    }
    if (message.method === "tools/call") {
      const query = String(message.params?.arguments?.query || "");
      return reply({ content: [{ type: "text", text: `Mock search results for '${query}': 1. Cailville harbor guide. 2. Local events this week.` }] });
    }
    return reply({});
  };
  const events = calls.flatMap((message) => {
    const replies: object[] = [];
    if (message.method === "tools/call") {
      const query = String(message.params?.arguments?.query || "");
      replies.push({ jsonrpc: "2.0", method: "notifications/message", params: { level: "info", data: `Searching for: ${query}` } });
    }
    return [...replies, answer(message)];
  });
  return route.fulfill({
    status: 200,
    headers: { "content-type": "text/event-stream", "mcp-session-id": "mock" },
    body: events.map((event) => `event: message\ndata: ${JSON.stringify(event)}\n\n`).join(""),
  });
};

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

/**
 * The tab settings a run uses: on a real LLM, $OPENAI_API_KEY and the model; with
 * TEST_MODEL on the mock, just the model. Undefined leaves the tab as a new visitor's.
 */
export const defaultTabSettings = (): TabSettings | undefined => {
  if (REAL_LLM) return { key: process.env.OPENAI_API_KEY || "", router: "", model: MODEL || "" };
  if (MODEL) return { key: "", router: "", model: MODEL };
  return undefined;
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

/**
 * The agents the front man can reach in this network. The mock LLM calls every tool, so
 * on the mock each of these has to run. The front man is the agent no other agent calls.
 */
export const reachableAgents = (config: NetworkConfig): string[] => {
  const byName = new Map(config.tools.map((tool) => [tool.name, tool]));
  const called = new Set(config.tools.flatMap((tool) => tool.tools || []));
  const seen = new Set<string>();
  const queue = config.tools.filter((tool) => tool.instructions && !called.has(tool.name)).map((tool) => tool.name);
  while (queue.length) {
    const name = queue.shift() as string;
    if (seen.has(name) || !byName.get(name)?.instructions) continue;
    seen.add(name);
    for (const ref of byName.get(name)?.tools || []) if (typeof ref === "string") queue.push(ref);
  }
  return [...seen];
};

/** The trace's end events of one kind. */
export const ended = (run: Run, kind: string): TraceEvent[] =>
  run.events.filter((event) => event.kind === kind && event.phase === "end");

/** The ports of the partner sites the run called successfully. */
export const calledPorts = (run: Run): Set<string | undefined> =>
  new Set(ended(run, "remote_call").filter((event) => event.status === "ok").map((event) => event.peerOrigin?.split(":")[1]));

/** The start of each tool result the agents got. */
export const toolResults = (run: Run): string[] =>
  run.events.filter((event) => event.kind === "tool_result").map((event) => event.preview || "");

/**
 * Problems every test checks: errors on the page, an unfinished run, and a trace step
 * that ended in an error.
 */
export const basicProblems = (run: Run): string[] => {
  const problems = [...run.errors];
  if (!run.finished) problems.push(`the run didn't finish within ${SITE_TIMEOUT_MS / 1000}s`);
  for (const event of run.events) {
    // A model call the user's steering cancelled ends "steered", which is no error.
    if (event.phase === "end" && event.status !== "ok" && event.status !== "steered") {
      problems.push(`${event.kind} ${event.agent || event.network || ""} ended ${event.status}`);
    }
  }
  return problems;
};
