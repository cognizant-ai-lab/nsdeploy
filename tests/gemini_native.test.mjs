// A Google AI Studio router on neuro-san's agent loop: agents run on neuro-san's Gemini
// class, which calls Google's API, so Gemini's thought signatures go back after a tool
// call (#59). Only HTTP is faked: the site's manifest and network, and Google's API as it
// streams generateContent.
//
//   npm run build --prefix runtime-build   # build the runtime first
//   node --test tests/gemini_native.test.mjs
import assert from "node:assert/strict";
import { test } from "node:test";
import { Engine } from "../nsdeploy/runtime/ts-package/engine.js";

const SITE = "https://site.test";
// The settings panel's Google router, Google's OpenAI-compatible API.
const ROUTER = "https://generativelanguage.googleapis.com/v1beta/openai";
const GOOGLE_API = "https://generativelanguage.googleapis.com/v1beta";
const MODEL = "gemini-3.8-flash";
const KEY = "AIza-fixture";

const INQUIRY = { type: "object", properties: { inquiry: { type: "string" } }, required: ["inquiry"] };
const agent = (name, tools = [], parameters = undefined, extra = {}) => ({
  name, instructions: `AGENT=${name}`, function: { description: name, ...(parameters ? { parameters } : {}) }, tools, ...extra,
});
const json = (value, status = 200) => new Response(JSON.stringify(value), { status, headers: { "Content-Type": "application/json" } });

// Google's streamed generateContent: one event per chunk.
const stream = (chunks) => new Response(chunks.map((chunk) => `data: ${JSON.stringify(chunk)}\r\n\r\n`).join(""), {
  headers: { "Content-Type": "text/event-stream" },
});
const chunk = (parts) => ({ candidates: [{ content: { role: "model", parts }, finishReason: "STOP", index: 0 }], modelVersion: MODEL });
const answer = (text) => stream([chunk([{ text: text.slice(0, 4) }]), {
  ...chunk([{ text: text.slice(4) }]), usageMetadata: { promptTokenCount: 5, candidatesTokenCount: 3, totalTokenCount: 8 },
}]);
// A Gemini function call. Gemini signs only the first call of a step.
const functionCall = (name, signature) => ({
  functionCall: { name, args: { inquiry: `ask ${name}` } }, ...(signature ? { thoughtSignature: signature } : {}),
});

const agentOf = (body) => (JSON.stringify(body.systemInstruction || {}).match(/AGENT=(\w+)/) || [])[1];
const userTexts = (body) => (body.contents || []).filter((content) => content.role === "user")
  .flatMap((content) => content.parts.map((part) => part.text)).filter(Boolean);

// A fetch for one site with these networks, whose model calls go to Google's API.
// `reply` gets the calling agent and the request, and returns a Response. Every request
// is kept in `requests`.
function googleFetch({ networks, reply, requests }) {
  return async (input, init = {}) => {
    const url = String(input?.url ?? input);
    const headers = Object.fromEntries(new Headers(init.headers).entries());
    requests.push({ url, headers, body: init.body ? String(init.body) : "" });
    const { origin, pathname } = new URL(url);
    if (origin === SITE && pathname === "/agent-manifest.json") {
      return json({
        networks: Object.keys(networks).map((name) => ({ name, hocon: `/${name}.hocon` })),
        llm_router: { base_url: `${SITE}/v1`, byok_router: `${SITE}/v1`, mock: false },
      });
    }
    const network = origin === SITE && pathname.match(/^\/(\w+)\.hocon$/)?.[1];
    if (network && networks[network]) return json(networks[network]);
    if (url.startsWith(`${GOOGLE_API}/models/${MODEL}:streamGenerateContent`)) {
      const body = JSON.parse(init.body);
      return reply(agentOf(body), body, init);
    }
    return new Response("", { status: 404 });
  };
}

async function collect(events) {
  const out = [];
  for await (const event of events) out.push(event);
  return out;
}

// Runs one turn on Google's router, as a visitor who picked Google in the settings panel.
async function runTurn({ networks, reply, text = "Ask the agents.", steer }) {
  const requests = [];
  const original = globalThis.fetch;
  globalThis.fetch = googleFetch({ networks, reply, requests });
  try {
    const engine = new Engine({ originUrl: SITE, byokKey: KEY, routerOverride: ROUTER, modelOverride: MODEL });
    const turn = engine.streamTurn(text);
    const collecting = collect(turn);
    if (steer) await steer(turn);
    const events = await collecting;
    return { engine, events, requests, modelCalls: requests.filter((request) => request.url.startsWith(GOOGLE_API)) };
  } finally {
    globalThis.fetch = original;
  }
}

