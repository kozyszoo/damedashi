const api = p => p;     // the session cookie authenticates; nothing secret in URLs
const TYPE = {rect:'四角', arrow:'矢印', text:'文字', page:'ページ全体'};
const $ = id => document.getElementById(id);
const home = '/';
const cv = $('cv'), ctx = cv.getContext('2d');
let D, page = 1, tool = 'rect', anns = [], ok = new Set(), verdicts = {}, nextId = 1;
let drag = null, editing = null, showBefore = false, saveTimer = null, sent = false;
let shown = '', base = '', seq = 0;
const client = Math.random().toString(36).slice(2);
const imgs = {};
const view = $('view');
let zoom = 1;                       // 「ちょうど良い大きさ」を 1 とした倍率

// ---------- 拡大・縮小 ----------
// 広い画面では、上のボタンと下の行を除いた残りの高さを表示枠に使う。狭い画面は CSS の高さのまま
const wide = matchMedia('(min-width:861px)');
function fitView() {
  if (!wide.matches) { view.style.maxHeight = ''; return; }
  const top = view.getBoundingClientRect().top + scrollY, below = view.nextElementSibling;
  const rest = below.offsetHeight + parseFloat(getComputedStyle(below).marginTop) + parseFloat(getComputedStyle($('layout')).paddingBottom);
  view.style.maxHeight = Math.max(240, Math.floor(innerHeight - top - rest)) + 'px';
}
const viewH = () => (parseFloat(getComputedStyle(view).maxHeight) || innerHeight * .7) - 2;      // 2 は枠線の分
const allScale = () => Math.min(view.clientWidth / cv.width, viewH() / cv.height, 1);
// 1ページ全体が入る大きさを基準にする。A4 の文書もスマホの画面も上下に動かさずに見える。
// 長い Web ページは、全体を入れると字が読めないので横幅に合わせる
const LONG = 2.5;
const baseScale = () => cv.height > cv.width * LONG ? Math.min(view.clientWidth / cv.width, 1) : allScale();
function applyZoom() {
  if (!cv.width || !view.clientWidth) return;
  fitView();
  cv.style.width = Math.floor(cv.width * baseScale() * zoom) + 'px';
  $('zfit').textContent = Math.round(zoom * 100) + '%';
}
const clampZoom = z => Math.min(Math.max(z, Math.min(allScale() / baseScale(), 1) * .8), Math.max(3 / baseScale(), 1));
// ページを移るとき、拡大していたら画面上の大きさ（画像1pxあたりの表示px）を次のページへ引き継ぐ。
// 倍率だけを引き継ぐと、横長→縦長のように基準の大きさが違うページで急に大きく表示される
let keepScale = null;
function rememberScale() { keepScale = cv.width > 0 && Math.abs(zoom - 1) > .02 ? baseScale() * zoom : null; }
// (x, y) に見えている場所を動かさずに倍率を変える
function setZoom(z, x, y) {
  const box = view.getBoundingClientRect();
  if (x === undefined) { x = box.left + box.width / 2; y = box.top + box.height / 2; }
  const before = cv.getBoundingClientRect(), px = (x - before.left) / before.width, py = (y - before.top) / before.height;
  zoom = clampZoom(z);
  applyZoom();
  const after = cv.getBoundingClientRect();
  view.scrollLeft += after.left + px * after.width - x;
  view.scrollTop += after.top + py * after.height - y;
}
function scrollView(dx, dy) {
  const top = view.scrollTop;
  view.scrollLeft += dx; view.scrollTop += dy;
  const rest = dy - (view.scrollTop - top);      // 端まで来たら、残りはページ全体を動かす
  if (Math.abs(rest) >= 1) window.scrollBy(0, rest);
}

function load(kind, n) {
  const key = kind + n;
  // 長い画像は大きいので、離れたページの分は手放す
  for (const old of Object.keys(imgs)) if (Math.abs(parseInt(old.replace(/\D/g, ''), 10) - n) > 2) delete imgs[old];
  if (!imgs[key]) imgs[key] = new Promise((res, rej) => {
    const i = new Image(); i.onload = () => res(i); i.onerror = () => { delete imgs[key]; rej(new Error('画像を読めません ' + key)); };
    i.src = api(kind + '/' + n);
  });
  return imgs[key];
}

