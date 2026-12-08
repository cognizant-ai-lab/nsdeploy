// Reading what ran from a site's execution trace.

import { SITE_TIMEOUT_MS } from "./config";
import type { NetworkConfig, Run, TraceEvent } from "./types";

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
