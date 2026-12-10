// Every Cailville site and the example sites, the way a person would use them: send the
// site's first sample query, approve each partner site the agent asks to contact, wait
// for the run to finish, then check the execution trace, so a site only passes when its
// agents actually ran. Also checks that the Cailville map opens.

import path from "path";
import { expect, test } from "@playwright/test";
import {
  EXAMPLES, MOCK_AGENT_LIMIT, OUT_DIR, REAL_LLM, ROOT, cailvilleSites, defaultTabSettings, fetchManifest, isUp,
} from "./config";
import { runPage } from "./run-page";
import { basicProblems, calledPorts, ended, reachableAgents } from "./trace";
import type { NetworkConfig } from "./types";

/** A site to test: its name in the test's title, its port, and the sites it has to call. */
interface Site {
  /** The name in the test's title. */
  readonly name: string;
  /** The port it serves on. */
  readonly port: string;
  /** Ports of the sites it has to call. */
  readonly peers: readonly string[];
}

/** The Cailville sites, started by hand. */
const CAILVILLE: readonly Site[] = cailvilleSites().map((site) => ({ name: site.name, port: String(site.port), peers: [] }));

/** The example sites the global setup starts, without the open link travel agency, which user-says-no tests. */
const EXAMPLE_SITES: readonly Site[] = EXAMPLES.filter((example) => !example.hocon.includes("open_link"))
  .map((example) => ({ name: path.basename(example.hocon, ".hocon"), port: String(example.port), peers: example.peers }));

test.describe("Cailville", () => {
  test.beforeAll(async () => {
    const down: string[] = [];
    for (const site of CAILVILLE) if (!(await isUp(Number(site.port)))) down.push(site.port);
    expect(down, "Start Cailville first: NSDEPLOY_MOCK_LLM=1 ./cailville/launch_all.sh").toEqual([]);
  });

  test("the map opens", async ({ page }) => {
    const errors: string[] = [];
    page.on("pageerror", (error) => errors.push(String(error)));
    await page.goto("file://" + path.join(ROOT, "cailville", "cailville.html"));
    await page.waitForTimeout(3000);
    await page.screenshot({ path: path.join(OUT_DIR, "map.png") });
    expect(errors).toEqual([]);
  });

  for (const site of CAILVILLE) test(`${site.name} :${site.port}`, ({ browser }) => checkSite(browser, site));
});

test.describe("examples", () => {
  for (const site of EXAMPLE_SITES) test(`${site.name} :${site.port}`, ({ browser }) => checkSite(browser, site));
});

/**
 * Sends the site's first sample query and checks the run: no errors, every step ended ok,
 * no link prompt, every reachable agent ran on the mock, and each required partner was called.
 */
const checkSite = async (browser: Parameters<typeof runPage>[0], site: Site): Promise<void> => {
  const manifest = await fetchManifest(site.port);
  const network = manifest.networks[0];
  const config: NetworkConfig = await (await fetch(`http://127.0.0.1:${site.port}/${network.name}.network.json`)).json();
  const run = await runPage(browser, site.port, {
    consent: "always", tab: defaultTabSettings(), agentLimit: REAL_LLM ? undefined : MOCK_AGENT_LIMIT,
  });

  const problems = basicProblems(run);
  // Every agent on these sites is defined or linked, so none should ask for a link.
  for (const link of run.links) problems.push(`asked to ${link}, but every agent here is defined or linked`);
  if (REAL_LLM && ended(run, "model_call").some((event) => event.mock)) problems.push("a model call used the mock LLM");
  if (!REAL_LLM) {
    const ran = new Set(run.events.filter((event) => event.kind === "agent" && event.origin === `127.0.0.1:${site.port}`
                                                     && event.network === network.name).map((event) => event.agent));
    const skipped = reachableAgents(config).filter((name) => !ran.has(name));
    if (skipped.length) problems.push(`agents that never ran: ${skipped.join(", ")}`);
  }
  for (const peer of site.peers) if (!calledPorts(run).has(peer)) problems.push(`never called the site on :${peer}`);

  const starts = (kind: string) => run.events.filter((event) => event.kind === kind && event.phase === "start");
  const partners = new Set(starts("remote_call").map((event) => event.peerOrigin)).size;
  test.info().annotations.push({
    type: "run",
    description: `${run.seconds}s agents=${starts("agent").length} partners=${partners} ` +
                 `mcp=${starts("mcp_call").length} approvals=${run.approvals}`,
  });
  expect(problems).toEqual([]);
};
