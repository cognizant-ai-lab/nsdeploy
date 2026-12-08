// A visitor with a key for a provider neuro-san has a class of its own for, on Harbor
// Guide (8091), with the provider mocked: the run finishes, every model call goes to the
// provider, what has to come back to the provider does (Gemini's thought signatures, #59,
// or each tool call's id with its result), and the key goes nowhere else. On the mock
// Cailville sites only.

import { expect, test, type Page, type Route } from "@playwright/test";
import { REAL_LLM } from "./config";
import { runPage } from "./run-page";
import { basicProblems, ended } from "./trace";

/** What the page sent to a mocked provider during one run. */
interface ProviderCalls {
  /** Model calls to the provider's own API, which the TS package runtime calls. */
  readonly native: string[];
  /** Model calls to its OpenAI-compatible API, which the original runtime calls. */
  readonly compatible: string[];
  /** What the mock sent that has to come back: Gemini's thought signatures, or Anthropic's tool call ids. */
  readonly sent: string[];
  /** Those of sent that came back on a later request. */
  readonly back: Set<string>;
  /** Requests anywhere but the provider that carried the key. */
  readonly keyElsewhere: string[];
}

/** A provider to test: its settings preset, a made-up key, and its mock. */
interface Provider {
  /** The test's title. */
  readonly label: string;
  /** The provider's API host, which the mock answers for. */
  readonly host: string;
  /** The router URL, as the settings panel's preset sets it. */
  readonly router: string;
  /** The model the tab uses. */
  readonly model: string;
  /** A made-up key, to check it goes nowhere but the provider. */
  readonly key: string;
  /** Answers the page's requests to the provider. */
  readonly mock: (route: Route, calls: ProviderCalls) => Promise<void>;
}

/** CORS headers, so the page can call the mock from the site's origin. */
const CORS: Readonly<Record<string, string>> = { "access-control-allow-origin": "*", "access-control-allow-headers": "*" };

/** Answers a request with a stream of server-sent events. */
const streamEvents = (route: Route, events: readonly string[], done = ""): Promise<void> => route.fulfill({
  status: 200, headers: { ...CORS, "content-type": "text/event-stream" }, body: events.join("") + done,
});

/** One server-sent event's data line. */
const data = (event: unknown): string => `data: ${JSON.stringify(event)}\n\n`;

/** Arguments for a tool call: a short text for each property the tool requires. */
const argsFor = (parameters: any): Record<string, string> => {
  const names = parameters?.required?.length ? parameters.required : Object.keys(parameters?.properties || {});
  return Object.fromEntries((names.length ? names : ["inquiry"]).map((name: string) => [name, "Plan a harbor day"]));
};

/**
 * A mocked provider's answer on its OpenAI-compatible API: the first two tools (one if
 * there's one), each in its own chunk with no index, or once the tools have answered,
 * text. extra adds fields to each call, given its place and id.
 */
const compatibleAnswer = (route: Route, body: any, model: string, calls: ProviderCalls,
                          extra: (i: number, id: string) => object): Promise<void> => {
  calls.compatible.push(route.request().url());
  for (const id of calls.sent) if ((body.messages || []).some((message: any) => message.tool_call_id === id)) calls.back.add(id);
  const tools = (body.tools || []).map((tool: any) => tool.function).filter(Boolean).slice(0, 2);
  const answered = (body.messages || []).some((message: any) => message.role === "tool");
  const chunk = (delta: unknown, finish: string | null) =>
    ({ id: "mock", object: "chat.completion.chunk", model, choices: [{ index: 0, delta, finish_reason: finish }] });
  if (tools.length && !answered) {
    return streamEvents(route, tools.map((tool: any, i: number) => {
      const id = `call_${calls.compatible.length}_${i}`;
      return data(chunk({
        ...(i === 0 ? { role: "assistant" } : {}),
        tool_calls: [{ id, type: "function", function: { name: tool.name, arguments: JSON.stringify(argsFor(tool.parameters)) }, ...extra(i, id) }],
      }, i === tools.length - 1 ? "tool_calls" : null));
    }), "data: [DONE]\n\n");
  }
  return streamEvents(route, [data(chunk({ role: "assistant", content: "Mock answer." }, "stop"))], "data: [DONE]\n\n");
};

