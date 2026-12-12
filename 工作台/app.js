/* VOC 工作台新版界面（上）：公共部分 + 今天 + 声音。行动 / 内容 / 评测 / Agent 在 app2.js。
   数据：页面打开时注入的 VOC（serve.py 的 page_data）；写操作走 /api/loop/* 和 /api/eval，返回最新的 loop 后原地重画。 */
'use strict';
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fmt = n => n == null ? '—' : Number(n).toLocaleString('en-US');
const short = n => n == null ? '—' : n >= 1e6 ? (n / 1e6).toFixed(1).replace(/\.0$/, '') + 'M' : n >= 1e4 ? Math.round(n / 1e3) + 'K' : n >= 1e3 ? (n / 1e3).toFixed(1).replace(/\.0$/, '') + 'K' : String(n);
const LINE = (VOC.line || {}).id || '';
const OWN = ((VOC.config || {}).own || {}).asin || '';
const OWN_LABEL = (VOC.line || {}).ownLabel || '你的产品';
const DET = (VOC.details || {})[OWN] || {};
const HOT = VOC.hot || {};
const CONTENT = VOC.content || {};
const LOCAL = new Set(VOC.videosLocal || []);
let LOOP = VOC.loop || { rows: [], cards: [] };
let EVAL = VOC.eval || null;
let SPEND = VOC.spend || {};
const S = { view: 'today', arg: '', pol: 'neg', stage: '', tag: '', csub: 'hot', cform: '', cfilter: 'hot', cmore: 60 };

const THEME = Object.fromEntries((DET.themes || []).map(t => [t.tag, t]));
const CMP = Object.fromEntries((((DET.compare || {}).rows) || []).map(r => [r.name, r]));
const XP = Object.fromEntries((((DET.xplat || {}).rows) || []).map(r => [r.name, r]));
const VID = {};
(HOT.videos || []).forEach((v, i) => { VID[v.id] = { ...v, src: '品类爆款', rank: i }; });
(HOT.byVideo || []).forEach(v => { VID[v.id] = { ...(VID[v.id] || {}), ...v, cm: v }; });
Object.values(CONTENT.products || {}).forEach(p => (p.videos || []).forEach(v => { VID[v.id] = { ...(VID[v.id] || {}), ...v, hook: (VID[v.id] || {}).hook || v.hook || '', src: VID[v.id] ? VID[v.id].src : p.name + ' 的带货视频', product: p.name }; }));

const KIND = { '做内容说清楚': 'content', '做内容放大': 'content', '做内容对打': 'content', '用视频回答': 'content', '内容降调 + 改产品': 'product', '改产品': 'product',
  '站得住，继续讲': 'keep', '讲了，但有人不认': 'hold', '有争议，先别主推': 'hold', '客服履约': 'svc', '先观察': 'watch' };
const chipA = a => `<span class="chip k-${KIND[a] || 'watch'}">${esc(a)}</span>`;
const STATUSES = ['待决定', '执行中', '等验证', '已复盘'];
const STATUS_HINT = { '待决定': '采纳，还是不做', '执行中': '拍出来、发出去', '等验证': '先看快圈，再等慢圈', '已复盘': '有效的写进固定做法' };
const cardOf = id => (LOOP.cards || []).find(c => c.id === id);
const rowOf = tag => (LOOP.rows || []).find(r => r.tag === tag);

function toast(t) { $$('.toast').forEach(e => e.remove()); const d = document.createElement('div'); d.className = 'toast'; d.textContent = t; document.body.appendChild(d); setTimeout(() => d.remove(), 2600); }
async function api(path, body) {
  const url = path + (path.includes('?') ? '&' : '?') + 'line=' + encodeURIComponent(LINE);
  const r = await fetch(url, body ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) } : {});
  let j = {}; try { j = await r.json(); } catch (_) { /* 空 */ }
  if (!r.ok || j.error) throw new Error(j.error || ('HTTP ' + r.status));
  if (j.loop) LOOP = j.loop; if (j.spend) SPEND = j.spend; if (j.scores) EVAL = j.scores;
  return j;
}
function copy(text, what) { navigator.clipboard.writeText(text).then(() => toast((what || '内容') + '已复制'), () => toast('复制没成功，手动选中复制')); }
function go(view, arg) { location.hash = '#' + view + (arg ? '/' + encodeURIComponent(arg) : ''); }

