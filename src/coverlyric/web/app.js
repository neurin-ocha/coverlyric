"use strict";

const $ = (id) => document.getElementById(id);
const FRAME_W = 1920;
const FRAME_H = 1080;
const DEFAULT_PLACES = {
  album_x: 0, album_y: 0, album_scale: 1,
  panel_x: 0, panel_y: 0, panel_scale: 1,
  title_x: 0, title_y: 0, title_scale: 1,
  bar_x: 0, bar_y: 0, bar_scale: 1,
  anim_x: 0, anim_y: 0, anim_scale: 1,
};
const NAMES = { album: "앨범", panel: "가사", title: "제목", bar: "재생 바", anim: "움직이는 그림" };

let state = null;
let diff = [];
let notes = {}; // lines to check: not found, or within 1 s of the line before
let heard = {}; // lines heard differently, shown only on hover
let checkAt = -1; // the line the 확인할 줄 bar points at
let peaks = null; // loudest sample per slice of the song, for the strip above the line list
const PEAK_SLICES = 4000;
let tapIndex = -1;
let tapUndo = [];
let syncTimer = null;
let syncing = false;
let again = false;
let lastBoxes = {};
let fits = [];  // per line: [size factor, rows] in the video, from the last preview
let dragging = false;

function toast(text, ms = 3500, action = null) {
  const t = $("toast");
  t.textContent = text;
  if (action) {
    const b = document.createElement("button");
    b.textContent = action.label;
    b.addEventListener("click", () => { t.classList.remove("show"); action.run(); });
    t.append(b);
  }
  t.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => t.classList.remove("show"), ms);
}

async function api(path, options = {}) {
  // The server takes a POST only as JSON or as an upload with its name header.
  if (options.method === "POST" && !(options.headers && options.headers["X-Name"])) {
    options = { ...options, headers: { ...options.headers, "Content-Type": "application/json" } };
  }
  const res = await fetch(path, options);
  if (res.status === 409) {
    // project.json changed elsewhere: take it, put this page's own changes back, then say so.
    const body = await res.json();
    adopt(body.state);
    throw new Error(body.error);
  }
  if (res.ok && options.method === "POST") {
    // What the server now holds: the page's sent fields, then its answer when that is the state.
    if (typeof options.body === "string" && options.body.includes('"rev"')) remember(JSON.parse(options.body));
    if ((res.headers.get("Content-Type") || "").startsWith("application/json")) {
      const data = await res.clone().json();
      if (data && "rev" in data && Array.isArray(data.lines)) remember(data);
    }
  }
  if (!res.ok) {
    let message = `오류 (${res.status})`;
    try { message = (await res.json()).error || message; } catch (e) { /* not JSON */ }
    throw new Error(message);
  }
  return res;
}

// What the server last held (merge.js). The page's own changes are what differs from it, so a change
// another program made to project.json is taken without losing them. The file is checked when the
// window gets the focus back and with every save: no timer.
let base = null;

function remember(s) {
  base = mergeBase(s);
}

function adopt(fresh) {
  const { out, both } = mergeState(base, state, fresh);
  if (both.length && confirm(`이 창과 다른 곳(명령이나 다른 창)에서 같은 항목을 바꿨습니다: ${both.map((b) => b.name).join(", ")}\n\n확인: 이 창의 값을 씁니다.\n취소: 다른 곳의 값을 씁니다.`)) {
    for (const b of both) b.keep();
  }
  const mine = !sameValue(mergeBase(out), mergeBase(fresh));
  state = out;
  remember(fresh);
  $("lyrics-text").value = state.lines.map(([, x]) => x).join("\n");
  fillAll();
  if (mine) scheduleSync(0);
}

async function refresh() {
  if (!state || document.hidden) return;
  try {
    const fresh = await (await api("/api/state")).json();
    if (fresh.rev !== state.rev) adopt(fresh);
  } catch (e) {
    /* the program has ended; the next action says so */
  }
}

function payload() {
  return { rev: state.rev, current: state.current, title: state.title, artist: state.artist, album: state.album, released: state.released, lines: state.lines, style: state.style, anim: state.anim, parts: state.parts || [], clean_tags: state.clean_tags };
}

function scheduleSync(delay = 150) {
  sumDeco();
  clearTimeout(syncTimer);
  syncTimer = setTimeout(sync, delay);
}

async function sync() {
  if (!state) return;
  if (syncing) { again = true; return; }
  syncing = true;
  try {
    if (!state.has_art) {
      await api("/api/state", { method: "POST", body: JSON.stringify(payload()) });
      $("stage-empty").hidden = false;
      $("still").hidden = true;
      $("boxes").innerHTML = "";
    } else {
      const t = Number($("time").value);
      const w = Math.round($("stage").clientWidth * (window.devicePixelRatio || 1));
      const res = await api(`/api/preview?t=${t}&w=${w}`, { method: "POST", body: JSON.stringify(payload()) });
      // A change made while this still was drawn makes it stale: skip it and fetch again. During a drag
      // the release fetches anyway, and redrawing the boxes would drop the one under the pointer.
      if (again || dragging) return;
      const blob = await res.blob();
      const old = $("still").src;
      $("still").src = URL.createObjectURL(blob);
      if (old.startsWith("blob:")) URL.revokeObjectURL(old);
      $("still").hidden = false;
      $("stage-empty").hidden = true;
      lastBoxes = JSON.parse(res.headers.get("X-Boxes") || "{}");
      fits = JSON.parse(res.headers.get("X-Fit") || "[]");
      markFits();
      drawBoxes();
    }
  } catch (e) {
    toast(e.message);
  } finally {
    syncing = false;
    if (again) { again = false; sync(); }
  }
}

function drawBoxes() {
  const holder = $("boxes");
  holder.innerHTML = "";
  for (const [name, b] of Object.entries(lastBoxes)) {
    const el = document.createElement("div");
    el.className = "box";
    el.dataset.el = name;
    placeBox(el, b);
    el.innerHTML = `<span class="tag">${NAMES[name]}</span><span class="grip" title="끌어서 크기 바꾸기"></span>`;
    el.addEventListener("pointerdown", (ev) => startDrag(ev, el, name, b));
    holder.appendChild(el);
  }
}

function placeBox(el, b) {
  el.style.left = `${(b[0] / FRAME_W) * 100}%`;
  el.style.top = `${(b[1] / FRAME_H) * 100}%`;
  el.style.width = `${((b[2] - b[0]) / FRAME_W) * 100}%`;
  el.style.height = `${((b[3] - b[1]) / FRAME_H) * 100}%`;
}

function startDrag(ev, el, name, box) {
  ev.preventDefault();
  const resize = ev.target.classList.contains("grip");
  const stage = $("stage").getBoundingClientRect();
  const k = FRAME_W / stage.width;
  const x0 = ev.clientX;
  const y0 = ev.clientY;
  const s = state.style;
  const start = { x: s[`${name}_x`], y: s[`${name}_y`], scale: s[`${name}_scale`] };
  const w0 = box[2] - box[0];
  dragging = true;
  el.appendChild(snapshot(box));
  el.classList.add("dragging");
  el.setPointerCapture(ev.pointerId);
  const move = (e) => {
    const dx = (e.clientX - x0) * k;
    const dy = (e.clientY - y0) * k;
    if (resize) {
      const scale = Math.min(2, Math.max(0.3, start.scale * (w0 + dx) / w0));
      s[`${name}_scale`] = Math.round(scale * 100) / 100;
      const grow = (scale / start.scale) - 1;
      placeBox(el, [box[0] - (w0 * grow) / 2, box[1] - ((box[3] - box[1]) * grow) / 2,
        box[2] + (w0 * grow) / 2, box[3] + ((box[3] - box[1]) * grow) / 2]);
    } else {
      s[`${name}_x`] = Math.round(start.x + dx);
      s[`${name}_y`] = Math.round(start.y + dy);
      placeBox(el, [box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy]);
    }
    fillPlaces();
  };
  const up = () => {
    dragging = false;
    el.classList.remove("dragging");
    el.removeEventListener("pointermove", move);
    el.removeEventListener("pointerup", up);
    scheduleSync(0);
  };
  el.addEventListener("pointermove", move);
  el.addEventListener("pointerup", up);
}

// The element's part of the last still, so it moves and grows with the pointer before the new still arrives.
function snapshot(box) {
  const still = $("still");
  const k = still.naturalWidth / FRAME_W;
  const canvas = document.createElement("canvas");
  canvas.className = "ghost";
  canvas.width = Math.max(1, Math.round((box[2] - box[0]) * k));
  canvas.height = Math.max(1, Math.round((box[3] - box[1]) * k));
  canvas.getContext("2d").drawImage(still, box[0] * k, box[1] * k, canvas.width, canvas.height,
    0, 0, canvas.width, canvas.height);
  return canvas;
}

const crop = { file: null, w: 0, h: 0, x: 0, y: 0, side: 0 };

function openCrop(file) {
  if (!file) return;
  const img = $("crop-img");
  const url = URL.createObjectURL(file);
  img.onload = () => {
    crop.file = file;
    crop.w = img.naturalWidth;
    crop.h = img.naturalHeight;
    crop.side = Math.min(crop.w, crop.h);
    crop.x = (crop.w - crop.side) / 2;
    crop.y = (crop.h - crop.side) / 2;
    $("crop-zoom").value = 1;
    $("crop").showModal();
    placeCrop();
  };
  img.onerror = () => { URL.revokeObjectURL(url); toast("이 그림을 열 수 없습니다. png 또는 jpg 파일을 고릅니다."); };
  const old = img.src;
  img.src = url;
  if (old.startsWith("blob:")) URL.revokeObjectURL(old);
}

function clampCrop() {
  const most = Math.min(crop.w, crop.h);
  crop.side = Math.min(most, Math.max(most / 4, crop.side));
  crop.x = Math.min(crop.w - crop.side, Math.max(0, crop.x));
  crop.y = Math.min(crop.h - crop.side, Math.max(0, crop.y));
}

function placeCrop() {
  clampCrop();
  const k = $("crop-img").clientWidth / crop.w;
  const box = $("crop-box").style;
  box.left = `${crop.x * k}px`;
  box.top = `${crop.y * k}px`;
  box.width = box.height = `${crop.side * k}px`;
  $("crop-zoom").value = Math.min(crop.w, crop.h) / crop.side;
}

function dragCrop(ev) {
  ev.preventDefault();
  const resize = ev.target.classList.contains("grip");
  const k = crop.w / $("crop-img").clientWidth;
  const x0 = ev.clientX;
  const y0 = ev.clientY;
  const start = { ...crop };
  const el = $("crop-box");
  el.setPointerCapture(ev.pointerId);
  const move = (e) => {
    const dx = (e.clientX - x0) * k;
    const dy = (e.clientY - y0) * k;
    if (resize) {
      crop.side = start.side + Math.max(dx, dy);
      crop.side = Math.min(crop.side, crop.w - start.x, crop.h - start.y);
    } else {
      crop.x = start.x + dx;
      crop.y = start.y + dy;
    }
    placeCrop();
  };
  const up = () => {
    el.removeEventListener("pointermove", move);
    el.removeEventListener("pointerup", up);
  };
  el.addEventListener("pointermove", move);
  el.addEventListener("pointerup", up);
}

function zoomCrop(zoom) {
  const cx = crop.x + crop.side / 2;
  const cy = crop.y + crop.side / 2;
  crop.side = Math.min(crop.w, crop.h) / zoom;
  crop.x = cx - crop.side / 2;
  crop.y = cy - crop.side / 2;
  placeCrop();
}

async function finishCrop() {
  const side = Math.round(crop.side);
  const out = Math.min(side, 2400);
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = out;
  canvas.getContext("2d").drawImage($("crop-img"), Math.round(crop.x), Math.round(crop.y), side, side, 0, 0, out, out);
  const blob = await new Promise((done) => canvas.toBlob(done, "image/jpeg", 0.95));
  $("crop").close();
  const stem = crop.file.name.replace(/\.[^.]+$/, "");
  await upload("art", new File([blob], `${stem}.jpg`, { type: "image/jpeg" }));
}

function fillPlaces() {
  for (const tr of document.querySelectorAll(".places tr[data-el]")) {
    for (const input of tr.querySelectorAll("input")) {
      const key = `${tr.dataset.el}_${input.dataset.k}`;
      if (document.activeElement !== input) input.value = state.style[key];
    }
  }
}