// 線や番号の大きさは画像の長辺に合わせる（縦長の画面でも同じ見え方にする）
const scaleOf = c => Math.max(c.width / 1568, .75);   // 縦に長いページでも線や番号が大きくなりすぎない
// 画面表示と書き出しで同じ描画を使う
function shape(c, a, s, color) {
  if (a.type === 'page') return;
  c.save(); c.strokeStyle = color; c.fillStyle = color; c.lineWidth = 4 * s; c.lineJoin = 'round'; c.lineCap = 'round';
  if (a.type === 'rect') c.strokeRect(Math.min(a.x1, a.x2), Math.min(a.y1, a.y2), Math.abs(a.x2 - a.x1), Math.abs(a.y2 - a.y1));
  if (a.type === 'arrow') {
    const g = Math.atan2(a.y2 - a.y1, a.x2 - a.x1), h = 22 * s;
    c.beginPath(); c.moveTo(a.x1, a.y1); c.lineTo(a.x2, a.y2); c.stroke();
    c.beginPath(); c.moveTo(a.x2, a.y2);
    c.lineTo(a.x2 - h * Math.cos(g - .45), a.y2 - h * Math.sin(g - .45));
    c.lineTo(a.x2 - h * Math.cos(g + .45), a.y2 - h * Math.sin(g + .45));
    c.closePath(); c.fill();
  }
  if (a.type === 'text') {
    c.font = `bold ${24 * s}px sans-serif`; c.textBaseline = 'top';
    const lines = wrap(c, a.comment || '', Math.max(c.canvas.width - a.x1 - 20 * s, 260 * s));
    const w = Math.max(...lines.map(l => c.measureText(l).width));
    c.fillStyle = 'rgba(255,255,255,.92)'; c.fillRect(a.x1, a.y1, w + 12 * s, lines.length * 30 * s + 8 * s);
    c.lineWidth = 2 * s; c.strokeRect(a.x1, a.y1, w + 12 * s, lines.length * 30 * s + 8 * s);
    c.fillStyle = color; lines.forEach((l, i) => c.fillText(l, a.x1 + 6 * s, a.y1 + 6 * s + i * 30 * s));
  }
  if (a.id) {
    const x = a.type === 'rect' ? Math.min(a.x1, a.x2) : a.x1, y = a.type === 'rect' ? Math.min(a.y1, a.y2) : a.y1, r = 16 * s;
    c.font = `bold ${18 * s}px sans-serif`;
    const pw = Math.max(2 * r, c.measureText(String(a.id)).width + 12 * s);          // 「田12」のような長い番号は、丸ではなく横長の札にする
    const cx = Math.max(x, pw / 2), cy = Math.max(y - (a.type === 'text' ? r : 0), r);
    c.fillStyle = color; c.beginPath();
    if (pw > 2 * r && c.roundRect) c.roundRect(cx - pw / 2, cy - r, pw, 2 * r, r); else c.arc(cx, cy, r, 0, 7);
    c.fill();
    c.fillStyle = '#fff'; c.textAlign = 'center'; c.textBaseline = 'middle'; c.fillText(a.id, cx, cy);
  }
  c.restore();
}
function wrap(c, text, max) {
  const out = [];
  for (const para of text.split('\n')) {
    let line = '';
    for (const ch of para) {
      if (line && c.measureText(line + ch).width > max) { out.push(line); line = ''; }
      line += ch;
    }
    out.push(line);
  }
  return out;
}

async function draw() {
  const before = showBefore, n = page;
  if (shown !== (before ? 'prev' : 'img') + n) { shown = ''; ctx.clearRect(0, 0, cv.width, cv.height); }   // 前のページの絵に書き込ませない
  const img = await load(before ? 'prev' : 'img', n);
  if (n !== page || before !== showBefore) return;
  shown = (before ? 'prev' : 'img') + n;
  if (cv.width !== img.naturalWidth || cv.height !== img.naturalHeight) { cv.width = img.naturalWidth; cv.height = img.naturalHeight; }
  ctx.drawImage(img, 0, 0);
  if (keepScale !== null) { zoom = clampZoom(keepScale / baseScale()); keepScale = null; }
  applyZoom();
  const s = scaleOf(cv);
  const list = before ? D.prev.annotations.filter(a => a.page === page) : anns.filter(a => a.page === page);
  list.forEach(a => shape(ctx, a, s, before ? '#888' : '#e5342b'));
  if (drag && !before) shape(ctx, drag, s, '#e5342b');
}