/* 视频小卡：本机有原片就能点开直接放，没有就跳 TikTok */
function vtile(id, opt = {}) {
  const v = VID[id] || opt.v || { id };
  const local = LOCAL.has(String(id));
  const label = v.hook || v.zh || (v.caption || v.desc || '').slice(0, 40) || '视频 ' + id;
  const st = [v.plays != null ? short(v.plays) + ' 播放' : '', v.gmv ? '$' + fmt(Math.round(v.gmv)) : ''].filter(Boolean).join('  ');
  return `<button class="vt ${local ? '' : 'nolocal'}" data-vid="${esc(id)}" title="${esc(v.zh || label)}">
    ${local ? `<img loading="lazy" src="/cover/${esc(id)}?line=${LINE}&c=2" alt="" onerror="this.remove()">` : ''}
    ${opt.badge ? `<span class="badge ${opt.hot ? 'hot' : ''}">${esc(opt.badge)}</span>` : (v.form ? `<span class="badge">${esc(v.form)}</span>` : '')}
    <span class="play"></span>
    <span class="shade"><span class="hook">${esc(label)}</span><span class="st">${esc(st)}</span></span></button>`;
}
const slip = (q, pol) => `<div class="slip ${pol || ''}"><div class="zh">${esc(q[1] || q[0])}</div>${q[1] ? `<div class="en">${esc(q[0])}</div>` : ''}${q[2] ? `<div class="meta">${esc(q[2])}</div>` : ''}</div>`;
const STANCE = { doubt: '质疑', bad: '买了说差', ask: '在问', good: '买了说好' };
function cmt(text, zh, meta, stance, likes) {
  return `<div class="cmt ${stance ? 's-' + stance : ''}"><span class="av">${esc((text || '?').trim()[0] || '?').toUpperCase()}</span><div class="bub"><div class="zh">${esc(zh || text)}</div>${zh ? `<div class="en">${esc(text)}</div>` : ''}
    <div class="meta">${likes != null ? `<span class="lk">${fmt(likes)}</span>` : ''}${stance && STANCE[stance] ? `<span>${STANCE[stance]}</span>` : ''}${meta ? `<span>${esc(meta)}</span>` : ''}</div></div></div>`;
}

/* ---------- 顶栏 ---------- */
function drawTop() {
  const lines = VOC.lines || [];
  $('#linesw').innerHTML = `<button id="lineBtn" aria-haspopup="true">${esc((VOC.line || {}).name || '')}</button><div id="lineMenu" class="menu hidden">${lines.map(l =>
    `<a class="${l.id === LINE ? 'on' : ''}" href="/?line=${esc(l.id)}">${esc(l.name)} <span class="faint small">${(l.platforms || []).map(p => p === 'tiktok' ? 'TikTok' : '亚马逊').join(' + ')}</span></a>`).join('')}
    <a href="/?line=${esc(LINE)}">回到原结构的页面</a></div>`;
  $('#lineBtn').onclick = e => { e.stopPropagation(); $('#lineMenu').classList.toggle('hidden'); };
  const wait = (LOOP.byStatus || {})['待决定'] || 0, stuck = (LOOP.stuck || []).length;
  const tabs = [['today', '今天'], ['voices', '声音'], ['actions', '行动', stuck || 0], ['content', '内容'], ['eval', '评测']];
  $('#nav').innerHTML = tabs.map(([k, t, n], i) => `<button data-v="${k}" class="${S.view === k ? 'on' : ''}" title="快捷键 ${i + 1}">${t}${n ? `<span class="n">${n}</span>` : ''}</button>`).join('');
  $$('#nav button').forEach(b => b.onclick = () => go(b.dataset.v));
  document.title = `${(VOC.line || {}).name || ''} · VOC 工作台`;
  void wait;
}
function drawData() {
  const xp = ((DET.xplat || {}).platforms) || {};
  const st = VOC.status || {};
  const pop = $('#dataPop');
  pop.innerHTML = `<div class="pop"><dl>
    ${Object.values(xp).map(p => `<dt>${esc(p.name)} 评论</dt><dd>${fmt(p.n)} 条 / ${(p.products || []).length} 个品</dd>`).join('')}
    <dt>品类视频</dt><dd>${fmt(HOT.total)} 条</dd><dt>视频评论</dt><dd>${fmt((HOT.comments || {}).n)} 条</dd>
    <dt>本机原片</dt><dd>${LOCAL.size} 条</dd><dt>最近一次拉评论</dt><dd>${esc(((st.pulled || {}).at) || '—')}</dd></dl><hr>
    <dl><dt>FastMoss 已用</dt><dd>${fmt(SPEND.fastmoss)} / 200 点</dd><dt>TikHub 已用</dt><dd>$${(SPEND.tikhub || 0).toFixed(3)} / $1</dd></dl><hr>
    <div class="lk"><button class="btn ghost sm" id="recalc">重算闭环（不拉数据）</button><a href="/?line=${esc(LINE)}">原结构的页面（看板、报告、竞品明细）</a><button class="btn ghost sm" id="jobcard">Agent 岗位卡</button></div>
    <p class="small faint" style="margin-top:10px">${esc(OWN_LABEL)}是 ${esc(DET.name || '')}：没有自家店铺数据，拿它当你要做的产品来练。</p></div>`;
  $('#recalc').onclick = async e => { e.target.disabled = true; e.target.textContent = '重算中，约半分钟…'; try { const j = await api('/api/loop/recalc', {}); toast('重算好了'); void j; render(); } catch (x) { toast(x.message); } pop.innerHTML = ''; };
  $('#jobcard').onclick = () => { const w = window.open('', '_blank'); w.document.write(VOC.jobcard || '没有岗位卡'); w.document.close(); };
}