/**
 * A mocked Google AI Studio. A model call that offers tools calls the first two, as Gemini
 * does: whole, with no index, and a thought signature on the first call only. Once the
 * tools have answered, it answers with text. A later request that has a signature the mock
 * sent counts it as back. The model list is Google's, which names each model "models/<id>".
 */
const mockGoogle = async (route: Route, calls: ProviderCalls): Promise<void> => {
  const request = route.request();
  if (request.method() === "OPTIONS") return route.fulfill({ status: 204, headers: CORS });
  const url = new URL(request.url());
  const model = GEMINI.model;
  if (request.method() === "GET" && url.pathname.endsWith("/models")) {
    const models = [model, "gemini-2.5-flash"].map((id) => ({ id: `models/${id}`, object: "model", owned_by: "google" }));
    return route.fulfill({ status: 200, headers: { ...CORS, "content-type": "application/json" }, body: JSON.stringify({ object: "list", data: models }) });
  }
  const body = JSON.parse(request.postData() || "{}");
  const sentText = JSON.stringify(body);
  for (const signature of calls.sent) if (sentText.includes(signature)) calls.back.add(signature);
  const sign = (): string => {
    const signature = `sig-${calls.sent.length + 1}`;
    calls.sent.push(signature);
    return signature;
  };
  if (/:(stream)?generateContent$/i.test(url.pathname)) {
    calls.native.push(request.url());
    const tools = (body.tools || []).flatMap((tool: any) => tool.functionDeclarations || []).slice(0, 2);
    const answered = (body.contents || []).some((content: any) => (content.parts || []).some((part: any) => part.functionResponse));
    const parts = tools.length && !answered
      ? tools.map((tool: any, i: number) => ({
        functionCall: { name: tool.name, args: argsFor(tool.parameters || tool.parametersJsonSchema) }, ...(i === 0 ? { thoughtSignature: sign() } : {}),
      }))
      : [{ text: "Mock Gemini answer." }];
    return streamEvents(route, [data({ candidates: [{ content: { role: "model", parts }, finishReason: "STOP", index: 0 }], modelVersion: model })]);
  }
  // Anything else, such as the page asking whether the router is a published mock.
  if (!url.pathname.endsWith("/chat/completions")) return route.fulfill({ status: 404, headers: CORS, body: "" });
  return compatibleAnswer(route, body, model, calls, (i) => (i === 0 ? { extra_content: { google: { thought_signature: sign() } } } : {}));
};

/**
 * A mocked Anthropic. A model call that offers tools calls the first two, then answers
 * with text once they have answered. Each call's id has to come back on a later request,
 * with the call's result.
 */