// A GIF is the whole moving picture and keeps its own speed; images are frames shown at anim_fps.
function drawAnim() {
  const list = state.anim || [];
  const gif = list.some((name) => name.toLowerCase().endsWith(".gif"));
  $("anim-panel").hidden = !list.length;
  document.querySelector('.places tr[data-el="anim"]').hidden = !list.length;
  $("anim-fps-row").hidden = gif || list.length < 2;
  $("anim_fps").value = state.style.anim_fps;
  $("anim-fps-label").textContent = state.style.anim_fps;
  $("anim_above").checked = state.style.anim_above;
  const holder = $("anim-list");
  holder.innerHTML = "";
  list.forEach((name, i) => {
    const li = document.createElement("li");
    li.innerHTML = `
      <span class="n">${i + 1}</span>
      <img alt="" loading="lazy">
      <span class="name"></span>
      <span class="acts">
        <button class="quiet" data-a="up" title="앞으로" ${i === 0 ? "disabled" : ""}>↑</button>
        <button class="quiet" data-a="down" title="뒤로" ${i === list.length - 1 ? "disabled" : ""}>↓</button>
        <button class="quiet" data-a="del" title="이 장 빼기">✕</button>
      </span>`;
    li.querySelector("img").src = `/media/anim?name=${encodeURIComponent(name)}`;
    li.querySelector(".name").textContent = name.split("/").pop();
    li.addEventListener("click", (e) => {
      const a = e.target.dataset && e.target.dataset.a;
      if (!a) return;
      const next = [...list];
      if (a === "del") next.splice(i, 1);
      else {
        const j = a === "up" ? i - 1 : i + 1;
        [next[i], next[j]] = [next[j], next[i]];
      }
      setAnim(next);
    });
    holder.appendChild(li);
  });
}

async function setAnim(names) {
  try {
    const res = await api("/api/state", { method: "POST", body: JSON.stringify({ ...payload(), anim: names }) });
    state = await res.json();
    fillLook();
    scheduleSync(0);
  } catch (e) {
    toast(e.message);
  }
}

async function addAnim(files) {
  // Images are frames in name order; one GIF replaces whatever was there.
  const list = [...files].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
  if (!list.length) return;
  toast(`${list.length}개 넣는 중...`);
  try {
    for (const file of list) {
      const res = await api("/api/upload?kind=anim", {
        method: "POST",
        headers: { "X-Name": encodeURIComponent(file.name) },
        body: file,
      });
      state = await res.json();
    }
    fillLook();
    scheduleSync(0);
    toast("넣었습니다. 미리보기에서 끌어 옮기고, 모서리를 끌어 크기를 바꿉니다.", 5000);
  } catch (e) {
    toast(e.message, 6000);
    fillLook();
  }
}

let looks = null; // {name: style keys} from the server, with the cards' stills

// The value each folded 꾸미기 section holds now, shown on its closed header.
function sumDeco() {
  if (!state) return;
  const s = state.style;
  const font = $("font").selectedOptions[0];
  const tone = document.querySelector(`input[name="tone"][value="${s.tone}"]`);
  const moved = ["album", "panel", "title", "bar", "anim"].some((el) => s[`${el}_x`] || s[`${el}_y`] || s[`${el}_scale`] !== 1);
  $("sum-album").textContent = { case: "CD 케이스", disc: "둥근 표지", player: "플레이어" }[s.layout] || "";
  $("sum-text").textContent = font ? font.textContent : "";
  $("sum-colour").textContent = tone ? tone.parentElement.textContent.trim() : "";
  $("sum-ends").textContent = [s.fade ? "페이드" : "", s.intro ? `제목 ${s.intro}초` : "", s.outro_title ? "끝 제목" : ""].filter(Boolean).join(" · ") || "없음";
  $("sum-anim").textContent = state.anim && state.anim.length ? `${state.anim.length}장` : "없음";
  $("sum-video").textContent = state.has_video ? "있음" : "없음";
  $("sum-place").textContent = moved ? "바꿈" : "처음대로";
  if (looks) {
    for (const card of document.querySelectorAll(".look")) {
      const on = Object.entries(looks[card.dataset.look]).every(([k, v]) => s[k] === v);
      card.classList.toggle("on", on);
      card.setAttribute("aria-checked", String(on));
    }
  }
}

async function loadLooks() {
  if (!state || !state.has_art) return;
  try {
    const data = await (await api(`/api/looks?t=${Number($("time").value)}`, { method: "POST", body: JSON.stringify(payload()) })).json();
    looks = data.looks;
    const holder = $("looks");
    holder.innerHTML = "";
    for (const name of Object.keys(looks)) {
      const card = document.createElement("button");
      card.className = "look";
      card.dataset.look = name;
      card.setAttribute("role", "radio");
      card.innerHTML = `<img alt=""><span></span>`;
      card.querySelector("img").src = data.stills[name];
      card.querySelector("span").textContent = name;
      card.addEventListener("click", () => {
        Object.assign(state.style, looks[name]);
        fillLook();
        scheduleSync(0);
      });
      holder.append(card);
    }
    sumDeco();
  } catch (e) { toast(e.message); }
}

function clipLabel(text, busy) {
  $("clip-label").textContent = text;
  $("clip-make").disabled = busy;
  $("deco-clip").firstChild.textContent = text === "10초 미리보기" ? "여기서 10초 재생" : text;
  $("deco-clip").disabled = busy;
}

// An upright video holds part of the song: clip_from to clip_to, a clip_to of 0 being the end.
function clipEnd() {
  const s = state.style;
  return s.clip_to > 0 ? s.clip_to : state.duration || 0;
}

function fillClip() {
  const s = state.style;
  const end = clipEnd();
  const plain = (t) => clock(t).replace(/\.\d+$/, "");
  $("clip-range").textContent = `${clock(s.clip_from)} – ${clock(end)}`;
  $("loop").checked = s.loop;
  $("loop-lead-row").hidden = !s.loop;
  const lead = s.loop_lead_line ? "line" : String(s.loop_lead);
  const pick = $("loop_lead");
  if (![...pick.options].some((o) => o.value === lead)) pick.add(new Option(`${s.loop_lead}초`, lead));
  pick.value = lead;
  // The preview runs over what the video holds: the part, or the whole song.
  const time = $("time");
  const upright = s.shape !== "wide";
  time.min = upright ? s.clip_from : 0;
  time.max = Math.max(Number(time.min) + 1, upright ? end : state.duration || 60);
  const t = Number(time.value);
  if (t < Number(time.min) || t > Number(time.max)) {
    time.value = time.min;
    $("time-label").textContent = plain(Number(time.min));
  }
  drawClip();
  fillOutputs();
  if (upright) askPart();
  else stopListening();
  fillParts();
}

function lineStarts() {
  return state.lines.filter(([start, text]) => start != null && text).map(([start]) => start);
}

function firstLine() {
  const starts = lineStarts();
  return starts.length ? Math.min(...starts) : 0;
}

// A dragged end lands on the nearest line start or bar line, or the song's end for the end handle,
// so the part starts and stops where a line or a bar does.
function nearestStart(t, orEnd) {
  const marks = lineStarts().concat(partMarks ? partMarks.bars : []);
  if (orEnd) marks.push(state.duration || 0);
  return marks.length ? marks.reduce((a, b) => (Math.abs(b - t) < Math.abs(a - t) ? b : a)) : t;
}

function setClip(from, to) {
  const s = state.style;
  const duration = state.duration || 0;
  s.clip_from = Math.max(0, Math.min(from, duration));
  const end = Math.min(duration, Math.max(to, s.clip_from + 1));
  s.clip_to = end >= duration ? 0 : end;
  fillClip();
  showAt(s.clip_from, 0);
}

function songLength() {
  return (state && state.duration) || (peaks && peaks.duration) || 0;
}

// The part's wave shows the part with a margin on either side (확대, the default), or the whole song
// (전체). While an end is dragged the view holds still, so the end stays under the pointer.
let clipZoom = true;
let heldView = null;
let partMarks = null; // {beats, bars}: seconds near the part, from part.describe

function clipView() {
  if (heldView) return heldView;
  const duration = songLength();
  if (!clipZoom) return [0, duration];
  const from = state.style.clip_from, to = clipEnd();
  const pad = Math.max(2, (to - from) * 0.2);
  return [Math.max(0, from - pad), Math.min(duration, to + pad)];
}

function drawClip() {
  const c = $("clip-wave");
  const duration = songLength();
  if (!c.clientWidth || !duration) return;
  const ratio = window.devicePixelRatio || 1;
  const w = (c.width = Math.round(c.clientWidth * ratio));
  const h = (c.height = Math.round(c.clientHeight * ratio));
  const g = c.getContext("2d");
  const css = getComputedStyle(document.documentElement);
  const [v0, v1] = clipView();
  const x = (t) => ((t - v0) / (v1 - v0)) * w;
  if (peaks) {
    g.fillStyle = css.getPropertyValue("--line");
    for (let px = 0; px < w; px++) {
      const t0 = v0 + (px / w) * (v1 - v0), t1 = v0 + ((px + 1) / w) * (v1 - v0);
      const i0 = Math.floor((t0 / duration) * peaks.length);
      const i1 = Math.max(i0 + 1, Math.floor((t1 / duration) * peaks.length));
      let top = 0;
      for (let i = i0; i < i1 && i < peaks.length; i++) top = Math.max(top, peaks[i] || 0);
      g.fillRect(px, h / 2 - (top * h) / 2, 1, Math.max(1, top * h));
    }
  }
  if (partMarks) {
    // Beats as ticks at the top, bar lines (whole bars from the part's start) across the wave, each
    // only when there is room to tell them apart.
    g.fillStyle = css.getPropertyValue("--muted");
    const gap = (list) => (list.length > 1 ? x(list[1]) - x(list[0]) : w);
    if (gap(partMarks.beats) >= 4 * ratio) {
      for (const t of partMarks.beats) if (t >= v0 && t <= v1) g.fillRect(Math.round(x(t)), 0, ratio, 4 * ratio);
    }
    if (gap(partMarks.bars) >= 6 * ratio) {
      g.globalAlpha = 0.45;
      for (const t of partMarks.bars) if (t >= v0 && t <= v1) g.fillRect(Math.round(x(t)), 0, ratio, h);
      g.globalAlpha = 1;
    }
  }
  g.fillStyle = css.getPropertyValue("--muted");
  for (const t of lineStarts()) if (t >= v0 && t <= v1) g.fillRect(Math.round(x(t)), h - 6 * ratio, ratio, 6 * ratio);
  const hearing = listening && listening.range;
  if (hearing) {
    g.strokeStyle = css.getPropertyValue("--ink");
    g.setLineDash([4 * ratio, 3 * ratio]);
    g.strokeRect(x(hearing.from), ratio, x(hearing.to) - x(hearing.from), h - 2 * ratio);
    g.setLineDash([]);
  }
  const a = x(state.style.clip_from), b = x(clipEnd());
  g.fillStyle = css.getPropertyValue("--accent");
  g.globalAlpha = 0.22;
  g.fillRect(a, 0, b - a, h);
  g.globalAlpha = 1;
  g.fillRect(Math.round(a), 0, 3 * ratio, h);
  g.fillRect(Math.round(b) - 3 * ratio, 0, 3 * ratio, h);
  g.fillStyle = css.getPropertyValue("--ink");
  g.fillRect(Math.round(x(hearing ? listening.at : Number($("time").value))), 0, ratio, h);
}

// The handles at the part's two ends are dragged; a press inside the part moves the preview there.
function bindClip() {
  const c = $("clip-wave");
  let held = null;
  const timeAt = (e) => {
    const [v0, v1] = clipView();
    return Math.min(songLength(), Math.max(0, v0 + (e.offsetX / c.clientWidth) * (v1 - v0)));
  };
  const handle = (e) => {
    const [v0, v1] = clipView();
    const px = (t) => ((t - v0) / (v1 - v0)) * c.clientWidth;
    const a = Math.abs(px(state.style.clip_from) - e.offsetX);
    const b = Math.abs(px(clipEnd()) - e.offsetX);
    if (Math.min(a, b) > 8) return null;
    return a < b ? "from" : "to";
  };
  c.addEventListener("pointermove", (e) => {
    if (!songLength()) return;
    if (!held) {
      c.style.cursor = handle(e) ? "ew-resize" : "";
      return;
    }
    const s = state.style;
    const t = nearestStart(timeAt(e), held === "to");
    if (held === "from" && t < clipEnd() - 0.5) s.clip_from = t;
    if (held === "to" && t > s.clip_from + 0.5) s.clip_to = t >= state.duration ? 0 : t;
    fillClip();
  });
  c.addEventListener("pointerdown", (e) => {
    if (!songLength()) return;
    held = handle(e);
    if (held) {
      heldView = clipView();
      c.setPointerCapture(e.pointerId);
      return;
    }
    const t = timeAt(e);
    if (t >= state.style.clip_from && t <= clipEnd()) showAt(t, 0);
  });
  const release = () => {
    if (!held) return;
    const moved = held;
    held = null;
    heldView = null;
    showAt(state.style.clip_from, 0);
    scheduleSync(0);
    relisten(moved);
  };
  c.addEventListener("pointerup", release);
  c.addEventListener("pointercancel", release);
  new ResizeObserver(drawClip).observe(c);
  $("clip-zoom").addEventListener("click", () => {
    clipZoom = !clipZoom;
    $("clip-zoom").textContent = clipZoom ? "전체" : "확대";
    $("clip-zoom").setAttribute("aria-pressed", String(clipZoom));
    drawClip();
  });
}