/* ---------- 今天 ---------- */
function heroRow() {
  const waiting = (LOOP.cards || []).filter(c => !c.demo && (c.status || '待决定') === '待决定' && rowOf(c.tag));
  const rows = waiting.map(c => ({ c, r: rowOf(c.tag) })).sort((a, b) => b.r.count - a.r.count);
  return rows[0] || null;
}
function todoItems() {
  const out = [];
  (LOOP.stuck || []).forEach(s => out.push({ tone: 'bad', t: `<b>${esc(s.id)}</b> 卡住了：${esc(s.why.join('；'))}`, go: ['actions', s.id], label: '去处理' }));
  (LOOP.cards || []).filter(c => !c.demo && c.due && !c.stuck).forEach(c => out.push({ tone: c.due.late ? 'warn' : '', t: `<b>${esc(c.id)}</b> ${esc(c.due.what)}：${esc(c.due.date)}　${esc(c.title)}`, go: ['actions', c.id], label: '打开' }));
  const wait = (LOOP.cards || []).filter(c => !c.demo && (c.status || '待决定') === '待决定');
  if (wait.length) out.push({ t: `<b>${wait.length} 张行动卡</b>等你决定：采纳，还是不做`, go: ['actions'], label: '去看板' });
  const fresh = (LOOP.topics || []).filter(t => !t.made && t.n >= 2);
  if (fresh.length) out.push({ t: `评论区有 <b>${fresh.length} 个问题</b>被反复问，还没人用视频回答`, go: ['content', 'topics'], label: '挑选题' });
  if (EVAL) { const left = EVAL.reduce((a, e) => a + Math.max(0, Math.min(e.min || 30, e.total) - e.reviewed), 0); if (left) out.push({ t: `模型的归类还有 <b>${left} 条</b>要人复核，复核够了才敢用结论`, go: ['eval'], label: '去复核' }); }
  return out;
}
function drawToday() {
  const h = heroRow();
  const th = h && THEME[h.r.tag], q = th && th.q && th.q[0];
  const xp = ((DET.xplat || {}).platforms) || {};
  const nRev = Object.values(xp).reduce((a, p) => a + (p.n || 0), 0) || (LOOP.voices || {}).reviews;
  const todos = todoItems();
  const hero = h && q ? `<section class="hero">
      <div class="who"><span>${esc(OWN_LABEL)}的买家</span><span class="faint">${esc(q[2] || '')}</span></div>
      <blockquote><span class="hl">${esc(q[1])}</span></blockquote>
      <p class="orig">${esc(q[0])}</p>
      <div class="fact">
        <div><b>${h.r.count} 人</b><span>说过同一件事：${esc(h.r.tag)}</span></div>
        <div><b>${h.r.share}%</b><span>占${esc(OWN_LABEL)}的评论</span></div>
        <div><b>${h.r.compAvg}%</b><span>竞品平均</span></div>
        ${h.r.lowStar != null ? `<div><b>${h.r.lowStar}%</b><span>说这话的人给了 1–3 星</span></div>` : ''}
      </div>
      <div class="verdict"><p>这句话该用 <b>${esc(h.r.action)}</b> 来接：${esc((LOOP.actions || {})[h.r.action] || '')}</p>
        <button class="btn" data-go="actions/${esc(h.c.id)}">打开行动卡 ${esc(h.c.id)}</button><button class="btn ghost" data-go="voices/${esc(h.r.tag)}">看全部原话</button></div>
    </section>` : `<section class="hero"><blockquote>现在没有等你决定的声音。</blockquote><p class="orig">去「声音」看买家在说什么，或者去「内容」从评论区挑一个问题拍成视频。</p></section>`;
  $('#main').innerHTML = `<div class="today"><div>${hero}
      <div class="todo"><h2 class="sec-t">轮到你的</h2><ul>${todos.length ? todos.map(t => `<li><button data-go="${esc(t.go.join('/'))}"><span class="dot ${t.tone || ''}"></span><span class="t">${t.t}</span><span class="go">${esc(t.label)}</span></button></li>`).join('') : '<li class="empty panel">今天没有要你处理的事。</li>'}</ul></div>
    </div>
    <aside>
      <div class="panel pipe"><h2 class="sec-t">闭环走到哪了</h2><ol>${STATUSES.map(s => { const cs = (LOOP.cards || []).filter(c => (c.status || '待决定') === s);
        return `<li><div class="st"><span>${s}</span><span class="num">${cs.length}</span><span class="faint small" style="font-weight:400">${STATUS_HINT[s]}</span></div><div class="cards">${cs.map(c => `<button data-go="actions/${esc(c.id)}" title="${esc(c.title)}">${esc(c.id)} ${esc(c.title.slice(0, 14))}${c.demo ? ' <span class="faint">演示</span>' : ''}</button>`).join('')}</div></li>`; }).join('')}</ol></div>
      <div class="two"><div><b>${fmt(nRev)}</b><span>条商品卡评论，${Object.values(xp).map(p => p.name + ' ' + fmt(p.n)).join('、')}</span></div>
        <div><b>${fmt((HOT.comments || {}).n)}</b><span>条视频评论，来自 ${fmt((HOT.comments || {}).videos)} 条爆款的评论区</span></div>
        <div><b>${fmt(HOT.total)}</b><span>条品类视频，播放前 ${fmt((HOT.hot || {}).n)} 条算爆款</span></div><div><b>${fmt((CONTENT.vs || []).reduce((a, v) => a + (v.videos || 0), 0))}</b><span>条带货视频，${(CONTENT.vs || []).length} 个品</span></div></div>
      ${LOOP.demoNote ? `<p class="small faint" style="margin-top:12px">${esc(LOOP.demoNote)}</p>` : ''}
    </aside></div>`;
}