function el(tag, text, cls) { const e = document.createElement(tag); if (text !== undefined) e.textContent = text; if (cls) e.className = cls; return e; }

function render() {
  $('pno').textContent = `${page} / ${D.pages}`;
  $('prevp').disabled = page === 1; $('nextp').disabled = page === D.pages;
  document.querySelectorAll('[data-tool]').forEach(b => b.classList.toggle('on', b.dataset.tool === tool));
  cv.classList.toggle('draw', tool !== 'move' && !showBefore);
  cv.classList.toggle('move', tool === 'move' || showBefore);
  $('ok').classList.toggle('okon', ok.has(page));
  $('ok').textContent = ok.has(page) ? '✓ OK' : 'このページOK';
  document.querySelectorAll('.th').forEach((t, i) => {
    const n = i + 1, c = anns.filter(a => a.page === n).length;
    t.classList.toggle('cur', n === page);
    t.querySelector('span').textContent = n + (ok.has(n) ? ' ✓' : '') + (c ? ` ●${c}` : '');
  });
  const list = $('list'); list.textContent = '';
  const mine = anns.filter(a => a.page === page);
  if (!mine.length) list.append(el('p', '指摘なし。画像の上をなぞって追加', 'mut'));
  mine.forEach(a => {
    const d = el('div', undefined, 'item'); d.tabIndex = 0;
    d.append(el('b', '#' + a.id + ' '), el('span', a.comment || '（コメントなし）'));
    d.append(el('div', [TYPE[a.type], a.category, a.priority === 'nice' ? 'できれば' : '必須', a.always ? '今後も' : '', a.reopen_of ? '直し残し' : ''].filter(Boolean).join('・'), 'mut'));
    d.onclick = () => openSheet(a);
    list.append(d);
  });
  const pl = $('prevlist'); pl.textContent = '';
  // ページが減ったときは、あふれた前回指摘を最後のページに出す
  const olds = D.prev ? D.prev.annotations.filter(a => Math.min(a.page, D.pages) === page) : [];
  $('prevwrap').style.display = D.prev ? '' : 'none';
  $('before').hidden = !(D.prev && page <= D.prev.pages);
  $('before').textContent = showBefore ? '今の版に戻る' : '前の版を表示';
  $('before').classList.toggle('on', showBefore);
  if (D.prev && !olds.length) pl.append(el('p', 'このページの前回指摘はなし', 'mut'));
  olds.forEach(a => {
    const r = a.resolution || {}, d = el('div', undefined, 'item');
    d.append(el('b', '前#' + a.id + ' '), el('span', a.comment || '（コメントなし）'));
    d.append(el('div', `対応: ${({fixed:'直した', declined:'直さない', asked:'確認したい', keep:'維持'})[r.action] || '未記録'} ${r.done || ''}`, 'mut'));
    const row = el('div', undefined, 'row');
    [['ok','直った'], ['ng','まだ']].forEach(([v, label]) => {
      const b = el('button', label); b.classList.toggle('on', verdicts[a.id] === v);
      b.onclick = () => setVerdict(a, v);
      row.append(b);
    });
    d.append(row); pl.append(d);
  });
  draw().catch(e => $('saved').textContent = e.message);
}

// 削除は必ずここを通す（直し残しを消したら「まだ」の判定も外す）
function remove(a) {
  anns = anns.filter(x => x !== a);
  if (a.reopen_of) delete verdicts[a.reopen_of];
}
function setVerdict(a, v) {
  verdicts[a.id] = v;
  const had = anns.find(x => x.reopen_of === a.id);
  if (v === 'ok') anns = anns.filter(x => x.reopen_of !== a.id);
  if (v === 'ng' && !had) {
    const c = {...a, id: nextId++, reopen_of: a.id, page: Math.min(a.page, D.pages)};
    delete c.resolution; delete c.near_text; delete c.near_shapes; delete c.views;
    anns.push(c); ok.delete(c.page);
  }
  changed();
}

