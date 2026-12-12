const test = require("node:test");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const vm = require("node:vm");
const page = readFileSync(require.resolve("../ebsearch/web/index.html"), "utf8");
function section(start, end) {
  const i = page.indexOf(start);
  return page.slice(i, page.indexOf(end, i));
}
const helpers = section("  function esc(s)", "  // ===================== view navigation")
  + section("  function vurl(", "  // collapsible section builder");

test("evidence excerpts are plain text and links use the owner and time", () => {
  const ctx = {};
  vm.runInNewContext(helpers, ctx);
  const rep = { evidence_cards: [{ section: "consensus", index: 1, up_count: 1, support_count: 2,
    items: [{ role: "support", n: 2, bvid: "BV_SYNTH", start_sec: 73,
      excerpt: '<svg onload="bad">', url: "javascript:bad" }] }] };
  const html = ctx.evidenceCard(rep, "consensus", 1);
  assert.match(html, /2 个视频（1 位 UP 主）支持/);
  assert.match(html, /角色由模型判断/);
  assert.match(html, /BV_SYNTH\?t=73/);
  assert.match(html, /&lt;svg/);
  assert.doesNotMatch(html, /onload="bad"|javascript:bad/);
  assert.equal(ctx.evidenceCard(rep, "disagreements", 1), "");
  assert.equal(ctx.evidenceCard({}, "consensus", 1), "");
});

test("history comparison keeps both numbering schemes and escapes all stored text", () => {
  const ctx = {};
  vm.runInNewContext(helpers + section("  function comparisonHTML(", "  var historyRecords"), ctx);
  const source = { bvid: "BV_SYNTH", title: '"><img onerror="bad">', n: 1 };
  const html = ctx.comparisonHTML({ added: [source], no_longer_cited: [], changes: [{
    section: "consensus", before: { text: "<svg> [1]", references: [source] },
    after: { text: "<script> [3]", references: [{ ...source, n: 3 }] }
  }] });
  assert.match(html, /本次新增引用/);
  assert.match(html, /本次未再引用/);
  assert.match(html, /&lt;svg&gt;/);
  assert.doesNotMatch(html, /<svg|<script|<img|onerror="bad"/);
  assert.match(html, />\[1\]<\/a>/);
  assert.match(html, />\[3\]<\/a>/);
  assert.equal(html.match(/bilibili.com\/video\/BV_SYNTH/g).length, 3);
});

test("selecting two stored reports only issues a comparison on explicit click", async () => {
  const nodes = {}, requests = [];
  function $(id) {
    return nodes[id] ||= {
      addEventListener(name, fn) { this[name] = fn; },
      replaceChildren(first) { this.options = [first]; this.value = ""; },
      add(option) { this.options.push(option); },
      showModal() { this.open = true; }
    };
  }
  const ctx = { $, authToken: "test", headers: () => ({}),
    Option: class { constructor(text, value) { Object.assign(this, { text, value }); } },
    async fetch(url) {
      requests.push(url);
      return { ok: true, json: () => ({ added: [], no_longer_cited: [], changes: [] }) };
    }
  };
  vm.runInNewContext(helpers + section("  function comparisonHTML(", "  var activeHistId"), ctx);
  ctx.historyRecords = [{ id: "old", topic: "Straße 灯箱" }, { id: "new", topic: " STRAẞE\u0085灯箱 " },
    { id: "other", topic: "STRASSE 灯箱" }];
  $("histCompare").click();
  $("compareBefore").value = "old";
  $("compareBefore").change();
  assert.deepEqual($("compareAfter").options.map(o => o.value), ["", "new"]);
  $("compareAfter").value = "new";
  $("compareAfter").change();
  assert.equal($("compareRun").disabled, false);
  assert.deepEqual(requests, []);
  await $("compareRun").click();
  assert.deepEqual(requests, ["/api/history/old/compare/new"]);
  assert.match($("compareResult").innerHTML, /无可明确匹配的变化/);
});

test("two retrieved passages keep their own links, source labels and escaped text", () => {
  const ctx = {};
  vm.runInNewContext(helpers, ctx);
  const rep = { evidence_cards: [{ section: "consensus", index: 1, up_count: 1, support_count: 1,
    items: [{ role: "support", n: 1, bvid: "BV_SYNTH", hits: [
      { start: 9.75, text: "<img>", source: "subtitle" },
      { start: 23, text: "<script>", source: "vision" }
    ] }] }] };
  const html = ctx.evidenceCard(rep, "consensus", 1);
  assert.match(html, /角色由模型判断/);
  assert.match(html, /BV_SYNTH\?t=9"/);
  assert.match(html, /BV_SYNTH\?t=23"/);
  assert.match(html, /字幕 &lt;img&gt;/);
  assert.match(html, /画面记录（可能由模型生成） &lt;script&gt;/);
});

test("synthetic submissions respect each checkbox even when the server default is true", () => {
  const fields = { preferRecent: "prefer_recent", evidenceCards: "evidence_cards",
    allowAsr: "allow_asr", queryExpand: "query_expand", querySuggest: "query_suggest",
    rerank: "allow_llm_rerank" };
  for (const selected of [null, ...Object.keys(fields)]) {
    let sent;
    const ctx = {
      authToken: "synthetic", headers: () => ({}), clearActiveHist() {}, resetProgress() {}, show() {},
      $: id => ({ value: id === "topic" ? "虚构纸桥" : "", checked: selected === id }),
      fetch(url, options) {
        assert.equal(url, "/api/research");
        assert.equal(options.method, "POST");
        sent = JSON.parse(options.body);
        return new Promise(() => {});
      }
    };
    vm.runInNewContext(section("  function start()", "  function poll(run)"), ctx);
    ctx.start();
    const expected = { topic: "虚构纸桥" };
    for (const [id, field] of Object.entries(fields)) expected[field] = selected === id;
    assert.deepEqual(sent, expected);
  }
});

test("synthetic retrieved and summary excerpts replace bidi, C0, DEL and C1 controls", () => {
  const ctx = {};
  vm.runInNewContext(helpers, ctx);
  const controls = "\x00\t\n\r\x1f\x7f\x80\x85\x9f\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069";
  const item = { role: "support", n: 1, bvid: "BV_SYNTH", start_sec: 4 };
  const items = [{ ...item, excerpt: "摘要甲" + controls + "<乙>" },
    { ...item, hits: [{ start: 1, source: "subtitle", text: "字幕甲" + controls + "<乙>" }] }];
  const html = ctx.evidenceCard({ evidence_cards: [{ section: "consensus", index: 1, items }] }, "consensus", 1);
  for (const label of ["字幕甲", "摘要甲"]) assert.ok(html.includes(label + " ".repeat(controls.length) + "&lt;乙&gt;"));
});