/* ---------- 声音 ---------- */
function drawVoices() {
  const stages = ((DET.journey || {}).stages) || [];
  const rows = (LOOP.rows || []).filter(r => r.pol === S.pol && (!S.stage || r.stage === S.stage)).sort((a, b) => b.count - a.count);
  if (!S.tag || !rows.some(r => r.tag === S.tag)) S.tag = rows[0] ? rows[0].tag : '';
  const max = Math.max(1, ...rows.map(r => Math.max(r.share || 0, r.compAvg || 0)));
  $('#main').innerHTML = `<div class="view-h"><h1>买家在说什么</h1><p>两种声音放在一起看：商品卡评论是买了以后说的，视频评论是刷到视频时说的。每个声音，规则都给了该用哪种行动接。</p></div>
    <div class="journey" role="tablist" aria-label="按旅程环节筛">${stages.map(s => { const tot = Math.max(1, s.good + s.bad);
      return `<button class="${S.stage === s.n ? 'on' : ''}" data-stage="${esc(s.n)}"><div class="nm">${esc(s.n)}</div><div class="sc ${s.score < 0 ? 'neg' : 'pos'}">${s.score > 0 ? '+' : ''}${s.score}</div>
        <div class="bar"><i style="width:${s.good / tot * 100}%;background:var(--good)"></i><i style="width:${s.bad / tot * 100}%;background:var(--bad)"></i></div><div class="small faint" style="margin-top:4px">${s.talked} 人提到</div></button>`; }).join('')}</div>
    <div class="voices"><div>
      <div class="vlist-h"><div class="seg"><button data-pol="neg" class="${S.pol === 'neg' ? 'on' : ''}">在抱怨的</button><button data-pol="pos" class="${S.pol === 'pos' ? 'on' : ''}">在夸的</button></div>
        ${S.stage ? `<button class="btn ghost sm" data-stage="">只看「${esc(S.stage)}」 ✕</button>` : ''}<span class="small faint" style="margin-left:auto">粗条是${esc(OWN_LABEL)}，细条是竞品平均</span></div>
      ${rows.length ? rows.map(r => `<button class="vrow ${r.tag === S.tag ? 'on' : ''}" data-tag="${esc(r.tag)}">
        <span><span class="nm">${esc(r.tag)}</span><span class="cnt">商品卡 <b>${r.count}</b> 人${r.vc && r.vc.n ? `　视频评论 <b>${r.vc.n}</b> 条` : ''}　${esc(r.stage || '')}</span></span>
        <span class="dbar ${r.pol}"><i class="me" style="width:${(r.share || 0) / max * 72}%"></i><i class="cp" style="width:${(r.compAvg || 0) / max * 72}%"></i><span class="lb">${r.share}%</span></span>
        ${chipA(r.action)}</button>`).join('') : '<div class="empty panel">这个环节没有声音。</div>'}
    </div><div class="panel vdetail" id="vdetail"></div></div>`;
  drawVoiceDetail();
}
function whyOf(r) {
  const c = r.card && cardOf(r.card);
  if (c && c.why && c.why.length) return c.why;
  const w = [`${r.count} 人提到，占 ${r.share}%` + (r.lowStar != null ? `，其中 ${r.lowStar}% 给了 1–3 星` : ''), `竞品平均 ${r.compAvg}%` + (r.weak ? `，${OWN_LABEL}明显更高` : '')];
  if (r.toldOf) w.push(`${OWN_LABEL}的 ${r.toldOf} 条带货视频里，${r.told} 条在讲这件事`);
  if (r.vc && r.vc.n) w.push(`视频评论区 ${r.vc.n} 条在说这件事，来自 ${r.vc.videos} 条视频`);
  return w;
}
function drawVoiceDetail() {
  const r = rowOf(S.tag), box = $('#vdetail');
  if (!r) { box.innerHTML = '<div class="empty">左边选一个声音。</div>'; return; }
  const th = THEME[r.tag] || {}, cp = CMP[r.tag], xp = XP[r.tag], c = r.card && cardOf(r.card);
  const names = ((DET.compare || {}).names) || [];
  const cmax = cp ? Math.max(1, cp.mine, ...cp.comps.filter(x => x != null)) : 1;
  const vids = r.vc && r.vc.ex ? [...new Set(r.vc.ex.map(e => e[4]).filter(Boolean))].slice(0, 4) : [];
  box.innerHTML = `<h2>${esc(r.tag)}</h2>
    <div class="sub">${esc(r.stage || '')}${r.nature ? '　性质：' + esc(r.nature) : ''}${th.trend ? '　近期 ' + esc(th.trend) : ''}</div>
    <div class="rule"><div class="to"><span class="mute">规则判成</span>${chipA(r.action)}<span class="small mute">${esc((LOOP.actions || {})[r.action] || '')}</span></div>
      <ul>${whyOf(r).map(w => `<li>${esc(w)}</li>`).join('')}</ul>
      <div class="act">${c ? `<button class="btn" data-go="actions/${esc(c.id)}">打开行动卡 ${esc(c.id)}（${esc(c.status || '待决定')}）</button>` : ''}
        <button class="btn ghost" data-ask="「${esc(r.tag)}」这个声音，规则判成「${esc(r.action)}」。你同意吗？如果做内容，该拍什么、别说什么？">问 Agent 怎么接</button></div></div>
    <div class="cols2"><div><h3 class="sec-t">商品卡评论（买了以后说的）</h3>${(th.q || []).length ? th.q.map(q => slip(q, r.pol)).join('') : '<p class="small faint">没有摘到原话。</p>'}</div>
      <div><h3 class="sec-t">视频评论（刷到视频时说的）</h3>${r.vc && r.vc.ex && r.vc.ex.length ? r.vc.ex.slice(0, 5).map(e => cmt(e[0], e[1], e[2], e[3])).join('') : '<p class="small faint">评论区里没人具体说到这件事。视频评论多数在求链接和闲聊，说到具体事的不多。</p>'}
        ${vids.length ? `<div class="minivids">${vids.map(v => vtile(v)).join('')}</div>` : ''}</div></div>
    ${cp ? `<div class="comps ${r.pol}"><h3 class="sec-t">和竞品比（提到这件事的评论占比）</h3>
      <div class="r me"><span>${esc(OWN_LABEL)}</span><span><i class="b" style="display:block;width:${cp.mine / cmax * 100}%"></i></span><span>${cp.mine}%</span></div>
      ${cp.comps.map((x, i) => x == null ? '' : `<div class="r"><span>${esc(names[i] || '')}</span><span><i class="b" style="display:block;width:${x / cmax * 100}%"></i></span><span>${x}%</span></div>`).join('')}</div>` : ''}
    ${xp && xp.tiktok && xp.amazon ? `<p class="small mute" style="margin-top:14px">全品类两个平台对比：TikTok ${xp.tiktok.share}%（${xp.tiktok.count} 条），亚马逊 ${xp.amazon.share}%（${xp.amazon.count} 条）。</p>` : ''}`;
}

