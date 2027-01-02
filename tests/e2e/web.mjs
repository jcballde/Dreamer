// 瀏覽器版端對端測試：兩台裝置共用一個模擬雲端。
// 用法：先執行 tools/build_web.py，再 node tests/e2e/web.mjs [截圖資料夾]
import { createRequire } from "node:module";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import assert from "node:assert";
const { chromium } = createRequire(import.meta.url)("playwright");
const [shots] = process.argv.slice(2);
const pyodide = new URL("../../dist/pyodide", import.meta.url).pathname;
const html = readFileSync(new URL("../../dist/index.html", import.meta.url), "utf8");
const store = new Map(), leases = new Map(), pages = [], errors = [], prompts = [];
let drafts = 0;
const DRAFT = { chapter: { title: "故人來訪", intro: "茶棚外停了一匹瘦馬。" }, locations: { c2_dock: "舊碼頭" },
  actions: [{ id: "c2_row", name: "到舊碼頭會故人", kind: "quest", at: "c2_dock", stat: "wit", difficulty: "易", weight: 5, once: true,
    success: { text: "你們對坐無言。", stat: { fame: 1 } }, fail: { text: "他沒有來。", stat: { qi: -1 } } }] };
const gm = []; // 主持人依序給的回覆
let failWrites = false, askMode = "ok";

const mock = () => {
  const subs = [], body = v => ({ exists: v !== undefined && v !== null, data: () => v ?? undefined, metadata: { fromCache: false } });
  const list = async path => { const rows = await window.__db("list", path); return { docs: rows.map(([id, v]) => ({ id, ...body(v) })), metadata: { fromCache: false } }; };
  const doc = path => ({
    get: async () => body(await window.__db("get", path)),
    set: async v => { if (await window.__db("set", path, v) === "fail") throw { code: "unavailable" }; },
    delete: () => window.__db("delete", path),
    acquire: async o => ({ acquired: await window.__db("acquire", path, o) }),
    collection: p => collection(path + "/" + p) });
  const collection = path => ({ get: () => list(path), doc: id => doc(path + "/" + id),
    onSnapshot(next) { const go = async () => next(await list(path)); subs.push(go); go(); } });
  window.__changed = () => subs.forEach(f => f());
  const ask = async (prompt, o) => { const t = await window.__ask(prompt); if (t.code) throw t; o?.onText?.({ text: t.text, delta: t.text }); return { text: t.text }; };
  ask.json = async prompt => { const t = await window.__ask(prompt, true); if (t.code) throw t; return t; };
  window.claude = { use: async n => ({ db: { collection }, user: { id: async () => "u1" }, sample: window.__noAsk ? null : ask })[n] ?? null };
};
const browser = await chromium.launch();
async function device(options, init) {
  const context = await browser.newContext(options);
  await context.exposeFunction("__db", async (op, path, v) => {
    if (op === "get") return store.get(path);
    if (op === "list") return [...store].filter(([k]) => k.startsWith(path + "/") && !k.slice(path.length + 1).includes("/")).map(([k, x]) => [k.slice(path.length + 1), x]);
    if (op === "acquire") { const l = leases.get(path); if (l && l.holder !== v.holder && l.until > Date.now()) return false; leases.set(path, { holder: v.holder, until: Date.now() + v.ttlMs }); return true; }
    if (failWrites) return "fail";
    op === "set" ? store.set(path, v) : store.delete(path);
    setTimeout(() => pages.forEach(p => p.evaluate(() => window.__changed?.()).catch(() => {})), 20);
  });
  await context.exposeFunction("__ask", async (prompt, json) => {
    prompts.push(prompt);
    if (askMode !== "ok") return { code: askMode };
    if (prompt.includes("主持人（GM）")) return { text: gm.shift() };
    if (json && prompt.includes("編劇")) return ++drafts === 1 ? { chapter: { title: "壞草稿", intro: "x" }, actions: [{ id: "c2_x" }] } : DRAFT;
    return json ? { action: "improv_talk" } : { text: `【Claude 敘事 ${prompts.length}】風雪拍打著窗櫺。` };
  });
  await context.route("https://game.test/", r => r.fulfill({ contentType: "text/html", body: html }));
  await context.route("https://game.test/pyodide/**", r => r.fulfill({
    path: join(pyodide, new URL(r.request().url()).pathname.split("/").pop()), headers: { "access-control-allow-origin": "*" } }));
  await context.addInitScript(mock);
  if (init) await context.addInitScript(init);
  const page = await context.newPage();
  page.on("pageerror", e => errors.push(e.message));
  pages.push(page);
  await page.goto("https://game.test/");
  await page.waitForSelector("#start:not([disabled])", { timeout: 60000 });
  return page;
}
const progress = p => p.textContent("#progress");
const moved = (p, old) => p.waitForFunction(t => document.getElementById("progress").textContent !== t, old);
const idle = p => p.waitForFunction(() => document.getElementById("ai").textContent === "" && !document.querySelector("#options button:disabled"));
const pick = async (p, n) => { const t = await progress(p); await p.click(`#options button >> nth=${n}`); await moved(p, t); };

