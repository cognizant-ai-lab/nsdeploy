// What happens when the user doesn't go along with the agent: cancels a link, links
// through the prompt, declines a contact, hits the agent limit, or has no key. On the mock
// only.

import { expect, test } from "@playwright/test";
import { AIRLINE, MOCK_AGENT_LIMIT, MODEL, REAL_LLM, defaultTabSettings, fetchManifest } from "./config";
import { runPage } from "./run-page";
import { basicProblems, calledPorts, toolResults } from "./trace";

test.describe("when the user says no", () => {
  test.skip(REAL_LLM, "relies on the mock's answers");

  // On the open link travel agency (8193), which doesn't define the airline. In order,
  // since linking it saves the link on the site.
  test.describe.serial("a link prompt", () => {
    test("cancel a link", async ({ browser }) => {
      const run = await runPage(browser, "8193", { link: "cancel", consent: "always", tab: defaultTabSettings(),
                                                   agentLimit: MOCK_AGENT_LIMIT }, "cancel");
      const problems = basicProblems(run);
      if (run.links.length !== 1) problems.push(`expected one link prompt, got ${run.links.length}`);
      if (!toolResults(run).some((text) => text.includes("did not link 'link_demo_airline'"))) {
        problems.push("the agent wasn't told the airline wasn't linked");
      }
      if (calledPorts(run).size) problems.push("called a partner after the link was cancelled");
      expect(problems).toEqual([]);
    });

    test("link through the prompt", async ({ browser }) => {
      const run = await runPage(browser, "8193", { link: AIRLINE, consent: "always", tab: defaultTabSettings(),
                                                   agentLimit: MOCK_AGENT_LIMIT }, "link");
      const problems = basicProblems(run);
      if (run.links.length !== 1) problems.push(`expected one link prompt, got ${run.links.length}`);
      if (!calledPorts(run).has("8192")) problems.push("never called the airline after linking it");
      expect(problems).toEqual([]);
    });
  });

  test("decline a contact", async ({ browser }) => {
    const run = await runPage(browser, "8191", { consent: "decline", tab: defaultTabSettings(),
                                                 agentLimit: MOCK_AGENT_LIMIT }, "decline");
    const problems = basicProblems(run);
    if (!run.declines) problems.push("never asked to contact the airline");
    if (calledPorts(run).size) problems.push("called the airline after the contact was declined");
    if (!toolResults(run).some((text) => text.includes("declined to contact"))) {
      problems.push("the agent wasn't told the contact was declined");
    }
    expect(problems).toEqual([]);
  });

  // At the site's own limit of 48 agents, a Cailville query stops calling agents and
  // still finishes, as on main.
  test("stop at the agent limit", async ({ browser }) => {
    const run = await runPage(browser, "8091", { consent: "always", tab: defaultTabSettings(), agentLimit: 48 }, "agent-limit");
    const problems = basicProblems(run);
    const agents = run.events.filter((event) => event.kind === "agent" && event.phase === "start").length;
    if (agents > 48) problems.push(`ran ${agents} agents, over the limit of 48`);
    if (!run.events.some((event) => event.kind === "composition_limit" && (event.reason || "").includes("limit of 48 agent"))) {
      problems.push("never reached the limit of 48 agents");
    }
    expect(problems).toEqual([]);
  });

  // A real router with no key: the chat asks for a key, no run starts, and nothing
  // reaches the router.
  test("no key for a real router", async ({ browser }) => {
    const router = (await fetchManifest("8192")).llm_router?.byok_router || "";
    const run = await runPage(browser, "8192", {
      consent: "always", tab: { key: "", router, model: MODEL || "" }, expectKeyPrompt: true, agentLimit: MOCK_AGENT_LIMIT,
    }, "no-key");
    const problems = run.errors.filter((error) => !error.startsWith("console:"));
    if (!run.keyPrompt) problems.push("the chat never asked for an API key");
    if (run.events.some((event) => event.kind === "run")) problems.push("a run started without a key");
    if (run.routerRequests) problems.push(`sent ${run.routerRequests} requests to the router without a key`);
    expect(problems).toEqual([]);
  });
});
