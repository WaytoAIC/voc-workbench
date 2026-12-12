/* VOC 工作台新版界面（下）：行动看板和行动卡抽屉、内容、评测、问 Agent、视频弹层。 */
'use strict';

/* ---------- 行动：看板 ---------- */
function drawActions() {
  const stuck = LOOP.stuck || [];
  $('#main').innerHTML = `<div class="view-h"><h1>行动</h1><p>一个声音一张卡。卡从左走到右才算闭环：采纳、发出去、看两圈数字、写复盘。</p></div>
    ${stuck.length ? `<div class="stuckbar"><b>${stuck.length} 张卡卡住了</b><span>${stuck.map(s => `${esc(s.id)}：${esc(s.why[0])}`).join('；')}</span></div>` : ''}
    <div class="board">${STATUSES.map(s => { const cs = (LOOP.cards || []).filter(c => (c.status || '待决定') === s);
      return `<div class="col"><div class="col-h"><b>${s}</b><span class="num">${cs.length}</span><span class="hint">${STATUS_HINT[s]}</span></div>
        ${cs.map(kcard).join('') || '<p class="small faint" style="padding:6px">没有卡。</p>'}</div>`; }).join('')}</div>
    <p class="small faint" style="margin-top:14px">${esc(LOOP.demoNote || '')}</p>`;
  if (S.arg && cardOf(S.arg)) openCard(S.arg); else if (!$('.modal')) $('#layer').innerHTML = '';
}
function kcard(c) {
  const r = rowOf(c.tag), v = (c.voice || [])[0];
  const tags = [];
  if (c.way) tags.push(`<span class="chip">${esc(c.way)}${c.owner ? ' · ' + esc(c.owner) : ''}</span>`);
  if (c.due) tags.push(`<span class="chip ${c.due.late ? 'k-bad' : ''}">${esc(c.due.what)} ${esc(c.due.date.slice(5))}</span>`);
  if (c.judgement) tags.push(`<span class="chip ${c.judgement === '有效' ? 'k-keep' : c.judgement === '无效' ? 'k-bad' : ''}">${esc(c.judgement)}</span>`);
  if (c.decision === '不做') tags.push('<span class="chip">不做</span>');
  if (c.stuck) tags.push(`<span class="chip k-bad">卡住</span>`);
  return `<button class="kc ${c.stuck ? 'stuck' : ''}" data-go="actions/${esc(c.id)}"><span class="hd"><span class="id">${esc(c.id)}</span>${chipA(c.action)}${c.demo ? '<span class="chip demo">演示</span>' : ''}</span>
    <span class="ti" style="display:block">${esc(c.title)}</span>${v ? `<span class="vo">“${esc(v[1] || v[0])}”</span>` : ''}
    <span class="ft">${r ? `<span class="chip">${r.count} 人在说</span>` : ''}${tags.join('')}</span></button>`;
}