/* ---------- 路由和启动 ---------- */
const VIEWS = { today: drawToday, voices: drawVoices };
function parseHash() {
  const [v, ...rest] = decodeURIComponent(location.hash.replace(/^#/, '')).split('/');
  S.view = VIEWS[v] ? v : 'today'; S.arg = rest.join('/');
}
function render() {
  parseHash();
  if (S.view === 'voices' && S.arg) { const r = rowOf(S.arg); if (r) { S.tag = r.tag; S.pol = r.pol; S.stage = ''; } }
  drawTop();
  VIEWS[S.view]();
  if (typeof afterRender === 'function') afterRender();
}
function boot() {
  window.addEventListener('hashchange', () => { render(); window.scrollTo(0, 0); });
  document.addEventListener('click', e => {
    const g = e.target.closest('[data-go]'); if (g) { const [v, ...a] = g.dataset.go.split('/'); go(v, a.join('/')); return; }
    const st = e.target.closest('[data-stage]'); if (st && S.view === 'voices') { S.stage = S.stage === st.dataset.stage ? '' : st.dataset.stage; S.tag = ''; drawVoices(); return; }
    const pl = e.target.closest('[data-pol]'); if (pl) { S.pol = pl.dataset.pol; S.tag = ''; drawVoices(); return; }
    const tg = e.target.closest('.vrow[data-tag]'); if (tg) { S.tag = tg.dataset.tag; $$('.vrow').forEach(b => b.classList.toggle('on', b === tg)); drawVoiceDetail(); return; }
    const vt = e.target.closest('[data-vid]'); if (vt && typeof openVideo === 'function') { openVideo(vt.dataset.vid); return; }
    const ask = e.target.closest('[data-ask]'); if (ask && typeof askAgent === 'function') { askAgent(ask.dataset.ask); return; }
    if (!e.target.closest('#linesw')) { const m = $('#lineMenu'); if (m) m.classList.add('hidden'); }
    if (!e.target.closest('#dataPop') && !e.target.closest('#dataBtn')) $('#dataPop').innerHTML = '';
  });
  $('#dataBtn').onclick = () => { if ($('#dataPop').innerHTML) $('#dataPop').innerHTML = ''; else drawData(); };
  $('#agentBtn').onclick = () => typeof openAgent === 'function' && openAgent();
  document.addEventListener('keydown', e => {
    if (e.target.matches('input,textarea,select') || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === 'Escape' && typeof closeLayers === 'function') { closeLayers(); return; }
    if (typeof evalKey === 'function' && evalKey(e)) return;
    const i = '12345'.indexOf(e.key); if (i >= 0 && !$('#layer').innerHTML) go(['today', 'voices', 'actions', 'content', 'eval'][i]);
  });
  render();
}
