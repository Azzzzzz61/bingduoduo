'use strict';

const firms = Array.isArray(window.PILOT) ? window.PILOT : [];
const nav = document.getElementById('companies');
const report = document.getElementById('report');
const search = document.getElementById('search');
const rules = document.getElementById('rules');
const completed = new Set(['达标', '部分兑现', '未达标', '未完成', '明确延期', '明确取消']);
const esc = (value) => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));

function pageLink(url, page) {
  if (!page || !url) return '';
  const target = new URL(url, document.baseURI);
  if (!['https:', 'http:', 'file:'].includes(target.protocol)) return '';
  target.hash = 'page=' + encodeURIComponent(page);
  return '<a target="_blank" rel="noopener" href="'+esc(target.href)+'">查看 PDF 第 '+esc(page)+' 页 ↗</a>';
}

function evidence(label, url, page, quote) {
  return '<div><h3>'+esc(label)+'</h3><p>'+esc(quote || '暂无可直接对齐的原句。')+'</p>'+pageLink(url,page)+'</div>';
}

function ledgerRow(row, company) {
  const tone = row.status === '达标' ? 'good' : ['部分兑现','未达标','未完成'].includes(row.status) ? 'partial' : '';
  return '<details class="entry"><summary><b>'+esc(row.metric)+'</b><span class="target"><span class="mobile-label">原计划</span>'+esc(row.target)+'</span><span class="actual"><span class="mobile-label">实际结果</span>'+esc(row.actual || '待核实')+'</span><span class="status '+tone+'">'+esc(row.status)+'</span><span class="arrow" aria-hidden="true">›</span></summary><div class="proof">'+evidence('原计划 · 2023 年报',company.plan_url,row.plan_page,row.plan_quote)+evidence('实际进展 · 2024 年报',company.result_url,row.result_page,row.result_quote)+'</div></details>';
}

function renderScore(score) {
  if (!score || score.value == null) return '';
  const parts = (score.parts || []).map(p => '<li>'+esc(p.metric)+'　计划 '+esc(p.target)+' / 实际 '+esc(p.actual)+'　缺口 '+esc(p.gap)+'</li>').join('');
  return '<details class="score"><summary>工程计划缺口分（试算）　<b>'+esc(score.value)+' 分</b></summary><p>开工与竣工面积分别计算未完成比例，超额部分按零计算。两项缺口等权平均后乘以 100。分值越低，表示这两项计划的未完成比例越小。</p><ul>'+parts+'</ul><p>'+esc(score.note)+'</p></details>';
}

let active = firms.find(c => c.code === location.hash.slice(1)) || firms[0];

function renderNav() {
  const q = search.value.trim().toLowerCase();
  const matches = firms.filter(c => (c.name+c.code).toLowerCase().includes(q));
  nav.innerHTML = matches.map(c => '<button class="company" data-code="'+esc(c.code)+'" aria-current="'+(c === active)+'"><span>'+esc(c.name)+'</span><span class="code">'+esc(c.code)+'</span></button>').join('') || '<p class="empty">试点名录中没有匹配公司。</p>';
}

function renderReport() {
  if (!active) {
    report.textContent = '试点数据尚未载入，请确认 data.js 与页面位于同一目录。';
    return;
  }
  const c = active;
  const rows = c.rows || [];
  const resolved = rows.filter(r => completed.has(r.status)).length;
  report.innerHTML = '<section class="hero"><div class="eyeline">2024 年度对账　/　房地产开发</div><h1>'+esc(c.name)+'<span class="ticker">'+esc(c.code)+'</span></h1><dl class="stats"><div><dt>已核验 / 总条目</dt><dd>'+resolved+' / '+rows.length+'</dd></div><div><dt>核验覆盖</dt><dd>'+ (rows.length ? Math.round(resolved / rows.length * 100)+'%' : '—') +'</dd></div><div><dt>年度画饼值</dt><dd class="quiet">证据不足 · 暂缓评分</dd></div></dl>'+renderScore(c.project_score)+'</section>'+
    '<div class="section-title"><h2>年度计划对账</h2><span class="hint">点条目查原文</span></div><section class="comparison" aria-label="年度计划对账"><div class="row-head" aria-hidden="true"><span>经营指标</span><span>2024 年原计划</span><span>披露的实际结果</span><span>判定</span></div>'+rows.map(r=>ledgerRow(r,c)).join('')+'</section>'+
    '<div class="section-title"><h2>目标变化与追问</h2></div><section class="change"><h3>从 2024 到 2025</h3><p>'+esc(c.change)+'</p>'+
    (c.before_quote ? '<details><summary>查看原目标</summary>'+evidence('2023 年报',c.plan_url,c.before_page,c.before_quote)+'</details>' : '')+
    (c.next_quote ? '<details><summary>查看新目标</summary>'+evidence('2024 年报',c.result_url,c.next_page,c.next_quote)+'</details>' : '')+
    '<h3 class="question">值得追问</h3><p>'+esc(c.question)+'</p></section>';
}
function select(c) {
  active = c;
  renderNav();
  renderReport();
}
nav.addEventListener('click', event => {
  const button = event.target.closest('button[data-code]');
  if (!button) return;
  const c = firms.find(f => f.code === button.dataset.code);
  if (c) { location.hash = c.code; select(c); }
});
window.addEventListener('hashchange', () => {
  const c = firms.find(f => f.code === location.hash.slice(1));
  if (c && c !== active) select(c);
});
search.addEventListener('input', renderNav);
document.getElementById('method').addEventListener('click', () => rules.showModal());
document.getElementById('total').textContent = firms.length+' 家';
renderNav();
renderReport();