// 구간 듣기 plays the part on repeat until it is pressed again, joined as the render joins it: with
// "끝을 처음과 이어지게" on, the end's last loop_blend seconds cross into the sound just before the
// start (seam.js); with it off the end jumps to the start, as a Short without the blend repeats. The
// loop lead is not played. The song is decoded once at full rate for this (about 85 MB for four
// minutes of stereo); a format the browser cannot decode falls back to a plain jump on the player.
let decoded = null;
let listening = null;
let audioCtx = null;
const SEAM_LEAD = 2; // seconds before the end the loop restarts at after the end moves

async function songAudio() {
  const src = $("player").src;
  if (decoded && decoded.src === src) return decoded.buffer;
  audioCtx ||= new AudioContext();
  const data = await (await fetch(src)).arrayBuffer();
  decoded = { src, buffer: await audioCtx.decodeAudioData(data) };
  return decoded.buffer;
}

function stopListening() {
  const was = listening;
  if (!was) return;
  listening = null;
  if (was.node) {
    was.node.stop();
    was.node.disconnect();
  } else {
    $("player").pause();
  }
  $("clip-play").textContent = "▶ 구간 듣기";
  $("clip-play").setAttribute("aria-pressed", "false");
  if (was.onstop) was.onstop();
}

// `range` ({from, to}) plays a kept part instead of the part being edited; moving the part's ends
// does not touch it.
async function listen(offset = 0, onstop = null, range = null) {
  if (!state.has_audio) { toast("노래 파일이 없습니다. 노래·표지 단계에서 넣습니다."); return; }
  if (listening) {
    onstop ||= listening.onstop;
    listening.onstop = null;
    stopListening();
  }
  const p = $("player");
  p.pause();
  const from = range ? range.from : state.style.clip_from, to = range ? range.to : clipEnd();
  const mine = { from, length: to - from, onstop, node: null, shown: 0, range, at: from };
  listening = mine;
  $("clip-play").textContent = "■ 멈추기";
  $("clip-play").setAttribute("aria-pressed", "true");
  let song = null;
  try { song = await songAudio(); } catch (e) { song = null; }
  if (listening !== mine) return;
  if (!song) {
    p.currentTime = from + Math.min(Math.max(0, offset), mine.length);
    p.play();
    const watch = () => {
      if (listening !== mine) return;
      if (p.paused) { stopListening(); return; }
      if (p.currentTime >= to) p.currentTime = from;
      mine.at = p.currentTime;
      if (range) drawClip();
      requestAnimationFrame(watch);
    };
    requestAnimationFrame(watch);
    return;
  }
  const blend = state.style.loop ? Math.max(MIN_BLEND, state.style.loop_blend) : 0;
  const channels = [...Array(song.numberOfChannels).keys()].map((c) => song.getChannelData(c));
  const pass = seamLoop(channels, song.sampleRate, from, to, blend);
  const buffer = audioCtx.createBuffer(pass.length, pass[0].length, song.sampleRate);
  pass.forEach((data, c) => buffer.copyToChannel(data, c));
  await audioCtx.resume();
  if (listening !== mine) return;
  const node = audioCtx.createBufferSource();
  node.buffer = buffer;
  node.loop = true;
  node.connect(audioCtx.destination);
  const at = Math.min(Math.max(0, offset), Math.max(0, buffer.duration - 0.05));
  node.start(0, at);
  mine.node = node;
  mine.length = buffer.duration;
  mine.began = audioCtx.currentTime - at;
  const tick = () => {
    if (listening !== mine) return;
    const t = mine.from + ((audioCtx.currentTime - mine.began) % mine.length);
    mine.at = t;
    if (range) {
      drawClip();
      requestAnimationFrame(tick);
      return;
    }
    $("time").value = t;
    drawClip();
    if (performance.now() - mine.shown > 1000 && !document.hidden) {
      mine.shown = performance.now();
      showAt(t, 0);
    }
    requestAnimationFrame(tick);
  };
  requestAnimationFrame(tick);
}

function playClip() {
  if (listening) stopListening();
  else listen(0);
}

// After an end moves while the part plays, it plays again with the new end: from the start when the
// start moved, from SEAM_LEAD seconds before the end when the end moved, so the new seam is heard.
function relisten(end) {
  if (!listening || listening.range) return;
  listen(end === "to" ? clipEnd() - state.style.clip_from - SEAM_LEAD : 0);
}

// The part's line under the wave: length in seconds and bars, its first and last sung lines, and a
// mark for an end that falls while a line sounds (part.describe on the server, which also moves
// the ends). Requests run one at a time, so quick presses move the ends one step each.
let partQueue = Promise.resolve();
let partTimer = null;

function askPart() {
  clearTimeout(partTimer);
  partTimer = setTimeout(() => movePart("", 0, "beat"), 250);
}

function movePart(end, by, unit) {
  partQueue = partQueue.then(async () => {
    if (!state || state.style.shape === "wide") return;
    const s = state.style;
    const q = new URLSearchParams({ from: s.clip_from, to: clipEnd(), end, by, unit });
    try {
      const res = await api(`/api/part?${q}`, { method: "POST", body: JSON.stringify(payload()) });
      const info = await res.json();
      const same = () => Math.abs(info.from - s.clip_from) < 1e-3 && Math.abs(info.to - clipEnd()) < 1e-3;
      if (by && !same()) {
        setClip(info.from, info.to);
        scheduleSync(0);
        relisten(end);
      }
      if (same()) showPart(info);
    } catch (e) {
      toast(e.message);
    }
  });
  return partQueue;
}

function showPart(info) {
  partMarks = info.marks || null;
  drawClip();
  const bits = [`${info.seconds.toFixed(1)}초`];
  if (info.grid) bits.push(info.beats ? `${info.bars}마디 ${info.beats}박` : `${info.bars}마디`);
  if (info.first) {
    bits.push(info.first.line === info.last.line ? info.first.text : `${info.first.text} … ${info.last.text}`);
  }
  const box = $("clip-info");
  box.replaceChildren(bits.join(" · "));
  for (const hit of info.inside) {
    const warn = document.createElement("span");
    warn.className = "warn";
    warn.textContent = `${hit.end === "from" ? "시작" : "끝"}이 '${hit.text}' 줄을 부르는 중에 걸립니다.`;
    box.append(warn);
  }
  for (const b of document.querySelectorAll(".part-nudge button")) {
    const sign = b.dataset.by === "1" ? "+" : "−";
    const unit = b.dataset.unit === "bar" ? (info.grid ? "마디" : "줄") : (info.grid ? "박" : "0.1초");
    b.textContent = sign + unit;
  }
}

// Kept parts (후보): the part saved under a name to compare later. A press on one plays it on
// repeat without changing the part; 구간으로 makes it the part; × removes it. They are saved with the
// video, in project.json.
function nextPartName() {
  const taken = new Set((state.parts || []).map((x) => x.name));
  for (let round = 1; ; round++) {
    for (const letter of "ABCDEFGHIJKLMNOPQRSTUVWXYZ") {
      const name = round === 1 ? letter : `${letter}${round}`;
      if (!taken.has(name)) return name;
    }
  }
}

// The line heard at the part's start: the one still on at the cut (an empty entry ends a line), or
// else the first to start inside the part.
function firstLineIn(from, to) {
  const timed = state.lines.filter(([t]) => t != null).sort((a, b) => a[0] - b[0]);
  const on = timed.filter(([t]) => t <= from + 0.05).pop();
  if (on && on[1]) return on[1];
  const next = timed.find(([t, text]) => text && t > from + 0.05 && t < to);
  return next ? next[1] : "";
}

function fillParts() {
  const list = $("parts");
  const parts = state.parts || [];
  const hearing = listening && listening.range;
  list.replaceChildren(...parts.map((item) => {
    const li = document.createElement("li");
    const play = document.createElement("button");
    play.type = "button";
    play.className = "quiet small part-play";
    const words = firstLineIn(item.from, item.to);
    play.textContent = `▶ ${item.name}  ${clock(item.from)} – ${clock(item.to)} · ${(item.to - item.from).toFixed(1)}초${words ? ` · ${words}` : ""}`;
    play.setAttribute("aria-pressed", String(!!hearing && hearing.name === item.name));
    play.addEventListener("click", () => hearPart(item));
    const use = document.createElement("button");
    use.type = "button";
    use.className = "quiet small";
    use.textContent = "구간으로";
    use.addEventListener("click", () => usePart(item));
    const drop = document.createElement("button");
    drop.type = "button";
    drop.className = "quiet small";
    drop.textContent = "×";
    drop.setAttribute("aria-label", `${item.name} 지우기`);
    drop.addEventListener("click", () => dropPart(item));
    li.append(play, use, drop);
    return li;
  }));
  list.hidden = !parts.length;
  $("part-name").placeholder = `후보 이름 (비우면 ${nextPartName()})`;
}

function savePart() {
  const name = $("part-name").value.trim().slice(0, 40) || nextPartName();
  const item = { name, from: Math.round(state.style.clip_from * 1000) / 1000, to: Math.round(clipEnd() * 1000) / 1000 };
  state.parts = (state.parts || []).filter((x) => x.name !== name).concat([item]);
  $("part-name").value = "";
  fillParts();
  scheduleSync(0);
}

function hearPart(item) {
  const again = listening && listening.range && listening.range.name === item.name;
  stopListening();
  if (!again) listen(0, () => fillParts(), { ...item });
  fillParts();
  drawClip();
}

function usePart(item) {
  const hearing = listening && listening.range;
  setClip(item.from, item.to);
  scheduleSync(0);
  if (hearing) {
    stopListening();
    listen(0);
  }
  fillParts();
}

function dropPart(item) {
  if (listening && listening.range && listening.range.name === item.name) stopListening();
  state.parts = (state.parts || []).filter((x) => x !== item);
  fillParts();
  scheduleSync(0);
}

// 반복 구간 찾기: parts a whole number of bars long, best first. A press on one makes it the part and
// plays it on repeat, as a Short is watched; a second press stops it.
let looping = null;

function playLoop(item, button) {
  const again = looping === item && listening;
  stopListening();
  if (again) return;
  if (!state.has_audio) { toast("노래 파일이 없습니다. 노래·표지 단계에서 넣습니다."); return; }
  setClip(item.from, item.to);
  state.style.loop = true;
  fillClip();
  scheduleSync(0);
  looping = item;
  button.setAttribute("aria-pressed", "true");
  listen(0, () => { looping = null; button.setAttribute("aria-pressed", "false"); });
}

function showSections(found) {
  const list = $("sections");
  const plain = (t) => clock(t).replace(/\.\d+$/, "");
  list.replaceChildren(...found.map((item) => {
    const li = document.createElement("li");
    const b = document.createElement("button");
    b.className = "quiet small";
    b.textContent = `${plain(item.from)} – ${plain(item.to)} (${Math.round(item.to - item.from)}초, ${item.bars}마디) ${item.text}`;
    b.addEventListener("click", () => playLoop(item, b));
    li.append(b);
    return li;
  }));
  list.hidden = !found.length;
}

function swatchColour(b) {
  return b.dataset.colour === "band" ? state.style.band : b.dataset.colour;
}

function fillBars() {
  const s = state.style;
  $("bars").checked = s.bars;
  $("bars-options").hidden = !s.bars;
  $("bars_colour").value = s.bars_colour;
  $("bars_height").value = s.bars_height;
  $("bars_top").value = s.bars_top;
  $("bars_bottom").value = s.bars_bottom;
  $("bars_size").value = s.bars_size;
  $("hook").value = s.hook;
  $("hook_hi").value = s.hook_hi;
  $("hook-hi-row").hidden = !s.hook;
  for (const b of document.querySelectorAll("#bars-swatches button")) {
    b.style.background = swatchColour(b);
    b.setAttribute("aria-pressed", String(swatchColour(b).toLowerCase() === s.bars_colour.toLowerCase()));
  }
  fillAdvanced();
}

// 고급: each row shows only where its key does something.
function fillAdvanced() {
  const s = state.style;
  for (const key of ["case_haze", "disc_glow", "disc_rainbow", "disc_shake", "loop_blend", "crop_top"]) $(key).value = s[key];
  $("case_haze").disabled = s.layout !== "case";
  $("disc-fx").hidden = s.upright_look !== "disc";
  $("loop-blend-row").hidden = !s.loop;
  $("crop-top-row").hidden = !s.bars;
}

// The text over a video has its own colours and place; the cover's own look keys do not apply.
function fillVideo() {
  const s = state.style;
  $("video-panel").hidden = !state.has_video;
  $("video_letter").checked = s.highlight === "letter";
  for (const key of ["video_ink", "video_lit", "video_edge", "video_band", "video_band_alpha", "video_text", "video_offset", "video_end"]) $(key).value = s[key];
  $("video-band-alpha-row").hidden = s.video_band === "none";
  $("video_sound").checked = s.video_sound;
}

