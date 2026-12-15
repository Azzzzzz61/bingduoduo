import { useState, useEffect, useRef, useLayoutEffect } from 'react';
import { ArrowUpRight, ChevronRight, ChevronUp, ChevronDown, FileText, X } from 'lucide-react';
import { companyUrl, ledger, percent } from '../model';
import {
  formatQuoteDisplay,
  buildPdfPageUrl,
  type LedgerItem,
  type CompanyRecord,
  type CompanyLedger,
  type ReportRef,
} from '../types/report';
import { Actions, Empty, Segments, Summary, Trend, useControls } from './Shared';
import { StatusPill } from './PromiseBar';

const tabs: Record<string, string> = {
  ledger: '年度对账',
  shift: '目标变脸',
  plans: '历年计划',
  reports: '年报原件',
};

function Evidence({
  report,
  page,
  quote,
}: {
  report: ReportRef;
  page: number | null;
  quote: string | null;
}) {
  const url = buildPdfPageUrl(report.url, page);
  return (
    <blockquote>
      <a className="more" href={url ?? report.url} target="_blank" rel="noreferrer">
        {report.year} 年报 · {url ? 'PDF 第 ' + page + ' 页 · 核验原文' : '查看年报原件'}{' '}
        <ArrowUpRight size={15} />
      </a>
      {quote ? (
        <p>
          {formatQuoteDisplay(quote)
            .split(/([+-]?\d[\d,]*(?:\.\d+)?[%％]?)/)
            .map((part, i) => (i % 2 ? <mark key={i}>{part}</mark> : part))}
        </p>
      ) : (
        <small>暂无可引用的同口径实绩原句</small>
      )}
    </blockquote>
  );
}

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
      <h3>值得追问</h3>
      <p>{s.question}</p>
    </section>
  );
}

function Progress({ item }: { item: LedgerItem }) {
  const ratio = item.progress?.ratio;
  if (!item.target_type) return null;
  return (
    <div className="progress">
      <span className="kind">{item.target_type}</span>
      {item.due_year && <small>{item.due_year} 年到期</small>}
      {item.parent_id && <small>明细 · 不重复计入</small>}
      {ratio != null && (
        <>
          <span className="meter">
            <i style={{ width: Math.min(100, ratio * 100) + '%' }} />
          </span>
          <b>完成 {percent(ratio)}</b>
        </>
      )}
      {item.progress?.detail && <span>{item.progress.detail}</span>}
      {item.progress?.parts?.map((part) => (
        <small key={part.label}>
          {part.label} · {part.status} {part.ratio != null ? percent(part.ratio) : part.detail}
        </small>
      ))}
      {item.evaluation?.is_approx && <small>约数 · 平台严格基准</small>}
    </div>
  );
}

function Inspector({
  entry: e,
  index,
  select,
}: {
  entry: CompanyLedger;
  index: number;
  select: (index: number) => void;
}) {
  const panel = useRef<HTMLElement>(null);
  const item = e.items[index];
  useEffect(() => {
    if (!item) return;
    const keyboard = (event: KeyboardEvent) => {
      if (document.querySelector('dialog[open]') || event.altKey || event.metaKey || event.ctrlKey)
        return;
      if (event.key === 'Escape') select(-1);
      else if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
        event.preventDefault();
        const next = index + (event.key === 'ArrowUp' ? -1 : 1);
        if (e.items[next]) select(next);
      }
    };
    window.addEventListener('keydown', keyboard);
    return () => window.removeEventListener('keydown', keyboard);
  }, [index, select, e, item]);
  useEffect(() => {
    if (!item) return;
    panel.current?.scrollTo(0, 0);
    const selected = document.querySelector<HTMLElement>('.target[aria-current=true]');
    selected?.scrollIntoView({ block: 'nearest' });
  }, [item]);
  return (
    <aside ref={panel} className="popover inspector" aria-label="目标检视器" inert={!item}>
      {item && (
        <>
          <div className="between">
            <small>
              {e.execution_year} 年 · 目标 {index + 1} / {e.items.length}
            </small>
            <div className="flex">
              <button aria-label="上一条" disabled={!index} onClick={() => select(index - 1)}>
                <ChevronUp />
              </button>
              <button
                aria-label="下一条"
                disabled={index === e.items.length - 1}
                onClick={() => select(index + 1)}
              >
                <ChevronDown />
              </button>
              <button aria-label="关闭检视器" onClick={() => select(-1)}>
                <X />
              </button>
            </div>
          </div>
          <div aria-live="polite">
            <h2>{item.metric}</h2>
            <StatusPill status={item.status} />
            <Progress item={item} />
            <section className="pair">
              <h3>原定目标</h3>
              <p>{item.target}</p>
              <h3>实绩完成</h3>
              <p>{item.actual}</p>
            </section>
            <h3>计划原文</h3>
            <Evidence report={e.plan_report} page={item.plan_page} quote={item.plan_quote} />
            {item.baseline && <Evidence report={e.plan_report} {...item.baseline} />}
            <h3>实绩原文</h3>
            {item.supplement && <Evidence report={e.result_report} {...item.supplement} />}
            {item.table_header && <Evidence report={e.result_report} {...item.table_header} />}
            <Evidence report={e.result_report} page={item.result_page} quote={item.result_quote} />
            {item.page_sums && item.table_header && (
              <details className="carry">
                <summary>逐页分类合计（平方米）</summary>
                {item.page_sums.map((sum, i) => (
                  <small key={i}>
                    第 {item.table_header!.page + i} 页 · {sum.toLocaleString('zh-CN')}
                  </small>
                ))}
              </details>
            )}
            {item.partial_evidence && item.partial_evidence.quote !== item.result_quote && (
              <Evidence report={e.result_report} {...item.partial_evidence} />
            )}
          </div>
          <small>↑ ↓ 切换目标　Esc 关闭</small>
        </>
      )}
    </aside>
  );
}