function changed() {
  render();
  clearTimeout(saveTimer);
  saveTimer = setTimeout(save, 400);
}
const draft = () => ({anns, ok: [...ok], verdicts, nextId, overall: $('overall').value, client, seq: ++seq, base});
async function save(leaving = false) {
  clearTimeout(saveTimer); saveTimer = null;
  if (sent) return;
  try {
    const body = JSON.stringify(draft());
    // keepalive is limited to about 64 KB; use it only when the page is going away and the draft is small (bytes, not characters)
    const bytes = new TextEncoder().encode(body).length;
    const r = await fetch(api('api/draft'), {method: 'POST', keepalive: leaving && bytes < 60000, headers: {'Content-Type': 'application/json'}, body});
    $('saved').textContent = r.ok ? '下書き保存済み' : (await r.json()).error;
    if (r.status === 409) $('saved').style.color = 'var(--red)';
  } catch (e) { $('saved').textContent = '通信できません。サーバーを確認'; }
}
// 入力中の内容も下書きに入れる
function commit() {
  if (!editing) return;
  const {a, priority} = editing;
  a.comment = $('sh-text').value.trim(); a.priority = priority; a.always = $('sh-always').checked;
  clearTimeout(saveTimer); saveTimer = setTimeout(save, 400);
}
// 閉じる・別アプリへ移る直前に出し切る
function flush() { commit(); if (saveTimer) save(true); }
addEventListener('pagehide', flush);
addEventListener('visibilitychange', () => { if (document.hidden) flush(); });

function go(n) { rememberScale(); page = Math.min(Math.max(n, 1), D.pages); showBefore = false; drag = null; view.scrollTo(0, 0); render(); }

function chips(box, values, current, set) {
  box.textContent = '';
  values.forEach(([v, label]) => {
    const b = el('button', label); b.type = 'button'; b.classList.toggle('on', current() === v);
    b.onclick = () => { set(current() === v ? '' : v); chips(box, values, current, set); commit(); };
    box.append(b);
  });
}
function openSheet(a, isNew) {
  closeSheet();
  editing = {a, isNew, priority: a.priority || 'must'};
  $('sh-title').textContent = `#${a.id} ${TYPE[a.type]}`;
  $('sh-text').value = a.comment || '';
  $('sh-always').checked = !!a.always;
  chips($('sh-pri'), [['must','必須'], ['nice','できれば']], () => editing.priority, v => editing.priority = v || 'must');
  $('sheet').style.display = 'block';
  // 文字・ページは常に、矢印・四角は描いた直後にコメント欄へフォーカス
  if (a.type === 'text' || a.type === 'page' || isNew) $('sh-text').focus();
}
function closeSheet() {
  if (!editing) return;
  const {a} = editing;
  commit();
  // 中身の無い文字・ページ指摘は残さない
  if ((a.type === 'text' || a.type === 'page') && !a.comment) remove(a);
  editing = null; $('sheet').style.display = 'none'; changed();
}
$('sh-ok').onclick = closeSheet;
$('sh-text').oninput = () => { commit(); draw(); };
$('sh-always').onchange = commit;
$('overall').oninput = () => { clearTimeout(saveTimer); saveTimer = setTimeout(save, 400); };
$('sh-del').onclick = () => { remove(editing.a); editing = null; $('sheet').style.display = 'none'; changed(); };

function add(a) { a.id = nextId++; anns.push(a); ok.delete(a.page); changed(); openSheet(a, true); }