function fillKaraoke() {
  const s = state.style;
  $("upright_disc").checked = s.upright_look === "disc";
  $("disc_wear").checked = s.disc_wear === "worn";
  $("disc-wear-row").hidden = s.upright_look !== "disc";
  $("letter_highlight").checked = s.highlight === "letter";
  fillAdvanced();
}

const RATIOS = { wide: "16 / 9", tall: "9 / 16", square: "1 / 1", portrait: "4 / 5" };
const SHAPE_NAMES = { wide: "16:9", tall: "9:16 쇼츠", square: "1:1", portrait: "4:5" };

function fillLook() {
  const s = state.style;
  for (const r of document.querySelectorAll('input[name="layout"]')) r.checked = r.value === s.layout;
  for (const r of document.querySelectorAll('input[name="tone"]')) r.checked = r.value === s.tone;
  for (const r of document.querySelectorAll('input[name="shape"]')) r.checked = r.value === s.shape;
  document.body.classList.toggle("upright", s.shape !== "wide");
  document.body.style.setProperty("--ratio", RATIOS[s.shape] || RATIOS.wide);
  fillClip();
  fillBars();
  fillKaraoke();
  fillVideo();
  $("spin").checked = s.spin > 0;
  $("show_cd").checked = s.show_cd;
  $("spin").disabled = !s.show_cd || s.layout === "disc";
  $("tilt").value = s.tilt;
  $("tilt-label").textContent = s.tilt;
  $("show_cd").disabled = s.layout === "disc";
  // The player look has its own title, bar and no floor: these do nothing there.
  for (const id of ["tilt", "floor", "show_title", "bar", "band"]) $(id).disabled = s.layout === "player";
  $("player-fields").hidden = s.layout !== "player";
  $("floor").value = s.floor;
  $("reflection").checked = s.reflection;
  $("reflection").disabled = s.layout !== "case";
  $("band").value = s.band;
  $("blur").value = s.blur;
  $("dim").value = s.dim;
  $("vignette").value = s.vignette;
  $("lyric_colour").value = s.lyric_colour;
  $("lyric_edge").value = s.lyric_edge;
  $("lyric_edge_colour").value = s.lyric_edge_colour;
  $("lyric-edge-colour-row").hidden = s.lyric_edge === "none";
  $("show_title").checked = s.show_title;
  $("intro").value = String(s.intro);
  $("bar").checked = s.bar;
  $("fade").checked = s.fade;
  for (const key of ["opening", "opening_hold", "drift", "band_quick"]) $(key).checked = s[key];
  $("interlude").value = s.interlude;
  $("interlude_ink").value = s.interlude_ink;
  $("interlude-ink-row").hidden = !["ridges", "brush"].includes(s.interlude);
  $("outro_title").value = s.outro_title ? String(s.outro_title) : "";
  $("outro_gap").value = String(s.outro_gap);
  $("outro-gap-row").hidden = !s.outro_title;
  $("title-image-clear").hidden = !state.has_title_image;
  $("height").value = String(s.height);
  $("fps").value = String(s.fps);
  $("lead").value = String(s.lead);
  $("tail").value = String(s.tail);
  drawAnim();
  fillPlaces();
  const select = $("font");
  if (![...select.options].some((o) => o.value === s.font)) {
    const o = new Option(s.font.split(/[\\/]/).pop(), s.font);
    select.add(o);
  }
  select.value = s.font;
  sumDeco();
}

// The videos made from the song, one row each, when there is more than one: picking a row makes it
// the one the whole page works on. The current row follows the part as it is dragged.
function fillOutputs() {
  const list = $("outputs");
  const rows = state.outputs || [];
  const focused = list.contains(document.activeElement);
  const plain = (t) => clock(t).replace(/\.\d+$/, "");
  list.hidden = rows.length < 2;
  list.replaceChildren();
  for (const o of rows) {
    const current = o.id === state.current;
    const [from, to] = current ? [state.style.clip_from, state.style.clip_to] : (o.clip || [0, 0]);
    const part = o.shape === "wide" ? "" : ` ${plain(from)}-${plain(to || songLength())}`;
    const b = document.createElement("button");
    b.className = "quiet";
    b.setAttribute("aria-current", String(current));
    b.append(`${SHAPE_NAMES[o.shape] || o.shape}${part}`);
    const file = document.createElement("span");
    file.className = "note";
    file.textContent = file.title = o.file;
    b.append(file);
    b.addEventListener("click", () => switchOutput({ use: o.id }));
    const li = document.createElement("li");
    li.append(b);
    list.append(li);
    if (focused && current) b.focus();
  }
}

// The file names follow the title, which the server puts into them.
async function refreshOutputs() {
  if (!state || (state.outputs || []).length < 2) return;
  try {
    const saved = await (await api("/api/state", { method: "POST", body: JSON.stringify(payload()) })).json();
    state.outputs = saved.outputs;
    fillOutputs();
  } catch (e) { toast(e.message); }
}

async function switchOutput(choice) {
  clearTimeout(syncTimer);
  try {
    const body = JSON.stringify({ ...payload(), ...choice });
    state = await (await api("/api/choose-output", { method: "POST", body })).json();
  } catch (e) {
    toast(e.message, 6000);
    fillLook();
    return;
  }
  fillLook();
  // A new upright video starts on the hook: with no part chosen yet, 30 s from the first sung line.
  const s = state.style;
  if (s.shape !== "wide" && !s.clip_from && !s.clip_to) setClip(firstLine(), firstLine() + 30);
  scheduleSync(0);
}

// The folder's last two parts fit the footer; the whole path is in the tooltip.
function showOutput() {
  const parts = (state.output || "").split(/[\\/]/).filter(Boolean);
  $("out-path").textContent = parts.slice(-2).join("\\");
  $("out-path").title = state.output || "";
  $("out-default").hidden = state.output_default !== false;
}

async function chooseOutput(body) {
  try {
    const s = await (await api("/api/output", { method: "POST", body: JSON.stringify(body) })).json();
    state.output = s.output;
    state.output_default = s.output_default;
    showOutput();
  } catch (e) { toast(e.message, 6000); }
}

async function saveTiming(fmt) {
  try {
    const saved = await (await api(`/api/save-timing?fmt=${fmt}`, { method: "POST" })).json();
    toast(`저장했습니다: ${saved.path}`, 8000, { label: "폴더 열기", run: () => api("/api/open", { method: "POST" }) });
  } catch (e) { toast(e.message, 6000); }
}

function fillAll() {
  $("version").textContent = state.version ? `v${state.version}` : "";
  $("title").value = state.title;
  $("artist").value = state.artist;
  $("album").value = state.album || "";
  $("released").value = state.released || "";
  $("clean_tags").checked = state.clean_tags !== false;
  // In a project folder of the user's, starting over or the demo would replace that project.
  $("new").hidden = $("demo").hidden = Boolean(state.own_folder);
  $("audio-name").textContent = state.has_audio ? `길이 ${clock(state.duration).replace(/\.\d+$/, "")}` : "없음";
  $("art-name").textContent = state.has_art ? "표지 있음" : "없음";
  updateStatus();
  showOutput();
  if (state.has_audio) $("player").src = `/media/audio?v=${Date.now()}`;
  else {
    $("player").removeAttribute("src");
    $("player").load();
  }
  loadWave();
  $("time").max = Math.max(1, state.duration || 60);
  fillLook();
  drawLines();
  scheduleSync(0);
}

function drawLines() {
  drawWave();
  const holder = $("lines");
  holder.innerHTML = state.lines.length ? "" : '<p class="note lines-empty">가사를 넣으면 줄이 여기에 나옵니다.</p>';
  state.lines.forEach(([t, text], i) => {
    const row = document.createElement("div");
    row.className = "line";
    if (i === tapIndex) row.classList.add("next");
    if (diff[i] != null) row.classList.add("differs");
    if (notes[i]) row.classList.add("doubt");
    row.innerHTML = `
      <span class="n">${i + 1}</span>
      <input class="t" type="text" value="${clockTenth(t)}" placeholder="0:00.0" aria-label="${i + 1}번째 줄 시작">
      <input class="x" type="text" aria-label="${i + 1}번째 줄 가사">
      <span class="nudge">
        <button class="quiet" data-a="minus" title="0.1초 빠르게">−0.1</button>
        <button class="quiet" data-a="plus" title="0.1초 늦게">+0.1</button>
        <button class="quiet" data-a="play" title="이 줄부터 듣기">▶</button>
      </span>
      <button class="quiet" data-a="del" title="이 줄 지우기">✕</button>`;
    row.querySelector(".x").value = text;
    if (i === checkAt) row.classList.add("checking");
    if (heard[i]) row.title = `들린 글자: ${heard[i]}`;
    if (diff[i] != null) {
      const mine = document.createElement("div");
      mine.className = "mine";
      mine.textContent = diff[i] ? `내 가사: ${diff[i]}` : "내 가사에 없는 줄";
      if (diff[i]) {
        const use = document.createElement("button");
        use.className = "quiet";
        use.textContent = "내 가사로";
        use.onclick = () => { state.lines[i][1] = diff[i]; diff[i] = null; drawLines(); scheduleSync(); };
        mine.append(" ", use);
      }
      row.appendChild(mine);
    }
    const box = row.querySelector(".t");
    const bad = () => box.value.trim() !== "" && parseClock(box.value) == null;
    box.addEventListener("input", () => box.classList.toggle("invalid", bad()));
    box.addEventListener("change", () => {
      if (bad()) {
        box.classList.add("invalid");
        toast("시간 형식: 10, 10.5, 1:05, 1:05.3");
        return;
      }
      state.lines[i][0] = box.value.trim() === "" ? null : parseClock(box.value);
      box.value = clockTenth(state.lines[i][0]);
      settle(i, row);
      updateCheck();
      scheduleSync();
    });
    row.querySelector(".x").addEventListener("change", (e) => { state.lines[i][1] = e.target.value; scheduleSync(); });
    row.addEventListener("click", (e) => {
      const a = e.target.dataset && e.target.dataset.a;
      if (!a) {
        if (!e.target.closest(".mine")) goLine(i);
        return;
      }
      if (a === "minus" || a === "plus") {
        if (state.lines[i][0] == null) return;
        state.lines[i][0] = Math.max(0, Math.round((state.lines[i][0] + (a === "plus" ? 0.1 : -0.1)) * 100) / 100);
        row.querySelector(".t").value = clockTenth(state.lines[i][0]);
        row.querySelector(".t").classList.remove("invalid");
        settle(i, row);
        showAt(state.lines[i][0] + 0.3);
      } else if (a === "play") {
        const p = $("player");
        p.currentTime = Math.max(0, (state.lines[i][0] || 0) - 1);
        p.play();
      } else if (a === "del") {
        const [gone] = state.lines.splice(i, 1);
        const [goneDiff] = diff.splice(i, 1);
        notes = {};
        heard = {};
        showCheck();
        drawLines();
        scheduleSync();
        toast("줄을 지웠습니다.", 6000, {
          label: "되돌리기",
          run: () => {
            state.lines.splice(i, 0, gone);
            if (diff.length >= i) diff.splice(i, 0, goneDiff);
            drawLines();
            scheduleSync();
          },
        });
      }
    });
    holder.appendChild(row);
  });
  markFits();
  markNow(Number($("time").value));
  const next = holder.querySelector(".line.next");
  if (next) next.scrollIntoView({ block: "center", behavior: "smooth" });
}

function fitKind(i) {
  const f = fits[i];
  if (!f || !state.lines[i] || !state.lines[i][1]) return "";
  return f[1] > 1 ? "wrap" : f[0] < 1 ? "shrink" : "";
}

// Lines too wide for the lyric panel are drawn smaller, or on two rows; the list says which.
function markFits() {
  $("lines").querySelectorAll(".line").forEach((row, i) => {
    const kind = fitKind(i);
    if (kind) row.dataset.fit = kind; else delete row.dataset.fit;
    const box = row.querySelector(".x");
    if (box) box.title = kind === "wrap" ? "영상에서 두 줄로 나뉩니다." : kind === "shrink" ? "영상에서 글자가 작게 표시됩니다." : "";
  });
  updateCheck();
}

function updateCheck() {
  const timed = state.lines.filter(([t]) => t != null).length;
  const long = state.lines.filter((_, i) => fitKind(i)).length;
  const note = long ? ` · 긴 줄 ${long}개 (영상에서 작게 또는 두 줄로 표시)` : "";
  $("check").textContent = state.lines.length ? `시간 입력됨: ${timed} / ${state.lines.length}줄${note}` : "";
  updateStatus();
}

