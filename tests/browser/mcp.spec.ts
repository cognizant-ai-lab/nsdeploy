// MCP on the travel agent system, which calls You.com's MCP server through the site's
// /ext-mcp proxy. On the mock, which calls every tool.

import { expect, test } from "@playwright/test";
import { MCP_SITE, MOCK_AGENT_LIMIT, REAL_LLM, defaultTabSettings } from "./config";
import { runPage } from "./run-page";
import { basicProblems, ended } from "./trace";

test.describe("MCP", () => {
  test.skip(REAL_LLM, "relies on the mock calling every tool");

  test("call an MCP tool", async ({ browser }) => {
    const run = await runPage(browser, MCP_SITE, { consent: "always", tab: defaultTabSettings(), agentLimit: MOCK_AGENT_LIMIT }, "mcp");
    const calls = ended(run, "mcp_call");
    const problems = basicProblems(run);
    if (!calls.length) problems.push("no MCP tool call finished");
    if (!calls.some((event) => (event.responsePreview || "").trim())) problems.push("no MCP tool call returned anything");
    // An MCP server can send notifications ahead of a tool's result (You.com sends a log
    // line with each one), and those show as the tool's progress.
    if (!run.events.some((event) => event.kind === "tool_progress")) {
      problems.push("an outside MCP server's notifications didn't show as tool progress");
    }
    expect(problems).toEqual([]);
  });

  // Declining has to keep the page from contacting the MCP server, discovery included,
  // while the run still finishes.
  test("decline an MCP call", async ({ browser }) => {
    const run = await runPage(browser, MCP_SITE, { consent: "decline", tab: defaultTabSettings(), agentLimit: MOCK_AGENT_LIMIT },
                              "mcp-decline");
    const problems = basicProblems(run);
    if (!run.declines) problems.push("never asked before contacting an outside MCP server");
    if (run.outsideMcpRequests) problems.push(`sent ${run.outsideMcpRequests} requests to outside MCP servers after they were declined`);
    if (ended(run, "mcp_call").length) problems.push("made an MCP tool call after it was declined");
    expect(problems).toEqual([]);
  });
});