/* ---------- 行动卡抽屉 ---------- */
const D = { way: '', busy: false };
function openCard(id) {
  const c = cardOf(id); if (!c) return;
  const st = c.status || '待决定', si = STATUSES.indexOf(st), r = rowOf(c.tag);
  if (!D.way || D.id !== id) D.way = c.way || '自己拍'; D.id = id;
  $('#layer').innerHTML = `<div class="drawer-bg" data-close></div><aside class="drawer" role="dialog" aria-label="行动卡 ${esc(c.id)}">
    <div class="drawer-h"><div class="row"><span class="num" style="font-weight:600">${esc(c.id)}</span>${chipA(c.action)}${c.demo ? '<span class="chip demo">演示卡：进度和数字是造的</span>' : ''}${c.gone ? '<span class="chip k-hold">这次重算不再出这张卡，按采纳时的内容留着</span>' : ''}<button class="x" data-close aria-label="关闭">×</button></div>
      <h2>${esc(c.title)}</h2>
      <div class="steps">${STATUSES.map((s, i) => `<span class="${i < si ? 'done' : i === si ? 'now' : ''}">${s}</span>`).join('')}</div></div>
    <div class="drawer-b">
      <section>${c.demo ? demoNow(c) : nowBlock(c)}</section>
      <section><h3>为什么要做</h3><ul class="why">${(c.why || []).map(w => `<li>${esc(w)}</li>`).join('')}</ul>
        <div style="margin-top:12px">${(c.voice || []).slice(0, 3).map(q => slip(q, r && r.pol)).join('')}</div>
        ${r && r.vc && r.vc.ex && r.vc.ex.length ? `<div style="margin-top:12px">${r.vc.ex.slice(0, 2).map(e => cmt(e[0], e[1], e[2], e[3])).join('')}</div>` : ''}
        ${r ? `<p style="margin-top:10px"><button class="btn ghost sm" data-go="voices/${esc(r.tag)}">看这个声音的全部原话和竞品对比</button></p>` : ''}</section>
      ${c.brief ? briefBlock(c) : ''}
      ${(c.refs || []).length ? `<section><h3>参考视频</h3><div class="refs">${c.refs.map(f => vtile(f.id, { v: f, badge: f.src })).join('')}</div></section>` : ''}
      ${verifyBlock(c)}
      ${histBlock(c)}
    </div></aside>`;
  $$('#layer [data-close]').forEach(b => b.onclick = () => go('actions'));
  wireCard(c);
}
function briefBlock(c) {
  const b = c.brief, d = c.draft;
  const li = xs => (xs || []).map(x => `<li>${esc(x)}</li>`).join('');
  return `<section><h3>拍什么</h3><div class="brief"><div><h4>要讲</h4><ul>${li(b.say)}</ul></div><div><h4>必须拍到</h4><ul>${li(b.show)}</ul></div><div class="dont"><h4>不要</h4><ul>${li(b.dont)}</ul></div></div>
    ${b.card ? `<p class="small" style="margin-top:8px"><b>商品卡同步改：</b>${esc(b.card)}</p>` : ''}${b.product ? `<p class="small" style="margin-top:6px"><b>产品同步查：</b>${esc(b.product)}</p>` : ''}
    ${d ? `<div class="draft"><div class="dh"><b style="color:var(--ink)">Agent 起草的开头和镜头</b><span>点一句开头就复制</span><button class="btn ghost sm" style="margin-left:auto" data-ask="行动卡 ${esc(c.id)}「${esc(c.title)}」的开头再给我 5 个更口语的版本，照买家原话的用词，不要用卡上「不要」里的说法。">让 Agent 再写几个</button></div>
      <div class="hooks">${d.hooks.map(h => `<button data-copy="${esc(h)}">${esc(h)}</button>`).join('')}</div>
      ${(d.beats || []).length ? `<ol>${d.beats.map(x => `<li>${esc(x.shot)}${x.line ? `<i>“${esc(x.line)}”</i>` : ''}</li>`).join('')}</ol>` : ''}
      ${d.caption ? `<div class="cap"><span class="mute">发布文案：</span>${esc(d.caption)}</div>` : ''}</div><p class="small faint" style="margin-top:6px">${esc(d.note || '')}</p>` : ''}</section>`;
}
function wayText(c, way) { const d = (c.do || []).find(x => x.way === way); return d ? (d.withDraft || d.text) : ''; }
function nowBlock(c) {
  const st = c.status || '待决定', today = new Date().toISOString().slice(0, 10);
  if (st === '待决定') {
    return `<h3>现在要定的：做不做，谁来做</h3><div class="ways">${(c.do || []).map(d => `<button class="way ${D.way === d.way ? 'on' : ''}" data-way="${esc(d.way)}"><b>${esc(d.way)}</b><p>${esc(d.text.split('\n')[0])}</p></button>`).join('')}</div>
      <div class="form"><label>负责人<input id="f-owner" placeholder="谁来盯这条视频" value="${esc(c.owner || '')}"></label><label>计划哪天发出<input id="f-plan" type="date" min="${today}" value="${esc(c.planDate || '')}"></label></div>
      <div class="form-act"><button class="btn" id="b-adopt">采纳</button><button class="btn ghost" id="b-copyway">复制「${esc(D.way)}」的做法</button>${D.way === '接视频复刻' && LOOP.framelab ? `<a class="btn ghost" target="_blank" rel="noopener" href="${esc(LOOP.framelab)}">打开视频复刻工作台</a>` : ''}
        <span style="flex:1"></span><input id="f-no" placeholder="不做的理由" style="padding:8px 10px;border:1px solid var(--line);border-radius:8px;width:180px"><button class="btn danger" id="b-no">不做</button></div>`;
  }
  if (st === '执行中') {
    return `<h3>现在要做的：拍出来、发出去</h3><p class="mute">做法是「${esc(c.way || '')}」${c.owner ? '，' + esc(c.owner) + '负责' : ''}${c.planDate ? '，计划 ' + esc(c.planDate) + ' 发出' : ''}。${c.stuck ? `<b style="color:var(--bad)">${esc(c.stuck.join('；'))}</b>` : ''}</p>
      <div class="form-act" style="margin-top:8px"><button class="btn ghost sm" data-copy="${esc(wayText(c, c.way))}">复制做法</button>${c.way === '接视频复刻' && LOOP.framelab ? `<a class="btn ghost sm" target="_blank" rel="noopener" href="${esc(LOOP.framelab)}">打开视频复刻工作台</a>` : ''}</div>
      <div class="form"><label>哪天发出的<input id="f-pub" type="date" max="${today}" value="${today}"></label><label class="full">发出去的视频（TikTok 链接或视频编号，一行一条）<textarea id="f-vids" placeholder="https://www.tiktok.com/@账号/video/7…"></textarea></label></div>
      <div class="form-act"><button class="btn" id="b-pub">标为已发出</button><button class="btn ghost" id="b-reopen">退回待决定</button><span class="small faint">填了视频，快圈才能读回播放和评论。</span></div>`;
  }
  if (st === '等验证') {
    const f = c.fast, s = c.slowRead, vd = c.verifyDates || {};
    return `<h3>现在要做的：看两圈数字</h3>
      <div class="vbox"><h4>快圈<span class="chip">${esc(vd.fast || '')} 起可以看</span></h4>
        ${f ? `<p>${esc(f.say)}</p><p class="small faint">${esc(f.at)} 读回</p>` : `<p class="mute">发出后 ${LOOP.verifyRules.fast_days} 天，看这条视频的播放和评论区。${(c.videoIds || []).length ? '' : '这张卡没填视频，读不回。'}</p>`}
        ${(c.videoIds || []).length ? `<div class="form-act"><button class="btn ghost sm" id="b-fast">${f ? '再读一次' : '读回快圈'}（调 TikHub，约 $${(0.001 * c.videoIds.length).toFixed(3)}）</button></div>` : ''}</div>
      <div class="vbox"><h4>慢圈<span class="chip ${s && s.isDue ? 'k-hold' : ''}">${esc(vd.slow || '')} 到期</span></h4>
        ${s ? `<p class="small mute">${esc(s.metric)}</p><div class="ba"><div><b>${s.before.share == null ? '—' : s.before.share + '%'}</b><span>发出前 ${s.before.n} 条里 ${s.before.hit} 条</span></div><span class="arrow">→</span>
          <div><b>${s.after.share == null ? '—' : s.after.share + '%'}</b><span>发出后 ${s.after.n} 条里 ${s.after.hit} 条</span></div></div><p>按规则算：<b>${esc(s.suggest)}</b>。${esc(s.why)}</p>` : '<p class="mute">这张卡的慢圈没法自动算（没有对应的评论标签），到期后自己看评论区。</p>'}</div>
      <div class="form"><label>你的判断<select id="f-judge"><option value="">选一个</option><option>有效</option><option>无效</option><option>看不出来</option></select></label><label>下一步（判无效必须写）<input id="f-next" placeholder="换个拍法，还是改产品"></label>
        <label class="full">一句复盘<textarea id="f-review" placeholder="哪里起了作用，哪里没有；值得写进固定做法的是什么"></textarea></label></div>
      <div class="form-act"><button class="btn" id="b-review">完成复盘</button><span class="small faint">规则只给参考，结论由你下。</span></div>`;
  }
  return `<h3>复盘结论</h3><p>${c.decision === '不做' ? '<b>不做。</b>' : `<span class="chip ${c.judgement === '有效' ? 'k-keep' : c.judgement === '无效' ? 'k-bad' : ''}">${esc(c.judgement || '')}</span> `}${esc(c.review || '')}</p>
    ${c.next ? `<p style="margin-top:6px"><b>下一步：</b>${esc(c.next)}</p>` : ''}${c.stuck ? `<p style="margin-top:6px;color:var(--bad)">${esc(c.stuck.join('；'))}</p>` : ''}
    <div class="form-act"><button class="btn ghost" id="b-reopen">重新打开这张卡</button></div>`;
}
function demoNow(c) {
  const L = c.loop || {};
  if (c.status === '执行中') return `<h3>进行到哪了</h3><p>做法：${esc(L.by || '')}。${esc(L.progress || '')}</p>`;
  if (c.status === '已复盘') return `<h3>复盘结论</h3><p><span class="chip k-keep">${esc(L.judgement || '')}</span> ${esc(L.review || '')}</p>`;
  return `<h3>等验证</h3><p class="mute">${esc(L.published || '')} 发出，${esc(L.by || '')}。快圈已经看了，慢圈${esc((L.slow || {}).after || '')}。</p>`;
}
function verifyBlock(c) {
  const v = c.verify || {}, L = c.demo ? (c.loop || {}) : null;
  if (L && (L.fast || []).length) {
    const sl = L.slow || {};
    return `<section><h3>两圈验证</h3>
      <div class="vbox"><h4>快圈：视频和评论区${L.video ? `<span class="chip">${esc(L.video.title)}　${fmt(L.video.plays)} 播放　$${fmt(L.video.gmv)}</span>` : ''}</h4><table>${L.fast.map(f => `<tr><td>${esc(f[0])}</td><td style="color:${f[3] === 'good' ? 'var(--good)' : 'inherit'}">${esc(f[1])}</td><td>${esc(f[2])}</td></tr>`).join('')}</table></div>
      <div class="vbox"><h4>慢圈：商品卡评论</h4><p class="small mute">${esc(sl.metric || '')}（${esc(sl.weeks || '')}）</p><div class="ba"><div><b>${esc(sl.before || '—')}</b><span>发出前</span></div><span class="arrow">→</span><div><b>${esc(sl.after || '—')}</b><span>${esc(sl.n || '发出后')}</span></div></div></div></section>`;
  }
  if (c.status === '等验证' && !c.demo) return '';
  const sl = (L && L.slow) || v.slow || {};
  return `<section><h3>发出去以后怎么验证</h3><div class="vbox"><h4>快圈：发出后 ${(LOOP.verifyRules || {}).fast_days || 7} 天</h4><ul class="why">${(v.fast || []).map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>
    <div class="vbox"><h4>慢圈：${esc(sl.window || sl.weeks || '发布后 4 周')}</h4><p>${esc(sl.metric || '')}：现在 <b>${esc(sl.start || sl.before || '—')}</b>，目标 <b>${esc(sl.target || '下降三成以上')}</b>。</p>
      <p class="small faint">发出后的新评论不到 ${(LOOP.verifyRules || {}).min_new_reviews || 20} 条，只说「看不出来」，不下结论。</p></div></section>`;
}
function histBlock(c) {
  const rows = c.demo ? (c.timeline || []).map(t => [t[0], t[1]]) : (c.history || []).map(h => [h.at, `${h.who}：${h.what}`]);
  if (!rows.length && c.demo) return '';
  return `<section><h3>留痕</h3>${rows.length ? `<ul class="hist">${rows.map(r => `<li><span>${esc(r[0])}</span><span>${esc(r[1])}</span></li>`).join('')}</ul>` : '<p class="small faint">还没有人动过这张卡。</p>'}
    ${c.demo ? '' : `<div class="form-act"><input id="f-note" placeholder="记一句备注" style="flex:1;padding:8px 10px;border:1px solid var(--line);border-radius:8px"><button class="btn ghost sm" id="b-note">记下</button></div>`}</section>`;
}
async function cardOp(c, op, fields, okMsg) {
  if (D.busy) return; D.busy = true;
  try { const j = await api('/api/loop/op', { id: c.id, op, fields }); toast(okMsg || j.msg); render(); }
  catch (e) { toast(e.message); } finally { D.busy = false; }
}
function wireCard(c) {
  const L = $('#layer'), on = (id, fn) => { const b = $('#' + id, L); if (b) b.onclick = fn; };
  $$('.way', L).forEach(b => b.onclick = () => { D.way = b.dataset.way; const o = ($('#f-owner', L) || {}).value, p = ($('#f-plan', L) || {}).value; openCard(c.id); if (o) $('#f-owner').value = o; if (p) $('#f-plan').value = p; });
  $$('[data-copy]', L).forEach(b => b.addEventListener('click', () => copy(b.dataset.copy)));
  on('b-copyway', () => copy(wayText(c, D.way), '做法'));
  on('b-adopt', () => cardOp(c, 'decide', { way: D.way, owner: $('#f-owner').value, planDate: $('#f-plan').value }, `已采纳，${D.way}`));
  on('b-no', () => cardOp(c, 'decide', { decision: '不做', note: $('#f-no').value }));
  on('b-pub', () => cardOp(c, 'publish', { publishedAt: $('#f-pub').value, videos: $('#f-vids').value.split(/\s+/).filter(Boolean) }, '已标为发出'));
  on('b-reopen', () => cardOp(c, 'reopen', {}, '已重新打开'));
  on('b-review', () => cardOp(c, 'review', { judgement: $('#f-judge').value, review: $('#f-review').value, next: $('#f-next').value }, '复盘已记下'));
  on('b-note', () => cardOp(c, 'note', { note: $('#f-note').value }, '备注已记下'));
  on('b-fast', async () => {
    const n = (c.videoIds || []).length;
    if (!confirm(`读回快圈要调 TikHub，${n} 条视频约 $${(0.001 * n).toFixed(3)}（已用 $${(SPEND.tikhub || 0).toFixed(3)} / $1）。继续吗？`)) return;
    const b = $('#b-fast'); b.disabled = true; b.textContent = '读取中…';
    try { await api('/api/loop/fast', { id: c.id, confirm: true }); toast('快圈读回来了'); render(); } catch (e) { toast(e.message); b.disabled = false; }
  });
}