const pc = await device({ viewport: { width: 1200, height: 800 }, deviceScaleFactor: 2 });
const phone = await device({ viewport: { width: 390, height: 800 }, deviceScaleFactor: 2, colorScheme: "dark", isMobile: true, hasTouch: true });
if (shots) await pc.screenshot({ path: join(shots, "web-home.png") });
await pc.selectOption("#genre", "wuxia"); assert.equal(await pc.textContent("#hero"), ""); await pc.fill("#name", "阿寒"); await pc.click("#start");
await pc.waitForSelector("#options button");
await pick(pc, 0); await idle(pc);
assert.match(await pc.textContent("#story"), /Claude 敘事/);

// 手機接續同一份進度，敘事也同步
await phone.click("#saves button"); await phone.waitForSelector("#options button");
assert.equal(await progress(phone), await progress(pc));
assert.match(await phone.textContent("#story"), /Claude 敘事/);

// 電腦剛行動過，仍佔用中：手機會被擋下且回合不變
const before = await progress(phone);
await phone.click("#options button >> nth=0");
await phone.waitForFunction(() => document.getElementById("error").textContent.includes("另一台裝置"));
assert.equal(await progress(phone), before);
leases.clear();
// 自由輸入經 Claude 對應；電腦畫面自動跟上
await phone.fill("#text", "大聲唱歌安撫大家"); await phone.click("#free button"); await moved(phone, before); await idle(phone);
assert.match(await phone.textContent("#story"), /即興：言語周旋/);
await moved(pc, before); assert.equal(await progress(pc), await progress(phone));
if (shots) { await pc.waitForTimeout(400); await pc.screenshot({ path: join(shots, "web-pc.png") }); await phone.screenshot({ path: join(shots, "web-phone.png") }); }
leases.clear();

