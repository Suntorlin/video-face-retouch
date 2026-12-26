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
  video: null,        // the answer of the server for the open video
  page: 'empty',      // empty, setup, working or result
  show: 'frame',      // the viewer: frame, preview, play (two videos) or stills (two images of the finished video)
  copy: null,         // while a file is copied: 0 to 1
  alerts: [], refused: null, check: false, at: 0, skips: [], skipError: null, zoom: true, stopping: false, version: 0,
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
  if (!file || request || running() || !await spare() || request) return;
  say([]); S.copy = 0; render(); $('drop-title').focus();
  const old = S.video, x = request = new XMLHttpRequest();
  const end = (code) => { request = null; S.copy = null; if (code) { fail({ code }, REFUSED[code] && { file: plain(file.name), kept: S.video && S.video.name }); $('alert').focus(); } else render(); };
  x.open('POST', '/api/videos'); x.setRequestHeader('X-Name', encodeURIComponent(file.name));
  x.upload.onprogress = (e) => { S.copy = e.loaded / e.total; render(); };
  x.onload = () => {
    let r = {}; try { r = JSON.parse(x.responseText); } catch {}
    if (x.status !== 201) return end(r.error || 'internal');
    if (old) api('DELETE', `/api/videos/${old.id}`).catch(() => {});
    S.skips = []; S.skipError = null; $('from').value = $('to').value = ''; end(); enter(r);
  };
  x.onerror = async () => { try { await api('GET', '/api/check'); end('internal'); } catch (e) { end(e.code); } };
  x.onabort = () => end();
  // The server checks the space too. Check here first, because a server that refuses a large upload closes the connection
  api('GET', '/api/check').then((c) => { if (request !== x) return; if (c.problems.length) { S.check = true; request = null; S.copy = null; say(c.problems); render(); } else if (file.size > c.room) end('disk_full'); else x.send(file); }, (e) => end(e.code));
}