/* ---------- 视频弹层 ---------- */
const CT_COLOR = { '求链接、想买': '#1A8052', '已买说好': '#59B38A', '纯夸、互动': '#A9D8C0', '买前疑问': '#E0A100', '质疑不信': '#E07A66', '已买说差': '#C93B2B', '无关': '#CBD5D8' };
const CT_STANCE = { '质疑不信': 'doubt', '已买说差': 'bad', '买前疑问': 'ask', '已买说好': 'good', '求链接、想买': 'good' };
function tagBar(tags) {
  const ks = Object.keys(CT_COLOR).filter(k => tags[k]), tot = ks.reduce((a, k) => a + tags[k], 0) || 1;
  return `<div class="tagbar">${ks.map(k => `<i style="width:${tags[k] / tot * 100}%;background:${CT_COLOR[k]}" title="${k} ${tags[k]}"></i>`).join('')}</div>
    <div class="legend">${ks.map(k => `<span><i style="background:${CT_COLOR[k]}"></i>${k} ${tags[k]}</span>`).join('')}</div>`;
}
function openVideo(id) {
  const v = VID[id] || { id }, local = LOCAL.has(String(id)), cm = v.cm;
  let prodCm = [];
  Object.values(CONTENT.products || {}).forEach(p => (p.comments || []).forEach(c => { if (String(c.video) === String(id)) prodCm.push(c); }));
  const m = document.createElement('div'); m.className = 'modal';
  m.innerHTML = `<div class="modal-bg" data-x></div><div class="modal-b vpanel" role="dialog" aria-label="视频"><button class="x" data-x aria-label="关闭">×</button>
    <div class="player">${local ? `<video src="/video/${esc(id)}?line=${LINE}" poster="/cover/${esc(id)}?line=${LINE}&c=2" controls autoplay playsinline></video>` : `<div class="noplay">这条原片没拉到本机。<br>可以去 TikTok 看。</div>`}
      <div><h2 style="font:26px/1.4 var(--voice)">${esc(v.hook || v.zh || '视频 ' + id)}</h2>${v.hook && v.zh ? `<p style="margin-top:8px">${esc(v.zh)}</p>` : ''}
        <dl class="kv"><dt>来源</dt><dd>${esc(v.src || '')}${v.creator ? '　@' + esc(v.creator) : ''}</dd>
          <dt>数字</dt><dd class="num">${v.plays != null ? fmt(v.plays) + ' 播放' : ''}${v.likes != null ? '　' + fmt(v.likes) + ' 赞' : ''}${v.commentCount != null ? '　' + fmt(v.commentCount) + ' 评论' : ''}${v.gmv ? '　成交 $' + fmt(Math.round(v.gmv)) : ''}${v.dur ? '　' + v.dur + ' 秒' : ''}</dd>
          ${v.form ? `<dt>形式</dt><dd>${esc(v.form)}${v.sells ? '　挂了商品' : ''}</dd>` : ''}${(v.claims || []).length ? `<dt>讲的卖点</dt><dd>${v.claims.map(c => `<span class="chip">${esc(c)}</span>`).join(' ')}</dd>` : ''}
          ${v.published ? `<dt>发布</dt><dd>${esc(v.published)}</dd>` : ''}</dl>
        <div class="form-act">${v.url ? `<a class="btn ghost sm" target="_blank" rel="noopener" href="${esc(v.url)}">在 TikTok 打开</a>` : ''}<button class="btn ghost sm" data-ask="视频 ${esc(id)}（${esc(v.hook || v.zh || '')}）：这条值得抄的是什么？开头、结构、镜头各说一句，再说一处我们不该照搬的。">问 Agent 这条值得抄什么</button></div>
        ${v.caption || v.desc ? `<p class="small faint" style="margin-top:12px;max-height:5.6em;overflow:auto">${esc(v.caption || v.desc)}</p>` : ''}</div></div>
    ${cm ? `<section style="margin-top:22px"><h3 class="sec-t">评论区：拉回 ${cm.pulled} 条，归类了 ${cm.labeled} 条</h3>${tagBar(cm.tags || {})}
      ${(cm.topics || []).length ? `<p class="small" style="margin-top:10px">在问、在质疑的：${cm.topics.map(t => `<span class="chip k-hold">${esc(t[0])} ${t[1]}</span>`).join(' ')}</p>` : ''}
      <div style="margin-top:12px">${(cm.top || []).map(c => cmt(c.text, c.zh, c.tag + (c.thing ? ' · ' + c.thing : ''), CT_STANCE[c.tag], c.likes)).join('')}</div></section>`
      : prodCm.length ? `<section style="margin-top:22px"><h3 class="sec-t">评论区</h3>${prodCm.slice(0, 8).map(c => cmt(c.text, c.zh, c.tag, CT_STANCE[c.tag], c.likes)).join('')}</section>` : '<p class="small faint" style="margin-top:18px">这条视频的评论区没有拉。</p>'}</div>`;
  document.body.appendChild(m);
  $$('[data-x]', m).forEach(b => b.onclick = () => m.remove());
}