// 寫入失敗：畫面與進度都停在原處
failWrites = true; const t3 = await progress(pc);
await pc.click("#options button >> nth=0");
await pc.waitForFunction(() => document.getElementById("error").textContent.includes("沒有存進去"));
assert.equal(await progress(pc), t3); failWrites = false;
// 用量用完：遊戲照常，只顯示簡短版
askMode = "rate_limited"; await pick(pc, 1);
await pc.waitForFunction(() => document.getElementById("ai").textContent.includes("用量"));
askMode = "not_granted"; await pick(pc, 1);
await pc.waitForFunction(() => document.getElementById("ai").textContent.includes("不能使用"));
askMode = "ok";
// 玩到結局
while (!(await progress(pc)).includes("最後決定")) await pick(pc, 0);
await pc.click("#accuse button >> nth=0"); await pc.click("#ask-no"); assert.match(await progress(pc), /最後決定/);
await pc.click("#accuse button >> nth=0"); await pc.click("#ask-yes");
await pc.waitForFunction(() => document.getElementById("progress").textContent === "已結束");
assert.match(await pc.textContent("#story"), /真相/);
// 刪除會同步
await pc.click("#back"); await pc.click("#saves button >> text=刪除"); await pc.click("#ask-yes");
await pc.waitForFunction(() => document.getElementById("saves-box").hidden);
assert.deepEqual([...store.keys()], ["data/users/u1/settings"]);
// 開放世界：沒有指認；章末請 Claude 續寫，第一份不合格會自動修正一次；可隨時收山
const budget = () => store.get("data/users/u1/settings").used;
const at = await phone.evaluate(() => (location.hash = "", document.getElementById("genre").options[0].value));
assert.equal(at, "qingxi");
await phone.waitForSelector("#start:visible"); await phone.selectOption("#genre", "jianghu");
await phone.selectOption('#hero [data-step="origin"]', "performer"); await phone.selectOption('#hero [data-step="art"]', "qing"); await phone.fill("#hero .about", "怕水");
assert.match(await phone.textContent("#hero"), /夜行送信/);
if (shots) await phone.screenshot({ path: join(shots, "web-hero.png"), fullPage: true });
await phone.click("#start");
await phone.waitForSelector("#options button");
assert.doesNotMatch(await phone.textContent("#side"), /線索/); assert.match(await phone.textContent("#side"), /跑江湖賣藝的.*怕水.*輕功.*重要道具舊劍/); assert.match(await phone.textContent("#story"), /戲班/); assert.match(await phone.textContent("#side"), /臨江城/); assert.match(await phone.textContent("#goal"), /主線：/); if (shots) { await phone.click("#toggle"); await phone.screenshot({ path: join(shots, "web-side.png") }); await phone.click("#toggle"); }
for (let i = 0; i < 5; i++) { await pick(phone, 0); await idle(phone); }
if (shots) await phone.screenshot({ path: join(shots, "web-grow.png") });
const spent = budget();
await phone.click("#grow button");
await phone.waitForFunction(() => document.getElementById("story").textContent.includes("故人來訪"));
assert.equal(budget(), spent + 3); assert.equal(drafts, 2); assert.equal(await phone.textContent("#grow"), ""); assert.match(await phone.textContent("#story"), /Claude 敘事/);
await idle(phone);
for (let i = 0; i < 5; i++) { await pick(phone, 0); await idle(phone); }
// 遊玩中關掉敘事：不再自動呼叫，但可單獨請 Claude 描寫這一回合；再打開就恢復
{
  const n = prompts.length, act = async () => { const t = await progress(phone); await phone.click("#options button >> nth=0"); await moved(phone, t); };
  await phone.click("#toggle"); await phone.click("#ai-now");
  if (shots) await phone.screenshot({ path: join(shots, "web-switch.png") });
  await phone.click("#toggle"); await act();
  await phone.waitForSelector("#ai button"); assert.equal(prompts.length, n);
  await phone.click("#ai button"); await idle(phone); assert.equal(prompts.length, n + 1);
  await phone.click("#toggle"); await phone.click("#ai-now"); await phone.click("#toggle");
  await act(); await idle(phone); assert.equal(prompts.length, n + 2);
}
// 每日次數用完：照常能玩、不再呼叫 Claude；另一台裝置看到同一份次數；隔天補滿
await phone.click("#back"); await phone.selectOption("#limit", "10");
await phone.waitForFunction(() => document.getElementById("limit-note").textContent.includes("今天已用"));
store.get("data/users/u1/settings").used = 10;
await pc.evaluate(() => window.__changed()); await phone.evaluate(() => window.__changed());
await phone.click("#saves button"); await phone.waitForSelector("#options button");
assert.match(await phone.textContent("#quota"), /用完/);
// 關掉限制就不再計較次數，再打開會恢復原本的數字
await phone.click("#back"); await phone.click("#limit-on"); await phone.waitForSelector("#limit-row", { state: "hidden" });
assert.equal(store.get("data/users/u1/settings").limit, 0);
if (shots) await phone.screenshot({ path: join(shots, "web-nolimit.png"), fullPage: true });
await phone.click("#saves button"); await phone.waitForSelector("#options button"); assert.equal(await phone.textContent("#quota"), "");
await phone.click("#back"); await phone.click("#limit-on"); await phone.waitForSelector("#limit-row");
assert.equal(store.get("data/users/u1/settings").limit, 10);
if (shots) await phone.screenshot({ path: join(shots, "web-limit.png"), fullPage: true });
await phone.click("#saves button"); await phone.waitForSelector("#options button");
const asked = prompts.length; await phone.fill("#text", "唱歌"); { const t = await progress(phone); await phone.click("#free button"); await moved(phone, t); }
assert.equal(prompts.length, asked);
if (shots) await phone.screenshot({ path: join(shots, "web-quota.png") });
store.get("data/users/u1/settings").day = "2000-01-01"; await phone.evaluate(() => window.__changed());
await pick(phone, 0); await idle(phone); assert.equal(prompts.length, asked + 1); assert.equal(budget(), 1);
await phone.click("#accuse button"); await phone.click("#ask-yes");
await phone.waitForFunction(() => document.getElementById("progress").textContent === "已結束");
assert.doesNotMatch(await phone.textContent("#story"), /真相/);
assert(!prompts.some(p => p.includes("下手的是")), "提示詞洩漏真相");
// 主持人模式：自己寫身世、開場、自由行動先擲骰、退回修正一次、場外、換章提升能力、斷線續接、收尾
{
  const told = (story, data = {}) => `${story}\n===\n${JSON.stringify(data)}`;
  const scene = { place: "茶棚", time: "第一天傍晚", situation: "老莫在收攤" };
  const ready = () => phone.waitForFunction(() => !document.getElementById("live") && document.getElementById("ai").textContent === "" && !document.getElementById("free").hidden);
  const has = t => phone.waitForFunction(x => document.getElementById("story").textContent.includes(x), t);
  await phone.click("#accuse button >> text=回到首頁"); await phone.selectOption("#genre", "qingxi");
  await phone.selectOption('#hero [data-step="origin"]', "="); await phone.fill("#hero .own:visible", "被逐出師門的廚師");
  if (shots) await phone.screenshot({ path: join(shots, "gm-hero.png"), fullPage: true });
  gm.push(told("傍晚，你走進清溪鎮。老莫抬眼看你：「外地人？」", { scene, people: [{ name: "老莫", trust: 2 }], threads: [{ name: "黑風寨討糧", note: "三天後來收", done: false }],
    options: [{ text: "坐下來，問他鎮上出了什麼事" }, { text: "假裝是來收帳的，嚇他一嚇", stat: "speech", difficulty: "中" }, { text: "幫他把攤子收好" }] }));
  await phone.click("#start"); await has("外地人"); await ready();
  assert.match(await progress(phone), /茶棚/); assert.match(await phone.textContent("#options"), /口才 3；中/);
  if (shots) await phone.screenshot({ path: join(shots, "gm-open.png") });
  const count = prompts.length;
  gm.push('{"check": {"stat": "wit", "difficulty": "易", "help": "被逐出師門的廚師", "hinder": null}}', told("你聞出茶裡多了一味藥。", { stats: { silver: -99 } }), told("你聞出茶裡多了一味藥，老莫的手停了一下。", { scene, memory: ["茶裡有藥"] }));
  await phone.fill("#text", "我端起茶先聞一聞，看是不是動過手腳"); await phone.click("#free button"); await has("手停了一下"); await ready();
  assert.equal(prompts.length, count + 3); assert.match(prompts.at(-1), /付不出/); assert.match(await phone.textContent("#story"), /被逐出師門的廚師 \+2/);
  if (shots) await phone.screenshot({ path: join(shots, "gm-turn.png") });
  const turn = await progress(phone);
  gm.push(told("是我疏忽，茶棚裡沒有後門。", { scene })); await phone.fill("#text", "剛剛不是說沒有後門嗎"); await phone.click("#accuse button >> text=場外"); await has("是我疏忽"); await ready();
  assert.equal(await progress(phone), turn);
  // 呼叫失敗：話不會不見，可改口或請他繼續；換一台裝置也能接
  askMode = "rate_limited"; await phone.fill("#text", "我跟他談條件"); await phone.click("#free button");
  await phone.waitForFunction(() => document.getElementById("error").textContent.includes("用量"));
  assert.equal(await phone.inputValue("#text"), "我跟他談條件"); askMode = "ok"; leases.clear();
  const other = await device({ viewport: { width: 1200, height: 800 }, deviceScaleFactor: 2 }); await other.waitForSelector("#saves button"); await other.click("#saves button >> text=清溪鎮");
  gm.push(told("老莫點了頭。事情就這麼定了。", { scene, threads: [{ name: "黑風寨討糧", note: "談成", done: true }], chapter_end: { summary: "談成了。", next_title: "過河" } }));
  await other.click("#ai button >> text=請主持人繼續"); await other.waitForFunction(() => document.getElementById("story").textContent.includes("過河"));
  await other.waitForSelector("#side .grow:not([disabled])"); assert.equal(await other.inputValue("#text"), "");
  if (shots) await other.screenshot({ path: join(shots, "gm-pc.png") });
  leases.clear(); await other.click("#side .grow >> nth=0"); await other.click("#ask-yes"); await other.waitForFunction(() => !document.querySelector("#side .grow"));
  leases.clear(); gm.push(told("你渡河而去。")); await other.click("#accuse button >> text=收尾"); await other.click("#ask-yes");
  await other.waitForFunction(() => document.getElementById("progress").textContent === "已結束"); assert.equal(gm.length, 0);
}
// 沒有 Claude 敘事的環境（手機 App）仍可玩
const app = await device({ viewport: { width: 390, height: 800 } }, () => { window.__noAsk = true; });
assert.match(await app.textContent("#home-ai"), /手機瀏覽器/);
await app.click("#start"); await app.waitForFunction(() => document.getElementById("ai").textContent.includes("手機瀏覽器")); await app.click("#back");
await app.selectOption("#genre", "jianghu"); await app.click("#start"); await app.waitForSelector("#options button"); await pick(app, 0);
assert.equal(await app.evaluate(() => document.documentElement.scrollWidth), 390);
assert.deepEqual(errors, []);
console.log("端對端測試通過");
await browser.close();