const mockAnthropic = async (route: Route, calls: ProviderCalls): Promise<void> => {
  const request = route.request();
  if (request.method() === "OPTIONS") return route.fulfill({ status: 204, headers: CORS });
  const url = new URL(request.url());
  const model = ANTHROPIC.model;
  if (request.method() === "GET" && url.pathname.endsWith("/models")) {
    const models = [{ id: model, type: "model", display_name: "Claude Sonnet" }];
    return route.fulfill({ status: 200, headers: { ...CORS, "content-type": "application/json" }, body: JSON.stringify({ data: models, has_more: false }) });
  }
  const body = JSON.parse(request.postData() || "{}");
  if (url.pathname.endsWith("/chat/completions")) {
    return compatibleAnswer(route, body, model, calls, (_i, id) => {
      calls.sent.push(id);
      return {};
    });
  }
  if (!url.pathname.endsWith("/messages")) return route.fulfill({ status: 404, headers: CORS, body: "" });
  calls.native.push(request.url());
  const results = (body.messages || []).flatMap((message: any) => (Array.isArray(message.content) ? message.content : []))
    .filter((block: any) => block.type === "tool_result").map((block: any) => block.tool_use_id);
  for (const id of calls.sent) if (results.includes(id)) calls.back.add(id);
  const tools = (body.tools || []).slice(0, 2);
  const events: string[] = [];
  const event = (type: string, fields: object) => events.push(`event: ${type}\n${data({ type, ...fields })}`);
  event("message_start", { message: { id: `msg_${calls.native.length}`, type: "message", role: "assistant", model, content: [], stop_reason: null, usage: { input_tokens: 1, output_tokens: 0 } } });
  if (tools.length && !results.length) {
    tools.forEach((tool: any, index: number) => {
      const id = `toolu_${calls.native.length}_${index}`;
      calls.sent.push(id);
      event("content_block_start", { index, content_block: { type: "tool_use", id, name: tool.name, input: {} } });
      event("content_block_delta", { index, delta: { type: "input_json_delta", partial_json: JSON.stringify(argsFor(tool.input_schema)) } });
      event("content_block_stop", { index });
    });
    event("message_delta", { delta: { stop_reason: "tool_use" }, usage: { output_tokens: 1 } });
  } else {
    event("content_block_start", { index: 0, content_block: { type: "text", text: "" } });
    event("content_block_delta", { index: 0, delta: { type: "text_delta", text: "Mock Claude answer." } });
    event("content_block_stop", { index: 0 });
    event("message_delta", { delta: { stop_reason: "end_turn" }, usage: { output_tokens: 1 } });
  }
  event("message_stop", {});
  return streamEvents(route, events);
};

/** Google AI Studio, as the settings panel's preset sets it. */
const GEMINI: Provider = {
  label: "Google AI Studio key", host: "generativelanguage.googleapis.com",
  router: "https://generativelanguage.googleapis.com/v1beta/openai", model: "gemini-3.8-flash",
  key: "AIza-cailville-browser-test", mock: (route, calls) => mockGoogle(route, calls),
};

/** Anthropic, as the settings panel's preset sets it. */
const ANTHROPIC: Provider = {
  label: "Anthropic key", host: "api.anthropic.com",
  router: "https://api.anthropic.com/v1", model: "claude-sonnet-4-6",
  key: "sk-ant-cailville-browser-test", mock: (route, calls) => mockAnthropic(route, calls),
};

test.describe("provider keys", () => {
  test.skip(REAL_LLM, "mocks the providers");

  for (const provider of [GEMINI, ANTHROPIC]) {
    test(provider.label, async ({ browser }) => {
      const calls: ProviderCalls = { native: [], compatible: [], sent: [], back: new Set(), keyElsewhere: [] };
      // Answer the provider with its mock, and note any request elsewhere that carries the key.
      const prepare = async (page: Page): Promise<void> => {
        await page.route(`https://${provider.host}/**`, (route) => provider.mock(route, calls));
        page.on("request", (request) => {
          if (new URL(request.url()).hostname === provider.host) return;
          const texts = [request.url(), JSON.stringify(request.headers()), request.postData() || ""];
          if (texts.some((text) => text.includes(provider.key))) calls.keyElsewhere.push(request.url());
        });
      };
      const run = await runPage(browser, "8091", {
        consent: "always", agentLimit: 12, prepare,
        tab: { key: provider.key, router: provider.router, model: provider.model },
      }, provider.label.split(" ")[0].toLowerCase());

      const problems = basicProblems(run);
      const modelCalls = ended(run, "model_call");
      if (!modelCalls.length) problems.push("no model call ran");
      if (calls.native.length + calls.compatible.length < modelCalls.length) problems.push(`a model call didn't go to ${provider.host}`);
      if (calls.sent.length < 2) problems.push(`the mock made ${calls.sent.length} tool calls that have to come back, expected at least 2`);
      const missing = calls.sent.filter((id) => !calls.back.has(id));
      if (missing.length) problems.push(`never came back to the provider: ${missing.join(", ")}`);
      for (const url of calls.keyElsewhere) problems.push(`sent the key to ${url}`);
      expect(problems).toEqual([]);
    });
  }
});