/* ---------- 内容 ---------- */
function hotList() { return [...(HOT.videos || [])].sort((a, b) => (b.plays || 0) - (a.plays || 0)); }
function drawContent() {
  if (['hot', 'topics', 'sell'].includes(S.arg)) S.csub = S.arg;
  const sub = [['hot', '什么内容火'], ['topics', '评论区在问什么'], ['sell', '谁在卖货']];
  $('#main').innerHTML = `<div class="view-h"><h1>内容</h1><p>${esc(HOT.window || '')}按关键词搜到的 ${fmt(HOT.total)} 条品类视频，和 ${(CONTENT.vs || []).length} 个品的带货视频。看什么形式火、评论区怎么反应、谁真的卖出去了。</p></div>
    <div class="subnav"><div class="seg">${sub.map(([k, t]) => `<button data-csub="${k}" class="${S.csub === k ? 'on' : ''}">${t}</button>`).join('')}</div></div><div id="cbody"></div>`;
  $$('[data-csub]').forEach(b => b.onclick = () => { S.csub = b.dataset.csub; history.replaceState(null, '', '#content/' + S.csub); drawContent(); });
  ({ hot: drawHotSub, topics: drawTopics, sell: drawSell }[S.csub])();
}
function drawHotSub() {
  const hot = HOT.hot || {}, rest = HOT.rest || {}, all = hotList(), cut = HOT.hotCut || 50;
  const hotIds = new Set(all.slice(0, cut).map(v => v.id));
  const fmax = Math.max(1, ...(HOT.byForm || []).map(f => f.medianPlays || 0));
  const cmaxv = Math.max(1, ...(HOT.claims || []).map(c => c[1]));
  let list = all.filter(v => !S.cform || v.form === S.cform);
  if (S.cfilter === 'hot') list = list.filter(v => hotIds.has(v.id));
  if (S.cfilter === 'cm') list = list.filter(v => VID[v.id] && VID[v.id].cm);
  if (S.cfilter === 'local') list = list.filter(v => LOCAL.has(String(v.id)));
  const dl = o => `<dl><dt>播放中位数</dt><dd>${short(o.medianPlays)}</dd><dt>时长中位数</dt><dd>${o.medianDur} 秒</dd><dt>挂了商品</dt><dd>${o.sells}%</dd><dt>有人说话</dt><dd>${o.speech}%</dd><dt>点赞率</dt><dd>${o.likeRate}%</dd><dt>粉丝中位数</dt><dd>${short(o.medianFollowers)}</dd></dl>`;
  $('#cbody').innerHTML = `<div class="insight">
      <div class="panel"><h2 class="sec-t">哪种形式容易火（点一行，下面只看这种）</h2><table class="ftab"><tr><th>形式</th><th>怎么拍</th><th style="text-align:right">条数</th><th style="text-align:right">进爆款</th><th style="width:26%">播放中位数</th></tr>
        ${(HOT.byForm || []).map(f => `<tr data-form="${esc(f.form)}" class="${S.cform === f.form ? 'sel' : ''}"><td><b>${esc(f.form)}</b></td><td class="small mute">${esc(f.desc || '')}</td><td class="n">${f.n}</td><td class="n">${f.inHot}（${Math.round(f.inHot / Math.max(1, f.n) * 100)}%）</td>
          <td><div style="display:flex;align-items:center;gap:8px"><div class="b" style="width:${(f.medianPlays || 0) / fmax * 100}%"></div><span class="num small">${short(f.medianPlays)}</span></div></td></tr>`).join('')}</table>
        <p class="small faint" style="margin-top:10px">${esc(HOT.note || '')}</p></div>
      <div class="panel"><h2 class="sec-t">爆款（播放前 ${hot.n} 条）和其他视频差在哪</h2><div class="hvr"><div><h4>爆款</h4>${dl(hot)}</div><div><h4>其他 ${rest.n} 条</h4>${dl(rest)}</div></div>
        <h2 class="sec-t" style="margin-top:18px">视频都在讲什么卖点</h2>${(HOT.claims || []).slice(0, 7).map(c => `<div class="comps"><div class="r" style="grid-template-columns:110px 1fr 90px"><span>${esc(c[0])}</span><span><i class="b" style="display:block;background:var(--water);width:${c[1] / cmaxv * 100}%"></i></span><span>${c[1]} 条，爆款 ${c[2]}</span></div></div>`).join('')}</div></div>
    <div class="subnav"><div class="seg">${[['hot', '爆款'], ['all', '全部'], ['cm', '有评论区的'], ['local', '本机有原片的']].map(([k, t]) => `<button data-cf="${k}" class="${S.cfilter === k ? 'on' : ''}">${t}</button>`).join('')}</div>
      ${S.cform ? `<button class="btn ghost sm" data-form="">只看「${esc(S.cform)}」 ✕</button>` : ''}<span class="small mute">${list.length} 条，按播放排</span></div>
    <div class="wall">${list.slice(0, S.cmore).map(v => vtile(v.id, hotIds.has(v.id) ? { badge: '爆款 · ' + (v.form || ''), hot: true } : {})).join('') || '<div class="empty panel" style="grid-column:1/-1">没有符合条件的视频。</div>'}</div>
    ${list.length > S.cmore ? `<p style="text-align:center;margin-top:16px"><button class="btn ghost" id="more">再看 60 条</button></p>` : ''}`;
  $$('[data-form]').forEach(b => b.onclick = () => { S.cform = S.cform === b.dataset.form ? '' : b.dataset.form; S.cmore = 60; drawHotSub(); });
  $$('[data-cf]').forEach(b => b.onclick = () => { S.cfilter = b.dataset.cf; S.cmore = 60; drawHotSub(); });
  if ($('#more')) $('#more').onclick = () => { S.cmore += 60; drawHotSub(); };
}
function drawTopics() {
  const cm = HOT.comments || {}, ts = LOOP.topics || [];
  $('#cbody').innerHTML = `<div class="panel" style="padding:20px 22px;margin-bottom:18px"><h2 class="sec-t">${fmt(cm.n)} 条视频评论，都在说什么</h2>${tagBar(cm.tags || {})}
      <p class="small faint" style="margin-top:10px">一共拉回 ${fmt(cm.pulled)} 条，每条视频取点赞最高的 60 条归类。在问和在质疑的，就是下面这些选题。</p></div>
    <h2 class="sec-t">值得拍成一条回复视频的问题（先看被问了几次，再看点赞）</h2>
    ${ts.length ? ts.map((t, i) => { const made = (LOOP.cards || []).find(c => c.fromComment && c.question === t.topic);
      return `<div class="topic"><div><h3>${esc(t.topic)}<span class="chip ${t.kind === '质疑不信' ? 'k-bad' : 'k-hold'}">${esc(t.kind)}</span><span class="small mute" style="font-weight:400">${t.n} 次　♥ ${fmt(t.likes)}</span></h3>
        ${t.ex ? cmt(t.ex.text, t.ex.zh, '', CT_STANCE[t.kind], t.ex.likes) : ''}</div>
        <div style="display:flex;flex-direction:column;gap:6px;align-items:stretch">${t.ex && t.ex.video ? `<button class="btn ghost sm" data-vid="${esc(t.ex.video)}">看这条视频</button>` : ''}
          ${made ? `<button class="btn ghost sm" data-go="actions/${esc(made.id)}">已有卡 ${esc(made.id)}</button>` : `<button class="btn sm" data-topic="${i}">起成一张卡</button>`}</div></div>`; }).join('') : '<div class="empty panel">评论区里没有被反复问的问题。</div>'}`;
  $$('[data-topic]').forEach(b => b.onclick = async () => {
    b.disabled = true; b.textContent = 'Agent 起草中，约半分钟…';
    try { const j = await api('/api/loop/topic', ts[+b.dataset.topic]); toast(j.msg); go('actions', j.id); } catch (e) { toast(e.message); b.disabled = false; b.textContent = '起成一张卡'; }
  });
}
function drawSell() {
  const vs = CONTENT.vs || [], sell = HOT.sell || {}, gap = ((CONTENT.products || {})[OWN] || {}).gap || [];
  $('#cbody').innerHTML = `<div class="insight"><div class="panel"><h2 class="sec-t">${esc(CONTENT.window || '')}，每个品的带货视频</h2><table class="sell"><tr><th>产品</th><th>视频</th><th>播放</th><th>成交</th><th>件数</th><th>投流占比</th></tr>
      ${vs.map(v => `<tr><td>${v.own ? `<b>${esc(v.name)}</b> <span class="chip k-content">${esc(OWN_LABEL)}</span>` : esc(v.name)}<div class="small faint">${(v.topClaims || []).map(c => c[0]).join('、')}</div></td><td>${v.videos}</td><td>${short(v.plays)}</td><td>$${fmt(Math.round(v.gmv))}</td><td>${fmt(v.units)}</td><td>${v.adShare}%</td></tr>`).join('')}</table>
      <p class="small faint" style="margin-top:10px">${esc(CONTENT.note || '')}</p></div>
    <div class="panel"><h2 class="sec-t">${esc(OWN_LABEL)}：视频讲的，买家认不认</h2><table class="sell"><tr><th>卖点</th><th>几条视频在讲</th><th>买家夸</th><th>买家说反话</th></tr>
      ${gap.map(g => `<tr><td>${esc(g.claim)}${g.bad >= g.good * 0.3 && g.bad >= 5 ? ' <span class="chip k-hold">有人不认</span>' : ''}</td><td>${g.videos} / ${g.ofVideos}</td><td style="color:var(--good)">${g.good}</td><td style="color:${g.bad ? 'var(--bad)' : 'inherit'}">${g.bad}</td></tr>`).join('')}</table>
      <p class="small faint" style="margin-top:10px">火的不一定卖：爆款前 ${sell.k || ''} 和成交前 ${sell.k || ''} 只有 ${sell.overlap != null ? sell.overlap : '—'} 条重合。</p></div></div>
    <h2 class="sec-t">成交最高的带货视频</h2><div class="wall">${(sell.topGmv || []).map(v => vtile(v.id, { v, badge: '$' + fmt(Math.round(v.gmv)) + ' · ' + (v.form || ''), hot: true })).join('')}</div>`;
}

