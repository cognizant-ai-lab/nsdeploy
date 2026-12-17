// Build/start examples/actions_demo first. Uses deterministic model responses,
// real runtime loops, actual DOM submission, two origins, popup and HTTP POST.
// The model is the router's API, answered here: the page's agent loop calls it as
// it would a real one.
import assert from "node:assert/strict";
// The model replies so far, for their ids.
let responses = 0;
const { chromium } = await import(process.env.NSDEPLOY_PLAYWRIGHT_MODULE || "playwright");
const browser = await chromium.launch({ headless: true, ...(process.env.NSDEPLOY_CHROME ? { executablePath: process.env.NSDEPLOY_CHROME } : {}) });
try {
  const context = await browser.newContext();
  // A page with a real router asks for a key and a model before it runs a turn. The test
  // answers every model call itself, so a made-up key is enough, and the model list the
  // page asks the router for is answered here, so nothing leaves the machine.
  await context.addInitScript(() => {
    sessionStorage.setItem("nsweb-byok-tab-key", "sk-test-not-a-real-key");
    sessionStorage.setItem("nsweb-byok-router", "");
    sessionStorage.setItem("nsweb-byok-model", "gpt-4o");
  });
  await context.route("https://api.openai.com/**", route => {
    const cors = { "access-control-allow-origin": "*", "access-control-allow-headers": "*" };
    if (route.request().method() === "OPTIONS") return route.fulfill({ status: 204, headers: cors });
    if (!new URL(route.request().url()).pathname.endsWith("/responses")) {
      return route.fulfill({ headers: cors, json: { object: "list", data: [{ id: "gpt-4o", object: "model" }] } });
    }
    return route.fulfill({ headers: { ...cors, "content-type": "text/event-stream" }, body: responsesStream(model(JSON.parse(route.request().postData()))) });
  });
  const page = await context.newPage();
  const errors = []; page.on("pageerror", e => errors.push(e.message));
  const requests = [];
  context.on("request", request => { if (request.method() === "POST" && request.url().includes("/api/reservations")) requests.push(JSON.parse(request.postData())); });
  async function prepare(url) {
    await page.goto(url);
    await page.waitForFunction(() => window.__nsweb?.engine?.top?.network);
    await page.evaluate(() => { window.__nsweb.engine.onConsent = async () => "allow"; });
    await page.locator(".ns-input").fill("Plan my restaurant visit");
    await page.locator(".ns-send").click();
    await page.locator(".ns-w-form").waitFor();
    await page.locator('input[type="date"]').fill("2026-12-15");
    await page.locator('input[type="number"]').fill("3");
  }
  await prepare("http://127.0.0.1:8122/");
  await page.locator('.ns-w-form button[type="submit"]').click();
  await page.getByRole("button", { name: "Cancel", exact: true }).click();
  assert.equal(requests.length, 0, "cancellation must not submit");
  await page.locator('.ns-w-form button[type="submit"]').click();
  await page.getByRole("button", { name: "Confirm actions", exact: true }).click();
  await page.getByText(/#reserve_table: succeeded/).waitFor();
  assert.equal(requests.length, 1);

  await prepare("http://127.0.0.1:8121/");
  assert.equal(await page.locator(".ns-w-form").count(), 1, "one consolidated form");
  await page.locator(".ns-w-form select").selectOption("outside");
  await page.locator('.ns-w-form button[type="submit"]').click();
  await page.getByRole("button", { name: "Confirm actions", exact: true }).click();
  const popupPromise = context.waitForEvent("page");
  await page.getByRole("button", { name: "Open action site" }).click();
  const popup = await popupPromise;
  await popup.getByRole("button", { name: "Confirm actions", exact: true }).click();
  await page.getByText(/#reserve_table: succeeded/).waitFor();
  assert.equal(requests.length, 2);
  assert.deepEqual(requests[1], { date: "2026-12-15", partySize: 3 }, "local-only seat must not leak to remote action");
  assert.equal(await page.evaluate(() => localStorage.getItem("nsdeploy-demo-seat")), "outside");
  assert.equal(await page.locator('.ns-w-form button[type="submit"]').isDisabled(), true);
  const rejection = await page.evaluate(async () => {
    const { ActionBridgeClient } = await import("./runtime/action-transport.js");
    const client = new ActionBridgeClient("http://127.0.0.1:8122/action-bridge.html");
    try {
      await client.connect();
      const catalog = await client.request("catalog");
      if (catalog.length !== 1) throw new Error("Expected one exposed remote action");
      try { await client.request("execute", { name: "reserve_table", args: { date: "2026-12-15", partySize: 2 }, requestId: "forged-confirmation" }); }
      catch (error) { return error.message; }
    } finally { client.dispose(); }
  });
  assert.match(rejection, /confirmation window/);
  assert.equal(requests.length, 2, "a caller cannot bypass first-party confirmation");
  // A second combined submission exercises refusal at the owning origin after
  // the local operation has already completed.
  await prepare("http://127.0.0.1:8121/");
  await page.locator(".ns-w-form select").selectOption("inside");
  await page.locator('.ns-w-form button[type="submit"]').click();
  await page.getByRole("button", { name: "Confirm actions", exact: true }).click();
  const deniedPopupPromise = context.waitForEvent("page");
  await page.getByRole("button", { name: "Open action site" }).click();
  const deniedPopup = await deniedPopupPromise;
  await deniedPopup.getByRole("button", { name: "Cancel", exact: true }).click();
  await page.getByText(/User declined; action not started/).waitFor();
  assert.equal(requests.length, 2, "remote refusal must not send a POST");
  assert.equal(await page.evaluate(() => localStorage.getItem("nsdeploy-demo-seat")), "inside");
  assert.deepEqual(errors, []);
  console.log("PASS: same-site POST, cancellation, remote fetch-and-run, unified local/remote form, first-party confirmation, field isolation, receipt and disabled resubmission.");
} finally { await browser.close(); }

// A model call's reply, from a Responses API request: an agent with tools first calls
// the first one, the venue's front man proposes a reservation form for its own action,
// and the caller's front man adds its own seat field and action to the venue's form.
function model(body) {
  const text = content => typeof content === "string" ? content : (content || []).map(part => part.text || "").join("");
  const system = [body.instructions || "", ...(body.input || []).filter(item => item.role === "system" || item.role === "developer").map(item => text(item.content))].join("\n");
  const catalog = JSON.parse(system.split("CRUSE browser actions (proposals only; these are NOT tool calls):\n")[1].split("\n")[0]);
  const child = (body.input || []).filter(item => item.type === "function_call_output");
  if (body.tools?.length && !child.length) return { call: { name: body.tools[0].name, arguments: '{"inquiry":"Plan a restaurant visit"}' } };
  const components = [];
  if (catalog[0]?.name === "reserve_table") components.push({ id: "reservation", kind: "form", title: "Restaurant visit", schema: catalog[0].inputSchema, submit: { actions: [{ action: catalog[0].ref, inputs: { date: "date", partySize: "partySize" } }] } });
  else {
    const remote = JSON.parse(child[0].output).presentation.components[0];
    remote.schema.properties.seat = catalog[0].inputSchema.properties.seat;
    remote.schema.required.push("seat");
    remote.submit.actions.unshift({ action: catalog[0].ref, inputs: { seat: "seat" } });
    components.push(remote);
  }
  return { text: "Demonstration only. Review your request.\n```cruse-ui\n" + JSON.stringify({ version: 1, components }) + "\n```" };
}

// A reply as the Responses API streams it.
function responsesStream(reply) {
  const n = ++responses;
  const output = reply.call
    ? { type: "function_call", id: `fc_${n}`, call_id: `call_${n}`, status: "completed", ...reply.call }
    : { type: "message", id: `msg_${n}`, role: "assistant", status: "completed", content: [{ type: "output_text", text: reply.text, annotations: [] }] };
  const response = { id: `resp_${n}`, object: "response", created_at: 0, status: "completed", model: "gpt-4o", output: [output], usage: { input_tokens: 0, output_tokens: 0, total_tokens: 0 } };
  const events = [];
  const event = (type, fields) => events.push(`event: ${type}\ndata: ${JSON.stringify({ type, sequence_number: events.length, ...fields })}\n\n`);
  event("response.created", { response: { ...response, status: "in_progress", output: [] } });
  if (reply.call) {
    event("response.output_item.added", { output_index: 0, item: { ...output, status: "in_progress", arguments: "" } });
    event("response.function_call_arguments.delta", { item_id: output.id, output_index: 0, delta: output.arguments });
    event("response.function_call_arguments.done", { item_id: output.id, output_index: 0, arguments: output.arguments });
  } else {
    const part = { type: "output_text", text: "", annotations: [] };
    event("response.output_item.added", { output_index: 0, item: { ...output, status: "in_progress", content: [] } });
    event("response.content_part.added", { item_id: output.id, output_index: 0, content_index: 0, part });
    event("response.output_text.delta", { item_id: output.id, output_index: 0, content_index: 0, delta: reply.text });
    event("response.output_text.done", { item_id: output.id, output_index: 0, content_index: 0, text: reply.text });
    event("response.content_part.done", { item_id: output.id, output_index: 0, content_index: 0, part: { ...part, text: reply.text } });
  }
  event("response.output_item.done", { output_index: 0, item: output });
  event("response.completed", { response });
  return events.join("");
}
