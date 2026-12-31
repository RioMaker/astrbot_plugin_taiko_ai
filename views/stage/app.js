const bridge = window.AstrBotPluginView || window.AstrBotPluginPage;
const $ = id => document.getElementById(id);
const courseNames = { Easy: "简单", Normal: "普通", Hard: "困难", Oni: "鬼", Edit: "里" };
let mode = "cloud", selected = null, page = 1, queryNo = 0;
let running = false, job = "", videoUrl = "", previewBytes = 0, ready = false;
const uploads = new WeakMap();
const scale = new Map();
const palettes = {
  "1P": ["#68bfc0", "#f94728", "#f9f0e1"],
  "2P": ["#f94728", "#68bfc0", "#f9f0e1"],
  "花火": ["#4847a7", "#ff7587", "#ffdfa9"],
  "青竹": ["#237a69", "#ffad66", "#e4f3cf"]
};
const colors = ["drum", "face", "rim"];
const initialLook = {name: "", title: "TaikoLab", parts: {}, colors: palettes["1P"]};
const parts = new Map(), filters = new Map();
let light = false, sound = "合成鼓声";
let lookReady = false, lookBusy = false, edited = false;
let musicQuery = 0, musicState = "", musicTimer;
const localAudio = new Map();
let matchedFile = null;
function connectLibrary() {
  localAudio.clear();
  let count = 0;
  for (const file of $("libraryFolder").files) {
    if (!/\.(ogg|opus|mp3|wav|flac|m4a|aac)$/i.test(file.name) ||
        file.size <= 0 || file.size > 64 * 1024 ** 2 || /(^|\/)\./.test(file.webkitRelativePath)) continue;
    if (!localAudio.has(file.size)) localAudio.set(file.size, []);
    localAudio.get(file.size).push(file);
    count++;
  }
  $("connectLibrary").textContent = count ? "断开曲库" : "选择本机曲库";
  $("libraryHint").textContent = count ? `本机曲库 · ${count} 首。生成时只上传匹配的单曲。` :
    $("libraryFolder").files.length ? "目录里没有支持的音频，请重新选择。" : "可选择本机 ESE 目录。生成时只上传匹配的单曲。";
  $("libraryFolder").value = "";
  matchMusic();
}
async function matchLocal(reference, seq) {
  for (const file of localAudio.get(reference.size) || []) {
    if (seq !== musicQuery) return;
    let bytes;
    try { bytes = await file.arrayBuffer(); }
    catch { continue; } // A file may have moved since the directory was selected.
    const digest = await crypto.subtle.digest("SHA-256", bytes);
    const sha = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
    if (sha === reference.sha256) return file;
  }
}
function showMusic(state, title = "", info = "") {
  musicState = state;
  $("music").hidden = !state;
  $("music").dataset.state = state;
  $("musicState").textContent = title;
  $("musicSource").textContent = info;
  $("matchAgain").hidden = state !== "missing" && state !== "error";
  $("audioLabel").textContent = state === "found" ? "替换原曲（可选）" : "配乐文件（可选）";
  updateControls();
}
function matchMusic(refresh = false) {
  clearTimeout(musicTimer);
  const seq = ++musicQuery;
  matchedFile = null;
  const code = selected?.code;
  if (!ready || !code || code === "示例" || mode === "import" || $("audio").files.length) {
    return showMusic("");
  }
  showMusic("pending", "正在匹配原曲…", code.startsWith("L") ? "正在核对本地谱包" :
    code.startsWith("F") ? "正在核对自制谱配乐" : "优先核对本地曲库与游戏缓存");
  musicTimer = setTimeout(async () => {
    try {
      const lookup = local => withTimeout(bridge.apiGet("accompaniment", {
        code, refresh: refresh ? 1 : 0, local_library: local ? 1 : 0
      }), "曲库响应超时");
      let result = await lookup(localAudio.size);
      if (seq !== musicQuery) return;
      if (result.code !== code) throw new Error("曲目已更新");
      if (!result.available && result.reference) {
        const file = await matchLocal(result.reference, seq);
        if (seq !== musicQuery) return;
        if (file) {
          matchedFile = file;
          return showMusic("found", "已匹配原曲", "本机曲库 · " + file.name);
        }
        if (result.shared) {
          showMusic("pending", "正在核对 Mac ESE 和授权曲库…");
          result = await lookup(false);
        }
      }
      if (seq !== musicQuery) return;
      if (result.code !== code) throw new Error("曲目已更新");
      if (result.available) {
        showMusic("found", "已匹配原曲", [result.source, selected.subtitle || selected.title].join(" · "));
      } else if (result.needs_audio || result.reference) {
        showMusic("missing", "曲库中未匹配到原曲", "使用 Mac ESE 时，请确认共享程序在线后重新匹配。也可上传配乐或生成纯鼓声版。");
      } else {
        showMusic("missing", "未找到匹配的原曲", "可上传有权使用的配乐，或直接生成纯鼓声版。");
      }
    } catch (e) {
      if (seq === musicQuery) showMusic("error", "原曲核对失败", "请重新匹配或上传音频。");
    }
  }, 180);
}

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
  $("libraryRow").hidden = local || selected?.code === "示例" || selected?.code.startsWith("L");
  $("cloud").setAttribute("aria-pressed", String(!local));
  $("import").setAttribute("aria-pressed", String(local));
  const file = $("tja").files[0];
  $("tag").textContent = local ? "本地谱面" : selected?.code === "示例" ? "内置练习" :
    selected ? ({ L: "本地", F: "自制", O: "官方" })[selected.code[0]] + "  /  " + selected.code : "等待选曲";
  $("title").textContent = local ? file?.name || "请选择 TJA 或 ZIP" : selected?.title || "从曲库选一首歌";
  $("play").disabled = !ready || running || lookBusy || musicState === "pending" || !(local ? file : selected);
  $("controls").disabled = running;
  $("running").hidden = !running;
  $("demo").disabled = running;
  $("clear").hidden = !$("audio").files.length;
  $("sound").textContent = $("audio").files.length ? "本次配乐使用 " + $("audio").files[0].name :
    musicState === "found" ? `完整原曲与${sound}将按谱面时间混音。` :
    local ? "生成时自动核对同一谱面，手动上传的配乐优先。" :
    selected?.code === "示例" ? `未提供配乐时，仅保留${sound}。` :
    selected ? `未匹配原曲时仅保留${sound}。` : "选曲后自动核对游戏缓存和已连接曲库，也可上传配乐。";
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
  matchMusic();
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
  // Keep the original File as the cache key. Send neither its directory nor its name.
  const outgoing = file === matchedFile ?
    new File([file], "matched" + file.name.slice(file.name.lastIndexOf(".")), {type: file.type}) : file;
  const response = await bridge.upload("upload", outgoing);
  uploads.set(file, { token: response.token, expires: Date.now() + 25*60000 });
  return response.token;
}
async function run(e) {
  e.preventDefault();
  if (running || !ready || lookBusy || musicState === "pending" || (mode === "cloud" && !selected)) return;
  notice();
  const payload = { song: mode === "cloud" ? selected.code : "", files: [], credit: $("credit").value.trim() };
  if (light) payload.background = $("background").value;
  if (musicState === "found") payload.require_music = true;
  if (lookReady) payload.appearance = readLook();
  for (const k of ["level","roll","balloon","seed","side","route","course"]) payload[k] = $(k).value;
  const files = [mode === "import" && $("tja").files[0], $("audio").files[0] || matchedFile].filter(Boolean);
  running = true;
  cancelPendingFit();
  job = "";
  resetPreview();
  $("output").hidden = true;
  $("progress").value = 0;
  $("elapsed").textContent = "";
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
      $("phase").textContent = info.phase;
      $("elapsed").textContent = [
        info.progress ? info.progress + "%" : "",
        info.elapsed ? "已用时 " + info.elapsed : ""
      ].filter(Boolean).join(" · ");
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
  finally { running = false; updateControls(); scheduleFit(); }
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
// Keep only the latest preview request while the previous one runs.
const fittings = new Map();
let fitTimer, queuedFit, currentFit = "", wantedFit = "", catalogId = 0;

async function withTimeout(request, message) {
  let timer;
  try {
    const expiry = new Promise((_, reject) => {
      timer = setTimeout(() => reject(new Error(message)), 30000);
    });
    return await Promise.race([request, expiry]);
  } finally { clearTimeout(timer); }
}
function cancelPendingFit() {
  clearTimeout(fitTimer);
  queuedFit = null;
  wantedFit = "";
}
function canFit() {
  return ready && lookReady && !running && !$("look").hidden && !document.hidden;
}
function fitStatus(message, failed = false) {
  $("fitting").setAttribute("aria-busy", String(!!message && !failed));
  $("fitStatus").textContent = message;
  $("fitStatus").classList.toggle("failed", failed);
  $("retryFit").hidden = !failed;
  if (failed) $("lookImage").hidden = true;
  $("lookPlaceholder").hidden = !$("lookImage").hidden;
}
function showFit(url) {
  $("lookImage").src = url;
  $("lookImage").hidden = false;
  fitStatus("");
}
function scheduleFit(delay = 350) {
  cancelPendingFit();
  if (!canFit()) return;
  const look = readLook();
  // The lightweight preview includes the actual nameplate and AI level.
  const pieces = Object.entries(look.parts).filter(([key]) => key !== "plate");
  const body = light ? { appearance: look, level: $("level").value || $("range").value, background: $("background").value } : look;
  const key = JSON.stringify([catalogId, light ? body : [look.colors, pieces]]);
  wantedFit = key;
  if (fittings.has(key)) return showFit(fittings.get(key));
  const needsDownload = pieces.some(([part]) => parts.get(part)?.selectedOptions[0]?.dataset.state === "云端");
  fitStatus(light ? "正在绘制预览…" : needsDownload ? "正在加载所选云端装扮…" : "正在试穿…");
  if (currentFit === key) return;
  fitTimer = setTimeout(() => {
    queuedFit = { key, body, pieces, catalogId };
    renderFit();
  }, delay);
}
async function renderFit() {
  if (currentFit || !queuedFit || !canFit()) return;
  const request = queuedFit;
  currentFit = request.key;
  queuedFit = null;
  try {
    const result = await withTimeout(bridge.apiPost("appearance_preview", request.body), "预览超时，请重试。");
    if (typeof result?.data64 !== "string" || !result.data64.startsWith("iVBORw0KGgo")) throw new Error("未收到预览图，请重试。");
    const image = new Image();
    image.src = "data:image/png;base64," + result.data64;
    try { await image.decode(); }
    catch { throw new Error("预览图片无法显示，请重试。"); }
    if (request.catalogId !== catalogId) return;
    if (fittings.size >= 4) fittings.delete(fittings.keys().next().value);
    fittings.set(request.key, image.src);
    for (const [part, id] of request.pieces) {
      const option = partOptions.get(part)?.find(el => el.value === id);
      if (option?.dataset.state === "云端") setSource(option, "已缓存");
    }
    updateSlots();
    if (wantedFit === request.key && canFit()) showFit(image.src);
  } catch (e) {
    if (wantedFit === request.key && canFit()) fitStatus(e?.message || "预览失败，请重试。", true);
  } finally {
    currentFit = "";
    renderFit();
  }
}
function showLook(open) {
  document.querySelector(".settings").classList.toggle("dressing", open);
  $("setup").hidden = open;
  $("look").hidden = !open;
  $("showSetup").setAttribute("aria-pressed", String(!open));
  $("showLook").setAttribute("aria-pressed", String(open));
  if (!open) cancelPendingFit();
  else if (!lookReady) loadLook();
  else scheduleFit(0);
}
function updatePlayer() {
  const auto = "AI " + ($("level").value || $("range").value);
  $("nickname").placeholder = auto + "（自动）";
  $("playerName").textContent = $("nickname").value.trim() || auto;
  $("playerTitle").textContent = $("badge").value.trim();
  for (const id of ["playerName", "playerTitle"]) $(id).title = $(id).textContent;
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
  updateSlots();
}
function resetFilter(key) {
  const filter = filters.get(key);
  if (filter?.value) {
    filter.value = "";
    filter.oninput();
  }
}
const partOptions = new Map();
let activeSlot = "";
function showSlot(key) {
  activeSlot = key;
  $("plateHint").hidden = key !== "plate";
  for (const el of $("parts").children) el.hidden = el.dataset.key !== key;
  for (const button of $("slots").children) {
    button.setAttribute("aria-pressed", String(button.dataset.key === key));
  }
}
function updateSlots() {
  for (const button of $("slots").children) {
    const option = parts.get(button.dataset.key).selectedOptions[0];
    button.querySelector("small").textContent = option?.dataset.name || "默认";
    button.title = option?.text || "";
  }
}
function setSource(option, state) {
  option.dataset.state = state;
  option.text = option.dataset.name + (state ? " · " + state : "");
}
function changePart(key, select) {
  if (key === "cos" && select.value) {
    for (const k of ["head", "body"]) if (parts.has(k)) parts.get(k).value = "";
  } else if (key === "head" || key === "body") {
    const counterpart = key === "head" ? "body" : "head";
    const other = parts.get(counterpart);
    if (!other) select.value = "";
    else if (!select.value) other.value = "";
    else {
      if (parts.has("cos")) parts.get("cos").value = "";
      if (!other.value) {
        resetFilter(counterpart);
        const options = partOptions.get(counterpart).filter(opt => opt.value);
        const pair = options.find(opt => opt.value === "0") ||
          options.find(opt => opt.dataset.state !== "云端") || options[0];
        if (pair) other.value = pair.value;
        else select.value = "";
      }
    }
  }
  updateSlots();
  markEdited();
  if (key !== "plate") scheduleFit();
}
function addFilter(group, row, select, options) {
  const filter = document.createElement("input"), noMatch = document.createElement("small");
  filters.set(group.key, filter);
  filter.type = "search";
  filter.autocomplete = "off";
  filter.placeholder = "名称或编号";
  filter.setAttribute("aria-label", "筛选" + group.label);
  noMatch.textContent = "没有匹配的款式，保留当前选择。";
  noMatch.setAttribute("role", "status");
  noMatch.hidden = true;
  const fold = value => value.normalize("NFKC").toLowerCase();
  filter.oninput = () => {
    const q = fold(filter.value.trim()), current = select.value;
    const matches = options.filter(el => fold(el.text + " " + el.value).includes(q));
    noMatch.hidden = !q || !!matches.length;
    // Retain the current choice and the reset option even outside the filter.
    const kept = new Set(matches);
    select.replaceChildren(...options.filter(el => !el.value || el.value === current || kept.has(el)));
    select.value = current;
  };
  row.classList.add("partSearch");
  row.append(filter, noMatch);
}
function buildParts(groups) {
  parts.clear();
  filters.clear();
  partOptions.clear();
  $("outfits").hidden = !groups.length;
  $("parts").replaceChildren();
  $("slots").replaceChildren();
  $("slots").style.setProperty("--cols", groups.length <= 4 ? groups.length : groups.length <= 6 ? 3 : 4);
  for (const group of groups) {
    const row = document.createElement("div"), label = document.createElement("label");
    const select = document.createElement("select");
    row.className = "part";
    row.dataset.key = group.key;
    row.id = "slot-" + group.key;
    if (groups.length === 1) label.textContent = group.label;
    else {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.key = group.key;
      button.setAttribute("aria-controls", row.id);
      button.append(group.label, document.createElement("small"));
      button.onclick = () => showSlot(group.key);
      $("slots").append(button);
    }
    select.setAttribute("aria-label", group.label);
    select.onchange = () => changePart(group.key, select);
    const options = group.options.map(item => {
      const option = new Option(item.name, item.id);
      option.dataset.name = item.name;
      setSource(option, option.value && item.cloud ? (item.cached ? "已缓存" : "云端") : "");
      return option;
    });
    partOptions.set(group.key, options);
    parts.set(group.key, select);
    select.replaceChildren(...options);
    label.append(select);
    row.append(label);
    if (options.length > 24) addFilter(group, row, select, options);
    $("parts").append(row);
  }
  showSlot(parts.has(activeSlot) ? activeSlot : parts.has("cos") ? "cos" : groups[0]?.key);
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
  cancelPendingFit();
  busyLook(true, light ? "正在读取主题设置…" : "正在读取装扮目录…");
  try {
    const data = await withTimeout(bridge.apiGet("appearance", refresh ? { refresh: 1 } : {}), "读取超时，请重新读取。");
    catalogId++;
    fittings.clear();
    buildParts(data.groups);
    applyLook(draft || data.appearance);
    const cloud = data.groups.some(g => g.key !== "plate" && g.options.some(opt => opt.id && opt.cloud));
    $("lookHint").textContent = data.hint || (cloud ? "云端装扮选中后按需加载。" : "");
    lookReady = true;
    $("lookFields").hidden = false;
    busyLook(false);
  } catch (e) {
    busyLook(false, e?.message || "装扮读取失败，请重新读取。");
  }
  scheduleFit(0);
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
    scheduleFit();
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
  scheduleFit();
};
$("saveLook").onclick = saveLook;
$("retryFit").onclick = () => scheduleFit(0);
for (const id of ["nickname", "badge"]) $(id).oninput = () => { markEdited(); if (light) scheduleFit(); };
for (const id of colors) $(id).oninput = () => { markEdited(); scheduleFit(); };
document.addEventListener("visibilitychange", () => document.hidden ? cancelPendingFit() : scheduleFit());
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
function updateLevel() {
  const step = scale.get($("level").valueAsNumber);
  $("rank").options[0].textContent = step && !step.preset ? step.name : "自定义";
  $("rank").value = step?.preset ? String(step.level) : "";
  $("recommended").textContent = step ? "推荐 " + step.hz + " 击/秒" : "每档 0.05";
  if (step) {
    $("range").value = step.level;
    if ($("followLevel").checked) $("roll").value = $("balloon").value = step.hz;
  }
  updatePlayer();
}
$("level").oninput = $("followLevel").onchange = updateLevel;
$("range").oninput = $("rank").onchange = e => { $("level").value = e.target.value; updateLevel(); };
$("roll").oninput = $("balloon").oninput = () => { $("followLevel").checked = false; };
$("matchAgain").onclick = () => matchMusic(true);
$("libraryFolder").onchange = connectLibrary;
$("connectLibrary").onclick = () => localAudio.size ? connectLibrary() : $("libraryFolder").click();
if (!crypto.subtle || !("webkitdirectory" in $("libraryFolder"))) {
  $("connectLibrary").hidden = true;
  $("libraryHint").textContent = "本机曲库需要支持目录选择的浏览器和 HTTPS 或 localhost。也可手动选择单曲。";
}
$("tja").onchange = $("audio").onchange = () => { $("credit").value = ""; matchMusic(); };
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
  for (const step of defaults.scale) {
    scale.set(step.level, step);
    if (step.preset) $("rank").add(new Option(step.name + " · " + step.level, step.level));
  }
  $("followLevel").checked = defaults.follow_level;
  updateLevel();
  light = defaults.light;
  sound = defaults.sound;
  const classic = defaults.renderer === "内置舞台";
  const size = light || classic ? "960 × 540" : "1280 × 720";
  const details = [defaults.renderer, defaults.theme_name, size, defaults.fps + " FPS"];
  if (light && typeof defaults.full_result === "boolean") {
    details.push(defaults.full_result ? "原速结算" : "4 秒结算");
  }
  const updateMeta = () => {
    const selected = light && $("background").value === "空白" ? "空白背景" : "";
    $("meta").textContent = [...details, selected].filter(Boolean).join("   /   ");
  };
  $("backgroundRow").hidden = !light;
  $("background").value = defaults.background || "默认";
  $("background").onchange = () => { updateMeta(); scheduleFit(0); };
  updateMeta();
  ready = !defaults.renderer_error;
  $("panels").hidden = classic;
  if (light) {
    $("fitting").classList.add("stagePreview");
    $("showLook").textContent = "主题预览与配色";
    $("lookImage").alt = "灯火练习场演奏主题预览";
    $("lookPlaceholder").textContent = "演奏主题预览";
    $("fitTitle").textContent = "练习谱预览 · 离线合成";
    $("retryFit").textContent = "重新预览";
    $("refreshLook").title = "重新读取演奏主题";
    $("colorTitle").textContent = "演奏角色配色";
    $("bodyColor").textContent = "外套";
    $("faceColor").textContent = "头带";
    $("edgeColor").textContent = "衬色";
  }
  if (!$("panels").hidden) applyLook(defaults.appearance || initialLook);
  $("rendererError").textContent = defaults.renderer_error || "";
  $("rendererError").hidden = ready;
  choose(null);
  search(1);
} catch (e) { error(e); }
