const bridge = window.AstrBotPluginView || window.AstrBotPluginPage;
const $ = id => document.getElementById(id);
const courseNames = { Easy: "简单", Normal: "普通", Hard: "困难", Oni: "鬼", Edit: "里" };
let mode = "cloud", selected = null, page = 1, queryNo = 0;
let running = false, job = "", videoUrl = "", previewBytes = 0, ready = false;
const uploads = new WeakMap();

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
  $("play").disabled = !ready || running || !(local ? file : selected);
  $("controls").disabled = running;
  $("running").hidden = !running;
  $("demo").disabled = running;
  $("clear").hidden = !$("audio").files.length;
  $("sound").textContent = $("audio").files.length ? "本次配乐使用 " + $("audio").files[0].name :
    local ? "未提供配乐时，视频中仅保留鼓声。" : "自动匹配本地配乐，未匹配时仅保留鼓声。";
  for (const el of $("songs").children) el.setAttribute("aria-pressed", String(el.dataset.code === selected?.code));
}
function choose(song, target = "cloud") {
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
  if (running || !ready) return;
  notice();
  const payload = { song: mode === "cloud" ? selected.code : "", files: [] };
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
$("find").onsubmit = e => { e.preventDefault(); search(1); };
$("back").onclick = () => search(page - 1);
$("next").onclick = () => search(page + 1);
$("source").onchange = () => search(1);
$("cloud").onclick = () => { if (!running && mode !== "cloud") choose(null); };
$("import").onclick = () => { if (!running && mode !== "import") choose(null, "import"); };
$("demo").onclick = () => choose({ code: "示例", title: "灯火练习场", courses: { Oni: 6 } });
$("level").oninput = () => { if ($("level").value) $("range").value = $("level").value; };
$("range").oninput = () => { $("level").value = $("range").value; };
$("tja").onchange = $("audio").onchange = updateControls;
$("clear").onclick = () => { $("audio").value = ""; updateControls(); };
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
  $("rendererError").textContent = defaults.renderer_error || "";
  $("rendererError").hidden = ready;
  choose(null);
  search(1);
} catch (e) { error(e); }
