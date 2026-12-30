const bridge = window.AstrBotPluginView || window.AstrBotPluginPage;
const $ = id => document.getElementById(id);
const courseNames = { Easy: "简单", Normal: "普通", Hard: "困难", Oni: "鬼", Edit: "里" };
let mode = "cloud", selected = null, page = 1, queryNo = 0;
let running = false, job = "", videoUrl = "", previewBytes = 0, ready = false;
const uploads = new WeakMap();
const palettes = {
  "1P": ["#68bfc0", "#f94728", "#f9f0e1"],
  "2P": ["#f94728", "#68bfc0", "#f9f0e1"],
  "花火": ["#4847a7", "#ff7587", "#ffdfa9"],
  "青竹": ["#237a69", "#ffad66", "#e4f3cf"]
};
const colors = ["drum", "face", "rim"];
const initialLook = {name: "", title: "TaikoLab", parts: {}, colors: palettes["1P"]};
const parts = new Map(), filters = new Map();
let lookReady = false, lookBusy = false, edited = false;

function notice(msg = "") {
  $("notice").hidden = !msg;
  $("notice").textContent = msg;
  if (msg) $("notice").scrollIntoView({ block: "nearest" });
}
function error(e) { notice(e?.message || String(e)); }
function theme(ctx) {
  document.documentElement.dataset.theme = ctx?.isDark || ctx?.theme === "dark" || ctx?.theme?.dark ? "dark" : "light";
}
function updateControls() {
  const local = mode === "import";
  $("catalog").hidden = local;
  $("local").hidden = !local;
  $("cloud").setAttribute("aria-pressed", String(!local));
  $("import").setAttribute("aria-pressed", String(local));
  const file = $("tja").files[0];
  $("tag").textContent = local ? "本地谱面" : selected?.code === "示例" ? "内置练习" :
    selected ? (selected.code.startsWith("F") ? "自制" : "官方") + "  /  " + selected.code : "等待选曲";
  $("title").textContent = local ? file?.name || "请选择 TJA 或 ZIP" : selected?.title || "从曲库选一首歌";
  $("play").disabled = !ready || running || lookBusy || !(local ? file : selected);
  $("controls").disabled = running;
  $("running").hidden = !running;
  $("demo").disabled = running;
  $("clear").hidden = !$("audio").files.length;
  $("sound").textContent = $("audio").files.length ? "本次配乐使用 " + $("audio").files[0].name :
    local ? "未提供配乐时，视频中仅保留鼓声。" : "自动匹配本地配乐，未匹配时仅保留鼓声。";
  for (const el of $("songs").children) el.setAttribute("aria-pressed", String(el.dataset.code === selected?.code));
}
function choose(song, target = "cloud") {
  if (mode !== target || selected?.code !== song?.code) $("credit").value = "";
  mode = target;
  selected = song;
  const choices = song?.courses;
  $("course").replaceChildren(new Option("自动", "auto"));
  for (const [value, name] of Object.entries(courseNames)) {
    if (!choices || value in choices) $("course").add(new Option(name + (choices ? "  ★" + choices[value] : ""), value));
  }
  $("side").value = $("route").value = "auto";
  notice();
  updateControls();
}
async function search(p) {
  const seq = ++queryNo;
  $("total").textContent = "正在读取曲库…";
  $("back").disabled = $("next").disabled = true;
  $("page").textContent = "";
  $("songs").replaceChildren();
  try {
    const info = await bridge.apiGet("search", { q: $("query").value.trim(), source: $("source").value, page: p });
    if (seq !== queryNo) return;
    page = info.page;
    $("total").textContent = (info.stale ? "缓存 · " : "") + (info.total ? "共 " + info.total + " 首" : "没有匹配的曲目");
    for (const s of info.songs) {
      const row = document.createElement("button");
      row.className = "song";
      row.dataset.code = s.code;
      row.title = [s.title, s.subtitle].filter(Boolean).join(" · ");
      const code = document.createElement("b"), title = document.createElement("span"), detail = document.createElement("small");
      code.textContent = s.code;
      title.textContent = s.title;
      const c = s.courses;
      const main = ["Oni", "Edit", "Hard", "Normal", "Easy"].find(k => k in c);
      detail.textContent = courseNames[main] + " ★" + c[main] + (main === "Oni" && "Edit" in c ? "  里 ★" + c.Edit : "");
      row.append(code, title, detail);
      row.onclick = () => { if (!running) choose(s); };
      $("songs").append(row);
    }
    const pages = Math.max(1, Math.ceil(info.total / 8));
    $("back").disabled = page <= 1;
    $("next").disabled = page >= pages;
    $("page").textContent = page + " / " + pages;
    updateControls();
  } catch (e) {
    if (seq === queryNo) $("total").textContent = e?.message || "曲库暂不可用，可导入 TJA。";
  }
}
function resetPreview() {
  if (videoUrl) URL.revokeObjectURL(videoUrl);
  videoUrl = "";
  $("video").pause();
  $("video").removeAttribute("src");
  $("video").hidden = true;
  $("preview").disabled = false;
  $("preview").textContent = "播放视频";
}
async function upload(file) {
  const saved = uploads.get(file);
  if (saved && saved.expires > Date.now()) return saved.token;
  const response = await bridge.upload("upload", file);
  uploads.set(file, { token: response.token, expires: Date.now() + 25*60000 });
  return response.token;
}
async function run(e) {
  e.preventDefault();
  if (running || !ready || lookBusy || (mode === "cloud" && !selected)) return;
  notice();
  const payload = { song: mode === "cloud" ? selected.code : "", files: [], credit: $("credit").value.trim() };
  if (lookReady) payload.appearance = readLook();
  for (const k of ["level","roll","balloon","seed","side","route","course"]) payload[k] = $(k).value;
  const files = [mode === "import" && $("tja").files[0], $("audio").files[0]].filter(Boolean);
  running = true;
  job = "";
  resetPreview();
  $("output").hidden = true;
  $("progress").value = 0;
  $("phase").textContent = files.length ? "正在上传文件…" : "正在准备演奏…";
  $("cancel").disabled = true;
  updateControls();
  try {
    for (const file of files) payload.files.push(await upload(file));
    job = (await bridge.apiPost("play", payload)).id;
    $("cancel").disabled = false;
    for (;;) {
      const info = await bridge.apiGet("status", { id: job });
      if (info.error) throw new Error(info.error);
      $("phase").textContent = info.phase + (info.progress ? "  " + info.progress + "%" : "");
      $("progress").value = info.progress;
      if (info.report) {
        previewBytes = info.bytes;
        $("report").textContent = info.report;
        $("output").hidden = false;
        $("output").scrollIntoView({ block: "start", behavior: "smooth" });
        break;
      }
      await new Promise(resolve => setTimeout(resolve, 1100));
    }
  } catch (e) { error(e); }
  finally { running = false; updateControls(); }
}
async function preview() {
  const id = job, button = $("preview");
  button.disabled = true;
  try {
    if (!videoUrl) {
      const parts = [];
      for (let offset = 0; offset < previewBytes;) {
        button.textContent = "载入 " + Math.floor(100*offset/previewBytes) + "%";
        const data = await bridge.apiGet("preview", { id, offset });
        if (id !== job) return;
        const part = Uint8Array.from(atob(data.data64), c => c.charCodeAt(0));
        if (!part.length) throw new Error("预览读取失败，请下载 MP4。");
        parts.push(part);
        offset += part.length;
      }
      videoUrl = URL.createObjectURL(new Blob(parts, { type: "video/mp4" }));
      $("video").src = videoUrl;
      $("video").hidden = false;
    }
    await $("video").play();
  } catch (e) { error(e); }
  finally { button.disabled = false; button.textContent = "播放视频"; }
}
function showLook(open) {
  $("setup").hidden = open;
  $("look").hidden = !open;
  $("showSetup").setAttribute("aria-pressed", String(!open));
  $("showLook").setAttribute("aria-pressed", String(open));
  if (open && !lookReady) loadLook();
}
function updatePlayer() {
  const auto = "AI " + ($("level").value || $("range").value);
  $("nickname").placeholder = auto + "（自动）";
  $("playerName").textContent = $("nickname").value.trim() || auto;
  $("playerTitle").textContent = $("badge").value.trim();
  for (const input of [$("nickname"), $("badge")]) {
    input.setCustomValidity(/[<>\x00-\x1f\x7f]/.test(input.value) ? "请去掉尖括号和控制字符。" : "");
  }
  for (const btn of $("palettes").children) {
    const active = colors.every((id, i) => $(id).value === palettes[btn.dataset.palette][i]);
    btn.setAttribute("aria-pressed", String(active));
  }
}
function markEdited() {
  edited = true;
  $("saveStatus").textContent = "修改只在当前页面生效。保存后，聊天和面板都使用这套默认装扮。";
  updatePlayer();
}
function readLook() {
  return {
    name: $("nickname").value.trim(),
    title: $("badge").value.trim(),
    colors: colors.map(id => $(id).value),
    parts: Object.fromEntries([...parts].filter(([, el]) => el.value).map(([key, el]) => [key, el.value]))
  };
}
function applyLook(look) {
  $("nickname").value = look.name;
  $("badge").value = look.title;
  colors.forEach((id, i) => { $(id).value = (look.colors || initialLook.colors)[i]; });
  for (const [key, select] of parts) {
    select.value = look.parts[key] || "";
    if (select.selectedIndex < 0) select.value = "";
  }
  // A set and individual pieces are exclusive. The game equips a head and body together.
  if (Boolean(parts.get("head")?.value) !== Boolean(parts.get("body")?.value)) {
    for (const k of ["head", "body"]) if (parts.has(k)) parts.get(k).value = "";
  }
  updatePlayer();
}
function resetFilter(key) {
  const filter = filters.get(key);
  if (filter?.value) {
    filter.value = "";
    filter.oninput();
  }
}
function changePart(key, select) {
  if (key === "cos" && select.value) {
    for (const k of ["head", "body"]) if (parts.has(k)) parts.get(k).value = "";
  } else if (key === "head" || key === "body") {
    const counterpart = key === "head" ? "body" : "head";
    const other = parts.get(counterpart);
    if (!select.value) other.value = "";
    else {
      if (parts.has("cos")) parts.get("cos").value = "";
      if (!other.value) {
        resetFilter(counterpart);
        other.value = [...other.options].find(option => option.value).value;
      }
    }
  }
  markEdited();
}
function buildParts(groups) {
  parts.clear();
  filters.clear();
  $("parts").replaceChildren();
  for (const group of groups) {
    const label = document.createElement("label"), select = document.createElement("select");
    label.textContent = group.label;
    select.onchange = () => changePart(group.key, select);
    for (const option of group.options) select.add(new Option(option.name, option.id));
    label.append(select);
    parts.set(group.key, select);
    if (group.options.length > 24) {
      const filter = document.createElement("input");
      filters.set(group.key, filter);
      filter.type = "search";
      filter.autocomplete = "off";
      filter.placeholder = "筛选" + group.label;
      filter.setAttribute("aria-label", filter.placeholder);
      const options = [...select.options];
      filter.oninput = () => {
        const q = filter.value.trim().toLowerCase(), current = select.value;
        const matches = options.filter(opt => !opt.value || opt.value === current ||
          (opt.text + " " + opt.value).toLowerCase().includes(q));
        select.replaceChildren(...matches);
        select.value = current;
      };
      const pair = document.createElement("div");
      pair.className = "partSearch";
      pair.append(label, filter);
      $("parts").append(pair);
    } else {
      $("parts").append(label);
    }
  }
}
function busyLook(busy, message = "") {
  lookBusy = busy;
  $("lookFields").disabled = busy || !lookReady;
  $("refreshLook").disabled = busy;
  $("lookStatus").textContent = message;
  $("lookStatus").classList.toggle("failed", !busy && !!message);
  if (!busy && message) $("lookStatus").scrollIntoView({block: "nearest"});
  updateControls();
}
async function loadLook(refresh = false) {
  if (lookBusy || running) return;
  const draft = lookReady && edited ? readLook() : null;
  busyLook(true, "正在读取本机装扮…");
  try {
    const data = await bridge.apiGet("appearance", refresh ? { refresh: 1 } : {});
    buildParts(data.groups);
    applyLook(draft || data.appearance);
    $("lookHint").textContent = data.hint || "";
    lookReady = true;
    $("lookFields").hidden = false;
    busyLook(false);
  } catch (e) {
    busyLook(false, e?.message || "装扮读取失败，请重新读取。");
  }
}
async function saveLook() {
  if (lookBusy || running || !lookReady || !$("nickname").reportValidity() || !$("badge").reportValidity()) return;
  busyLook(true, "正在保存装扮…");
  try {
    const result = await bridge.apiPost("appearance", readLook());
    applyLook(result.appearance);
    edited = false;
    $("saveStatus").textContent = "已存为插件默认，聊天和面板的后续演奏均可使用。";
    busyLook(false);
  } catch (e) {
    busyLook(false, e?.message || "保存失败，请重试。");
  }
}
for (const [name, palette] of Object.entries(palettes)) {
  const btn = document.createElement("button");
  btn.type = "button";
  btn.dataset.palette = name;
  btn.textContent = name;
  for (const value of palette) {
    const dot = document.createElement("i");
    dot.style.backgroundColor = value;
    btn.append(dot);
  }
  btn.onclick = () => {
    colors.forEach((id, i) => { $(id).value = palette[i]; });
    markEdited();
  };
  $("palettes").append(btn);
}
$("showSetup").onclick = () => showLook(false);
$("showLook").onclick = () => showLook(true);
$("refreshLook").onclick = () => loadLook(true);
$("resetLook").onclick = () => {
  for (const key of filters.keys()) resetFilter(key);
  applyLook(initialLook);
  markEdited();
};
$("saveLook").onclick = saveLook;
for (const id of ["nickname", "badge", ...colors]) $(id).oninput = markEdited;
$("settings").addEventListener("invalid", e => showLook($("look").contains(e.target)), true);
$("look").onkeydown = e => {
  if (e.key === "Enter" && e.target.matches("input") && !e.isComposing) e.preventDefault();
};
$("find").onsubmit = e => { e.preventDefault(); search(1); };
$("back").onclick = () => search(page - 1);
$("next").onclick = () => search(page + 1);
$("source").onchange = () => search(1);
$("cloud").onclick = () => { if (!running && mode !== "cloud") choose(null); };
$("import").onclick = () => { if (!running && mode !== "import") choose(null, "import"); };
$("demo").onclick = () => choose({ code: "示例", title: "灯火练习场", courses: { Oni: 6 } });
$("level").oninput = () => {
  if ($("level").value) $("range").value = $("level").value;
  updatePlayer();
};
$("range").oninput = () => { $("level").value = $("range").value; updatePlayer(); };
$("tja").onchange = $("audio").onchange = () => { $("credit").value = ""; updateControls(); };
$("clear").onclick = () => { $("audio").value = ""; $("audio").onchange(); };
$("settings").onsubmit = run;
$("preview").onclick = preview;
$("download").onclick = async () => {
  try { await bridge.download("download", { id: job }, "taiko-ai.mp4"); }
  catch (e) { error(e); }
};
$("cancel").onclick = async () => {
  try {
    $("cancel").disabled = true;
    await bridge.apiPost("cancel", { id: job });
    $("phase").textContent = "正在取消…";
  } catch (e) { error(e); }
};
window.addEventListener("pagehide", resetPreview);
try {
  if (!bridge) throw new Error("请在 AstrBot 管理面板打开太鼓 AI 演奏。");
  theme(await bridge.ready());
  bridge.onContext(theme);
  const defaults = await bridge.apiGet("defaults");
  for (const key of ["level","roll","balloon","seed"]) $(key).value = defaults[key];
  $("range").value = defaults.level;
  const size = defaults.renderer === "内置舞台" ? "960 × 540" : "1280 × 720";
  $("meta").textContent = [defaults.renderer, size, defaults.fps + " FPS"].join("   /   ");
  ready = !defaults.renderer_error;
  $("panels").hidden = defaults.renderer !== "OurTaikoPlay";
  if (!$("panels").hidden) applyLook(defaults.appearance || initialLook);
  $("rendererError").textContent = defaults.renderer_error || "";
  $("rendererError").hidden = ready;
  choose(null);
  search(1);
} catch (e) { error(e); }
