// A turn while it runs, on the travel agent system: the chat shows a status line while
// the agents work and drops it for the answer, the trace has the answer's text as it
// streamed, and guidance sent while the front man's first model call runs replaces that
// call with one that includes it. These also run on a real model, since steering has to
// work there. Both tests check the same run.

import { expect, test } from "@playwright/test";
import { MCP_SITE, MOCK_AGENT_LIMIT, REAL_LLM, defaultTabSettings } from "./config";
import { runPage } from "./run-page";
import { basicProblems } from "./trace";
import type { Run } from "./types";

/** The guidance the test sends while the turn runs. */
const STEER: string = "Keep the whole trip under 2000 dollars.";

test.describe("a running turn", () => {
  let run: Run;

  test.beforeAll(async ({ browser }) => {
    run = await runPage(browser, MCP_SITE, {
      consent: "always", steer: STEER, tab: defaultTabSettings(), agentLimit: REAL_LLM ? undefined : MOCK_AGENT_LIMIT,
    }, "live");
  });

  test("shows what's happening", () => {
    const problems = basicProblems(run);
    if (!run.statusTexts.length) problems.push("the status line never showed while the agents worked");
    if (run.statusLeft) problems.push("the status line was still there after the answer");
    if (!run.events.some((event) => event.kind === "model_call" && event.phase === "update" && event.streamChunk)) {
      problems.push("no model call's text streamed into the trace");
    }
    // The mock calls every tool; a real model may answer without one.
    if (!REAL_LLM && !run.events.some((event) => event.kind === "tool" && event.phase === "start")) {
      problems.push("no tool call showed in the trace");
    }
    expect(problems).toEqual([]);
  });

  test("steers it", () => {
    const problems: string[] = [];
    const notes = run.events.filter((event) => event.kind === "steering");
    if (!run.steered) problems.push("the first model call never started, so nothing was steered");
    if (run.steeringMessages !== 1) problems.push(`the chat shows ${run.steeringMessages} steering messages, not 1`);
    if (!notes.some((event) => event.state === "received")) problems.push("the trace never got the steering");
    if (!notes.some((event) => event.state === "applied")) problems.push("the steering was never applied");
    if (!run.steeredRequests) problems.push("no model call after the steering included it");
    if (!run.events.some((event) => event.kind === "model_call" && event.status === "steered")) {
      problems.push("the running model call wasn't cancelled for the steering");
    }
    expect(problems).toEqual([]);
  });
});