// A finished step shows a check in place of its number; 꾸미기 and 만들기 have nothing to finish.
function updateStatus() {
  const count = state.lines.length;
  const timed = state.lines.filter(([t]) => t != null).length;
  const done = { files: state.has_audio && state.has_art, lyrics: count > 0, timing: count > 0 && timed === count };
  for (const [key, ok] of Object.entries(done)) {
    const n = $(`n-${key}`);
    n.textContent = ok ? "✓" : String(GROUPS.indexOf(key) + 1);
    n.classList.toggle("done", ok);
  }
  showNeeds();
}

// What a step's main button still needs and the step that gives it, or null.
function missing(art) {
  if (!state.has_audio || (art && !state.has_art)) {
    return { text: art ? "노래와 표지가 필요합니다" : "노래 파일이 필요합니다", group: "files" };
  }
  if (!state.lines.some(([, x]) => x)) return { text: "가사가 필요합니다", group: "lyrics" };
  return null;
}

// A button that cannot work yet is greyed with one line under it naming what is missing.
function showNeeds() {
  for (const box of document.querySelectorAll(".needs")) {
    const need = missing(box.dataset.needs === "make");
    box.hidden = !need;
    if (!need) continue;
    const go = document.createElement("button");
    go.className = "link";
    go.textContent = `${GROUPS.indexOf(need.group) + 1} ${$(`tab-${need.group}`).lastElementChild.textContent}`;
    go.addEventListener("click", () => openGroup(need.group));
    box.replaceChildren(`${need.text}: `, go);
  }
  $("make").disabled = !$("progress").hidden || !!missing(true);
  $("clip-make").disabled = !state.has_audio || !state.has_art;
  $("auto-start").disabled = !$("auto-stop").hidden || !!missing(false);
  $("tap-start").disabled = !!missing(false);
  $("empty-pick").textContent = state.has_audio ? "앨범 표지 고르기" : "노래 파일 고르기";
}

// The first line on screen, so a preview opens on lyrics and not on the empty start of the song.
function firstLine() {
  const times = state.lines.map(([t]) => t).filter((t) => t != null);
  return times.length ? Math.min(...times) + 0.3 : 0;
}

function lineAt(t) {
  let at = -1;
  state.lines.forEach(([start], i) => {
    if (start != null && start <= t && (at < 0 || start >= state.lines[at][0])) at = i;
  });
  return at;
}

function markNow(t) {
  const at = lineAt(t);
  const rows = $("lines").children;
  for (let i = 0; i < rows.length; i++) rows[i].classList.toggle("now", i === at);
  const row = rows[at];
  if (row && !$("player").paused && !$("lines").contains(document.activeElement)) {
    row.scrollIntoView({ block: "nearest" });
  }
}

// Lines automatic timing was unsure of, in order; a line whose time is changed by hand is settled.
function checkLines() {
  return Object.keys(notes).map(Number).sort((a, b) => a - b);
}

function showCheck() {
  const list = checkLines();
  $("check-bar").hidden = !list.length;
  if (!list.length) { checkAt = -1; return; }
  if (!list.includes(checkAt)) checkAt = list[0];
  $("check-count").textContent = `확인할 줄 ${list.length}`;
  $("check-why").textContent = `${checkAt + 1} · ${notes[checkAt]}`;
  $("check-at").textContent = `${list.indexOf(checkAt) + 1}/${list.length}`;
}

function moveCheck(step) {
  const list = checkLines();
  if (!list.length) return;
  const at = list.indexOf(checkAt);
  checkAt = list[(at + step + list.length) % list.length];
  for (const row of document.querySelectorAll(".line.checking")) row.classList.remove("checking");
  const row = $("lines").children[checkAt];
  row.classList.add("checking");
  row.scrollIntoView({ block: "nearest" });
  showCheck();
  drawWave();
  goLine(checkAt);
}

function settle(i, row) {
  if (!notes[i]) return;
  delete notes[i];
  row.classList.remove("doubt", "checking");
  showCheck();
}

function goLine(i) {
  const start = state.lines[i][0];
  if (start == null || tapIndex >= 0) return;
  const p = $("player");
  if (!p.paused) p.currentTime = start;
  showAt(start + 0.3, 0);
}

function showAt(t, delay = 150) {
  $("time").value = t;
  $("time-label").textContent = clock(t).replace(/\.\d+$/, "");
  markNow(t);
  drawWave();
  drawClip();
  scheduleSync(delay);
}

// Decoded at 8 kHz in one channel: a four-minute song takes about 8 MB while it is read, then only
// the slices are kept.
async function loadWave() {
  peaks = null;
  drawWave();
  if (!state.has_audio) return;
  try {
    const data = await (await fetch(`/media/audio?v=${Date.now()}`)).arrayBuffer();
    const song = await new OfflineAudioContext(1, 1, 8000).decodeAudioData(data);
    const samples = song.getChannelData(0);
    const step = Math.max(1, Math.floor(samples.length / PEAK_SLICES));
    peaks = new Float32Array(Math.ceil(samples.length / step));
    for (let k = 0; k < peaks.length; k++) {
      let top = 0;
      for (let j = k * step, end = Math.min(samples.length, j + step); j < end; j++) top = Math.max(top, Math.abs(samples[j]));
      peaks[k] = top;
    }
    peaks.duration = song.duration;
  } catch (e) {
    peaks = null; // a format the browser cannot decode: the list works without the strip
  }
  drawWave();
  drawClip();
}

// On the strip a line's mark can be dragged to a new start; anywhere else a press moves the preview.
// A dragged line stays between its neighbours, so the order of the lines never changes.
function markNear(x, width) {
  let best = -1, gap = 6;
  state.lines.forEach(([t, text], i) => {
    if (t == null || !text) return;
    const d = Math.abs((t / peaks.duration) * width - x);
    if (d <= gap) { best = i; gap = d; }
  });
  return best;
}

function bindWave() {
  const wave = $("wave");
  // A mark only moves once the pointer has gone 3 px, so a plain press never shifts a time by rounding.
  let held = -1, downX = 0, from = null;
  const timeAt = (e) => Math.min(peaks.duration, Math.max(0, (e.offsetX / wave.clientWidth) * peaks.duration));
  wave.addEventListener("pointermove", (e) => {
    if (!peaks) return;
    if (held < 0) {
      wave.style.cursor = markNear(e.offsetX, wave.clientWidth) >= 0 ? "ew-resize" : "";
      return;
    }
    if (from === null && Math.abs(e.offsetX - downX) < 3) return;
    from ??= state.lines[held][0];
    const before = state.lines.slice(0, held).findLast(([t]) => t != null);
    const after = state.lines.slice(held + 1).find(([t]) => t != null);
    const low = before ? before[0] + 0.1 : 0;
    const high = after ? after[0] - 0.1 : peaks.duration;
    const t = Math.round(Math.min(high, Math.max(low, timeAt(e))) * 10) / 10;
    state.lines[held][0] = t;
    $("lines").children[held].querySelector(".t").value = clockTenth(t);
    drawWave();
  });
  wave.addEventListener("pointerdown", (e) => {
    if (!peaks) return;
    held = markNear(e.offsetX, wave.clientWidth);
    if (held >= 0) {
      downX = e.offsetX;
      from = null;
      wave.setPointerCapture(e.pointerId);
      return;
    }
    const t = timeAt(e);
    const p = $("player");
    if (!p.paused) p.currentTime = t;
    showAt(t, 0);
  });
  const release = () => {
    if (held < 0) return;
    const i = held, t = state.lines[i][0];
    held = -1;
    if (from === null || t === from) {
      const p = $("player");
      if (!p.paused) p.currentTime = t;
      showAt(t, 0);
      return;
    }
    settle(i, $("lines").children[i]);
    updateCheck();
    showAt(t + 0.3);
  };
  wave.addEventListener("pointerup", release);
  wave.addEventListener("pointercancel", release);
}

function drawWave() {
  const wave = $("wave");
  wave.hidden = !peaks;
  if (!peaks || !wave.clientWidth) return;
  const ratio = window.devicePixelRatio || 1;
  const w = (wave.width = Math.round(wave.clientWidth * ratio));
  const h = (wave.height = Math.round(wave.clientHeight * ratio));
  const g = wave.getContext("2d");
  const css = getComputedStyle(document.documentElement);
  const x = (t) => (t / peaks.duration) * w;
  g.fillStyle = css.getPropertyValue("--line");
  for (let px = 0; px < w; px++) {
    const top = peaks[Math.floor((px / w) * peaks.length)] || 0;
    g.fillRect(px, h / 2 - (top * h) / 2, 1, Math.max(1, top * h));
  }
  g.font = `${11 * ratio}px sans-serif`;
  state.lines.forEach(([t, text], i) => {
    if (t == null || !text) return;
    g.fillStyle = css.getPropertyValue(i === checkAt ? "--warn" : notes[i] ? "--warn" : "--muted");
    g.globalAlpha = i === checkAt || !notes[i] ? 1 : 0.6;
    g.fillRect(Math.round(x(t)), 0, ratio, h);
    g.fillText(String(i + 1), x(t) + 3 * ratio, 12 * ratio);
  });
  g.globalAlpha = 1;
  g.fillStyle = css.getPropertyValue("--accent");
  g.fillRect(Math.round(x(Number($("time").value))), 0, 2 * ratio, h);
}

// While the song plays the still follows it about once a second; a pause or a seek shows that moment.
let follow = null;
function followPlayer() {
  const p = $("player");
  clearInterval(follow);
  follow = null;
  if (!p.paused) {
    follow = setInterval(() => {
      if (!dragging && !document.hidden) showAt(p.currentTime, 0);
    }, 1000);
  }
  showAt(p.currentTime, 0);
}

function togglePlay() {
  const p = $("player");
  if (!state.has_audio) { toast("노래 파일이 없습니다. 노래·표지 단계에서 넣습니다."); return; }
  if (listening) { stopListening(); return; }
  if (p.paused) p.play(); else p.pause();
}

function seekBy(seconds) {
  const p = $("player");
  if (!state.has_audio) return;
  p.currentTime = Math.min(Math.max(0, p.currentTime + seconds), p.duration || state.duration || 0);
}

const TEXT_FIELDS = 'input:not([type]), input[type="text"], input[type="number"], textarea, select, [contenteditable]';

// , and . move the part's start a beat back or on, [ and ] its end; with Shift, a bar.
const PART_KEYS = { Comma: ["from", -1], Period: ["from", 1], BracketLeft: ["to", -1], BracketRight: ["to", 1] };

// Space and the arrows drive the song unless the key belongs to the focused control: a text field,
// a slider, the audio element, or a button reached with the keyboard.
function shortcut(e) {
  if (e.ctrlKey || e.altKey || e.metaKey || $("crop").open) return;
  const el = document.activeElement;
  if (el && (el.matches(TEXT_FIELDS) || el.tagName === "AUDIO")) return;
  if (e.code === "Space") {
    if (el && el !== document.body && el.matches(":focus-visible")) return;
    if (e.repeat) { e.preventDefault(); return; }
    e.preventDefault();
    if (el && el !== document.body) el.blur();
    togglePlay();
  } else if (PART_KEYS[e.code] && $("clip-wave").offsetParent && state.style.shape !== "wide") {
    if (e.repeat) { e.preventDefault(); return; }
    e.preventDefault();
    const [end, by] = PART_KEYS[e.code];
    movePart(end, by, e.shiftKey ? "bar" : "beat");
  } else if (e.code === "ArrowLeft" || e.code === "ArrowRight") {
    if (el && el.matches('input[type="range"], input[type="radio"]')) return;
    e.preventDefault();
    seekBy(e.code === "ArrowLeft" ? -5 : 5);
  }
}

const KINDS = {
  audio: [".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac"],
  art: [".png", ".jpg", ".jpeg", ".webp", ".bmp"],
  anim: [".gif", ".png", ".jpg", ".jpeg", ".webp"],
  timing: [".srt", ".lrc", ".vtt"],
  lyrics: [".txt"],
  font: [".ttf", ".otf", ".ttc"],
};

function kindOf(file, onAnim) {
  const name = file.name.toLowerCase();
  const is = (kind) => KINDS[kind].some((s) => name.endsWith(s));
  if (onAnim && is("anim")) return "anim";
  if (name.endsWith(".gif")) return "anim";
  return ["audio", "art", "timing", "lyrics", "font"].find(is) || null;
}

async function takeFiles(files, onAnim) {
  const groups = {};
  for (const file of files) {
    const kind = kindOf(file, onAnim);
    if (!kind) { toast(`${file.name}: 넣을 수 없는 파일입니다. 넣을 수 있는 파일: 노래, 사진, 자막, 가사, 글꼴.`, 6000); continue; }
    (groups[kind] ||= []).push(file);
  }
  if (groups.audio) { await upload("audio", groups.audio[0]); openGroup("files"); }
  if (groups.font) await upload("font", groups.font[0]);
  if (groups.timing) {
    try { await importText(groups.timing[0].name, await groups.timing[0].text()); } catch (e) { toast(e.message); }
    openGroup("timing");
  }
  if (groups.lyrics) {
    $("lyrics-text").value = await groups.lyrics[0].text();
    openGroup("lyrics");
    $("lyrics-apply").click();
  }
  if (groups.anim) { await addAnim(groups.anim); openGroup("deco"); }
  if (groups.art) openCrop(groups.art[0]);
}