function pos(e) {
  const r = cv.getBoundingClientRect();
  return [Math.min(Math.max((e.clientX - r.left) * cv.width / r.width, 0), cv.width), Math.min(Math.max((e.clientY - r.top) * cv.height / r.height, 0), cv.height)];
}
// 1本指は描く（移動ではスクロール）、2本指は拡大・縮小と移動
const fingers = new Map();
let pinch = null, pan = null;
const two = () => {
  const [a, b] = [...fingers.values()];
  return {d: Math.hypot(a.x - b.x, a.y - b.y) || 1, x: (a.x + b.x) / 2, y: (a.y + b.y) / 2};
};
// 2本指は画像の外の余白でも受け取る（細く表示していると画像に指が2本載らない）
view.addEventListener('pointerdown', e => {
  if (e.button > 0 || (e.target !== cv && e.pointerType === 'mouse')) return;   // スクロールバーはそのまま使う
  e.preventDefault(); view.setPointerCapture(e.pointerId);
  if (e.isPrimary) { fingers.clear(); pinch = null; }
  fingers.set(e.pointerId, {x: e.clientX, y: e.clientY});
  if (fingers.size === 2) { drag = null; pan = null; pinch = {...two(), zoom}; draw(); return; }
  if (fingers.size > 2 || pinch) return;
  if (tool === 'move' || showBefore || e.target !== cv) { pan = {x: e.clientX, y: e.clientY}; return; }
  closeSheet();
  if (shown !== 'img' + page) return;
  const [x, y] = pos(e);
  drag = {type: tool, page, x1: x, y1: y, x2: x, y2: y};
});
view.addEventListener('pointermove', e => {
  if (!fingers.has(e.pointerId)) return;
  fingers.set(e.pointerId, {x: e.clientX, y: e.clientY});
  if (pinch) {
    if (fingers.size < 2) return;
    const now = two();
    setZoom(pinch.zoom * now.d / pinch.d, now.x, now.y);
    scrollView(pinch.x - now.x, pinch.y - now.y);
    pinch.x = now.x; pinch.y = now.y;
  } else if (pan) {
    scrollView(pan.x - e.clientX, pan.y - e.clientY);
    pan = {x: e.clientX, y: e.clientY};
  } else if (drag) { [drag.x2, drag.y2] = pos(e); if (drag.type !== 'text') draw(); }
});
view.addEventListener('pointerup', e => {
  fingers.delete(e.pointerId); pan = null;
  if (pinch) { if (!fingers.size) pinch = null; return; }
  if (!drag) return;
  const d = drag; drag = null;
  if (d.type === 'text') { d.x2 = d.x1; d.y2 = d.y1; return add(d); }
  if (Math.hypot(d.x2 - d.x1, d.y2 - d.y1) < 12) return draw();
  add(d);
});
view.addEventListener('pointercancel', e => { fingers.delete(e.pointerId); if (!fingers.size) pinch = null; pan = null; drag = null; draw(); });
view.addEventListener('wheel', e => {          // トラックパッドのつまむ操作と ⌘/Ctrl＋ホイール
  if (!(e.ctrlKey || e.metaKey)) return;
  e.preventDefault();
  setZoom(zoom * Math.exp(-Math.max(-50, Math.min(50, e.deltaY)) * .01), e.clientX, e.clientY);
}, {passive: false});
$('zin').onclick = () => setZoom(zoom * 1.3);
$('zout').onclick = () => setZoom(zoom / 1.3);
$('zfit').onclick = () => { setZoom(1); view.scrollLeft = 0; };
$('zall').onclick = () => { setZoom(allScale() / baseScale()); view.scrollTo(0, 0); };
addEventListener('resize', applyZoom);

// ---------- 左右の欄を畳む（会議の画面共有中に、中央を大きく見せる）----------
const FOLD = 'vr-fold';
function applyFold(save) {
  const l = $('layout'), st = JSON.parse(localStorage.getItem(FOLD) || '{}');
  l.classList.toggle('nol', !!st.l); l.classList.toggle('nor', !!st.r);
  $('foldl').classList.toggle('on', !!st.l); $('foldr').classList.toggle('on', !!st.r);
  applyZoom();
}
function toggleFold(side) {
  const st = JSON.parse(localStorage.getItem(FOLD) || '{}');
  st[side] = !st[side]; localStorage.setItem(FOLD, JSON.stringify(st));
  applyFold(); setZoom(zoom);
}
$('foldl').onclick = () => toggleFold('l');
$('foldr').onclick = () => toggleFold('r');
try { applyFold(); } catch (e) {}

