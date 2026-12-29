import { useRef, useState } from 'react';
import { ChevronDown, ChevronLeft, ChevronRight } from 'lucide-react';
import {
  activeMarkets,
  companyLifetimeRows,
  companyRows,
  companyStats,
  companyUrl,
  groupStats,
  lifetimeReason,
  link,
  missing,
  percent,
  reason,
  site,
  sortLabels,
  years,
  type RankingPerspective,
  type SortKey,
  type ParsedRoute,
} from '../model';
import type { CompanyRecord } from '../types/report';
import {
  Actions,
  Bar,
  CopyLinkButton,
  Empty,
  RateValue,
  Segments,
  Summary,
  UnverifiedExplain,
  useControls,
} from './Shared';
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

type QuickFilter = '' | 'resolved' | 'missed' | 'directional' | 'watch';

const quickFilterOptions: { key: QuickFilter; label: string }[] = [
  { key: '', label: '全部' },
  { key: 'resolved', label: '有硬目标结论' },
  { key: 'missed', label: '含未达标' },
  { key: 'directional', label: '纯方向样本' },
  { key: 'watch', label: '仅看自选' },
];

function CompactSummaryStrip({
  companies,
  year,
  expanded,
  onToggleExpand,
}: {
  companies: CompanyRecord[];
  year: number;
  expanded: boolean;
  onToggleExpand: () => void;
}) {
  const s = groupStats(companies, year);
  if (!s || s.recorded_count === 0) return null;
  return (
    <section className="card summary-strip">
      <div className="summary-strip-metrics">
        <div className="strip-stat">
          <small>筛选范围</small>
          <b>{companies.length} 家</b>
          <span>{s.covered_companies} 家有结论</span>
        </div>
        <div className="strip-stat">
          <small>公司平均达标率</small>
          <RateValue rate={s.equal_weight_rate} />
          <span>按项合计 {percent(s.hit_rate)}</span>
        </div>
        <div className="strip-stat">
          <small>含数值计划占比</small>
          <b>{percent(s.numeric_plan_rate)}</b>
          <span>
            {s.numeric_plan_count}/{s.total} 条
          </span>
        </div>
        <div className="strip-stat strip-stat--bar">
          <small>
            全部 {s.total} 条计划构成 · 达标 {s.status_counts['达标']} / 未达标{' '}
            {s.status_counts['未达标']} / 方向性 {s.status_counts['方向性']}
          </small>
          <Bar stats={s} size="sm" />
        </div>
      </div>
      <div className="summary-strip-actions">
        <UnverifiedExplain compact />
        <button type="button" onClick={onToggleExpand}>
          {expanded ? '收起详细概况' : '展开详细概况'}
        </button>
      </div>
    </section>
  );
}

const pageSize = 25;