/* ---------- 评测 ---------- */
const E = { task: '', set: null, i: 0, sel: new Set() };
function drawEval() {
  if (!EVAL) { $('#main').innerHTML = `<div class="view-h"><h1>评测</h1></div><div class="empty panel">还没有评测集。在终端跑：voc2 eval ${esc(LINE)}</div>`; return; }
  if (S.arg && EVAL.some(e => e.key === S.arg)) return drawReview(S.arg);
  E.task = '';
  $('#main').innerHTML = `<div class="view-h"><h1>评测</h1><p>模型在这套工作台里做了五种归类。每种抽一批出来，你看一眼对不对；复核够 ${(EVAL[0] || {}).min || 30} 条，才知道它的结论能不能用。</p></div>
    <div class="evals">${EVAL.map(e => { const ln = e.line || {}, sc = e.multi ? e.jaccard : e.agreePct, has = e.reviewed > 0;
      return `<button class="ev" data-go="eval/${esc(e.key)}"><h3>${esc(e.name)}</h3><div class="prog"><i style="width:${e.reviewed / Math.max(1, e.total) * 100}%"></i></div><div class="small mute">已复核 ${e.reviewed} / ${e.total}</div>
        <div class="score"><b>${has ? (e.multi ? sc : sc + '%') : '—'}</b><span class="small mute">${e.multi ? '重合度' : '一致率'}，验收线 ${ln.jaccard != null ? ln.jaccard : (ln.agree_pct || '—') + '%'}</span></div>
        <div style="margin-top:8px">${'pass' in e ? `<span class="chip ${e.pass ? 'k-keep' : 'k-bad'}">${e.pass ? '过线' : '没过线'}</span>` : `<span class="chip">复核满 ${e.min} 条才下结论</span>`}</div>
        ${(e.wrong || []).length ? `<ul class="wrong">${e.wrong.slice(0, 3).map(w => `<li>${esc(w[0])} × ${w[1]}</li>`).join('')}</ul>` : ''}</button>`; }).join('')}</div>`;
}
async function drawReview(task) {
  if (E.task !== task) {
    $('#main').innerHTML = '<div class="empty">读取评测集…</div>';
    try { const j = await api('/api/eval?task=' + encodeURIComponent(task)); E.task = task; E.set = j.set; E.i = Math.max(0, E.set.items.findIndex(x => x.human == null)); } catch (e) { $('#main').innerHTML = `<div class="empty panel">${esc(e.message)}</div>`; return; }
    E.sel = new Set((E.set.items[E.i] || {}).human || (E.set.items[E.i] || {}).model || []);
  }
  const meta = EVAL.find(e => e.key === task), it = E.set.items[E.i], done = E.set.items.filter(x => x.human != null).length;
  if (!it) { go('eval'); return; }
  const inp = it.input || {}, local = inp.video && LOCAL.has(String(inp.video));
  const body = `<div><div class="zh">${esc(inp.zh || inp.text)}</div>${inp.zh ? `<div class="en">${esc(inp.text)}</div>` : ''}${inp.script ? `<div class="en" style="margin-top:10px;max-height:9em;overflow:auto">字幕：${esc(inp.script)}</div>` : ''}<div class="meta">${esc(inp.meta || '')}${it.human != null ? '　已复核' + (it.ok ? '：模型对' : '：改过') : ''}</div></div>`;
  $('#main').innerHTML = `<div class="review"><div class="top2"><button class="btn ghost sm" data-go="eval">返回</button><b>${esc(meta.name)}</b><span class="mute small">第 ${E.i + 1} / ${E.set.items.length} 条，已复核 ${done}</span></div>
    <div class="panel item">${local && task.startsWith('video') ? `<div class="withvid"><video src="/video/${esc(inp.video)}?line=${LINE}" poster="/cover/${esc(inp.video)}?line=${LINE}&c=2" controls muted playsinline></video>${body}</div>` : body}
      <div class="opts">${Object.entries(E.set.options).map(([g, os]) => `<h4>${esc(g)}${meta.multi ? '（可多选）' : '（选一个）'}</h4>${os.map(o => `<button class="o ${E.sel.has(o) ? 'on' : ''} ${(it.model || []).includes(o) ? 'model' : ''}" data-o="${esc(o)}">${esc(o)}</button>`).join('')}`).join('')}
        <p class="small faint" style="margin-top:10px">黄圈是模型的答案${(it.model || []).length ? '' : '（模型这条什么都没标）'}。</p></div>
      <div class="bar"><button class="btn" id="e-ok">模型标得对 <kbd>回车</kbd></button><button class="btn ghost" id="e-save">按我选的保存 <kbd>S</kbd></button><span style="flex:1"></span><button class="btn ghost sm" id="e-prev">上一条 <kbd>←</kbd></button><button class="btn ghost sm" id="e-next">跳过 <kbd>→</kbd></button></div></div></div>`;
  $$('.o').forEach(b => b.onclick = () => { const o = b.dataset.o; if (meta.multi) { E.sel.has(o) ? E.sel.delete(o) : E.sel.add(o); } else { E.sel = new Set(E.sel.has(o) ? [] : [o]); } drawReview(task); });
  $('#e-ok').onclick = () => evalSave(it.model || []); $('#e-save').onclick = () => evalSave([...E.sel]);
  $('#e-prev').onclick = () => evalMove(-1); $('#e-next').onclick = () => evalMove(1);
}
function evalMove(d) { const n = E.set.items.length; E.i = Math.min(n - 1, Math.max(0, E.i + d)); const it = E.set.items[E.i]; E.sel = new Set(it.human || it.model || []); drawReview(E.task); }
async function evalSave(human) {
  const it = E.set.items[E.i];
  try { await api('/api/eval', { task: E.task, id: it.id, human }); it.human = human; it.ok = JSON.stringify([...human].sort()) === JSON.stringify([...(it.model || [])].sort()); }
  catch (e) { toast(e.message); return; }
  const nx = E.set.items.findIndex((x, i) => i > E.i && x.human == null), any = E.set.items.findIndex(x => x.human == null);
  if (nx < 0 && any < 0) { toast('这一项复核完了'); drawTop(); go('eval'); return; }
  E.i = nx >= 0 ? nx : any; const n = E.set.items[E.i]; E.sel = new Set(n.human || n.model || []); drawReview(E.task);
}
function evalKey(e) {
  if (S.view !== 'eval' || !E.task || !E.set || $('.modal') || $('.agent')) return false;
  if (e.key === 'Enter') { evalSave(E.set.items[E.i].model || []); return true; }
  if (e.key === 's' || e.key === 'S') { evalSave([...E.sel]); return true; }
  if (e.key === 'ArrowRight') { evalMove(1); return true; }
  if (e.key === 'ArrowLeft') { evalMove(-1); return true; }
  return false;
}