// ---- pages
const running = () => S.video && [S.video.run, S.video.preview].some((j) => j && j.state === 'running');
function enter(v) {           // open a video, also after the page loads again
  S.video = v; history.replaceState(null, '', '/#' + v.id);
  $('stage').style.setProperty('--ratio', v.width / v.height); $('time').max = Math.max(0, v.duration - 1 / v.fps);
  const last = v.run || v.preview;
  if (last) { S.skips = last.settings.skip; if (last.settings.level) level(last.settings.level); }
  $('skip-box').open = S.skips.length > 0; S.at = v.duration / 2; still++;
  if (v.run && v.run.state === 'running') { go('working'); frame(); follow(); }
  else if (v.run && v.run.state === 'done') finished();
  else { go('setup'); frame(); if (v.preview && v.preview.state === 'running') follow(); else if (v.preview && v.preview.state === 'done') previewed(); }
}
function go(page) {
  S.page = page; render();
  ({ empty: $('drop-title'), setup: $('name'), working: $('stage-now'), result: $('name') })[page].focus({ preventScroll: page !== 'result' });
}
async function follow() {     // read the progress until the task ends
  clearTimeout(poll); const id = S.video.id;
  try {
    let v; try { v = await api('GET', `/api/videos/${id}`); } catch (e) { if (e.code !== 'offline') throw e; await new Promise((r) => setTimeout(r, 1500)); v = await api('GET', `/api/videos/${id}`); }
    if (!S.video || S.video.id !== id) return;
    S.video = v;
  } catch (e) { return fail(e); }
  if (running()) { render(); poll = setTimeout(follow, 400); } else ended();
}
function ended() {
  S.stopping = false; const v = S.video, job = S.page === 'working' ? v.run : v.preview;
  if (job && job.state === 'failed') say([job.error]);
  if (S.page === 'working') { if (job.state === 'done') finished(); else go('setup'); }
  else if (job && job.state === 'done') previewed(); else render();
}
async function start(kind) {
  if (running() || (kind === 'run' && !await spare())) return;
  say([]); const body = { skip: S.skips, level: level(), at: S.at };
  try { S.video = await api('POST', url(kind), body); } catch (e) { if (e.code !== 'busy') return fail(e); say(['busy']); try { S.video = await api('GET', `/api/videos/${S.video.id}`); } catch (x) { return fail(x); } if (!running()) return render(); say([]); }
  if (S.video.run && S.video.run.state === 'running') { frame(); go('working'); } else render();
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
  if (set) document.querySelector(`[name=level][value=${set}]`).checked = true;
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
const frame = () => draw('frame', url(`frame?at=${S.at}`));
const stills = () => draw('stills', url(`frame?of=output&at=${S.at}`), url(`frame?at=${S.at}`));
function previewed() {
  const p = S.video.preview.result; S.at = p.at; S.version++;
  if (p.after.length) draw('preview', url(`file/${level()}?${S.version}`), url(`file/before?${S.version}`)); else { S.show = 'frame'; frame(); }
}
function finished() {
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
  if (S.show === 'preview') return S.video.preview.result.face;
  const L = S.page === 'result' && S.video.run.result.faces; if (!L || !L.length) return null;
  let i = L.findIndex((f) => f[0] > S.at); if (i < 0) i = L.length; const p = L[Math.max(0, i - 1)], q = L[Math.min(i, L.length - 1)], m = q[0] > p[0] && q[0] - p[0] < .5 ? clamp((S.at - p[0]) / (q[0] - p[0]), 0, 1) : 0;
  return [1, 2, 3].map((k) => p[k] + (q[k] - p[k]) * m);
}
function look() {                   // time, zoom and the line
  const f = S.video && face(), near = f ? clamp(.55 / f[2], 1, 5) : 1, z = S.zoom ? near : 1, move = (c) => clamp(.5 - c * z, 1 - z, 0) * 100;
  const css = z > 1 ? `translate(${move(f[0])}%, ${move(f[1])}%) scale(${z})` : '';
  for (const m of document.querySelectorAll('.media')) m.style.transform = css;
  $('zoom').hidden = near < 1.15; $('zoom').setAttribute('aria-pressed', S.zoom);
  $('time').value = S.at; $('time').setAttribute('aria-valuetext', `${S.at.toFixed(1)} s`);
  $('clock').textContent = S.video ? `${clock(S.at)} / ${clock(S.video.duration)}` : '';
}

// ---- texts and state
function render() {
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

  $('name').textContent = v.name; $('info').textContent = `${v.width} × ${v.height} · ${+v.fps.toFixed(2)} fps · ${short(v.duration)}`;
  for (const p of ['setup', 'working', 'result']) $(p).hidden = page !== p;
  viewer(); if (page === 'setup') setup(); if (page === 'working') working(v.run); if (page === 'result') result(v.run.result);
}
function alerts() {
  const key = JSON.stringify([S.alerts, S.refused, S.check, lang]), box = $('alert'); if (box.dataset.key === key) return; box.dataset.key = key;
  box.hidden = !S.alerts.length; box.replaceChildren();
  for (const code of S.alerts) {
    const file = S.refused, [name, next] = problem(code), title = file ? fill(REFUSED[code][lang], { f: file.file }) : name, soft = ['no_face', 'no_face_skip', 'busy'].includes(code), i = icon(soft ? 'warn' : 'error'); i.classList.add(soft ? 'orange' : 'red');
    box.append(i, make('p', { className: 'title', textContent: title }), make('p', { textContent: next }));
    if (file && file.kept) box.append(make('p', { textContent: t('kept', { x: plain(file.kept) }) }));
  }
  if (S.check && S.alerts.length) { const b = make('button', { type: 'button', textContent: t('retry') }); b.onclick = checkSetup; box.append(make('div', { className: 'actions' }, b)); }
}
function viewer() {
  const two = S.show !== 'frame', vids = S.show === 'play', busy = S.page === 'working' || running();
  for (const l of ['after', 'before']) { media(l, 'video').hidden = !vids; media(l, 'img').hidden = vids || (l === 'before' && !two); }
  $('before').hidden = $('compare').hidden = !two; $('before').classList.toggle('split', two);
  media('after', 'img').alt = t('frame_of', { x: `${S.at.toFixed(1)} s` });
  $('play').hidden = !vids; $('play').textContent = t(vids && !player().paused ? 'pause' : 'play'); $('time').disabled = busy; $('bar').hidden = S.page === 'working';
  let h = '';
  if (S.page === 'setup' && !busy) {
    const p = S.video.preview && S.video.preview.state === 'done' && Math.abs(S.video.preview.result.at - S.at) < 1e-3 && S.video.preview.result;
    if (p && !p.after.length) h = t('hint_none', { why: reason(p.why) });
    else if (p && S.show === 'preview') h = (p.strength < .995 ? t('hint_weak', { x: Math.round(p.strength * 100), why: reason(p.why) }) + (lang ? '' : ' ') : '') + t('hint_preview');
  }
  if (S.show === 'stills') h = t('hint_stills');
  $('hint').hidden = !h; if ($('hint').textContent !== h) $('hint').textContent = h; look();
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
  $('heavy-note').hidden = level() !== 'heavy';
  $('skip-error').hidden = !S.skipError; $('skip-error').textContent = S.skipError ? t(S.skipError, { x: S.video.duration.toFixed(2) }) : '';
}
function working(j) {
  const order = ['analyze', 'retouch', 'check'], n = order.indexOf(j.stage), now = t('now', { n: n + 1, x: t(j.stage) });
  if ($('stage-now').textContent !== now) $('stage-now').textContent = now;
  for (const li of $('steps').children) { const k = order.indexOf(li.dataset.stage); li.classList.toggle('past', k < n); if (k === n) li.setAttribute('aria-current', 'step'); else li.removeAttribute('aria-current'); }
  $('done').value = Math.min(1, j.done / (j.total || 1)); $('count').textContent = t('count', { a: j.done, b: Math.max(j.total, j.done), t: short(j.elapsed) });
  $('cancel').disabled = S.stopping; if (S.stopping) $('cancel').textContent = t('cancelling');
}
function result(r) {
  const made = !!r.output, line = (name, color, text) => { const i = icon(name); i.classList.add(color); return make('p', { className: 'status' }, i, make('span', { textContent: text })); };
  $('summary').hidden = $('download').hidden = $('qa').hidden = !made; $('untouched').hidden = !r.skipped.length; $('again').hidden = !made && !skipped();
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
for (const r of document.querySelectorAll('[name=level]')) r.onchange = () => { render(); if (S.show === 'preview') draw('preview', url(`file/${level()}?${S.version}`), url(`file/before?${S.version}`)); };
$('wipe').oninput = (e) => $('stage').style.setProperty('--pos', e.target.value + '%');
$('time').oninput = (e) => { if (S.show === 'play') player().pause(); seek(+e.target.value); };
$('time').onkeydown = (e) => { const d = { ArrowLeft: -1, ArrowDown: -1, ArrowRight: 1, ArrowUp: 1 }[e.key]; if (d) { e.preventDefault(); if (S.show === 'play') player().pause(); seek(S.at + d / S.video.fps * (e.shiftKey ? 10 : 1)); } };
$('zoom').onclick = () => { S.zoom = !S.zoom; look(); };
$('play').onclick = play;
for (const l of ['after', 'before']) media(l, 'video').onerror = () => { if (S.show === 'play') stills(); };
for (const e of ['play', 'pause', 'ended']) player().addEventListener(e, () => S.show === 'play' && render());
narrow.onchange = render;
document.ondragover = (e) => { e.preventDefault(); document.body.classList.toggle('over', !running()); };
document.ondragleave = (e) => { if (!e.relatedTarget) document.body.classList.remove('over'); };
document.ondrop = (e) => { e.preventDefault(); document.body.classList.remove('over'); open(e.dataTransfer.files[0]); };

(async () => {
  const id = location.hash.slice(1); history.replaceState(null, '', '/' + location.hash); render(); await checkSetup();
  if (/^[0-9a-f]{32}$/.test(id) && !S.alerts.length) { try { enter(await api('GET', `/api/videos/${id}`)); } catch (e) { fail(e); } } else if (!S.alerts.length) $('drop-title').focus();
})();