export function CompanyView({
  company: c,
  tab,
  target,
}: {
  company: CompanyRecord;
  tab: string;
  target?: string;
}) {
  const { year } = useControls();
  const source = ledger(c, year);
  const [numeric, setNumeric] = useState(false);
  const filtered =
    numeric &&
    source?.schema_version === '2.0' &&
    (!target || source.items.some((i) => i.id === target && i.target_type === '数值'));
  const e =
    filtered && source
      ? { ...source, items: source.items.filter((i) => i.target_type === '数值') }
      : source;
  const index = e?.items.findIndex((i) => i.id === target) ?? -1;
  // 宽度变化会让上方卡片或目标文字换行，展开和收起时保持当前行的位置。
  const anchor = useRef<{ row: HTMLButtonElement; top: number } | null>(null);
  useLayoutEffect(() => {
    if (!anchor.current) return;
    const { row, top } = anchor.current;
    anchor.current = null;
    if (!row.isConnected) return;
    window.scrollBy(0, row.getBoundingClientRect().top - top);
    if (index < 0) {
      row.focus({ preventScroll: true });
      row.scrollIntoView({ block: 'nearest' });
    }
  }, [index]);
  function select(next: number, clicked?: HTMLButtonElement) {
    const row =
      next < 0 ? document.querySelector<HTMLButtonElement>('.target[aria-current=true]') : clicked;
    if (row && (index < 0 || next < 0))
      anchor.current = { row, top: row.getBoundingClientRect().top };
    const url = companyUrl(c, 'ledger', year, e?.items[next]?.id);
    if (index >= 0) location.replace(url);
    else location.hash = url;
  }
  return (
    <div className={'stack company ' + (index >= 0 ? 'inspecting' : '')}>
      <div className="between wrap">
        <div>
          <h1>
            {c.name} <small>{c.code}</small>
          </h1>
          <p className="subtitle">
            {c.market} · {{ sse: '上交所', szse: '深交所', bse: '北交所' }[c.exchange]} ·{' '}
            {c.industry} · {c.cap_tier}
          </p>
        </div>
        <Actions company={c} full />
      </div>
      <div className="duo">
        <Summary companies={[c]} />
        <Trend companies={[c]} />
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
                    options={['全部', '数值计划']}
                    value={filtered ? '数值计划' : '全部'}
                    onChange={(v) => {
                      if (index >= 0) select(-1);
                      setNumeric(v === '数值计划');
                    }}
                  />
                )}
                <small>共 {e.items.length} 条 · 点击查看原文</small>
              </div>
              {e.maturities.map((m) => (
                <details className="carry" key={m.id}>
                  <summary>
                    跨年到期 · {m.metric} · <StatusPill status={m.status} />
                    　已计入本年达标率
                  </summary>
                  <p>
                    {m.origin_year} 年计划 · {m.target}
                  </p>
                  <p>{m.actual}</p>
                  <Evidence report={m.plan_report} page={m.plan_page} quote={m.plan_quote} />
                  <Evidence report={m.plan_report} {...m.baseline} />
                  <Evidence report={e.result_report} {...m.result} />
                </details>
              ))}
              <div className="group">
                {!e.items.length && <p>本年度没有收录数值计划</p>}
                {e.items.map((item, i) => (
                  <button
                    key={item.id}
                    aria-current={index === i}
                    className="row target"
                    onClick={(event) => select(i, event.currentTarget)}
                  >
                    <div className="grow">
                      <b>{item.metric}</b>
                      <p>{item.target}</p>
                      <Progress item={item} />
                    </div>
                    <StatusPill status={item.status} />
                    <ChevronRight />
                  </button>
                ))}
              </div>
            </section>
          ) : (
            <Empty>本年度尚未收录对账记录</Empty>
          ))}
        {tab === 'shift' && (e ? <Shift entry={e} /> : <Empty>暂无跨年目标记录</Empty>)}
        {tab === 'plans' &&
          c.plans_by_year.map((group) => (
            <section className="card" key={group.report.announcement_id}>
              <h2>{group.planning_year} 年计划</h2>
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
            <h2>巨潮资讯 · 年报原件</h2>
            <div className="group">
              {c.reports.map((r) => (
                <div className="row report" key={r.announcement_id}>
                  <a className="flex" href={r.url} target="_blank" rel="noreferrer">
                    <FileText />
                    <div className="grow">
                      <b>{r.title}</b>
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
      {tab === 'ledger' && e && <Inspector entry={e} index={index} select={select} />}
    </div>
  );
}