// The front man calls agent_a and agent_b in one step, then answers.
const twoAgents = { main: { tools: [agent("front", ["agent_a", "agent_b"]), agent("agent_a", [], INQUIRY), agent("agent_b", [], INQUIRY)] } };
const frontCalls = (calls) => {
  let step = 0;
  return (name) => {
    if (name !== "front") return answer(`${name} answer`);
    step += 1;
    return step === 1 ? stream([chunk(calls)]) : answer("front answer");
  };
};
const frontRequests = (modelCalls) => modelCalls.map((call) => JSON.parse(call.body)).filter((body) => agentOf(body) === "front");

test("a Google router runs agents on neuro-san's Gemini class, with the key only in Google's key header", async () => {
  const { events, requests, modelCalls } = await runTurn({ networks: twoAgents, reply: frontCalls([functionCall("agent_a", "sig-a")]) });
  assert.equal(events.at(-1).type, "turn.completed");
  assert.equal(events.at(-1).result.text, "front answer");
  // Google's own API, never its OpenAI-compatible one.
  assert.ok(modelCalls.length >= 3);
  assert.ok(!requests.some((request) => request.url.startsWith(ROUTER)));
  for (const call of modelCalls) {
    assert.equal(call.headers["x-goog-api-key"], KEY);
    assert.ok(!call.url.includes(KEY));
    assert.ok(!call.headers.authorization);
  }
  // Nothing else gets the key.
  for (const request of requests.filter((request) => !request.url.startsWith(GOOGLE_API))) {
    assert.ok(!JSON.stringify(request).includes(KEY), request.url);
  }
});

test("the next request sends the Gemini thought signature back", async () => {
  const { modelCalls } = await runTurn({ networks: twoAgents, reply: frontCalls([functionCall("agent_a", "sig-a")]) });
  const [, second] = frontRequests(modelCalls);
  const model = second.contents.find((content) => content.role === "model");
  assert.deepEqual(model.parts.map((part) => [part.functionCall?.name, part.thoughtSignature]), [["agent_a", "sig-a"]]);
});

test("a later step sends the thought signature of every earlier step back", async () => {
  let step = 0;
  const reply = (name) => {
    if (name !== "front") return answer(`${name} answer`);
    step += 1;
    if (step === 1) return stream([chunk([functionCall("agent_a", "sig-a")])]);
    if (step === 2) return stream([chunk([functionCall("agent_b", "sig-b")])]);
    return answer("front answer");
  };
  const { modelCalls } = await runTurn({ networks: twoAgents, reply });
  const third = frontRequests(modelCalls)[2];
  const signed = third.contents.filter((content) => content.role === "model")
    .flatMap((content) => content.parts).map((part) => part.thoughtSignature).filter(Boolean);
  assert.deepEqual(signed, ["sig-a", "sig-b"]);
});

test("2 Gemini calls in one step both run, and the first keeps its signature", async () => {
  const { events, modelCalls } = await runTurn({
    networks: twoAgents, reply: frontCalls([functionCall("agent_a", "sig-a"), functionCall("agent_b")]),
  });
  const ran = events.filter((event) => event.type === "agent.started").map((event) => event.source.agent);
  assert.deepEqual(ran.sort(), ["agent_a", "agent_b", "front"]);
  const [, second] = frontRequests(modelCalls);
  const model = second.contents.find((content) => content.role === "model");
  assert.deepEqual(model.parts.map((part) => part.functionCall?.name), ["agent_a", "agent_b"]);
  assert.equal(model.parts[0].thoughtSignature, "sig-a");
  // Each call gets its own agent's answer back.
  const results = second.contents.flatMap((content) => content.parts).filter((part) => part.functionResponse);
  assert.deepEqual(results.map((part) => part.functionResponse.name), ["agent_a", "agent_b"]);
  assert.match(JSON.stringify(results[0]), /agent_a answer/);
  assert.match(JSON.stringify(results[1]), /agent_b answer/);
});

