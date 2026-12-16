import { useRef, useState } from 'react';
import { ChevronDown, ChevronLeft, ChevronRight } from 'lucide-react';
import {
  activeMarkets,
  companyRows,
  companyUrl,
  link,
  missing,
  percent,
  reason,
  site,
  sortLabels,
  type SortKey,
  type readRoute,
} from '../model';
import type { CompanyRecord } from '../types/report';
import { Actions, Empty, Segments, Summary, useControls } from './Shared';
import { ShiftList } from './OverviewView';

function Industry({
  companies,
  value,
  choose,
}: {
  companies: CompanyRecord[];
  value: string;
  choose: (name: string) => void;
}) {
  const [query, setQuery] = useState('');
  const popup = useRef<HTMLDivElement>(null);
  const counts = new Map<string, number>();
  for (const c of companies) {
    for (const key of ['门类 · ' + c.sector_name, c.industry_name])
      counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  const term = query.trim().toUpperCase();
  function choice(key: string, label: string, child = false) {
    return (
      <button
        key={key}
        className={child ? 'subindustry' : 'sector'}
        aria-pressed={value === key}
        onClick={() => {
          choose(key);
          popup.current?.hidePopover();
        }}
      >
        <span>{label}</span>
        <small>{key ? (counts.get(key) ?? 0) : companies.length} 家</small>
      </button>
    );
  }
  const groups = site.sectors.flatMap((s) => {
    const all = (s.code + s.name).includes(term);
    const children = s.industries.filter((i) => all || (i.code + i.name).includes(term));
    return !children.length
      ? []
      : [
          choice('门类 · ' + s.name, (s.code + '　' + s.name).trim()),
          ...children.map((i) => choice(i.name, (i.code + '　' + i.name).trim(), true)),
        ];
  });
  return (
    <div className="industry">
      <button
        popoverTarget="industries"
        onClick={(e) => {
          const rect = e.currentTarget.getBoundingClientRect();
          const box = popup.current!;
          box.style.left = Math.max(12, Math.min(rect.left, innerWidth - 432)) + 'px';
          box.style.top = Math.max(12, Math.min(rect.bottom + 8, innerHeight - 360)) + 'px';
          box.style.maxHeight = Math.min(570, innerHeight - parseFloat(box.style.top) - 12) + 'px';
          setQuery('');
        }}
      >
        <span>{value || '全部行业'}</span>
        <ChevronDown size={16} />
      </button>
      <div
        className="popover choices"
        id="industries"
        popover="auto"
        ref={popup}
        onToggle={(e) => {
          if (e.newState === 'open') popup.current?.querySelector('input')?.focus();
        }}
      >
        <input
          type="search"
          aria-label="搜索行业"
          placeholder="搜索行业"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <div className="dialog-body">
          {choice('', '全部行业')}
          {groups.length ? groups : <p className="empty">未找到相关行业</p>}
        </div>
      </div>
    </div>
  );
}

const pageSize = 25;
export function Browse({ route }: { route: ReturnType<typeof readRoute> }) {
  const { watch, year } = useControls();
  const { params, path, market } = route;
  const ranking = !market;
  const region = market?.id || params.get('region');
  const industry = params.get('industry') || '',
    tier = params.get('tier') || '',
    q = params.get('q') || '';
  const favorites = params.get('watch') === '1',
    shifts = !ranking && params.get('mode') === 'shift';
  const field = params.get('sort') || '';
  const sort: SortKey = Object.hasOwn(sortLabels, field)
    ? (field as SortKey)
    : ranking
      ? 'hit_rate'
      : 'code';
  const desc = (params.get('dir') ?? (sort === 'code' ? 'asc' : 'desc')) === 'desc';
  const base = site.companies.filter(
    (c) =>
      (!region || region === c.market) &&
      (!favorites || watch.includes(c.code)) &&
      (!tier || tier === c.index_tier) &&
      [c.name, c.code].some((v) => v.toLowerCase().includes(q.trim().toLowerCase())),
  );
  const companies = base.filter(
    (c) => !industry || industry === c.industry_name || industry === '门类 · ' + c.sector_name,
  );
  const { rows, rest } = companyRows(companies, year, sort, desc, ranking);
  const pages = Math.max(1, Math.ceil(rows.length / pageSize));
  const page = Math.min(pages, Math.max(1, Math.floor(Number(params.get('page')) || 1)));
  const visible = rows.slice((page - 1) * pageSize, page * pageSize);
  const list = useRef<HTMLElement>(null);
  function update(change: Record<string, string | number>) {
    const url = link(path, year, { ...Object.fromEntries(params), page: '', ...change });
    if ('q' in change) {
      history.replaceState(null, '', url);
      window.dispatchEvent(new HashChangeEvent('hashchange'));
    } else location.hash = url;
    if (change.page || change.sort) list.current?.scrollIntoView({ block: 'start' });
  }
  function heading(key: SortKey) {
    const current = key === sort;
    return (
      <th aria-sort={current ? (desc ? 'descending' : 'ascending') : 'none'}>
        <button
          onClick={() =>
            update({ sort: key, dir: (current ? !desc : key !== 'code') ? 'desc' : 'asc' })
          }
          title={key === 'numeric_plan_rate' ? '含数值目标的计划占比' : sortLabels[key]}
        >
          {sortLabels[key]}
          {current ? (desc ? ' ↓' : ' ↑') : ''}
        </button>
      </th>
    );
  }
  return (
    <>
      <div className="between wrap">
        <h1>{ranking ? '达标率排名' : favorites ? '自选公司' : market.label + ' 市场'}</h1>
        {ranking ? (
          activeMarkets.length > 1 && (
            <select
              aria-label="市场"
              value={region || ''}
              onChange={(e) => update({ region: e.target.value, industry: '' })}
            >
              <option value="">全部市场</option>
              {activeMarkets.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.label}
                </option>
              ))}
            </select>
          )
        ) : (
          <Segments
            label="浏览内容"
            value={shifts ? '目标变化' : '公司列表'}
            options={['公司列表', '目标变化']}
            onChange={(v) => update({ mode: v === '目标变化' ? 'shift' : '' })}
          />
        )}
      </div>
      <div className="filters">
        <input
          type="search"
          aria-label="本页检索"
          placeholder="本页检索公司或代码"
          value={q}
          onChange={(e) => update({ q: e.target.value })}
        />
        <Industry companies={base} value={industry} choose={(v) => update({ industry: v })} />
        <div className="tier-select">
          <select
            value={tier}
            aria-label="指数分组"
            onChange={(e) => update({ tier: e.target.value })}
          >
            <option value="">全部指数</option>
            {site.tiers.map((v) => (
              <option key={v}>{v}</option>
            ))}
          </select>
          <ChevronDown size={16} />
        </div>
        <button
          onClick={() => {
            location.hash = link(path, year, { mode: shifts ? 'shift' : '' });
          }}
        >
          重置
        </button>
      </div>
      {!companies.length ? (
        <Empty>暂无符合条件的公司</Empty>
      ) : (
        <>
          {!ranking && !shifts && <Summary companies={companies} />}
          <section className="card directory" ref={list}>
            <div className="between wrap">
              <h2>{ranking ? '参与排名的公司' : shifts ? '目标变化' : '公司列表'}</h2>
              <small>
                {ranking ? '筛选命中 ' + companies.length + ' 家 · ' : ''}共 {rows.length} 家
              </small>
            </div>
            <small>
              中上协行业 {site.classifications.capco.as_of} · 中证指数{' '}
              {site.classifications.csi.as_of}
            </small>
            {ranking && (
              <p className="subtitle">至少有 2 项数值目标得出结论才参与排名，达标率相同则并列。</p>
            )}
            {shifts ? (
              <ShiftList companies={visible.map((r) => r.c)} />
            ) : !rows.length ? (
              <p>暂无公司符合排名条件</p>
            ) : (
              <table>
                <thead>
                  <tr>
                    {heading('code')}
                    <th>中上协行业</th>
                    <th>指数分组</th>
                    {heading('hit_rate')}
                    {heading('D')}
                    {heading('numeric_plan_rate')}
                    <th>自选与对比</th>
                  </tr>
                </thead>
                <tbody>
                  {visible.map(({ c, s, position }) => (
                    <tr key={c.code}>
                      <td>
                        <a className="flex" href={companyUrl(c)}>
                          {ranking && <b className="position">{position}</b>}
                          <div>
                            <b>{c.name}</b>
                            <small>{c.code}</small>
                          </div>
                        </a>
                      </td>
                      <td>
                        {c.industry_name}
                        <small>
                          {c.sector_name === c.industry_name
                            ? c.sector_code &&
                              '门类 ' + c.sector_code + ' · 大类 ' + c.industry_code
                            : c.sector_name}
                        </small>
                      </td>
                      <td>{c.index_tier}</td>
                      {s ? (
                        <>
                          <td data-title="达标率">
                            <b>{percent(s.hit_rate)}</b>
                            {!!s.D && (
                              <small>
                                {s.H}/{s.D}
                              </small>
                            )}
                          </td>
                          <td data-title="有结论项数">
                            {s.Q ? (
                              <>
                                {s.D}/{s.Q} 项有结论
                                {!!(s.Q - (s.D ?? 0)) && <small>{s.Q - (s.D ?? 0)} 项待核实</small>}
                              </>
                            ) : (
                              <small>无到期可比项</small>
                            )}
                          </td>
                          <td data-title="含数值占比">{percent(s.numeric_plan_rate)}</td>
                        </>
                      ) : (
                        <td colSpan={3}>{missing}</td>
                      )}
                      <td>
                        <Actions company={c} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {pages > 1 && (
              <div className="flex pager">
                <button disabled={page === 1} onClick={() => update({ page: page - 1 })}>
                  <ChevronLeft />
                  上一页
                </button>
                <span>
                  第 {page} / {pages} 页
                </span>
                <button disabled={page === pages} onClick={() => update({ page: page + 1 })}>
                  下一页
                  <ChevronRight />
                </button>
              </div>
            )}
            {!!rest.length && (
              <details className="carry">
                <summary>未参与排名的公司（{rest.length} 家）</summary>
                <div className="group">
                  {rest.map(({ c, s }) => (
                    <a className="row between" key={c.code} href={companyUrl(c)}>
                      <b>
                        {c.name} · {c.code}
                      </b>
                      <small>{reason(s)}</small>
                    </a>
                  ))}
                </div>
              </details>
            )}
          </section>
        </>
      )}
    </>
  );
}