export function Browse({ route }: { route: ParsedRoute }) {
  const { watch, year } = useControls();
  const { params, path, market } = route;
  const ranking = !market;
  const region = market?.id || params.get('region');

  // 兼容 #market/A股?sector=采矿业 与 ?industry=门类 · 采矿业
  const sectorParam = params.get('sector') || '';
  const industryParam = params.get('industry') || '';
  const industry = industryParam || (sectorParam ? '门类 · ' + sectorParam : '');

  const tier = params.get('tier') || '';
  const q = params.get('q') || '';
  const watchParam = params.get('watch') === '1';
  const quickParam = (params.get('quick') || (watchParam ? 'watch' : '')) as QuickFilter;
  const quick: QuickFilter = quickFilterOptions.some((o) => o.key === quickParam)
    ? quickParam
    : '';
  const favorites = quick === 'watch' || watchParam;
  const shifts = !ranking && params.get('mode') === 'shift';

  // 排名页支持四年累计 / 单年 + 高兑现 / 低兑现观察 / 纯方向观察
  const periodParam = params.get('period');
  const isLifetimeRanking = ranking && periodParam !== 'year';
  const viewParam = params.get('view');
  const perspective: RankingPerspective =
    viewParam === 'low' || viewParam === 'directional' ? viewParam : 'high';

  const field = params.get('sort') || '';
  const defaultSort: SortKey = ranking ? 'hit_rate' : 'code';
  const sort: SortKey = Object.hasOwn(sortLabels, field) ? (field as SortKey) : defaultSort;
  const defaultDir =
    sort === 'code' ? 'asc' : ranking && perspective === 'low' ? 'asc' : 'desc';
  const desc = (params.get('dir') ?? defaultDir) === 'desc';

  const [expandSummary, setExpandSummary] = useState(false);

  const base = site.companies.filter((c) => {
    if (region && region !== c.market) return false;
    if (favorites && !watch.includes(c.code)) return false;
    if (tier && tier !== c.index_tier) return false;
    if (q && ![c.name, c.code].some((v) => v.toLowerCase().includes(q.trim().toLowerCase())))
      return false;
    if (!ranking && quick && quick !== 'watch') {
      const s = companyStats(c, year);
      if (quick === 'resolved') return Boolean(s && (s.D ?? 0) > 0);
      if (quick === 'missed')
        return Boolean(s && ((s.status_counts['未达标'] ?? 0) > 0 || (s.D ?? 0) > (s.H ?? 0)));
      if (quick === 'directional')
        return Boolean(s && s.total > 0 && s.status_counts['方向性'] === s.total);
    }
    return true;
  });

  const companies = base.filter(
    (c) => !industry || industry === c.industry_name || industry === '门类 · ' + c.sector_name,
  );

  // 市场目标变化模式只展示有实质跨年变化的公司
  const shiftCompanies = shifts ? companies.filter((c) => Boolean(c.shifts[year])) : [];

  const singleYearResult = companyRows(companies, year, sort, desc, ranking, perspective);
  const lifetimeResult = companyLifetimeRows(companies, sort, desc, perspective);

  const totalRowCount = shifts
    ? shiftCompanies.length
    : isLifetimeRanking
      ? lifetimeResult.rows.length
      : singleYearResult.rows.length;

  const pages = Math.max(1, Math.ceil(totalRowCount / pageSize));
  const page = Math.min(pages, Math.max(1, Math.floor(Number(params.get('page')) || 1)));
  const start = (page - 1) * pageSize;

  const visibleSingle = singleYearResult.rows.slice(start, start + pageSize);
  const visibleLifetime = lifetimeResult.rows.slice(start, start + pageSize);
  const visibleShifts = shiftCompanies.slice(start, start + pageSize);

  const list = useRef<HTMLElement>(null);

  function update(change: Record<string, string | number | undefined>) {
    const merged: Record<string, string | number | undefined> = {
      ...Object.fromEntries(params),
      page: '',
      ...change,
    };
    if ('industry' in change) merged.sector = '';
    if ('quick' in change && change.quick !== 'watch') merged.watch = '';
    const url = link(path, year, merged);
    if ('q' in change) {
      history.replaceState(null, '', url);
      window.dispatchEvent(new HashChangeEvent('hashchange'));
    } else {
      location.hash = url;
    }
    if (change.page || change.sort) list.current?.scrollIntoView({ block: 'start' });
  }

  function resetAll() {
    if (ranking) {
      location.hash = link(path, year, {
        period: isLifetimeRanking ? 'lifetime' : 'year',
        view: perspective,
      });
    } else {
      location.hash = link(path, year, { mode: shifts ? 'shift' : '' });
    }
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

  const periodOptions = [`四年累计（${years[0]}–${years.at(-1)}）`, `${year} 年`];
  const perspectiveLabels: Record<RankingPerspective, string> = {
    high: '高兑现榜',
    low: '低兑现观察',
    directional: '纯方向观察',
  };

  const rankingSubtitle = (() => {
    if (perspective === 'directional') {
      return isLifetimeRanking
        ? '四年全部计划均为方向性表述（零数值目标），按累计计划条数排序。'
        : `${year} 年全部计划均为方向性表述（零数值目标），按当年计划条数排序。`;
    }
    if (perspective === 'low') {
      return isLifetimeRanking
        ? '四年累计至少有 2 项硬目标得出结论且存在未达标项，按累计达标率从低到高排列。'
        : `${year} 年至少有 2 项硬目标得出结论且存在未达标项，按达标率从低到高排列。`;
    }
    return isLifetimeRanking
      ? '四年累计至少有 2 项到期数值目标得出结论才参与排名，达标率相同则并列。'
      : `${year} 年至少有 2 项到期数值目标得出结论才参与排名，达标率相同则并列。`;
  })();

  const restCount = isLifetimeRanking ? lifetimeResult.rest.length : singleYearResult.rest.length;

  return (
    <>
      <div className="between wrap">
        <div>
          <h1>
            {ranking
              ? perspectiveLabels[perspective]
              : favorites
                ? '自选公司'
                : market.label + ' 市场'}
          </h1>
          {ranking && (
            <p className="subtitle">
              {isLifetimeRanking
                ? `${years[0]}–${years.at(-1)} 年四年累计口径`
                : `${year} 年单年执行口径`}
            </p>
          )}
        </div>
        <div className="flex wrap">
          {ranking ? (
            <>
              <Segments
                label="统计周期"
                options={periodOptions}
                value={isLifetimeRanking ? periodOptions[0] : periodOptions[1]}
                onChange={(v) =>
                  update({
                    period: v === periodOptions[0] ? 'lifetime' : 'year',
                    sort: '',
                    dir: '',
                  })
                }
              />
              {activeMarkets.length > 1 && (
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
              )}
            </>
          ) : (
            <Segments
              label="浏览内容"
              value={shifts ? '目标变化' : '公司列表'}
              options={['公司列表', '目标变化']}
              onChange={(v) => update({ mode: v === '目标变化' ? 'shift' : '' })}
            />
          )}
          <CopyLinkButton />
        </div>
      </div>

      {ranking && (
        <div className="between wrap ranking-tabs">
          <Segments
            label="榜单视角"
            options={['高兑现榜', '低兑现观察', '纯方向观察']}
            value={perspectiveLabels[perspective]}
            onChange={(label) => {
              const next = (Object.keys(perspectiveLabels) as RankingPerspective[]).find(
                (k) => perspectiveLabels[k] === label,
              )!;
              update({ view: next, sort: '', dir: '' });
            }}
          />
          <UnverifiedExplain compact />
        </div>
      )}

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
        <button onClick={resetAll}>重置</button>
      </div>

      {!ranking && !shifts && (
        <div className="quick-filters" role="group" aria-label="快捷筛选">
          {quickFilterOptions.map((o) => (
            <button
              type="button"
              key={o.key || 'all'}
              className="chip"
              aria-pressed={quick === o.key}
              onClick={() => update({ quick: o.key })}
            >
              {o.label}
              {o.key === 'watch' && watch.length > 0 ? ` (${watch.length})` : ''}
            </button>
          ))}
        </div>
      )}

      {!companies.length ? (
        <Empty
          action={
            <button className="primary" onClick={resetAll}>
              一键重置筛选
            </button>
          }
        >
          暂无符合条件的公司
        </Empty>
      ) : (
        <>
          {!ranking && !shifts && (
            <>
              <CompactSummaryStrip
                companies={companies}
                year={year}
                expanded={expandSummary}
                onToggleExpand={() => setExpandSummary((v) => !v)}
              />
              {expandSummary && <Summary companies={companies} />}
            </>
          )}

          <section className="card directory" ref={list}>
            <div className="between wrap">
              <h2>
                {ranking
                  ? perspectiveLabels[perspective]
                  : shifts
                    ? '实质跨年目标变化'
                    : '公司列表'}
              </h2>
              <small>
                {ranking
                  ? perspective === 'directional'
                    ? `筛选 ${companies.length} 家中 ${totalRowCount} 家为纯方向样本`
                    : `筛选 ${companies.length} 家中 ${totalRowCount} 家符合入榜门槛`
                  : shifts
                    ? `筛选 ${companies.length} 家中 ${totalRowCount} 家有实质目标变化`
                    : `共 ${totalRowCount} 家`}
              </small>
            </div>
            <small>
              中上协行业 {site.classifications.capco.as_of} · 中证指数{' '}
              {site.classifications.csi.as_of}
            </small>
            {ranking && <p className="subtitle">{rankingSubtitle}</p>}

            {shifts ? (
              visibleShifts.length ? (
                <ShiftList companies={visibleShifts} />
              ) : (
                <p className="empty-inline">筛选范围内本年暂无实质跨年目标变化（已过滤纯方向占位）</p>
              )
            ) : !totalRowCount ? (
              <div className="empty-inline-box">
                <p>筛选范围内暂无公司符合当前门槛</p>
                <button className="primary" onClick={resetAll}>
                  一键重置筛选
                </button>
              </div>
            ) : isLifetimeRanking ? (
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
                  {visibleLifetime.map(({ c, lt, position }) => (
                    <tr key={c.code}>
                      <td>
                        <a className="flex" href={companyUrl(c)}>
                          <b className="position">{position}</b>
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
                      {lt ? (
                        <>
                          <td data-title="四年达标率">
                            <RateValue rate={lt.hit_rate} h={lt.H} d={lt.D} showFraction />
                            <small>{lt.years_with_D} 年有结论</small>
                          </td>
                          <td data-title="四年有结论">
                            {lt.Q ? (
                              <>
                                {lt.D}/{lt.Q} 项有结论
                                {!!(lt.Q - lt.D) && <small>{lt.Q - lt.D} 项待核实</small>}
                              </>
                            ) : (
                              <small>四年无到期硬目标</small>
                            )}
                          </td>
                          <td data-title="四年含数值">
                            <div>{percent(lt.numeric_plan_rate)}</div>
                            <Bar
                              stats={{ total: lt.total_items, status_counts: lt.status_counts }}
                              size="xs"
                            />
                          </td>
                        </>
                      ) : (
                        <td colSpan={3}>暂无四年汇总</td>
                      )}
                      <td>
                        <Actions company={c} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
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
                  {visibleSingle.map(({ c, s, position }) => (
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
                            <RateValue rate={s.hit_rate} h={s.H} d={s.D} showFraction />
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
                          <td data-title="含数值与构成">
                            <div>{percent(s.numeric_plan_rate)}</div>
                            <Bar stats={s} size="xs" />
                          </td>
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

            {ranking && restCount > 0 && (
              <details className="carry">
                <summary>
                  未进入本视角的公司（{restCount} 家）
                </summary>
                <div className="group">
                  {isLifetimeRanking
                    ? lifetimeResult.rest.map(({ c, lt }) => (
                        <a className="row between" key={c.code} href={companyUrl(c)}>
                          <b>
                            {c.name} · {c.code}
                          </b>
                          <small>
                            {perspective === 'directional'
                              ? lt?.numeric_plan_count
                                ? `含 ${lt.numeric_plan_count} 条数值目标`
                                : '含具体可验事项'
                              : perspective === 'low' && lt?.ranking_eligible
                                ? `四年全达标（${lt.H}/${lt.D}）`
                                : lifetimeReason(lt)}
                          </small>
                        </a>
                      ))
                    : singleYearResult.rest.map(({ c, s }) => (
                        <a className="row between" key={c.code} href={companyUrl(c)}>
                          <b>
                            {c.name} · {c.code}
                          </b>
                          <small>
                            {perspective === 'directional'
                              ? s
                                ? `含非方向性计划（共 ${s.total} 条）`
                                : missing
                              : perspective === 'low' && s?.ranking_eligible
                                ? `本年全达标（${s.H}/${s.D}）`
                                : reason(s)}
                          </small>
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
