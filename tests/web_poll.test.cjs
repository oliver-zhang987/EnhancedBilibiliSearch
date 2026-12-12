// Exercise the standalone page's poll loop with no browser or network.
const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const vm = require("node:vm");

const page = readFileSync(require.resolve("../ebsearch/web/index.html"), "utf8");
const source = page.slice(page.indexOf("  function poll(run)"), page.indexOf("  // ===================== progress:"));

function harness() {
  const run = { id: "job", headers: {}, failures: 0 };
  const requests = [], notices = [];
  let next = () => ctx.poll(run), response;
  const ctx = {
    activeRun: run, polling: null, POLL_MS: 3000,
    window: { addEventListener() {} }, $: () => ({}),
    setTimeout(fn) { assert.equal(next, null); next = fn; return fn; },
    clearTimeout(fn) { if (next === fn) next = null; },
    setAuth() {}, show() {}, openAuth() {}, setStepperError() {},
    renderLog() {}, renderFeed() {}, updateStepper() {},
    toast(text) { notices.push(text); },
    async fetch(url, options) {
      requests.push(options.method || "GET");
      if (options.method === "DELETE") return { ok: true };
      if (!response) throw new Error("offline");
      return { status: response, ok: response === 200, json: () => ({ status: "running" }) };
    },
  };
  vm.runInNewContext(source, ctx);
  async function tick(status) {
    response = status;
    assert.ok(next, "expected another poll");
    const fire = next;
    next = null;
    fire();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(Boolean(next), Boolean(ctx.activeRun));
  }
  return { ctx, tick, requests, notices };
}

test("expired auth stops polling without DELETE", async () => {
  const { ctx, tick, requests, notices } = harness();
  await tick(401);
  assert.equal(ctx.activeRun, null);
  assert.deepEqual(requests, ["GET"]);
  assert.equal(notices.length, 1);
  assert.match(notices[0], /登录/);
});

test("a successful poll resets the retry budget before eventual abandonment", async () => {
  const { ctx, tick, requests } = harness();
  for (const status of [0, 503, 200, 502, 0]) {
    await tick(status);
    assert.ok(ctx.activeRun);
    assert.ok(!requests.includes("DELETE"));
  }
  await tick(503);
  assert.equal(ctx.activeRun, null);
  assert.deepEqual(requests, [...Array(6).fill("GET"), "DELETE"]);
});
