// Offline synthetic demo. Run from the repository root with Node, Playwright,
// Chromium, Python 3.9+ and FFmpeg. DEMO_CHROMIUM can select a local executable.
const assert = require("node:assert/strict");
const { execFileSync } = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { chromium } = require("playwright");

// Resolve citations and evidence through the same offline replay as the tests.
const report = JSON.parse(execFileSync("python3", ["-c", `
import json
from pathlib import Path
from ebsearch.citation_eval import fixture_summaries
from ebsearch.config import Config
from ebsearch.synthesize.report import synthesize

data = json.loads(Path("tests/fixtures/cards_research.json").read_text())
assert data["synthetic"]
answer = data["synthesis"]
answer["overview"] = "夜间读图时，渐暗能减轻刺眼感[1][2]。需要校色时，建议关闭渐暗[3]。"
answer["consensus"] = ["暗室里可以降低亮度[1][2]。"]
answer["evidence_cards"].append(dict(section="consensus", index=1, support=["V1C1P1", "V2C1P1"]))
report = synthesize(data["topic"], fixture_summaries(data), Config(evidence_cards=True),
                    llm_call=lambda *_: json.dumps(answer))
report.generated_at = "2025-01-01 12:00"
print(json.dumps(report.to_dict()))
`]));
const ids = report.sources.map(s => s.bvid);
assert.equal(ids.length, 4);
assert(ids.every(id => id.startsWith("BV_SYNTH_")));

async function record(browser, dir) {
  const page = await browser.newPage({ offline: true, serviceWorkers: "block",
    viewport: { width: 1160, height: 730 }, locale: "zh-CN", colorScheme: "light",
    timezoneId: "UTC", reducedMotion: "reduce" });
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  const origin = "https://demo.invalid/";
  await page.route("**/*", route => route.request().url() === origin
    ? route.fulfill({ path: "ebsearch/web/index.html", contentType: "text/html" })
    : route.abort());
  await page.clock.install({ time: new Date("2025-01-01T11:59:50Z") });
  await page.clock.pauseAt(new Date("2025-01-01T12:00:00Z"));
  await page.addInitScript(({ report, ids }) => {
    localStorage.setItem("ebs_token", "synthetic");
    const progress = ["任务已启动…", "search: 24 candidates", "select: 4 chosen",
      ...ids.map(id => "summarized " + id + " (subtitle)"), "summarize: 4/4 ok"];
    let submitted = false, poll = 0;
    window.fetch = async (url, options) => {
      if (url === "/api/auth/me") return Response.json({ user: { id: 42 } });
      if (url === "/api/history") return Response.json(poll > progress.length
        ? [{ id: "synthetic", topic: report.topic, created_at: report.generated_at, n_summarized: 4 }] : []);
      if (url === "/api/research" && !submitted && options.method === "POST") {
        const body = JSON.parse(options.body);
        if (body.topic === report.topic && body.evidence_cards === true) {
          submitted = true;
          return Response.json({ job_id: "synthetic" }, { status: 202 });
        }
      }
      if (url === "/api/research/synthetic" && submitted) {
        if (++poll <= progress.length) return Response.json({ status: "running", progress: progress.slice(0, poll) });
        return Response.json({ status: "done", progress, report, n_candidates: 24, n_selected: 4, n_summarized: 4 });
      }
      throw new Error("Unexpected demo request");
    };
  }, { report, ids });
  await page.goto(origin);
  await page.addStyleTag({ content: `
    *, *::before, *::after { animation: none !important; transition: none !important; caret-color: transparent; }
    #acctPanel::before { content: "离线演示  ·  SYNTHETIC"; display: block; padding: 10px;
      font-size: 12px; font-weight: 600; letter-spacing: 1px; color: var(--pink-d); }
  ` });
  let n = 0;
  async function frame(ticks) {
    const image = await page.screenshot();
    for (let i = 0; i < ticks; i++) fs.writeFileSync(path.join(dir, n++ + ".png"), image);
  }
  await frame(6);
  for (let i = 1; i <= report.topic.length; i++) {
    await page.fill("#topic", report.topic.slice(0, i));
    await frame(1);
  }
  await page.click(".options summary");
  await page.click(".chip:has(#evidenceCards)");
  await page.hover("#go");
  await frame(10);
  await page.click("#go");
  await page.mouse.move(0, 0);
  await page.waitForSelector(".step.active[data-step=search]");
  await frame(5);
  for (let i = 0; i < 8; i++) {
    await page.clock.fastForward(3000);
    await frame(i === 6 ? 8 : 5);
  }
  await page.clock.fastForward(800);
  await page.waitForSelector(".evidence-card", { timeout: 3000 });
  await frame(14);
  await page.clock.fastForward(3500);
  const offset = await page.locator("#sec-consensus").evaluate(el => el.offsetTop - 24);
  for (let i = 1; i <= 6; i++) {
    await page.evaluate(y => window.scrollTo(0, y), Math.round(offset * i / 6));
    await frame(i === 6 ? 30 : 1);
  }
  assert.deepEqual(errors, []);
}

async function main() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "ebsearch-demo-"));
  try {
    const browser = await chromium.launch({ executablePath: process.env.DEMO_CHROMIUM,
      args: ["--disable-background-networking", "--host-resolver-rules=MAP * ~NOTFOUND"] });
    try { await record(browser, dir); } finally { await browser.close(); }
    const gif = path.join(dir, "demo.gif");
    execFileSync("ffmpeg", ["-v", "error", "-framerate", "10", "-i", path.join(dir, "%d.png"),
      "-filter_complex", "split[a][b];[a]palettegen[p];[b][p]paletteuse=dither=none",
      "-loop", "0", gif]);
    assert(fs.statSync(gif).size < 3000000);
    fs.copyFileSync(gif, "docs/demo.gif");
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