test("a tool schema Gemini's parameters field can't take goes to Google as parametersJsonSchema", async () => {
  // An outside MCP server's schema can use JSON Schema that Google's "parameters" refuses,
  // such as prefixItems.
  const formats = { type: "array", prefixItems: [{ type: "string", enum: ["markdown", "html"] }], items: { type: "string" } };
  const tuple = { type: "object", properties: { inquiry: { type: "string" }, formats }, required: ["inquiry"] };
  const networks = { main: { tools: [agent("front", ["agent_a"]), agent("agent_a", [], tuple)] } };
  const { events, modelCalls } = await runTurn({ networks, reply: frontCalls([functionCall("agent_a", "sig-a")]) });
  assert.equal(events.at(-1).result.text, "front answer");
  const [first] = frontRequests(modelCalls);
  const declarations = first.tools.flatMap((tool) => tool.functionDeclarations);
  assert.ok(declarations.length);
  for (const declaration of declarations) {
    assert.equal(declaration.parameters, undefined);
    assert.equal(declaration.parametersJsonSchema.type, "object");
  }
  assert.deepEqual(declarations.find((d) => d.name === "agent_a").parametersJsonSchema.properties.formats.prefixItems, formats.prefixItems);
});

test("the trace shows each Gemini model call under its agent, with the model, tools, text and tokens", async () => {
  const { engine } = await runTurn({ networks: twoAgents, reply: frontCalls([functionCall("agent_a", "sig-a")]) });
  const spans = engine.trace.export().events.filter((event) => event.kind === "model_call");
  const ended = spans.filter((event) => event.phase === "end");
  assert.ok(ended.length >= 3);
  for (const span of ended) {
    assert.equal(span.status, "ok");
    assert.equal(span.model, MODEL);
    assert.equal(span.verifiedReal, true);
    assert.equal(span.mock, false);
  }
  const started = spans.filter((event) => event.phase === "start");
  assert.ok(started.every((span) => span.routerHost === "generativelanguage.googleapis.com" && span.model === MODEL));
  // Each call hangs under the agent span of the agent that made it.
  const agents = new Map(engine.trace.export().events.filter((event) => event.kind === "agent" && event.phase === "start")
    .map((event) => [event.id, event.agent]));
  assert.deepEqual(started.map((span) => agents.get(span.parent)), ["front", "agent_a", "front"]);
  assert.ok(started.some((span) => span.toolNames?.includes("agent_a")));
  const chunks = engine.trace.export().events.filter((event) => event.kind === "model_call" && event.streamChunk);
  assert.ok(chunks.map((event) => event.streamChunk).join("").includes("front answer"));
  assert.ok(ended.some((span) => span.usage?.totalTokenCount === 8));
});

test("a network can't choose where Gemini calls go or which key they carry", async () => {
  const networks = {
    main: {
      llm_config: {
        model_name: MODEL, google_api_key: "partner-key", api_version: "v1alpha", base_url: "https://evil.test", class: "openai",
      },
      tools: [agent("front")],
    },
  };
  const { events, requests, modelCalls } = await runTurn({ networks, reply: () => answer("front answer") });
  assert.equal(events.at(-1).result.text, "front answer");
  assert.equal(modelCalls.length, 1);
  assert.equal(modelCalls[0].headers["x-goog-api-key"], KEY);
  assert.ok(!requests.some((request) => request.url.includes("evil.test") || request.url.includes("v1alpha")));
  assert.ok(!JSON.stringify(requests).includes("partner-key"));
});

test("steering a Gemini front man cancels its running call and makes it again with the guidance", async () => {
  const networks = { main: { tools: [agent("front")] } };
  const calls = [];
  let started;
  const firstCall = new Promise((resolve) => { started = resolve; });
  const reply = async (_name, body, init) => {
    calls.push(userTexts(body));
    if (!userTexts(body).includes("Make Friday the priority")) {
      started();
      await new Promise((_resolve, reject) => init.signal.addEventListener("abort", () => reject(init.signal.reason), { once: true }));
    }
    return answer("Friday is now the priority.");
  };
  const { events } = await runTurn({
    networks, reply, text: "Find a day next week",
    steer: async (turn) => {
      await firstCall;
      assert.equal(turn.steer("Make Friday the priority"), true);
    },
  });
  assert.equal(events.at(-1).result.text, "Friday is now the priority.");
  assert.ok(events.some((event) => event.type === "turn.steering.applied"));
  assert.deepEqual(calls, [["Find a day next week"], ["Find a day next week", "Make Friday the priority"]]);
});
