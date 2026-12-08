// MCP on the travel agent system, which has both kinds of MCP tool: its own coded tools,
// hosted as MCP servers under /_mcp, and You.com's MCP server, reached through the site's
// /ext-mcp proxy. On the mock, which calls every tool.

import { expect, test } from "@playwright/test";
import { MCP_SITE, MOCK_AGENT_LIMIT, REAL_LLM, defaultTabSettings } from "./config";
import { runPage } from "./run-page";
import { basicProblems, ended } from "./trace";
import type { TraceEvent } from "./types";

/** The site's own MCP tools, which need no consent. */
const OWN_MCP: string = `http://127.0.0.1:${MCP_SITE}/_mcp/`;

/** Whether a trace event is a call to an MCP server outside the site. */
const outside = (event: TraceEvent): boolean => event.kind === "mcp_call" && !(event.url || "").startsWith(OWN_MCP);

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
    if (calls.some(outside) && !run.events.some((event) => event.kind === "tool_progress")) {
      problems.push("an outside MCP server's notifications didn't show as tool progress");
    }
    expect(problems).toEqual([]);
  });

  // Only an MCP server outside the site needs consent. Declining it has to keep the page
  // from contacting it, discovery included, while the site's own tools still run.
  test("decline an MCP call", async ({ browser }) => {
    const run = await runPage(browser, MCP_SITE, { consent: "decline", tab: defaultTabSettings(), agentLimit: MOCK_AGENT_LIMIT },
                              "mcp-decline");
    const problems = basicProblems(run);
    if (!run.declines) problems.push("never asked before contacting an outside MCP server");
    if (run.outsideMcpRequests) problems.push(`sent ${run.outsideMcpRequests} requests to outside MCP servers after they were declined`);
    if (run.events.some(outside)) problems.push("made an outside MCP tool call after it was declined");
    if (!ended(run, "mcp_call").some((event) => !outside(event))) problems.push("the site's own MCP tools didn't run");
    expect(problems).toEqual([]);
  });
});
