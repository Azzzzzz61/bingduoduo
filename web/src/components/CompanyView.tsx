import { useRef, useLayoutEffect } from 'react';
import { ArrowUpRight, FileText, TrendingDown } from 'lucide-react';
import { site, companyUrl, ledger, link, percent, missing, readRoute, years } from '../model';
import {
  STATUS_META,
  STATUS_ORDER,
  buildPdfPageUrl,
  type LedgerItem,
  type CompanyDetail,
  type CompanyLedger,
} from '../types/report';
import {
  Actions,
  CopyLinkButton,
  Empty,
  RateValue,
  Segments,
  Summary,
  Trend,
  useControls,
} from './Shared';
import { StatusPill } from './PromiseBar';
import { Evidence, actualText, isDeferred } from './Evidence';
import { Inspector, type InspectorRecord } from './Inspector';

const tabs: Record<string, string> = {
  ledger: '年度对账',
  shift: '目标变化',
  plans: '历年计划',
  reports: '年报原件',
};

function Shift({ entry: e }: { entry: CompanyLedger }) {
  const s = e.target_shift;
  return (
    <section className="card shift">
      <h2>{s.topic}</h2>
      <p>{s.summary}</p>
      <div className="duo">
        <div>
          <b>{e.execution_year} 年计划</b>
          <Evidence report={e.plan_report} page={s.before_page} quote={s.before_quote} />
        </div>
        <div>
          <b>{e.execution_year + 1} 年计划</b>
          <Evidence report={e.result_report} page={s.next_page} quote={s.next_quote} />
        </div>
      </div>
      <h3>仍需关注的问题</h3>
      <p>{s.question}</p>
    </section>
  );
}

function LifetimeCoordinateStrip({ company: c, year }: { company: CompanyDetail; year: number }) {
  const lt = c.lifetime;
  if (!lt) return null;
  const ind = site.insights?.industries.find(
    (i) => i.industry_code === c.industry_code && i.sector_code === c.sector_code,
  );
  const marketId = c.market;

  return (
    <section className="card lifetime-strip" aria-label="四年累计战绩与行业坐标">
      <div className="lifetime-stat">
        <small>
          四年累计战绩（{years[0]}–{years.at(-1)}）
        </small>
        <div className="lifetime-val">
          <RateValue rate={lt.hit_rate} h={lt.H} d={lt.D} showFraction />
          <span className="lifetime-sub">
            {lt.D > 0
              ? `${lt.years_with_D}/${lt.years_covered} 年有结论`
              : lt.archetype === 'directional_only'
                ? '四年均为方向性计划'
                : '四年暂无到期硬目标'}
          </span>
        </div>
      </div>

      <div className="lifetime-stat">
        <small>四年硬目标占比</small>
        <div className="lifetime-val">
          <b>{percent(lt.numeric_plan_rate)}</b>
          <span className="lifetime-sub">
            {lt.numeric_plan_count}/{lt.total_items} 条计划含数值
          </span>
        </div>
      </div>

      {ind && (
        <div className="lifetime-stat">
          <small>
            行业坐标 ·{' '}
            <a
              className="more inline-link"
              href={link('market/' + marketId, year, { industry: c.industry_name })}
            >
              {c.industry_name}（{ind.company_count} 家）
            </a>
          </small>
          <div className="lifetime-val">
            <RateValue rate={ind.hit_rate} h={ind.H} d={ind.D} showFraction />
            <span className="lifetime-sub">
              行业给硬数率 {percent(ind.numeric_rate)}
              {ind.single_company ? ' · 仅 1 家样本' : ''}
            </span>
          </div>
        </div>
      )}

      {lt.downgrade_years >= 2 && (
        <div className="lifetime-flag">
          <span className="badge badge--warn">
            <TrendingDown size={13} />
            近四年 {lt.downgrade_years} 年提及目标下调或收缩
          </span>
        </div>
      )}
    </section>
  );
}