document.querySelectorAll('[data-tool]').forEach(b => b.onclick = () => { tool = b.dataset.tool; render(); });
$('prevp').onclick = () => { closeSheet(); go(page - 1); };
$('nextp').onclick = () => { closeSheet(); go(page + 1); };
$('pagec').onclick = () => add({type: 'page', page, x1: 0, y1: 0, x2: 0, y2: 0});
$('before').onclick = () => { closeSheet(); showBefore = !showBefore; render(); };
$('undo').onclick = () => {
  closeSheet();
  const last = [...anns].reverse().find(a => a.page === page);
  if (!last) return;
  remove(last); changed();
};
$('ok').onclick = () => {
  closeSheet();
  if (ok.has(page)) ok.delete(page); else { ok.add(page); if (page < D.pages) { rememberScale(); page++; view.scrollTo(0, 0); } showBefore = false; }
  changed();
};
addEventListener('keydown', e => {
  if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) {
    if (sent || e.isComposing) return;
    e.preventDefault();                       // フォーカス中のボタンを一緒に押さない
    if (e.repeat) return;                     // 押しっぱなしで送信まで進まない
    if (editing) closeSheet();
    else if ($('send').style.display === 'block') $('send-go').click();
    return;
  }
  if (/TEXTAREA|INPUT/.test(e.target.tagName)) return;
  if ((e.metaKey || e.ctrlKey) && e.key === 'z') { e.preventDefault(); return $('undo').click(); }
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  const t = {v:'move', r:'rect', a:'arrow', t:'text'}[e.key.toLowerCase()];
  if (t) { tool = t; render(); }
  else if (e.key === '+' || e.key === '=' || e.key === ';') setZoom(zoom * 1.3);
  else if (e.key === '-') setZoom(zoom / 1.3);
  else if (e.key === '0') setZoom(1);
  else if (e.key === '[') toggleFold('l');
  else if (e.key === ']') toggleFold('r');
  else if (e.key === 'ArrowLeft') $('prevp').click();
  else if (e.key === 'ArrowRight') $('nextp').click();
  else if (e.key.toLowerCase() === 'o') $('ok').click();
});

$('submit').onclick = () => {
  closeSheet();
  const seen = new Set([...ok, ...anns.map(a => a.page)]);
  const unseen = []; for (let i = 1; i <= D.pages; i++) if (!seen.has(i)) unseen.push(i);
  const open = D.prev ? D.prev.annotations.filter(a => !verdicts[a.id]).length : 0;
  $('send-sum').textContent = `指摘 ${anns.length} 件、OK ${ok.size} ページ。` +
    (unseen.length ? ` 未確認: ${unseen.join(', ')} ページ。` : '') + (open ? ` 前回の指摘で未回答 ${open} 件。` : '');
  $('send').style.display = 'block';
  $('overall').focus();
};
$('send-back').onclick = () => $('send').style.display = 'none';
$('send-go').onclick = async () => {
  const b = $('send-go'); b.disabled = true; b.textContent = '送信中';
  try {
    clearTimeout(saveTimer); saveTimer = null;
    const d = draft();
    // only coordinates and text are sent; the server draws the marked-up images itself
    // the notes travel once; the draft part only carries the client and its counter
    const r = await fetch(api('api/submit'), {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({annotations: anns, ok_pages: [...ok].sort((a, b) => a - b), verdicts, overall: $('overall').value.trim(), draft: {client, seq: d.seq, base}, client, seq: d.seq, base})});
    if (!r.ok) throw new Error((await r.json().catch(() => ({}))).error || r.status);
    sent = true;
    document.body.textContent = '';
    const p = el('p', `送信しました（指摘 ${anns.length} 件）。`); p.style.padding = '24px';
    const back = el('a', '依頼の一覧へ戻る'); back.href = home; p.append(document.createElement('br'), back);
    document.body.append(p);
  } catch (e) {
    b.disabled = false; b.textContent = 'この内容で送る';
    $('send-sum').textContent = '送れませんでした: ' + e.message;
  }
};

(async () => {
  const r = await fetch(api('api/data'));
  if (!r.ok) return document.body.textContent = 'URL が正しくありません';
  D = await r.json();
  if (D.submitted) return document.body.textContent = 'この回は送信済みです';
  $('home').href = home; $('home').title = '依頼の一覧';
  $('title').textContent = `${D.name} r${D.round}`;
  if (D.draft) base = `${D.draft.client}:${D.draft.seq}`;
  if (D.prev && D.prev.pages !== D.pages) $('saved').textContent = `ページ数が ${D.prev.pages} → ${D.pages} に変化。前回指摘の位置がずれることあり`;
  if (D.draft) { anns = D.draft.anns; ok = new Set(D.draft.ok); verdicts = D.draft.verdicts; nextId = D.draft.nextId; $('overall').value = D.draft.overall || ''; }
  for (let i = 1; i <= D.pages; i++) {
    const t = el('div', undefined, 'th'), im = el('img'); im.src = api('img/' + i); im.loading = 'lazy'; im.alt = i + 'ページ';
    t.append(im, el('span', String(i))); t.onclick = () => { closeSheet(); go(i); }; $('thumbs').append(t);
  }
  render();
})();
