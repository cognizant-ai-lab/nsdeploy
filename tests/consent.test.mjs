// requestConsent treats only "allow", "always" and "decline" as documented answers.
// Any other hook answer declines the call, and a declined turn never contacts the
// partner origin. Both runtime distributions are covered.
//
//   npm run build --prefix runtime-build
//   node --test tests/consent.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { Engine as ClassicEngine } from "../nsdeploy/runtime/engine.js";
import { Engine as PackageEngine } from "../nsdeploy/runtime/ts-package/engine.js";

const SITE = "https://caller.example";
const PEER = "https://partner.example";
const PEER_NET = `${PEER}/partner_net`;
const INFO = {
  kind: "network",
  peerOrigin: PEER,
  peerLabel: "Partner",
};
const INVALID = ["deny", "no", "yes", "ALLOW", "Allow", "", null, undefined, 0, false, true, {}, []];

const json = (value, status = 200) => new Response(JSON.stringify(value), {
  status,
  headers: { "Content-Type": "application/json" },
});

async function ask(Engine, answer) {
  const engine = new Engine({ originUrl: SITE });
  engine.onConsent = async () => answer;
  return engine.requestConsent(INFO);
}

function sse(delta, finishReason) {
  const chunk = {
    model: "scripted",
    choices: [{ index: 0, delta, finish_reason: finishReason }],
  };
  return new Response(`data: ${JSON.stringify(chunk)}\n\ndata: [DONE]\n\n`, {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

function classicAgent(name, tools = []) {
  return {
    name,
    instructions: `Agent ${name}. Answer the request.`,
    function: { description: name },
    tools,
  };
}

function classicFetch(fetched) {
  return async (input, init = {}) => {
    const url = new URL(String(input));
    fetched.push(url.href);
    if (url.pathname === "/chat/completions") {
      const body = JSON.parse(init.body);
      const called = (body.messages || []).some((message) => message.role === "tool");
      if (!called && (body.tools || []).length) {
        return sse({
          tool_calls: [{
            index: 0,
            id: "call_partner",
            type: "function",
            function: { name: body.tools[0].function.name, arguments: JSON.stringify({ request: "Ask the partner." }) },
          }],
        }, "tool_calls");
      }
      return sse({ content: "caller answer" }, "stop");
    }
    if (url.href === `${SITE}/agent-manifest.json`) {
      return json({
        networks: [{ name: "caller_net", hocon: "/caller_net.json" }],
        llm_router: { base_url: SITE, byok_router: SITE, mock: false },
        allowed_peers: [PEER],
      });
    }
    if (url.href === `${SITE}/caller_net.json`) {
      return json({ tools: [classicAgent("caller_front", [PEER_NET])] });
    }
    if (url.href === `${PEER}/agent-manifest.json`) {
      return json({
        networks: [{ name: "partner_net", hocon: "/partner_net.json" }],
        llm_router: { base_url: `${PEER}/v1`, mock: false },
      });
    }
    if (url.href === `${PEER}/partner_net.json`) {
      return json({ tools: [classicAgent("partner_front")] });
    }
    if (url.pathname === "/links.json") {
      return json({});
    }
    return new Response("Not found", { status: 404 });
  };
}

const packageAgent = (name, tools = []) => ({
  name,
  instructions: `AGENT=${name}`,
  function: {
    description: name,
    parameters: { type: "object", properties: { inquiry: { type: "string" } }, required: ["inquiry"] },
  },
  tools,
});

function responsesAnswer(body, item) {
  const calls = item.call ? [item.call] : [];
  const outputs = calls.length
    ? calls.map((call, i) => ({ type: "function_call", id: `fc_${i}`, call_id: `call_${i}`, status: "completed", ...call }))
    : [{ type: "message", id: "msg_1", role: "assistant", status: "completed", content: [{ type: "output_text", text: item.text, annotations: [] }] }];
  const result = {
    id: "resp_1",
    object: "response",
    created_at: 0,
    status: "completed",
    model: body.model,
    output: outputs,
    usage: { input_tokens: 0, output_tokens: 0, total_tokens: 0 },
  };
  if (!body.stream) return json(result);
  const events = [];
  const event = (type, fields) => events.push(`event: ${type}\ndata: ${JSON.stringify({ type, sequence_number: events.length, ...fields })}\n\n`);
  event("response.created", { response: { ...result, status: "in_progress", output: [] } });
  outputs.forEach((output, index) => {
    if (output.type === "function_call") {
      event("response.output_item.added", { output_index: index, item: { ...output, status: "in_progress", arguments: "" } });
      event("response.function_call_arguments.delta", { item_id: output.id, output_index: index, delta: output.arguments });
      event("response.function_call_arguments.done", { item_id: output.id, output_index: index, arguments: output.arguments });
    } else {
      const part = { type: "output_text", text: "", annotations: [] };
      const half = Math.ceil(item.text.length / 2);
      event("response.output_item.added", { output_index: index, item: { ...output, status: "in_progress", content: [] } });
      event("response.content_part.added", { item_id: output.id, output_index: index, content_index: 0, part });
      for (const delta of [item.text.slice(0, half), item.text.slice(half)]) {
        event("response.output_text.delta", { item_id: output.id, output_index: index, content_index: 0, delta });
      }
      event("response.output_text.done", { item_id: output.id, output_index: index, content_index: 0, text: item.text });
      event("response.content_part.done", { item_id: output.id, output_index: index, content_index: 0, part: { ...part, text: item.text } });
    }
    event("response.output_item.done", { output_index: index, item: output });
  });
  event("response.completed", { response: result });
  return new Response(events.join(""), { headers: { "Content-Type": "text/event-stream" } });
}

function packageFetch(fetched) {
  return async (input, init = {}) => {
    const url = new URL(String(input?.url ?? input));
    fetched.push(url.href);
    if (url.origin === SITE && url.pathname === "/agent-manifest.json") {
      return json({
        networks: [{ name: "caller_net", hocon: "/caller_net.hocon" }],
        llm_router: { base_url: `${SITE}/v1`, mock: true },
        allowed_peers: [PEER],
      });
    }
    if (url.origin === SITE && url.pathname === "/caller_net.hocon") {
      return json({ tools: [packageAgent("caller_front", [PEER_NET])] });
    }
    if (url.origin === SITE && url.pathname === "/v1/responses") {
      const body = JSON.parse(init.body);
      const agentName = (JSON.stringify((body.input || []).filter((item) => item.role === "system")).match(/AGENT=(\w+)/) || [])[1];
      const done = (body.input || []).some((item) => item.type === "function_call_output");
      if (agentName === "caller_front" && !done && (body.tools || []).length) {
        return responsesAnswer(body, {
          call: { name: body.tools[0].name, arguments: JSON.stringify({ inquiry: "Ask the partner." }) },
        });
      }
      return responsesAnswer(body, { text: `${agentName || "agent"} answer` });
    }
    if (url.origin === PEER && url.pathname === "/agent-manifest.json") {
      return json({
        networks: [{ name: "partner_net", hocon: "/partner_net.hocon" }],
        llm_router: { base_url: `${PEER}/v1`, mock: true },
      });
    }
    if (url.origin === PEER && url.pathname === "/partner_net.hocon") {
      return json({ tools: [packageAgent("partner_front")] });
    }
    if (url.pathname === "/links.json") {
      return json({});
    }
    return new Response("Not found", { status: 404 });
  };
}

async function withFetch(fetchImpl, run) {
  const original = globalThis.fetch;
  globalThis.fetch = fetchImpl;
  try {
    return await run();
  } finally {
    globalThis.fetch = original;
  }
}

async function classicTurn(answer) {
  const fetched = [];
  const consents = [];
  return withFetch(classicFetch(fetched), async () => {
    const engine = new ClassicEngine({
      originUrl: SITE,
      byokKey: "sk-test-not-a-real-key",
      routerOverride: SITE,
      modelOverride: "visitor-model",
    });
    engine.onConsent = async (info) => {
      consents.push(info);
      return answer;
    };
    const result = await engine.runTurn("Ask the partner.");
    return { fetched, consents, result };
  });
}

async function packageTurn(answer) {
  const fetched = [];
  const consents = [];
  return withFetch(packageFetch(fetched), async () => {
    const engine = new PackageEngine({ originUrl: SITE });
    engine.onConsent = async (info) => {
      consents.push(info);
      return answer;
    };
    const result = await engine.runTurn("Ask the partner.");
    return { fetched, consents, result };
  });
}

function partnerFetches(fetched) {
  return fetched.filter((url) => url.startsWith(`${PEER}/`));
}

for (const [name, Engine] of [["classic runtime", ClassicEngine], ["ts-package runtime", PackageEngine]]) {
  test(`${name}: no consent hook still allows the call`, async () => {
    const engine = new Engine({ originUrl: SITE });
    assert.equal(await engine.requestConsent(INFO), "allow");
  });

  test(`${name}: allow and decline pass through`, async () => {
    assert.equal(await ask(Engine, "allow"), "allow");
    assert.equal(await ask(Engine, "decline"), "decline");
  });

  test(`${name}: always allows this call and later calls to the same origin`, async () => {
    const engine = new Engine({ originUrl: SITE });
    let asked = 0;
    engine.onConsent = async () => {
      asked += 1;
      return "always";
    };
    assert.equal(await engine.requestConsent(INFO), "allow");
    assert.equal(asked, 1);
    engine.onConsent = async () => {
      throw new Error("always should skip the hook");
    };
    assert.equal(await engine.requestConsent(INFO), "allow");
  });

  test(`${name}: an unknown hook answer declines the call`, async () => {
    for (const answer of INVALID) {
      assert.equal(await ask(Engine, answer), "decline", `expected decline for ${JSON.stringify(answer)}`);
    }
  });
}

async function assertAllowedTurn(runTurn) {
  const run = await runTurn("allow");
  assert.equal(run.consents.length, 1, "The allowed turn never asked for consent.");
  assert.ok(partnerFetches(run.fetched).length > 0, "The allowed turn never contacted the partner.");
}

async function assertDeclinedTurns(runTurn) {
  for (const answer of INVALID) {
    const run = await runTurn(answer);
    assert.equal(run.consents.length, 1, `consent was not asked for ${JSON.stringify(answer)}`);
    assert.deepEqual(partnerFetches(run.fetched), [], `partner origin was contacted after ${JSON.stringify(answer)}`);
  }
}

test("classic runtime: an allowed turn contacts the partner origin", async () => {
  await assertAllowedTurn(classicTurn);
});

test("classic runtime: an unknown hook answer never contacts the partner origin", async () => {
  await assertDeclinedTurns(classicTurn);
});

test("ts-package runtime: an allowed turn contacts the partner origin", async () => {
  await assertAllowedTurn(packageTurn);
});

test("ts-package runtime: an unknown hook answer never contacts the partner origin", async () => {
  await assertDeclinedTurns(packageTurn);
});