function bindDrop() {
  let depth = 0;
  const hasFiles = (e) => [...(e.dataTransfer?.types || [])].includes("Files");
  document.addEventListener("dragenter", (e) => {
    if (!hasFiles(e)) return;
    depth += 1;
    $("drop").hidden = false;
  });
  document.addEventListener("dragleave", (e) => {
    if (!hasFiles(e)) return;
    depth = Math.max(0, depth - 1);
    if (!depth) $("drop").hidden = true;
  });
  document.addEventListener("dragover", (e) => { if (hasFiles(e)) e.preventDefault(); });
  document.addEventListener("drop", (e) => {
    if (!hasFiles(e)) return;
    e.preventDefault();
    depth = 0;
    $("drop").hidden = true;
    const onAnim = Boolean(e.target.closest && e.target.closest("#anim-group"));
    takeFiles([...e.dataTransfer.files], onAnim).catch((err) => toast(err.message));
  });
}

async function upload(kind, file) {
  if (!file) return;
  toast(`${file.name} 넣는 중...`);
  try {
    const res = await api(`/api/upload?kind=${kind}`, {
      method: "POST",
      headers: { "X-Name": encodeURIComponent(file.name) },
      body: file,
    });
    state = await res.json();
    if (kind === "font") await loadFonts();
    fillAll();
    toast("완료");
  } catch (e) {
    toast(e.message);
  }
}

async function loadFonts() {
  const data = await (await api("/api/fonts")).json();
  const select = $("font");
  select.innerHTML = "";
  const groups = [["함께 들어 있는 글꼴", data.bundled], ["이 컴퓨터의 글꼴", data.installed]];
  for (const [label, list] of groups) {
    if (!list.length) continue;
    const g = document.createElement("optgroup");
    g.label = label;
    for (const f of list) g.appendChild(new Option(f.name, f.id));
    select.appendChild(g);
  }
}

async function importText(name, text) {
  const res = await api("/api/import", {
    method: "POST",
    headers: { "X-Name": encodeURIComponent(name), "X-Clean": state.clean_tags === false ? "0" : "1" },
    body: text,
  });
  const data = await res.json();
  state.lines = data.lines;
  diff = data.diff;
  notes = {};
  heard = {};
  showCheck();
  tapIndex = -1;
  drawLines();
  scheduleSync();
  const bad = diff.filter((d) => d != null).length;
  const sung = data.lines.filter(([, x]) => x).length;
  if (data.own && bad) {
    toast(`${sung}줄을 넣었습니다. 내 가사와 다른 줄 ${bad}개는 테두리로 표시됩니다.`, 6000);
  } else if (data.own && sung !== data.own) {
    toast(`${sung}줄을 넣었습니다. 내 가사(${data.own}줄)와 줄 수가 다르니 목록을 확인합니다.`, 6000);
  } else {
    toast(`${sung}줄을 넣었습니다.`);
  }
}

const PHASES = {
  install: "필요한 프로그램 설치 중 (처음 한 번)",
  download: "듣기 모델 내려받는 중 (처음 한 번)",
  load: "듣기 모델 여는 중",
  listen: "노래 듣는 중",
  align: "가사 맞추는 중",
};

function size(mb) {
  return mb >= 1000 ? `${(mb / 1000).toFixed(1)} GB` : `${Math.round(mb)} MB`;
}

function timeLeft(seconds) {
  if (seconds == null) return "";
  return seconds < 60 ? ` · 남은 시간 약 ${Math.max(1, Math.round(seconds))}초` : ` · 남은 시간 약 ${Math.round(seconds / 60)}분`;
}

async function loadModels() {
  const data = await (await api("/api/auto")).json();
  const m = data.models.small;
  $("auto-size").textContent = m.ready ? "" : `처음 한 번 듣기 모델 ${size(m.size_mb)} 내려받기`;
  $("auto-size").hidden = m.ready;
  return data;
}

// Times found so far are shown in the list while the song is heard; the list before the run is
// kept so that cancel or an error puts it back.
function showPartial(found) {
  const rows = [];
  pollAuto.before.forEach(([, text], i) => { if (text) rows.push(i); });
  state.lines = pollAuto.before.map(([, text]) => [null, text]);
  for (const [k, t] of found) if (rows[k] != null) state.lines[rows[k]][0] = t;
  drawLines();
}

function restoreLines() {
  if (!pollAuto.before) return;
  state.lines = pollAuto.before;
  pollAuto.before = null;
  drawLines();
}

function showAutoRunning(running) {
  $("auto-progress").hidden = !running;
  $("auto-stop").hidden = !running;
  $("auto-start").disabled = running || !!missing(false);
}

async function pollAuto() {
  try {
    const job = await (await api("/api/auto")).json();
    const running = job.state === "running";
    showAutoRunning(running);
    if (running) {
      pollAuto.waiting = true;
      if (!pollAuto.before) pollAuto.before = state.lines.map((row) => [...row]);
      const bar = $("auto-bar");
      const measured = (job.phase === "download" || job.phase === "listen") && job.total > 0;
      const share = measured ? Math.min(1, job.done / job.total) : 0;
      if (measured) bar.value = share; else bar.removeAttribute("value");
      let line = PHASES[job.phase] || "준비 중";
      if (job.phase === "download" && measured) line += ` ${size(job.done)} / ${size(job.total)}`;
      if (job.phase === "listen" && measured) line += ` ${clock(job.done).replace(/\.\d+$/, "")} / ${clock(job.total).replace(/\.\d+$/, "")}`;
      if (measured) line += ` · ${Math.round(share * 100)}%`;
      line += timeLeft(job.eta);
      if (job.phase === "install" && job.detail) line += ` · ${job.detail}`;
      if (job.smaller) line += ` · 메모리가 부족해 더 작은 모델(${job.smaller})로 하는 중`;
      $("auto-text").textContent = line;
      if (job.partial && pollAuto.before) showPartial(job.partial);
      setTimeout(pollAuto, 1000);
      return;
    }
    if (job.state === "done" && pollAuto.waiting) {
      pollAuto.waiting = false;
      pollAuto.before = null;
      state.lines = job.lines;
      diff = [];
      notes = {};
      heard = {};
      const lyricIndex = [];
      job.lines.forEach(([, text], i) => { if (text) lyricIndex.push(i); });
      for (const n of job.notes) {
        const at = lyricIndex[n.line];
        if (n.kind === "differs") heard[at] = n.heard;
        else notes[at] = n.kind === "unplaced" ? "못 찾음, 앞뒤 줄 사이에 둠" : "앞 줄과 1초 안";
      }
      checkAt = -1;
      showCheck();
      drawLines();
      scheduleSync();
      const sung = lyricIndex.length;
      const bad = job.notes.filter((n) => n.kind !== "differs").length;
      const smaller = job.smaller ? ` 메모리가 부족해 더 작은 모델(${job.smaller})로 맞췄으니 시간을 한 번 더 확인합니다.` : "";
      const said = `${sung}줄 중 ${sung - bad}줄의 시간을 찾았습니다.${bad ? ` 확인이 필요한 줄 ${bad}개를 표시했습니다.` : ""}${smaller}`;
      toast(said, 10000);
      $("auto-done-text").textContent = said;
      $("auto-done").hidden = false;
      loadModels();
    } else if (job.state === "error" && pollAuto.waiting) {
      pollAuto.waiting = false;
      restoreLines();
      const instead = job.instead || [];
      $("auto-failed-text").textContent = job.message;
      for (const b of document.querySelectorAll("[data-instead]")) b.hidden = !instead.includes(b.dataset.instead);
      $("auto-failed").hidden = false;
      $("auto-failed").scrollIntoView({ block: "nearest", behavior: "smooth" });
      toast(job.message, 10000);
    }
  } catch (e) {
    toast(e.message);
  }
}

function setTab(name) {
  for (const b of document.querySelectorAll(".tab")) {
    b.classList.toggle("active", b.dataset.tab === name);
    b.setAttribute("aria-checked", String(b.dataset.tab === name));
  }
  for (const body of document.querySelectorAll(".tab-body")) body.hidden = body.dataset.body !== name;
  if (name === "auto") loadModels().catch((e) => toast(e.message));
}

function tapNextLabel() {
  if (tapIndex < 0) { $("tap-next").textContent = ""; return; }
  $("tap-next").textContent = tapIndex >= state.lines.length
    ? "모든 줄에 시간이 들어갔습니다. 목록에서 다듬습니다."
    : state.lines[tapIndex][1] || "(빈 줄)";
}

function tap() {
  if (tapIndex < 0 || tapIndex >= state.lines.length) return;
  tapUndo.push([tapIndex, state.lines[tapIndex][0]]);
  state.lines[tapIndex][0] = Math.round($("player").currentTime * 100) / 100;
  tapIndex += 1;
  drawLines();
  tapNextLabel();
  if (tapIndex >= state.lines.length) stopTap(false);
  scheduleSync(600);
}

function untap() {
  const last = tapUndo.pop();
  if (!last) return;
  [tapIndex] = last;
  state.lines[tapIndex][0] = last[1];
  drawLines();
  tapNextLabel();
  scheduleSync(600);
}

function stopTap(pause = true) {
  if (pause) $("player").pause();
  $("tap-bar").hidden = true;
  tapIndex = -1;
  tapUndo = [];
  drawLines();
}

// One step at a time; the line list under the preview belongs to the lyrics and timing steps.
const GROUPS = ["files", "lyrics", "timing", "deco", "make"];
const PANES = { files: ["g-files"], lyrics: ["g-lyrics"], timing: ["g-timing"], deco: ["g-deco"], make: ["g-make"] };
const OLD_GROUPS = { look: "deco", colour: "deco", "step-files": "files", "step-lyrics": "lyrics", "step-timing": "timing", "step-look": "deco" };

function openGroup(name) {
  for (const g of GROUPS) {
    const on = g === name;
    for (const id of PANES[g]) $(id).hidden = !on;
    $(`tab-${g}`).setAttribute("aria-selected", String(on));
    $(`tab-${g}`).tabIndex = on ? 0 : -1;
  }
  document.querySelector(".steps").scrollTop = 0;
  document.body.classList.toggle("timing-open", name === "lyrics" || name === "timing");
  if (name === "deco") loadLooks();
  if (name === "make") refreshOutputs();
}

function bindRail() {
  for (const b of document.querySelectorAll(".next-step")) b.addEventListener("click", () => openGroup(b.dataset.next));
  for (const b of document.querySelectorAll(".rail-tab")) {
    b.addEventListener("click", () => openGroup(b.dataset.group));
    b.addEventListener("keydown", (e) => {
      const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
      if (!step) return;
      e.preventDefault();
      e.stopPropagation();
      const next = GROUPS[(GROUPS.indexOf(b.dataset.group) + step + GROUPS.length) % GROUPS.length];
      openGroup(next);
      $(`tab-${next}`).focus();
    });
  }
}

function megabytes(bytes) {
  const mb = bytes / 1e6;
  if (mb >= 1000) return `${(mb / 1000).toFixed(1)} GB`;
  return mb < 1 ? "1 MB 미만" : `${Math.round(mb)} MB`;
}

