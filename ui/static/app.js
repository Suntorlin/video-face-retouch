'use strict';
const $ = (id) => document.getElementById(id);
const media = (layer, tag) => $(layer).querySelector(tag);
const make = (tag, props = {}, ...children) => { const e = Object.assign(document.createElement(tag), props); e.append(...children); return e; };
const icon = (name) => { const ns = 'http://www.w3.org/2000/svg', s = document.createElementNS(ns, 'svg'), u = document.createElementNS(ns, 'use'); s.setAttribute('class', 'icon'); s.setAttribute('aria-hidden', 'true'); u.setAttribute('href', '#i-' + name); s.append(u); return s; };
const FLICKER = 10;           // hundredths. Normal videos change by -0.02 to +0.03, so a smaller increase is only a number in the self-check
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
const clock = (s) => { const d = Math.floor(s * 10 + 1e-6); return `${Math.floor(d / 600)}:${String(Math.floor(d / 10) % 60).padStart(2, '0')}.${d % 10}`; };
const short = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s) % 60).padStart(2, '0')}`;

const S = {
  video: null,        // the answer of the server for the open video or image
  page: 'empty',      // empty, setup, working or result
  show: 'frame',      // the viewer: frame, preview, play (two videos), stills (two images of the finished video) or image (a finished image)
  copy: null,         // while a file is copied: 0 to 1
  alerts: [], refused: null, check: false, at: 0, skips: [], skipError: null, zoom: true, full: false, center: null, chosen: {}, strength: 1, denoise: true, leaving: null, adjusting: false, stopping: false, version: 0,
};
let request = null, poll = 0, still = 0, drawn = 0;

// ---- server
async function api(method, path, body) {
  let r, data;
  try { r = await fetch(path, { method, body: body && JSON.stringify(body) }); data = await r.json(); }
  catch { throw { code: 'offline' }; }
  if (!r.ok) throw { code: r.status === 404 && data.error === 'not_found' ? 'gone' : data.error };
  return data;
}
const say = (codes, refused = null) => { S.alerts = codes; S.refused = refused; };        // refused: { file, kept }, when the tool did not open a file
const plain = (name) => { const s = name.replace(/[\p{Cc}\p{Cf}]/gu, ''); return s.length > 80 ? s.slice(0, 60) + '…' + s.slice(-16) : s; };
const narrow = matchMedia('(max-width: 480px)');
const url = (rest) => `/api/videos/${S.video.id}/${rest}`;
function fail(e, refused) {
  if (!e.code) console.error(e);
  say([e.code || 'internal'], refused);
  if (e.code === 'gone') { S.video = null; S.page = 'empty'; history.replaceState(null, '', '/'); }
  render();
}

async function open(file) {
  if (!file || request || blocked() || S.adjusting || !await spare() || request) return;
  say([]); S.copy = 0; render(); $('drop-title').focus();
  const old = S.video, x = request = new XMLHttpRequest();
  const end = (code) => { request = null; S.copy = null; if (code) { fail({ code }, REFUSED[code] && { file: plain(file.name), kept: S.video && S.video.name }); $('alert').focus(); } else render(); };
  x.open('POST', '/api/videos'); x.setRequestHeader('X-Name', encodeURIComponent(file.name));
  x.upload.onprogress = (e) => { S.copy = e.loaded / e.total; render(); };
  x.onload = async () => {
    let r = {}; try { r = JSON.parse(x.responseText); } catch {}
    if (x.status !== 201) return end(r.error || 'internal');
    clearTimeout(poll); S.leaving = old && old.id; if (old) await api('DELETE', `/api/videos/${old.id}`).catch(() => {});       // this also stops its task
    S.skips = []; S.skipError = null; $('from').value = $('to').value = ''; end(); enter(r);
  };
  x.onerror = async () => { try { await api('GET', '/api/check'); end('internal'); } catch (e) { end(e.code); } };
  x.onabort = () => end();
  // The server checks the space too. Check here first, because a server that refuses a large upload closes the connection
  api('GET', '/api/check').then((c) => { if (request !== x) return; if (c.problems.length) { S.check = true; request = null; S.copy = null; say(c.problems); render(); } else if (file.size > c.room) end('disk_full'); else x.send(file); }, (e) => end(e.code));
}

// ---- pages
const still_image = () => !!S.video && S.video.kind === 'image';
const ready = () => { const j = S.video && S.video.run; return j && (j.result || j.part); };      // an image: the log and the levels that are ready
const blocked = () => running() && !(still_image() && S.page === 'result');      // an image that shows its first level does not stop a new file
const running = () => S.video && [S.video.run, S.video.preview].some((j) => j && j.state === 'running');
function enter(v) {           // open a video or an image, also after the page loads again
  S.video = v; history.replaceState(null, '', '/#' + v.id); S.full = false; S.center = null; levels(v);
  if (S.show === 'image') S.show = 'frame';
  $('stage').style.setProperty('--ratio', v.width / v.height); if (v.kind === 'image') return enterImage(v);
  $('time').max = Math.max(0, v.duration - 1 / v.fps);
  const last = v.run || v.preview;
  if (last) { S.skips = last.settings.skip; if (last.settings.level) level(last.settings.level); }
  $('skip-box').open = S.skips.length > 0; S.at = v.duration / 2; still++;
  if (v.run && v.run.state === 'running') { go('working'); frame(); follow(); }
  else if (v.run && v.run.state === 'done') finished();
  else { go('setup'); frame(); if (v.preview && v.preview.state === 'running') follow(); else if (v.preview && v.preview.state === 'done') previewed(); }
}
function enterImage(v) {      // an image needs only seconds, so start immediately and make all levels
  S.skips = []; still++; clearTimeout(still);
  const p = v.preview; S.strength = p && (p.state === 'running' || p.state === 'done') ? p.settings.options.strength : 1; S.denoise = !p || (p.state !== 'running' && p.state !== 'done') || p.settings.denoise; if (p && p.state === 'running') setTimeout(adjust);
  if (v.run && v.run.state === 'done') return finished();
  if (v.run && v.run.state === 'running') { if (v.run.part) finished(); else { go('working'); frame(); } return follow(); }
  S.page = 'setup'; if (v.run) { go('setup'); frame(); } else start('run');
}
function levels(v) {          // the server gives the list of the levels
  const keep = v.kind === 'video' && S.chosen.video || v.default; $('levels').append($('strength'));
  $('choices').replaceChildren(...v.levels.map((x) => { const b = make('b'), s = make('small'); b.dataset.t = x; s.dataset.t = x + '_text'; return make('label', { className: 'choice' }, make('input', { type: 'radio', name: 'level', value: x, checked: x === keep }), make('span', {}, b, make('i'), s)); }));
}
function go(page) {
  S.page = page; render();
  ({ empty: $('drop-title'), setup: $('name'), working: $('stage-now'), result: $('name') })[page].focus({ preventScroll: page !== 'result' });
}
async function follow() {     // read the progress until the task ends
  clearTimeout(poll); const id = S.video.id;
  try {
    let v; try { v = await api('GET', `/api/videos/${id}`); } catch (e) { if (e.code !== 'offline') throw e; await new Promise((r) => setTimeout(r, 1500)); v = await api('GET', `/api/videos/${id}`); }
    if (!S.video || S.video.id !== id || S.leaving === id) return;
    S.video = v;
  } catch (e) { if (S.leaving !== id) fail(e); return; }
  if (running()) { if (still_image() && S.page === 'working' && ready()) finished(); else render(); poll = setTimeout(follow, 400); } else ended();
}
function ended() {
  S.stopping = false;
  if (still_image() && S.page === 'result') { if (S.video.run.state === 'done') return render(); say([S.video.run.error]); S.show = 'frame'; frame(); return go('setup'); }
  const v = S.video, job = S.page === 'working' ? v.run : v.preview;
  if (job && job.state === 'failed') say([job.error]);
  if (S.page === 'working') { if (job.state === 'done') finished(); else go('setup'); }
  else if (job && job.state === 'done') previewed(); else render();
}
async function start(kind, force = false) {
  if (running() || (kind === 'run' && !await spare())) return;
  say([]); const body = { skip: S.skips, level: level(), at: S.at, force };
  try { S.video = await api('POST', url(kind), body); } catch (e) { if (e.code !== 'busy') return fail(e); say(['busy']); try { S.video = await api('GET', `/api/videos/${S.video.id}`); } catch (x) { return fail(x); } if (!running()) return render(); say([]); }
  if (S.video.run && S.video.run.state === 'running') { if (S.show === 'image') S.show = 'frame'; frame(); go('working'); } else render();
  follow();
}
let asking = false;
async function spare() {      // a new run or a new video deletes the last result. Ask first if the user did not download it
  const old = S.video && S.video.run; if (!old || old.state !== 'done' || !old.result.output) return true;
  if (asking) return false; asking = true;
  try {
    const v = await api('GET', `/api/videos/${S.video.id}`); S.video.run = v.run; if (!v.run || v.run.state !== 'done' || v.run.saved) return true;
    $('ask-title').textContent = t('ask_title', { x: v.name }); $('ask-save').href = url('file/output?save'); const box = $('ask');
    return await new Promise((ok) => { let go = false; $('ask-go').onclick = () => { go = true; box.close(); }; $('ask-no').onclick = $('ask-save').onclick = () => box.close(); box.onclose = () => ok(go); box.showModal(); $('ask-no').focus(); });
  } catch (e) { fail(e); return false; } finally { asking = false; }
}
async function stop() {
  if (S.stopping) return; S.stopping = true; render(); clearTimeout(poll);
  try { S.video = await api('POST', url('cancel')); ended(); } catch (e) { S.stopping = false; fail(e); }
}
function level(set) {
  if (set) { document.querySelector(`[name=level][value=${set}]`).checked = true; S.chosen[S.video.kind] = set; }
  return document.querySelector('[name=level]:checked').value;
}

// ---- viewer
function picture(layer, src) {      // load first, then show, so that the viewer does not flash
  const im = media(layer, 'img');
  return new Promise((ok) => { const n = new Image(); n.onload = () => ok(() => { im.src = src; }); n.onerror = () => ok(null); n.src = src; });
}
function players(on) {
  for (const [layer, name] of [['after', 'output'], ['before', 'input']]) {
    const v = media(layer, 'video'); v.pause();
    if (on) v.src = url('file/' + name) + '?' + S.version; else if (v.hasAttribute('src')) { v.removeAttribute('src'); v.load(); }
  }
}
async function draw(show, a, b) {
  const id = ++drawn, [x, y] = await Promise.all([picture('after', a), b && picture('before', b)]);
  if (id !== drawn || !x || (b && !y)) return;
  if (S.show === 'play') players(false);
  x(); if (y) y(); S.show = show; render();
}
const frame = () => draw('frame', url(still_image() ? 'file/before' : `frame?at=${S.at}`));
const adjustable = () => still_image() && S.video.adjustable.includes(level());
const plain_clean = () => S.strength === 1 && S.denoise;      // the file of the run is the correct one
const source = () => { const p = S.video.preview; return level() + (adjustable() && !plain_clean() && !S.adjusting && p && p.state === 'done' && p.settings.options.strength === S.strength && p.settings.denoise === S.denoise ? '_part' : ''); };
async function image() {            // show the level. If its strength is not ready, show a mix of the full strength and the original
  const src = url(`file/${source()}?${S.version}`), before = url(`file/before?${S.version}`);
  if (S.show !== 'image' || media('after', 'img').getAttribute('src') !== src) await draw('image', src, before);
  render();
}
function mix() {
  const im = media('after', 'img'), part = S.show === 'image' && adjustable() && S.strength < 1 && !im.src.includes('_part?'), low = $('under');
  if (part && low.getAttribute('src') !== media('before', 'img').getAttribute('src')) low.src = media('before', 'img').src;
  low.hidden = !part; im.style.opacity = part ? S.strength : '';
}
async function adjust() {           // make the file at the strength of the slider. The last position counts
  S.again = true; if (S.adjusting) return; S.adjusting = true; render(); const id = S.video.id, here = () => S.video && S.video.id === id;
  try {
    while (S.again && here()) {
      S.again = false; while (here() && S.video.run.state === 'running') await new Promise((r) => setTimeout(r, 250));       // follow() reads the state
      if (!here() || S.video.run.state !== 'done') return;
      if (plain_clean()) { await api('POST', url('cancel')); break; }
      let v = await api('POST', url('preview'), { options: { strength: S.strength }, denoise: S.denoise });
      while (v.preview.state === 'running' && !S.again && here()) { await new Promise((r) => setTimeout(r, 250)); v = await api('GET', `/api/videos/${id}`); }
      if (!here()) return; S.video = v; if (!S.again && v.preview.state !== 'done') { S.strength = 1; S.denoise = true; say([v.preview.error || 'internal']); }
    }
  } catch (e) { S.strength = 1; S.denoise = true; S.adjusting = false; return fail(e); } finally { S.adjusting = false; }
  S.version++; image();
}
const stills = () => draw('stills', url(`frame?of=output&at=${S.at}`), url(`frame?at=${S.at}`));
function previewed() {
  const p = S.video.preview.result; S.at = p.at; S.version++;
  if (p.after.length) draw('preview', url(`file/${level()}?${S.version}`), url(`file/before?${S.version}`)); else { S.show = 'frame'; frame(); }
}
function finished() {
  if (still_image()) { S.version++; if (ready().after.length) { if (!ready().after.includes(level())) document.querySelector(`[name=level][value=${ready().after[0]}]`).checked = true; image(); } else { say([ready().cg ? 'cg_face' : 'no_face']); frame(); } return go('result'); }
  if (!S.video.run.result.output) { say([skipped() ? 'no_face_skip' : 'no_face']); S.at = S.video.duration / 2; frame(); return go('result'); }
  drawn++; S.version++; S.at = 0; S.show = 'play'; players(true); go('result'); seek(S.at);
}
const skipped = () => S.video.run.result.skipped.some((x) => x.why === 'skipped by --skip');      // then the settings can be the reason for no face
const player = () => media('after', 'video');
function seek(at) {
  S.at = clamp(at, 0, +$('time').max);
  if (S.show === 'play') { const f = S.video.fps, x = (Math.floor(S.at * f + 1e-3) + .5) / f; for (const l of ['after', 'before']) media(l, 'video').currentTime = x; render(); return; }
  if (S.show === 'preview') S.show = 'frame';
  render(); clearTimeout(still); still = setTimeout(S.show === 'stills' ? stills : frame, 120);
}
function play() {
  const a = player(), b = media('before', 'video');
  if (!a.paused) { a.pause(); return; }
  if (a.ended || S.at >= +$('time').max - .05) seek(0);
  b.currentTime = a.currentTime; Promise.all([a.play(), b.play()]).then(tick, () => {});
}
function tick() {                   // keep the two videos together
  const a = player(), b = media('before', 'video'); if (S.show !== 'play') return;
  S.at = Math.min(a.currentTime, +$('time').max);
  if (a.paused) { b.pause(); if (!a.ended) seek(S.at); else render(); return; }
  const d = a.currentTime - b.currentTime;
  if (Math.abs(d) > .3) b.currentTime = a.currentTime; else b.playbackRate = Math.abs(d) < .01 ? 1 : clamp(1 + d * 3, .7, 1.4);
  look(); requestAnimationFrame(tick);
}
function face() {                   // [center x, center y, width] of the face, or null
  if (still_image()) return S.show === 'image' ? ready().face : null;
  if (S.show === 'preview') return S.video.preview.result.face;
  const L = S.page === 'result' && S.video.run.result.faces; if (!L || !L.length) return null;
  let i = L.findIndex((f) => f[0] > S.at); if (i < 0) i = L.length; const p = L[Math.max(0, i - 1)], q = L[Math.min(i, L.length - 1)], m = q[0] > p[0] && q[0] - p[0] < .5 ? clamp((S.at - p[0]) / (q[0] - p[0]), 0, 1) : 0;
  return [1, 2, 3].map((k) => p[k] + (q[k] - p[k]) * m);
}
function lookImage() {              // zoom and position. At 100%, one pixel of the image is one CSS pixel
  const f = face(), on = S.show === 'image', near = f ? clamp(.55 / f[2], 1, 5) : 1, full = on ? S.video.width / $('stage').clientWidth : 1, z = Math.max(1, S.full ? full : S.zoom ? near : 1);
  const c = (S.center || (f ? [f[0], f[1]] : [.5, .5])).map((x) => clamp(x, .5 / z, 1 - .5 / z)); S.view = { z, c };
  for (const m of document.querySelectorAll('.media')) m.style.transform = z > 1 ? `translate(${(.5 - c[0] * z) * 100}%, ${(.5 - c[1] * z) * 100}%) scale(${z})` : '';
  $('zoom').hidden = near < 1.15; $('zoom').setAttribute('aria-pressed', S.zoom && !S.full); $('full').hidden = full < 1.15; $('full').setAttribute('aria-pressed', S.full); $('pan').hidden = z <= 1; mix();
}
function look() {                   // time, zoom and the line
  $('time').hidden = $('clock').hidden = still_image(); if (!still_image()) mix(); if (still_image()) return lookImage(); $('full').hidden = $('pan').hidden = true;
  const f = S.video && face(), near = f ? clamp(.55 / f[2], 1, 5) : 1, z = S.zoom ? near : 1, move = (c) => clamp(.5 - c * z, 1 - z, 0) * 100;
  const css = z > 1 ? `translate(${move(f[0])}%, ${move(f[1])}%) scale(${z})` : '';
  for (const m of document.querySelectorAll('.media')) m.style.transform = css;
  $('zoom').hidden = near < 1.15; $('zoom').setAttribute('aria-pressed', S.zoom);
  $('time').value = S.at; $('time').setAttribute('aria-valuetext', `${S.at.toFixed(1)} s`);
  $('clock').textContent = S.video ? `${clock(S.at)} / ${clock(S.video.duration)}` : '';
}

// ---- texts and state
function render() {
  variant = still_image() ? '_image' : '';
  document.documentElement.lang = lang ? 'zh-CN' : 'en'; document.title = t('title');
  for (const e of document.querySelectorAll('[data-t]')) e.textContent = t(e.dataset.t);
  for (const e of document.querySelectorAll('[data-t-label]')) e.setAttribute('aria-label', t(e.dataset.tLabel));
  $('lang').textContent = lang ? 'English' : '中文'; $('lang').lang = lang ? 'en' : 'zh-CN';

  const copying = S.copy !== null, v = S.video, page = copying || !v ? 'empty' : S.page;
  $('empty').hidden = page !== 'empty'; $('work').hidden = page === 'empty';
  $('drop-title').textContent = copying ? (S.copy < 1 ? t('copying', { x: Math.floor(S.copy * 100) }) : t('reading')) : t(narrow.matches ? 'drop_narrow' : 'drop'); $('choose').textContent = t(narrow.matches ? 'choose_narrow' : 'choose');
  $('copying').hidden = $('stop-copy').hidden = !copying; $('choose').hidden = copying;
  $('copying').value = S.copy || 0; $('copying').setAttribute('aria-label', t('progress'));
  alerts(); if (page === 'empty') return;

  $('name').textContent = v.name; $('info').textContent = still_image() ? `${v.width} × ${v.height} · ${v.format}` : `${v.width} × ${v.height} · ${+v.fps.toFixed(2)} fps · ${short(v.duration)}`;
  for (const p of ['setup', 'working', 'result']) $(p).hidden = page !== p;
  place(); viewer(); if (page === 'setup') setup(); if (page === 'working') working(v.run); if (page === 'result') if (still_image()) resultImage(ready()); else result(v.run.result);
}
function place() {                  // the levels: before the start for a video, beside the result for an image
  const img = still_image(), box = $('levels'), next = img ? $('get') : $('skip-box');
  if (box.nextElementSibling !== next) next.before(box); if (!img) box.hidden = false;
  $('skip-box').hidden = $('preview').hidden = $('steps').lastElementChild.hidden = img; $('heavy-note').hidden = img || level() !== 'heavy';
  if (img && S.page === 'result') for (const e of document.querySelectorAll('[name=level]')) { const r = ready(), why = r.skipped[e.value]; e.disabled = !r.after.includes(e.value); e.parentElement.querySelector('i').textContent = why !== undefined ? t('not_available', { why: reason(why) }) : e.disabled ? t('wait') : ''; }
  const s = $('strength'), row = document.querySelector('[name=level]:checked').parentElement; s.hidden = !adjustable(); if (!s.hidden && row.nextElementSibling !== s) row.after(s);
  for (const b of document.querySelectorAll('[data-strength]')) b.setAttribute('aria-pressed', +b.dataset.strength === Math.round(S.strength * 100));
  const g = still_image() && ready() && ready().grain; $('grain').hidden = !(g && g.denoised); $('denoise').checked = S.denoise; $('grain-note').textContent = t(!S.denoise ? 'grain_off' : S.strength === 0 ? 'grain_zero' : 'grain_on');
  $('amount').value = Math.round(S.strength * 100); $('amount-text').textContent = $('amount').value + '%'; $('amount').setAttribute('aria-valuetext', $('amount').value + '%');
}
function alerts() {
  const key = JSON.stringify([S.alerts, S.refused, S.check, lang, variant]), box = $('alert'); if (box.dataset.key === key) return; box.dataset.key = key;
  box.hidden = !S.alerts.length; box.replaceChildren();
  for (const code of S.alerts) {
    const file = S.refused, [name, next] = problem(code), title = file ? fill(REFUSED[code][lang], { f: file.file }) : name, soft = ['no_face', 'no_face_skip', 'cg_face', 'busy'].includes(code), i = icon(soft ? 'warn' : 'error'); i.classList.add(soft ? 'orange' : 'red');
    box.append(i, make('p', { className: 'title', textContent: title }), make('p', { textContent: next }));
    if (file && file.kept) box.append(make('p', { textContent: t('kept', { x: plain(file.kept) }) }));
  }
  if (S.check && S.alerts.length) { const b = make('button', { type: 'button', textContent: t('retry') }); b.onclick = checkSetup; box.append(make('div', { className: 'actions' }, b)); }
}
function viewer() {
  const two = S.show !== 'frame', vids = S.show === 'play', busy = S.page === 'working' || running();
  for (const l of ['after', 'before']) { media(l, 'video').hidden = !vids; media(l, 'img').hidden = vids || (l === 'before' && !two); }
  $('before').hidden = $('compare').hidden = !two; $('before').classList.toggle('split', two); $('after').classList.toggle('split', S.show === 'image');
  media('after', 'img').alt = t('frame_of', { x: `${S.at.toFixed(1)} s` });
  $('play').hidden = !vids; $('play').textContent = t(vids && !player().paused ? 'pause' : 'play'); $('time').disabled = busy; $('bar').hidden = S.page === 'working';
  look(); let h = '';
  if (S.page === 'setup' && !busy) {
    const p = S.video.preview && S.video.preview.state === 'done' && Math.abs(S.video.preview.result.at - S.at) < 1e-3 && S.video.preview.result;
    if (p && !p.after.length) h = t('hint_none', { why: reason(p.why) });
    else if (p && S.show === 'preview') h = (p.strength < .995 ? t('hint_weak', { x: Math.round(p.strength * 100), why: reason(p.why) }) + (lang ? '' : ' ') : '') + t('hint_preview');
  }
  if (S.show === 'image' && S.view.z > 1) h = t('hint_pan');
  if (S.show === 'stills') h = t('hint_stills');
  $('hint').hidden = !h; if ($('hint').textContent !== h) $('hint').textContent = h;
}
function arrange(box, ...list) {     // put the buttons in this order. Do not move them if the order is correct, because a move loses the keyboard focus
  if (list.some((e, i) => box.children[i] !== e)) box.append(...list);
  for (const e of list) { const first = e === list[0] && box.id !== 'more'; e.classList.toggle('primary', first); e.classList.toggle('plain', !first && (e.id === 'other' || e.id === 'new')); }
}
const seconds = (x) => { const s = String(x), d = (s.split('.')[1] || '').length; return d > 2 ? s : x.toFixed(2); };
function setup() {
  const [lead, ...rest] = S.refused ? [$('other'), $('run'), $('preview')] : [$('run'), $('preview'), $('other')]; arrange($('cta'), lead); arrange($('more'), ...rest);
  $('skip-title').textContent = S.skips.length ? t('skip_count', { n: S.skips.length }) : t('skip');
  const p = S.video.preview, busy = p && p.state === 'running', b = $('preview');
  $('run').disabled = $('other').disabled = $('add').disabled = busy; b.disabled = S.stopping;
  b.textContent = S.stopping ? t('cancelling') : busy ? t('preview_stop', { x: Math.floor(100 * Math.min(1, p.done / (p.total || 1))) }) : t('preview');
  $('skips').replaceChildren(...S.skips.map((s, i) => {
    const x = `${seconds(s[0])}–${seconds(s[1])} s`, del = make('button', { type: 'button', className: 'plain', textContent: '✕', title: t('remove', { x }), disabled: busy }); del.setAttribute('aria-label', t('remove', { x }));
    del.onclick = () => { S.skips.splice(i, 1); stale(); $('from').focus(); }; return make('li', {}, make('span', { textContent: x }), del);
  }));
  $('skip-error').hidden = !S.skipError; $('skip-error').textContent = S.skipError ? t(S.skipError, { x: S.video.duration.toFixed(2) }) : '';
}
function working(j) {
  const order = ['analyze', 'retouch', 'check'], n = order.indexOf(j.stage), now = t('now', { n: n + 1, x: t(j.stage) });
  if ($('stage-now').textContent !== now) $('stage-now').textContent = now;
  for (const li of $('steps').children) { const k = order.indexOf(li.dataset.stage); li.classList.toggle('past', k < n); if (k === n) li.setAttribute('aria-current', 'step'); else li.removeAttribute('aria-current'); }
  $('done').value = Math.min(1, j.done / (j.total || 1)); $('count').textContent = t('count', { a: j.done, b: Math.max(j.total, j.done), t: short(j.elapsed) });
  $('cancel').disabled = S.stopping; if (S.stopping) $('cancel').textContent = t('cancelling');
}
const line = (name, color, text) => { const i = icon(name); i.classList.add(color); return make('p', { className: 'status' }, i, make('span', { textContent: text })); };
function resultImage(r) {
  const made = r.after.length > 0, v = S.video;
  $('summary').hidden = $('download').hidden = $('levels').hidden = !made; $('qa').hidden = $('untouched').hidden = $('again').hidden = true; $('force').hidden = !r.cg; $('urgent').replaceChildren(); $('notes').replaceChildren();
  arrange($('get'), ...(made && !S.refused ? [$('download'), $('force'), $('new')] : r.cg && !S.refused ? [$('force'), $('new'), $('download')] : [$('new'), $('download'), $('force')]), $('again'));
  if (!made) { $('notes').append(line('info', 'blue', t('hint_none_image', { why: reason(r.why) }))); return; }
  const all = v.levels.length, n = r.after.length, wait_more = running() && S.video.run.state === 'running';
  $('summary').replaceChildren(...line('ok', 'green', wait_more ? t('part_image', { x: t(r.after[0]), a: n, b: all }) : t('done', { t: short(v.run.elapsed), a: r.retouched, b: r.faces })).childNodes); $('download').href = url(`file/${source()}?save`);
  const wait = S.adjusting && adjustable(); $('new').disabled = S.adjusting; $('force').disabled = S.adjusting || running(); $('download').textContent = t(wait ? 'updating_image' : 'download'); $('download').toggleAttribute('aria-disabled', wait); if (wait) $('download').removeAttribute('href');
  if (r.strength < .995) $('notes').append(line('info', 'blue', t('weak_image', { x: Math.round(r.strength * 100), why: reason(r.why) }))); else if (r.why && !r.cg) $('notes').append(line('info', 'blue', t('some_image', { why: reason(r.why) })));
  if (r.cg) $('notes').append(line('warn', 'orange', t('cg_image', { n: r.cg })));
  if (r.ai || r.aigc) $('notes').append(line('info', 'blue', t('ai_image')));
  if (v.c2pa) $('notes').append(line('warn', 'orange', t('c2pa')));
  if (v.more) $('notes').append(line('info', 'blue', t('more_image')));
  $('notes').append(line('info', 'blue', t('exif_image')));
}
function result(r) {
  const made = !!r.output;
  $('summary').hidden = $('download').hidden = $('qa').hidden = !made; $('force').hidden = true; $('untouched').hidden = !r.skipped.length; $('again').hidden = !made && !skipped();
  if ($('get').lastElementChild !== $('force')) $('get').append($('force'));       // it is only for images. arrange() needs the other buttons first
  if (made && !S.refused) arrange($('get'), $('download'), $('again'), $('new')); else if (made) arrange($('get'), $('new'), $('download'), $('again')); else arrange($('get'), $('new'), $('again'), $('download'));
  const rows = (id, list) => $(id).querySelector('.times').replaceChildren(...list.map(([a, b, text]) => {
    const e = make('button', { type: 'button' }, make('span', { textContent: b === null ? `${a.toFixed(2)} s` : `${a.toFixed(2)}–${b.toFixed(2)} s` }), make('span', { textContent: text })); e.onclick = () => { player().pause(); seek(a); }; return make('li', {}, e);
  }));
  rows('untouched', r.skipped.map((x) => [x.start, x.end, reason(x.why)]));
  $('notes').replaceChildren(); $('urgent').replaceChildren();
  if (r.short) $('urgent').append(line('warn', 'orange', t(made ? 'short' : 'short_no_file', { a: r.short[0], b: r.short[1] })));
  if (!made) return;
  $('summary').replaceChildren(...line('ok', 'green', t('done', { t: short(S.video.run.elapsed), a: r.retouched, b: r.frames })).childNodes);
  for (const [name, file] of [['download', 'output'], ['get-compare', 'compare'], ['get-frames', 'frames'], ['get-log', 'log']]) $(name).href = url(`file/${file}?save`);
  const q = r.qa || {}, jumps = [...Object.entries(q.fail_frames || {}).map(([i]) => [i / r.fps, null, t('qa_bad')]), ...Object.entries(q.warn_frames || {}).map(([i]) => [i / r.fps, null, t('qa_jump')])].sort((a, b) => a[0] - b[0]);
  if (S.video.c2pa) $('notes').append(line('warn', 'orange', t('c2pa')));
  if (S.video.vfr) $('notes').append(line('info', 'blue', t('vfr')));
  const flicker = Math.round((q.flicker_after - q.flicker_before) * 100) >= FLICKER, bad = Object.keys(q.fail_frames || {}).length, n = jumps.length, two = (x) => (typeof x === 'number' ? x.toFixed(2) : '–');
  if (bad) $('urgent').append(line('warn', 'orange', t('jumps', { n: bad })));
  if (flicker) $('urgent').append(line('warn', 'orange', t('flicker_up')));
  $('qa-title').textContent = t(flicker && n ? 'qa_both' : flicker ? 'qa_flicker' : n ? 'qa_look' : 'qa_ok', { n });
  if ($('qa').dataset.run !== $('download').href + S.version) { $('qa').dataset.run = $('download').href + S.version; $('qa').open = bad > 0; }
  $('qa-text').textContent = t('qa_text', { a: two(q.flicker_before), b: two(q.flicker_after), c: two(q.same_face) }); rows('qa', jumps);
}
function stale() { if (S.show === 'preview') { S.show = 'frame'; frame(); } S.video.preview = null; render(); }     // the preview does not match the settings now

// ---- events
async function checkSetup() {
  try { const c = await api('GET', '/api/check'); say(c.problems); S.check = !!c.problems.length; } catch (e) { say([e.code]); }
  render();
}
$('lang').onclick = () => { lang = 1 - lang; try { localStorage.setItem('lang', lang ? 'zh' : 'en'); } catch {} render(); };
$('choose').onclick = $('other').onclick = $('new').onclick = () => $('file').click();
$('file').onchange = (e) => { const f = e.target.files[0]; e.target.value = ''; open(f); };
$('stop-copy').onclick = () => { const x = request; if (x) { request = null; S.copy = null; x.onabort = null; x.abort(); render(); $(S.video ? 'name' : 'choose').focus(); } };
$('setup').onsubmit = (e) => { e.preventDefault(); if (pending()) start('run'); };
for (const i of ['from', 'to']) $(i).onkeydown = (e) => { if (e.key === 'Enter') { e.preventDefault(); add(); } };
$('preview').onclick = () => { if (running()) stop(); else if (pending()) start('preview'); };
$('cancel').onclick = stop;
$('force').onclick = () => { S.strength = 1; S.denoise = true; start('run', true); };
$('again').onclick = () => { players(false); say([]); S.show = 'frame'; S.video.preview = null; frame(); go('setup'); };
$('add').onclick = add;
const pending = () => !($('from').value.trim() || $('to').value.trim()) || add();       // the user typed a range but did not press Add
function add() {
  $('skip-box').open = true;
  const [a, b] = ['from', 'to'].map((i) => { const x = $(i).value.trim().replace(',', '.'); return /^\d+(\.\d+)?$/.test(x) ? +x : NaN; });
  S.skipError = !(a < b) ? 'skip_error' : a >= S.video.duration && S.video.duration ? 'skip_after_end' : null;
  if (S.skipError) { render(); $('from').focus(); return false; }
  S.skips = [...S.skips, [a, b]].sort((x, y) => x[0] - y[0]); $('from').value = $('to').value = ''; stale(); $('from').focus(); return true;
}
$('amount').oninput = (e) => { S.strength = e.target.value / 100; image(); };
$('amount').onchange = adjust;
$('denoise').onchange = (e) => { S.denoise = e.target.checked; adjust(); };
for (const b of document.querySelectorAll('[data-strength]')) b.onclick = () => { S.strength = b.dataset.strength / 100; image(); adjust(); };
$('choices').onchange = (e) => { if (e.target.name !== 'level') return; S.chosen[S.video.kind] = level(); render(); if (S.show === 'image') image(); if (S.show === 'preview') draw('preview', url(`file/${level()}?${S.version}`), url(`file/before?${S.version}`)); };
$('wipe').oninput = (e) => $('stage').style.setProperty('--pos', e.target.value + '%');
$('time').oninput = (e) => { if (S.show === 'play') player().pause(); seek(+e.target.value); };
$('time').onkeydown = (e) => { const d = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[e.key]; if (d) { e.preventDefault(); if (S.show === 'play') player().pause(); seek(S.at + d / S.video.fps * (e.shiftKey ? 10 : 1)); } };
$('zoom').onclick = () => { if (S.full) { S.full = false; S.zoom = true; } else S.zoom = !S.zoom; S.center = null; render(); };
$('full').onclick = () => { S.full = !S.full; render(); };
function pan(x, y) { const { z, c } = S.view; S.center = [c[0] + x / z, c[1] + y / z].map((v) => clamp(v, .5 / z, 1 - .5 / z)); look(); }       // x and y are parts of the visible area
{
  const box = $('pan'), at = (e) => { const b = box.getBoundingClientRect(); return [(e.clientX - b.left) / b.width, (e.clientY - b.top) / b.height, b.width]; };
  const near = (e) => { const [x, , w] = at(e); return Math.abs(x - $('wipe').value / 100) * w < 24; }; let last = null, onLine = false;
  box.onpointerdown = (e) => { if (e.button) return; e.preventDefault(); box.setPointerCapture(e.pointerId); last = at(e); onLine = near(e); box.classList.toggle('moving', !onLine); };
  box.onpointermove = (e) => {
    if (!last) { box.classList.toggle('line', near(e)); return; }
    const p = at(e); if (onLine) { $('wipe').value = p[0] * 100; $('wipe').oninput({ target: $('wipe') }); } else pan(last[0] - p[0], last[1] - p[1]); last = p;
  };
  box.onpointerup = box.onpointercancel = () => { last = null; box.classList.remove('moving'); };
}
$('wipe').onkeydown = (e) => { const d = { ArrowLeft: [-.1, 0], ArrowRight: [.1, 0], ArrowUp: [0, -.1], ArrowDown: [0, .1] }[e.key]; if (d && e.shiftKey && still_image() && S.view.z > 1) { e.preventDefault(); pan(...d); } };
window.onresize = () => { if (still_image()) render(); };
$('play').onclick = play;
for (const l of ['after', 'before']) media(l, 'video').onerror = () => { if (S.show === 'play') stills(); };
for (const e of ['play', 'pause', 'ended']) player().addEventListener(e, () => S.show === 'play' && render());
narrow.onchange = render;
document.ondragover = (e) => { e.preventDefault(); document.body.classList.toggle('over', !blocked()); };
document.ondragleave = (e) => { if (!e.relatedTarget) document.body.classList.remove('over'); };
document.ondrop = (e) => { e.preventDefault(); document.body.classList.remove('over'); open(e.dataTransfer.files[0]); };

(async () => {
  const id = location.hash.slice(1); history.replaceState(null, '', '/' + location.hash); render(); await checkSetup();
  if (/^[0-9a-f]{32}$/.test(id) && !S.alerts.length) { try { enter(await api('GET', `/api/videos/${id}`)); } catch (e) { fail(e); } } else if (!S.alerts.length) $('drop-title').focus();
})();