/* ---------- 问 Agent ---------- */
const A = { conv: [], busy: false };
function mdLite(t) {
  const lines = esc(t).split('\n'); let out = '', ul = false;
  for (const l of lines) {
    const m = l.match(/^\s*(?:[-*•]|\d+[.、])\s+(.*)/);
    const inl = s => s.replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/`([^`]+)`/g, '<code>$1</code>');
    if (m) { if (!ul) { out += '<ul>'; ul = true; } out += `<li>${inl(m[1])}</li>`; continue; }
    if (ul) { out += '</ul>'; ul = false; }
    if (/^#{1,4}\s/.test(l)) out += `<p><b>${inl(l.replace(/^#+\s/, ''))}</b></p>`; else if (l.trim()) out += `<p>${inl(l)}</p>`;
  }
  return out + (ul ? '</ul>' : '');
}
function ctxText() {
  if (S.view === 'voices' && S.tag) { const r = rowOf(S.tag); return `「声音」页，选中的声音是「${S.tag}」（${r ? `${r.count} 人，占 ${r.share}%，竞品平均 ${r.compAvg}%，规则判成「${r.action}」` : ''}）`; }
  if (S.view === 'actions' && S.arg) { const c = cardOf(S.arg); return c ? `行动卡 ${c.id}「${c.title}」，状态「${c.status || '待决定'}」，行动「${c.action}」，对应的声音「${c.tag}」。卡的内容在 ${LINE} 品线数据目录的 loop.json，人的决定在 loop_state.json` : '「行动」页'; }
  return { today: '「今天」页', voices: '「声音」页', actions: '「行动」看板', content: '「内容」页（品类爆款、评论区、带货视频）', eval: '「评测」页' }[S.view] || '';
}
function quickAsk() {
  if (S.view === 'actions' && S.arg) { const c = cardOf(S.arg) || {}; return [`把 ${c.id} 写成给达人的英文 brief，照卡上的要讲、必须拍到、不要`, `${c.id} 的开头再给 5 个更口语的版本`, `${c.id} 发出去以后，哪些数字说明它没用？`]; }
  if (S.view === 'voices' && S.tag) return [`「${S.tag}」这个痛点拍什么最直接？`, `「${S.tag}」是产品问题还是期望问题？依据是什么`, `哪条爆款视频讲过「${S.tag}」，值得抄哪一点？`];
  if (S.view === 'content') return ['这个品类什么形式的视频最容易火？给数字', '评论区里哪个问题最值得先拍一条回复视频？', '火的视频和卖货的视频差在哪？'];
  if (S.view === 'eval') return ['哪种归类最不可信？现在的复核结果说明什么'];
  return ['今天最该先处理哪张卡？为什么', '有没有卡住的行动卡？各差哪一步', '用三句话讲清这个品现在最大的问题和该怎么接'];
}
function openAgent() {
  if ($('.agent')) return;
  $('#agentLayer').innerHTML = `<aside class="agent" role="dialog" aria-label="问 Agent"><div class="agent-h"><b>问 Agent</b><span class="chip">${esc(((VOC.status || {}).hermesProfile) || 'voctk')}</span><button class="x" id="a-x" aria-label="关闭">×</button></div>
    <div class="agent-ctx" id="a-ctx"></div><div class="agent-log" id="a-log"></div><div class="quick" id="a-quick"></div>
    <div class="agent-in"><textarea id="a-in" placeholder="问数据、让它起草、让它挑刺"></textarea><button class="btn" id="a-send">发送</button></div></aside>`;
  $('#a-x').onclick = () => { $('#agentLayer').innerHTML = ''; };
  $('#a-send').onclick = () => { const t = $('#a-in').value.trim(); if (t) { $('#a-in').value = ''; askAgent(t); } };
  $('#a-in').addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); $('#a-send').click(); } });
  A.conv.forEach(m => addMsg(m.role === 'user' ? 'u' : 'a', m.content));
  agentChrome();
  $('#a-in').focus();
}
function agentChrome() {
  if (!$('.agent')) return;
  $('#a-ctx').textContent = '它知道你现在在看：' + ctxText();
  $('#a-quick').innerHTML = quickAsk().map(q => `<button data-ask="${esc(q)}">${esc(q)}</button>`).join('');
}
function addMsg(kind, text) { const d = document.createElement('div'); d.className = 'msg ' + kind; d.innerHTML = kind === 'u' ? `<div>${esc(text)}</div>` : `<div>${mdLite(text)}</div>`; $('#a-log').appendChild(d); $('#a-log').scrollTop = 1e9; return d.firstChild; }
async function askAgent(q) {
  openAgent();
  if (A.busy) { toast('上一个问题还在回答'); return; }
  A.busy = true; A.conv.push({ role: 'user', content: q }); addMsg('u', q);
  const out = addMsg('a', ''); out.innerHTML = '<p class="step">在读数据…</p>'; let text = '';
  try {
    const res = await fetch('/api/agent?line=' + encodeURIComponent(LINE), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ messages: A.conv, context: ctxText() }) });
    if (!res.ok || !res.body) { let e = ''; try { e = (await res.json()).error; } catch (_) { /* 空 */ } throw new Error(e || ('HTTP ' + res.status)); }
    const rd = res.body.getReader(), dec = new TextDecoder(); let buf = '', ev = '', steps = [];
    for (;;) { const { value, done } = await rd.read(); if (done) break; buf += dec.decode(value, { stream: true });
      let i; while ((i = buf.indexOf('\n')) >= 0) { const line = buf.slice(0, i).replace(/\r$/, ''); buf = buf.slice(i + 1);
        if (!line) { ev = ''; continue; }
        if (line.startsWith('event:')) { ev = line.slice(6).trim(); continue; }
        if (!line.startsWith('data:')) continue;
        const data = line.slice(5).trim(); if (data === '[DONE]') continue;
        let j; try { j = JSON.parse(data); } catch (_) { continue; }
        if (ev === 'hermes.tool.progress') { if (j.status === 'running') { steps.push((j.tool || '') + (j.label ? '：' + j.label : '')); if (!text) out.innerHTML = steps.slice(-4).map(s => `<p class="step">${esc(s)}</p>`).join(''); } continue; }
        const d = j.choices && j.choices[0] && j.choices[0].delta; if (d && d.content) { text += d.content; out.innerHTML = mdLite(text.replace(/^\s+/, '')); $('#a-log').scrollTop = 1e9; }
      } }
    if (!text.trim()) out.innerHTML = '<p class="step">Agent 这次没有给出文字回答，换个问法再问一次。</p>';
    A.conv.push({ role: 'assistant', content: text });
  } catch (e) { out.innerHTML = `<p class="step" style="color:var(--bad)">没问成：${esc(e.message)}</p>`; A.conv.pop(); }
  A.busy = false;
}

/* ---------- 收尾 ---------- */
function closeLayers() {
  const m = $('.modal'); if (m) { m.remove(); return; }
  if ($('.agent')) { $('#agentLayer').innerHTML = ''; return; }
  if ($('.drawer')) { go('actions'); return; }
  $('#dataPop').innerHTML = '';
}
function afterRender() { if (S.view !== 'actions') $('#layer').innerHTML = ''; agentChrome(); }
Object.assign(VIEWS, { actions: drawActions, content: drawContent, eval: drawEval });