export function CompanyView({
  company: c,
  tab,
  target,
}: {
  company: CompanyDetail;
  tab: string;
  target?: string;
}) {
  const { year } = useControls();
  const source = ledger(c, year);
  const { back, params } = readRoute();
  const filter = params.get('filter') ?? '';
  const numeric = filter === 'numeric';
  const status = STATUS_ORDER.find((k) => k === filter);

  function filterLedger(value?: string) {
    const url = companyUrl(c, 'ledger', year, undefined, value);
    if (target) location.replace(url);
    else location.hash = url;
  }

  const matches = (i: LedgerItem) =>
    (!numeric || i.target_type === '数值') && (!status || status === i.status);

  const visibleMaturities = source
    ? source.maturities.filter((m) => !status || status === m.status)
    : [];

  const targetInFiltered =
    source &&
    (!target ||
      source.items.some((i) => i.id === target && matches(i)) ||
      visibleMaturities.some((m) => m.id === target));

  const e =
    source && targetInFiltered
      ? { ...source, items: source.items.filter(matches) }
      : source;

  const displayedMaturities = targetInFiltered ? visibleMaturities : (source?.maturities ?? []);

  // 往年到期项与本年条目统一接入 Inspector，顺序与页面展示一致
  const records: InspectorRecord[] = e
    ? [
        ...displayedMaturities.map((maturity): InspectorRecord => ({
          kind: 'maturity',
          id: maturity.id,
          maturity,
        })),
        ...e.items.map((item): InspectorRecord => ({
          kind: 'item',
          id: item.id,
          item,
        })),
      ]
    : [];

  const index = target ? records.findIndex((r) => r.id === target) : -1;

  // 仅桌面端并排模式维持当前行视觉锚点，避免移动端 showModal 同帧 scrollBy 冲突。
  const anchor = useRef<{ row: HTMLButtonElement; top: number } | null>(null);
  useLayoutEffect(() => {
    if (!anchor.current) return;
    const { row, top } = anchor.current;
    anchor.current = null;
    if (!row.isConnected || matchMedia('(max-width: 880px)').matches) return;
    window.scrollBy(0, row.getBoundingClientRect().top - top);
    if (index < 0) {
      row.focus({ preventScroll: true });
      row.scrollIntoView({ block: 'nearest' });
    }
  }, [index]);

  function select(next: number, clicked?: HTMLButtonElement) {
    if (!matchMedia('(max-width: 880px)').matches) {
      const row =
        next < 0
          ? document.querySelector<HTMLButtonElement>('.target[aria-current=true]')
          : clicked;
      if (row && (index < 0 || next < 0))
        anchor.current = { row, top: row.getBoundingClientRect().top };
    }
    const nextId = next >= 0 ? records[next]?.id : undefined;
    const url = companyUrl(c, 'ledger', year, nextId, filter);
    // 使用 history API 更新 hash，避免 location.hash 触发浏览器锚点滚动导致移动端固定浮层合帧延迟
    if (index >= 0) history.replaceState(null, '', url);
    else history.pushState(null, '', url);
    window.dispatchEvent(new HashChangeEvent('hashchange'));
  }

  const allDeferred = Boolean(e && e.items.length > 0 && e.items.every(isDeferred));

  return (
    <div className={'stack company ' + (index >= 0 ? 'inspecting' : '')}>
      {back && (
        <a className="more" href={back}>
          ← 返回上一页
        </a>
      )}
      <div className="between wrap">
        <div>
          <h1>
            {c.name} <small>{c.code}</small>
          </h1>
          <p className="subtitle">
            {c.market} · {{ sse: '上交所', szse: '深交所', bse: '北交所' }[c.exchange]} ·{' '}
            {c.sector_name !== c.industry_name && c.sector_name + ' / '}
            {c.industry_name}
            {c.sector_code && '（' + c.sector_code + c.industry_code + '）'} · {c.index_tier}
            <small>
              中上协行业 {site.classifications.capco.as_of} · 中证指数{' '}
              {site.classifications.csi.as_of}
            </small>
          </p>
        </div>
        <div className="flex wrap">
          <CopyLinkButton />
          <Actions company={c} full />
        </div>
      </div>

      <LifetimeCoordinateStrip company={c} year={year} />

      <div className="duo">
        <Summary
          company={c}
          status={status}
          filter={(next) => {
            filterLedger(next);
            requestAnimationFrame(() =>
              document.querySelector('.detail')?.scrollIntoView({ block: 'start' }),
            );
          }}
        />
        <Trend company={c} />
      </div>

      <div className="detail">
        <Segments
          options={Object.values(tabs)}
          label="公司资料"
          value={tabs[tab]}
          onChange={(label) =>
            (location.hash = companyUrl(
              c,
              Object.keys(tabs).find((k) => tabs[k] === label),
              year,
            ))
          }
        />

        {tab === 'ledger' &&
          (e ? (
            <section className="card">
              <div className="between wrap">
                <h2>{year} 年经营目标</h2>
                {source?.schema_version === '2.0' && (
                  <Segments
                    label="计划筛选"
                    options={['全部', '含数值目标']}
                    value={numeric ? '含数值目标' : '全部'}
                    onChange={(v) => {
                      filterLedger(v === '含数值目标' ? 'numeric' : undefined);
                    }}
                  />
                )}
                <small>
                  本年计划 {source?.items.length} 条
                  {e.maturities.length ? '，另有 ' + e.maturities.length + ' 项往年到期' : ''}
                </small>
                {(status || numeric) && (
                  <button onClick={() => filterLedger()}>
                    {status ? STATUS_META[status].label : '含数值目标'} · {e.items.length} 条 ·
                    清除筛选
                  </button>
                )}
              </div>

              {displayedMaturities.length > 0 && (
                <div className="maturities-block">
                  <small className="maturities-title">
                    往年跨期计划，{year} 年到期（已计入本年达标率，点击查看原文对照）
                  </small>
                  <div className="group">
                    {displayedMaturities.map((m, mi) => (
                      <button
                        key={m.id}
                        aria-current={index === mi}
                        className="row target maturity-row"
                        onClick={(event) => select(mi, event.currentTarget)}
                      >
                        <div>
                          <span className="badge">{m.origin_year} 年计划到期</span>
                          <b>{m.metric}</b>
                        </div>
                        <p>
                          <small>原定目标</small>
                          {m.target}
                        </p>
                        <p>
                          <small>实际结果</small>
                          {m.actual}
                        </p>
                        <StatusPill status={m.status} />
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {allDeferred && (
                <p className="deferred-banner">
                  本年收录计划均为方向性表述，暂未作逐条实绩核对；已收起重复实绩说明列以展开计划全文，点击任意条目可核查原年报 PDF 原句。
                </p>
              )}

              {target && index < 0 && <p>未找到该目标，请从下方列表重新选择。</p>}

              <div className="group">
                {!e.items.length && <p>本年收录的计划均未列出数值目标</p>}
                {e.items.map((item, i) => {
                  const recIdx = displayedMaturities.length + i;
                  return (
                    <button
                      key={item.id}
                      aria-current={index === recIdx}
                      className={'row target' + (allDeferred ? ' target--directional' : '')}
                      onClick={(event) => select(recIdx, event.currentTarget)}
                    >
                      <b>{item.metric}</b>
                      <p>
                        <small>原定目标</small>
                        {item.target}
                      </p>
                      {!allDeferred && (
                        <p>
                          <small>实际结果</small>
                          {actualText(item)}
                        </p>
                      )}
                      <StatusPill status={item.status} />
                    </button>
                  );
                })}
              </div>
            </section>
          ) : (
            <Empty>{missing}</Empty>
          ))}

        {tab === 'shift' && (e ? <Shift entry={e} /> : <Empty>{missing}</Empty>)}

        {tab === 'plans' &&
          c.plans_by_year.map((group) => (
            <section className="card" key={group.report.announcement_id}>
              <h2>{group.planning_year} 年计划（全部年份）</h2>
              <div className="group">
                {group.items.map((item, i) => (
                  <details className="row" key={i}>
                    <summary>
                      <b>{item.topic}</b>
                      <p>{item.plan_summary}</p>
                    </summary>
                    <Evidence
                      report={group.report}
                      page={item.source_page}
                      quote={item.source_quote}
                    />
                  </details>
                ))}
              </div>
            </section>
          ))}

        {tab === 'reports' && (
          <section className="card">
            <h2>巨潮资讯 · 年报原件（全部年份）</h2>
            <div className="group">
              {c.reports.map((r) => (
                <div className="row report" key={r.announcement_id}>
                  <a className="flex" href={r.url} target="_blank" rel="noreferrer">
                    <FileText />
                    <div className="grow">
                      <b>{r.title}</b>
                      {r.text_issue && <small>{r.text_issue}</small>}
                      <small>
                        {r.disclosure_date} · 公告 {r.announcement_id}
                        {r.pages ? ' · ' + r.pages + ' 页' : ''}
                      </small>
                    </div>
                    <ArrowUpRight />
                  </a>
                  {r.project_tables.map((t) => (
                    <a
                      className="more"
                      href={buildPdfPageUrl(r.url, t.first_page) ?? r.url}
                      key={t.title + t.first_page}
                      target="_blank"
                      rel="noreferrer"
                    >
                      {t.title} · 第 {t.first_page}–{t.last_page} 页<ArrowUpRight />
                    </a>
                  ))}
                </div>
              ))}
            </div>
          </section>
        )}
      </div>

      {tab === 'ledger' && e && index >= 0 && (
        <Inspector entry={e} records={records} index={index} select={select} />
      )}
    </div>
  );
}