function minutes(seconds) {
  const s = Math.round(seconds);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

async function pollRender() {
  let job;
  try {
    job = await (await api("/api/render")).json();
    pollRender.failed = 0;
  } catch (e) {
    // One lost request must not end the watch: the render keeps running in its own process.
    pollRender.failed = (pollRender.failed || 0) + 1;
    if (pollRender.failed === 5) {
      showRenderError("프로그램에 연결할 수 없습니다. 터미널 창이 열려 있는지 확인합니다.", { again: false });
    }
    setTimeout(pollRender, 2000);
    return;
  }
  if (job.state === "running") {
    $("progress").hidden = false;
    $("done").hidden = true;
    $("make-error").hidden = true;
    $("make").disabled = true;
    const share = job.total ? job.done / job.total : 0;
    $("progress-bar").value = share;
    $("progress-text").textContent = `${Math.round(share * 100)}%${job.eta != null ? timeLeft(job.eta) : " · 남은 시간 계산 중"}`;
    showRenderPlace(job.done || 0, job.total || videoLength());
    pollRender.watched = true;
    setTimeout(pollRender, 1000);
    return;
  }
  $("progress").hidden = true;
  $("make").disabled = !!missing(true);
  const finished = pollRender.watched;
  pollRender.watched = false;
  if (job.state === "done") {
    const name = job.out.split(/[\\/]/).pop();
    $("done").hidden = false;
    $("done-name").textContent = name;
    $("done-name").title = job.out;
    const meta = [job.length ? minutes(job.length) : "", job.size != null ? megabytes(job.size) : ""];
    $("done-meta").textContent = meta.filter(Boolean).map((x) => ` · ${x}`).join("");
    $("done-note").textContent = job.note || "";
    $("done-note").hidden = !job.note;
    if (finished) {
      toast(`영상을 만들었습니다: ${name}`, 8000, { label: "폴더 열기", run: () => api("/api/open", { method: "POST" }) });
    }
  } else if (job.state === "error") {
    showRenderError(`영상 만들기 실패: ${job.message}${job.log ? `\n기록 파일: ${job.log}` : ""}`);
  } else if (job.state === "interrupted") {
    // The program was closed in the middle of a render; its half-made file is already gone.
    showRenderError("지난번 영상 만들기가 끝나지 않았습니다.", { quiet: true });
  }
}

async function pollClip() {
  let job;
  try {
    job = await (await api("/api/clip")).json();
  } catch (e) {
    setTimeout(pollClip, 1000);
    return;
  }
  if (job.state === "running") {
    clipLabel(`만드는 중 ${Math.round((job.total ? job.done / job.total : 0) * 100)}%`, true);
    showRenderPlace((job.at || 0) + (job.done || 0), videoLength());
    setTimeout(pollClip, 500);
    return;
  }
  clipLabel("10초 미리보기", false);
  if (job.state === "done") {
    const video = $("clip");
    video.src = job.url;
    video.hidden = false;
    $("boxes").hidden = true;
    clipLabel("미리보기 닫기", false);
    video.play().catch(() => {});
    if (job.note) toast(job.note, 9000);
  } else if (job.state === "error") {
    toast(`미리보기 영상 실패: ${job.message}`, 9000);
  }
}

function closeClip() {
  const video = $("clip");
  video.pause();
  video.removeAttribute("src");
  video.load();
  video.hidden = true;
  $("boxes").hidden = false;
  $("clip-label").textContent = "10초 미리보기";
}

// The video is the song with the silence before and after it.
function videoLength() {
  return (state.duration || 0) + (state.style.lead || 0) + (state.style.tail || 0);
}

// Progress on the video's clock, and the lyric sung there, so the pace reads against the song itself.
function showRenderPlace(done, total) {
  const short = (t) => clock(t).replace(/\.\d+$/, "");
  $("progress-song").textContent = `${short(done)} / ${short(total)}`;
  const at = lineAt(done - (state.style.lead || 0));
  const text = at < 0 ? "" : state.lines[at][1].trim();
  const el = $("progress-line");
  el.textContent = text || (at < 0 ? "전주" : "간주");
  el.classList.toggle("gap", !text);
}

function showRenderError(message, { again = true, quiet = false } = {}) {
  $("make-error-text").textContent = message;
  $("make-again").hidden = !again;
  $("make-error").hidden = false;
  if (!quiet) toast(message.split("\n")[0], 9000);
}

async function makeVideo() {
  const untimed = state.lines.findIndex(([t]) => t == null);
  if (untimed >= 0) {
    toast(`${untimed + 1}번째 줄에 시간이 없습니다. 타이밍 목록에서 시간을 넣거나 줄을 지웁니다.`, 6000);
    openGroup("timing");
    return;
  }
  const minutes = Math.max(1, Math.round((state.duration || 60) / 60));
  if (!confirm(`미리보기 모양 그대로 영상을 만드시겠습니까?\n예상 시간: 약 ${minutes}분 이하`)) return;
  try {
    await api("/api/state", { method: "POST", body: JSON.stringify(payload()) });
    await api("/api/render", { method: "POST" });
    pollRender();
  } catch (e) {
    toast(e.message, 6000);
  }
}

function bind() {
  $("audio-file").addEventListener("change", (e) => upload("audio", e.target.files[0]));
  $("art-file").addEventListener("change", (e) => { openCrop(e.target.files[0]); e.target.value = ""; });
  $("crop-box").addEventListener("pointerdown", dragCrop);
  $("crop-box").addEventListener("keydown", (e) => {
    const step = Math.min(crop.w, crop.h) / 50;
    const moves = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
    if (!moves[e.key]) return;
    e.preventDefault();
    crop.x += moves[e.key][0];
    crop.y += moves[e.key][1];
    placeCrop();
  });
  $("crop-zoom").addEventListener("input", (e) => zoomCrop(Number(e.target.value)));
  $("crop-cancel").addEventListener("click", () => $("crop").close());
  $("crop-ok").addEventListener("click", () => finishCrop().catch((e) => toast(e.message)));
  window.addEventListener("resize", () => { if ($("crop").open) placeCrop(); });
  $("font-file").addEventListener("change", (e) => upload("font", e.target.files[0]));
  $("title").addEventListener("input", (e) => { state.title = e.target.value; scheduleSync(500); });
  $("artist").addEventListener("input", (e) => { state.artist = e.target.value; scheduleSync(500); });
  $("album").addEventListener("input", (e) => { state.album = e.target.value; scheduleSync(500); });
  $("released").addEventListener("input", (e) => { state.released = e.target.value; scheduleSync(500); });
  $("clean_tags").addEventListener("change", (e) => { state.clean_tags = e.target.checked; scheduleSync(0); });

  $("lyrics-apply").addEventListener("click", async () => {
    const text = $("lyrics-text").value;
    if (!text.trim()) { toast("가사 칸이 비어 있습니다. 가사를 붙여 넣습니다."); return; }
    if (state.lines.some(([t]) => t != null) && !confirm("목록의 시간이 지워집니다. 새 가사로 바꾸시겠습니까?")) return;
    const res = await api("/api/import", { method: "POST", headers: { "X-Name": "lyrics.txt", "X-Clean": state.clean_tags === false ? "0" : "1" }, body: text });
    state.lines = (await res.json()).lines;
    diff = [];
    drawLines();
    scheduleSync();
    openGroup("timing");
    toast(`${state.lines.length}줄을 넣었습니다.`);
  });

  for (const b of document.querySelectorAll(".tab")) b.addEventListener("click", () => setTab(b.dataset.tab));
  bindRail();
  new ResizeObserver(() => drawWave()).observe($("wave"));
  bindWave();
  $("check-prev").addEventListener("click", () => moveCheck(-1));
  $("deco-clip").addEventListener("click", () => $("clip-make").click());
  $("check-next").addEventListener("click", () => moveCheck(1));

  $("tap-start").addEventListener("click", () => {
    if (!state.has_audio) { toast("노래 파일이 없습니다. 노래·표지 단계에서 넣습니다."); return; }
    if (!state.lines.length) { toast("가사가 없습니다. 가사 단계에서 가사를 넣습니다."); return; }
    tapIndex = 0;
    tapUndo = [];
    diff = [];
    $("tap-bar").hidden = false;
    const p = $("player");
    p.currentTime = 0;
    p.play();
    drawLines();
    tapNextLabel();
    $("tap-now").focus();
  });
  $("tap-now").addEventListener("click", tap);
  $("tap-undo").addEventListener("click", untap);
  $("tap-stop").addEventListener("click", () => stopTap());
  document.addEventListener("keydown", (e) => {
    if ($("tap-bar").hidden) { shortcut(e); return; }
    const typing = ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName);
    if (typing) return;
    if (e.code === "Space" || e.code === "Enter") {
      e.preventDefault();
      tap();
    } else if (e.code === "Backspace") {
      e.preventDefault();
      untap();
    } else if (e.code === "Escape") {
      stopTap();
    }
  });

  $("prompt-copy").addEventListener("click", async () => {
    try {
      await api("/api/state", { method: "POST", body: JSON.stringify(payload()) });
      const data = await (await api("/api/prompt")).json();
      if (!data.lines) { toast("가사가 없습니다. 가사 단계에서 가사를 넣습니다."); return; }
      $("prompt").value = data.prompt;
      await navigator.clipboard.writeText(data.prompt);
      toast("복사했습니다. 채팅 AI에 노래 파일과 함께 붙여 넣습니다.", 5000);
    } catch (e) {
      $("prompt").hidden = false;
      $("prompt").select();
      toast("Ctrl+C 를 눌러 복사합니다.");
    }
  });
  $("answer-apply").addEventListener("click", async () => {
    const text = $("answer").value;
    if (!text.trim()) { toast("붙여 넣기 칸이 비어 있습니다. 받은 자막을 붙여 넣습니다."); return; }
    try { await importText("answer.srt", text); } catch (e) { toast(e.message); }
  });
  $("timing-file").addEventListener("change", async (e) => {
    const f = e.target.files[0];
    if (!f) return;
    try { await importText(f.name, await f.text()); } catch (err) { toast(err.message); }
    e.target.value = "";
  });

  $("auto-start").addEventListener("click", async () => {
    if (!state.has_audio) { toast("노래 파일이 없습니다. 노래·표지 단계에서 넣습니다."); return; }
    if (!state.lines.some(([, x]) => x)) { toast("가사가 없습니다. 가사 단계에서 가사를 넣습니다."); return; }
    if (state.lines.some(([t]) => t != null) && !confirm("목록의 시간이 새로 찾은 시간으로 바뀝니다. 계속하시겠습니까?")) return;
    const model = document.querySelector('input[name="model"]:checked').value;
    try {
      await api("/api/state", { method: "POST", body: JSON.stringify(payload()) });
      await api("/api/auto", { method: "POST", body: JSON.stringify({ model }) });
      $("auto-failed").hidden = true;
      $("auto-done").hidden = true;
      pollAuto.before = state.lines.map((row) => [...row]);
      pollAuto.waiting = true;
      pollAuto();
    } catch (e) {
      toast(e.message, 6000);
    }
  });
  for (const b of document.querySelectorAll("[data-instead]")) {
    b.addEventListener("click", () => {
      setTab(b.dataset.instead);
      document.querySelector(`.tab[data-tab="${b.dataset.instead}"]`).scrollIntoView({ block: "nearest", behavior: "smooth" });
    });
  }
  $("auto-stop").addEventListener("click", async () => {
    pollAuto.waiting = false;
    await api("/api/auto/stop", { method: "POST" });
    restoreLines();
    showAutoRunning(false);
  });

  $("line-add").addEventListener("click", () => {
    state.lines.push([null, ""]);
    drawLines();
    const rows = $("lines").querySelectorAll(".line .x");
    rows[rows.length - 1].focus();
  });

  for (const r of document.querySelectorAll('input[name="layout"]')) {
    r.addEventListener("change", () => { state.style.layout = r.value; fillLook(); scheduleSync(0); });
  }
  for (const r of document.querySelectorAll('input[name="tone"]')) {
    r.addEventListener("change", () => { state.style.tone = r.value; scheduleSync(0); });
  }
  $("clip-play").addEventListener("click", playClip);
  $("part-save").addEventListener("click", savePart);
  $("part-name").addEventListener("keydown", (e) => { if (e.key === "Enter") savePart(); });
  for (const b of document.querySelectorAll(".part-nudge button")) {
    b.addEventListener("click", () => movePart(b.dataset.end, Number(b.dataset.by), b.dataset.unit));
  }
  $("player").addEventListener("play", () => { if (listening && listening.node) stopListening(); });
  $("clip-chorus").addEventListener("click", async () => {
    const length = Math.round(clipEnd() - state.style.clip_from) || 30;
    try {
      const res = await api(`/api/chorus?len=${length}`, { method: "POST", body: JSON.stringify(payload()) });
      const found = await res.json();
      if (found.from == null) toast("두 번 이상 나오는 줄이 없어 후렴을 찾지 못했습니다.");
      else setClip(found.from, found.to);
    } catch (e) {
      toast(e.message);
    }
  });
  $("clip-sections").addEventListener("click", async () => {
    const length = Math.round(clipEnd() - state.style.clip_from) || 30;
    $("clip-sections").disabled = true;
    try {
      const res = await api(`/api/sections?len=${length}`, { method: "POST", body: JSON.stringify(payload()) });
      const found = (await res.json()).sections;
      if (!found.length) toast("이 길이에 맞는 반복 구간이 없습니다.");
      showSections(found);
    } catch (e) {
      toast(e.message);
    } finally {
      $("clip-sections").disabled = false;
    }
  });
  bindClip();
  $("bars").addEventListener("change", (e) => { state.style.bars = e.target.checked; fillBars(); scheduleSync(0); });
  for (const b of document.querySelectorAll("#bars-swatches button")) {
    b.addEventListener("click", () => { state.style.bars_colour = swatchColour(b); fillBars(); scheduleSync(0); });
  }
  $("bars_colour").addEventListener("input", (e) => { state.style.bars_colour = e.target.value; fillBars(); scheduleSync(); });
  for (const key of ["bars_height", "bars_size"]) {
    $(key).addEventListener("input", (e) => { state.style[key] = Number(e.target.value); scheduleSync(); });
  }
  for (const key of ["bars_top", "bars_bottom", "hook", "hook_hi"]) {
    $(key).addEventListener("input", (e) => { state.style[key] = e.target.value; scheduleSync(); });
  }
  $("hook").addEventListener("input", (e) => { $("hook-hi-row").hidden = !e.target.value; });
  $("loop").addEventListener("change", (e) => {
    state.style.loop = e.target.checked;
    $("loop-lead-row").hidden = !e.target.checked;
    fillAdvanced();
    scheduleSync(0);
  });
  for (const key of ["case_haze", "disc_glow", "disc_rainbow", "disc_shake"]) {
    $(key).addEventListener("input", (e) => { state.style[key] = Number(e.target.value); scheduleSync(); });
  }
  for (const key of ["loop_blend", "crop_top"]) {
    $(key).addEventListener("change", (e) => { state.style[key] = Number(e.target.value); scheduleSync(0); });
  }
  $("advanced").addEventListener("toggle", (e) => {
    if (e.target.open === state.advanced) return;
    state.advanced = e.target.open;
    api("/api/advanced", { method: "POST", body: JSON.stringify({ open: state.advanced }) }).catch(() => {});
  });
  $("loop_lead").addEventListener("change", (e) => {
    const line = e.target.value === "line";
    state.style.loop_lead_line = line;
    state.style.loop_lead = line ? 0 : Number(e.target.value);
    scheduleSync(0);
  });
  $("upright_disc").addEventListener("change", (e) => {
    state.style.upright_look = e.target.checked ? "disc" : "cover";
    fillKaraoke();
    scheduleSync(0);
  });
  $("disc_wear").addEventListener("change", (e) => { state.style.disc_wear = e.target.checked ? "worn" : "none"; scheduleSync(0); });
  $("letter_highlight").addEventListener("change", (e) => {
    state.style.highlight = e.target.checked ? "letter" : "line";
    scheduleSync(0);
  });
  // A shape is a video of its own: choosing one goes to the song's video of that shape, or adds it,
  // copied from this one with what a phone video needs (the server's tall.SHORTS).
  for (const r of document.querySelectorAll('input[name="shape"]')) {
    r.addEventListener("change", () => switchOutput({ shape: r.value }));
  }
  $("spin").addEventListener("change", (e) => { state.style.spin = e.target.checked ? 7 : 0; scheduleSync(0); });
  $("tilt").addEventListener("input", (e) => {
    state.style.tilt = Number(e.target.value);
    $("tilt-label").textContent = e.target.value;
    scheduleSync();
  });
  $("floor").addEventListener("input", (e) => { state.style.floor = Number(e.target.value); scheduleSync(); });
  $("reflection").addEventListener("change", (e) => { state.style.reflection = e.target.checked; scheduleSync(0); });
  $("show_cd").addEventListener("change", (e) => { state.style.show_cd = e.target.checked; fillLook(); scheduleSync(0); });
  $("font").addEventListener("change", (e) => { state.style.font = e.target.value; scheduleSync(0); });
  $("band").addEventListener("input", (e) => { state.style.band = e.target.value; scheduleSync(); });
  $("band-cover").addEventListener("click", async () => {
    try {
      const { band } = await (await api("/api/band-from-cover")).json();
      state.style.band = band;
      $("band").value = band;
      scheduleSync(0);
    } catch (e) {
      toast(e.message);
    }
  });
  $("blur").addEventListener("input", (e) => { state.style.blur = Number(e.target.value); scheduleSync(); });
  $("dim").addEventListener("input", (e) => { state.style.dim = Number(e.target.value); scheduleSync(); });
  $("vignette").addEventListener("input", (e) => { state.style.vignette = Number(e.target.value); scheduleSync(); });
  $("lyric_colour").addEventListener("input", (e) => { state.style.lyric_colour = e.target.value; scheduleSync(); });
  $("lyric_edge").addEventListener("change", (e) => {
    state.style.lyric_edge = e.target.value;
    $("lyric-edge-colour-row").hidden = e.target.value === "none";
    scheduleSync(0);
  });
  $("lyric_edge_colour").addEventListener("input", (e) => { state.style.lyric_edge_colour = e.target.value; scheduleSync(); });
  $("show_title").addEventListener("change", (e) => { state.style.show_title = e.target.checked; scheduleSync(0); });
  $("intro").addEventListener("change", (e) => { state.style.intro = Number(e.target.value); scheduleSync(0); });
  $("bar").addEventListener("change", (e) => { state.style.bar = e.target.checked; scheduleSync(0); });
  $("fade").addEventListener("change", (e) => { state.style.fade = e.target.checked; scheduleSync(0); });
  $("interlude").addEventListener("change", (e) => {
    state.style.interlude = e.target.value;
    $("interlude-ink-row").hidden = !["ridges", "brush"].includes(e.target.value);
    scheduleSync(0);
  });
  $("interlude_ink").addEventListener("change", (e) => { state.style.interlude_ink = e.target.value; scheduleSync(0); });
  $("outro_title").addEventListener("change", (e) => {
    state.style.outro_title = Math.max(0, Number(e.target.value) || 0);
    e.target.value = state.style.outro_title ? String(state.style.outro_title) : "";
    $("outro-gap-row").hidden = !state.style.outro_title;
    scheduleSync(0);
  });
  $("outro_gap").addEventListener("change", (e) => {
    state.style.outro_gap = Math.min(3, Math.max(0, Number(e.target.value) || 0));
    e.target.value = String(state.style.outro_gap);
    scheduleSync(0);
  });
  for (const key of ["opening", "opening_hold", "drift", "band_quick"]) {
    $(key).addEventListener("change", (e) => {
      state.style[key] = e.target.checked;
      scheduleSync(0);
    });
  }
  $("height").addEventListener("change", (e) => { state.style.height = Number(e.target.value); scheduleSync(0); });
  $("fps").addEventListener("change", (e) => { state.style.fps = Number(e.target.value); scheduleSync(0); });
  for (const key of ["lead", "tail"]) {
    $(key).addEventListener("change", (e) => {
      const seconds = Math.min(10, Math.max(0, Math.round((Number(e.target.value) || 0) * 2) / 2));
      e.target.value = String(seconds);
      state.style[key] = seconds;
      scheduleSync(0);
    });
  }
  $("anim-file").addEventListener("change", (e) => { addAnim(e.target.files); e.target.value = ""; });
  $("anim_fps").addEventListener("input", (e) => {
    state.style.anim_fps = Number(e.target.value);
    $("anim-fps-label").textContent = e.target.value;
    scheduleSync();
  });
  $("anim_above").addEventListener("change", (e) => { state.style.anim_above = e.target.checked; scheduleSync(0); });
  $("anim-clear").addEventListener("click", () => setAnim([]));
  $("video-file").addEventListener("change", async (e) => {
    await upload("video", e.target.files[0]);
    e.target.value = "";
  });
  $("title-image-file").addEventListener("change", async (e) => {
    await upload("title", e.target.files[0]);
    e.target.value = "";
  });
  $("title-image-clear").addEventListener("click", async () => {
    try {
      state = await (await api("/api/state", { method: "POST", body: JSON.stringify({ ...payload(), title_image: "" }) })).json();
      fillAll();
    } catch (e) { toast(e.message); }
  });
  $("video-clear").addEventListener("click", async () => {
    try {
      state = await (await api("/api/state", { method: "POST", body: JSON.stringify({ ...payload(), video: "" }) })).json();
      fillAll();
    } catch (e) { toast(e.message); }
  });
  $("video_letter").addEventListener("change", (e) => {
    state.style.highlight = e.target.checked ? "letter" : "line";
    fillKaraoke();
    scheduleSync(0);
  });
  for (const key of ["video_ink", "video_lit", "video_band_alpha"]) {
    $(key).addEventListener("input", (e) => {
      state.style[key] = key === "video_band_alpha" ? Number(e.target.value) : e.target.value;
      scheduleSync();
    });
  }
  for (const key of ["video_edge", "video_band", "video_text", "video_end"]) {
    $(key).addEventListener("change", (e) => {
      state.style[key] = e.target.value;
      $("video-band-alpha-row").hidden = state.style.video_band === "none";
      scheduleSync(0);
    });
  }
  $("video_offset").addEventListener("change", (e) => {
    state.style.video_offset = Number(e.target.value) || 0;
    scheduleSync(0);
  });
  $("video_sound").addEventListener("change", (e) => { state.style.video_sound = e.target.checked; scheduleSync(0); });
  for (const tr of document.querySelectorAll(".places tr[data-el]")) {
    for (const input of tr.querySelectorAll("input")) {
      input.addEventListener("change", () => {
        const v = Number(input.value);
        if (Number.isNaN(v)) return;
        state.style[`${tr.dataset.el}_${input.dataset.k}`] = v;
        scheduleSync(0);
      });
    }
  }
  $("reset-look").addEventListener("click", () => {
    Object.assign(state.style, DEFAULT_PLACES);
    fillPlaces();
    scheduleSync(0);
  });

  $("time").addEventListener("input", (e) => {
    const t = Number(e.target.value);
    const p = $("player");
    if (!p.paused) p.currentTime = t;
    showAt(t);
  });
  for (const ev of ["play", "pause", "ended"]) $("player").addEventListener(ev, followPlayer);
  $("player").addEventListener("seeked", () => showAt($("player").currentTime, 0));
  bindDrop();
  $("clip-make").addEventListener("click", async () => {
    if (!$("clip").hidden) return closeClip();
    try {
      await api("/api/state", { method: "POST", body: JSON.stringify(payload()) });
      await api(`/api/clip?t=${Number($("time").value)}`, { method: "POST" });
      $("player").pause();
      pollClip();
    } catch (e) {
      toast(e.message, 6000);
    }
  });

  $("make").addEventListener("click", makeVideo);
  $("make-again").addEventListener("click", makeVideo);
  $("make-stop").addEventListener("click", async () => {
    if (!confirm("영상 만들기를 멈추시겠습니까?")) return;
    await api("/api/render/stop", { method: "POST" });
  });
  $("open-folder").addEventListener("click", () => api("/api/open", { method: "POST" }));
  $("done-play").addEventListener("click", () => api("/api/open-video", { method: "POST" }));
  $("out-open").addEventListener("click", () => api("/api/open", { method: "POST" }));
  $("out-pick").addEventListener("click", () => chooseOutput({}));
  $("out-default").addEventListener("click", () => chooseOutput({ folder: "" }));
  for (const id of ["save-lrc", "save-srt"]) $(id).addEventListener("click", (e) => saveTiming(e.currentTarget.dataset.fmt));
  $("auto-save-srt").addEventListener("click", () => saveTiming("srt"));

  $("demo").addEventListener("click", async () => {
    if (state.has_audio && !confirm("지금 작업 대신 데모 노래를 불러오시겠습니까?")) return;
    state = await (await api("/api/demo", { method: "POST" })).json();
    diff = [];
    $("lyrics-text").value = state.lines.map(([, x]) => x).join("\n");
    fillAll();
    showAt(firstLine(), 0);
    openGroup("deco");
  });
  $("empty-pick").addEventListener("click", () => {
    openGroup("files");
    $(state.has_audio ? "art-file" : "audio-file").click();
  });
  $("new").addEventListener("click", async () => {
    if (!confirm("지금 작업을 지우고 새로 시작하시겠습니까? 만든 영상은 남습니다.")) return;
    try {
      state = await (await api("/api/new", { method: "POST" })).json();
      diff = [];
      notes = {};
      heard = {};
      $("lyrics-text").value = "";
      fillAll();
      showCheck();
      showAt(0, 0);
      for (const id of ["done", "done-note", "make-error"]) $(id).hidden = true;
    } catch (e) {
      toast(e.message);
    }
  });
  $("quit").addEventListener("click", async () => {
    if (!confirm("프로그램을 끝내시겠습니까? 작업은 저장되어 있습니다.")) return;
    await api("/api/quit", { method: "POST" });
    document.body.innerHTML = "<p style='padding:40px;font-size:20px'>프로그램을 끝냈습니다. 이 탭은 닫아도 됩니다.</p>";
  });
}

async function boot() {
  bind();
  await loadFonts();
  state = await (await api("/api/state")).json();
  remember(state);
  window.addEventListener("focus", refresh);
  document.addEventListener("visibilitychange", refresh);
  $("lyrics-text").value = state.lines.map(([, x]) => x).join("\n");
  fillAll();
  $("advanced").open = state.advanced;
  pollRender();
  pollAuto();
  const params = new URLSearchParams(location.search);
  showAt(params.get("t") ? Number(params.get("t")) : firstLine(), 0);
  setTab(document.querySelector(".tab:not(:disabled)").dataset.tab);
  const asked = params.get("group") || params.get("step");
  const group = OLD_GROUPS[asked] || asked;
  openGroup(GROUPS.includes(group) ? group : "files");
  if (group) {
    if (params.get("tab")) setTab(params.get("tab"));
    if (params.get("tapping")) $("tap-start").click();
  }
}

boot().catch((e) => toast(e.message));
