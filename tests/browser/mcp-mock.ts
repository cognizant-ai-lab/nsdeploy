// A mock of the outside MCP server behind a site's /ext-mcp proxy.

import type { Route } from "@playwright/test";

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
