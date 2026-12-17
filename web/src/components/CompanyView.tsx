import { useEffect, useRef, useLayoutEffect } from 'react';
import { ArrowUpRight, ChevronUp, ChevronDown, FileText, X } from 'lucide-react';
import { site, companyUrl, ledger, percent, missing, readRoute } from '../model';
import {
  STATUS_META,
  STATUS_ORDER,
  formatQuoteDisplay,
  buildPdfPageUrl,
  type LedgerItem,
  type CompanyDetail,
  type CompanyLedger,
  type ReportRef,
} from '../types/report';
import { Actions, Empty, Segments, Summary, Trend, useControls } from './Shared';
import { StatusPill } from './PromiseBar';

const tabs: Record<string, string> = {
  ledger: '年度对账',
  shift: '目标变化',
  plans: '历年计划 · 全部年份',
  reports: '年报原件 · 全部年份',
};

// 仅标出数值和单位都与比较规则一致、在该段中唯一的数值。
function highlight(text: string, rule?: LedgerItem['evaluation'], result = false) {
  if (!rule || rule.kind === 'group' || !rule.unit) return text;
  const value = result ? rule.actual_value : rule.target_value;
  if (value == null) return text;
  const matches = [...text.matchAll(/[+-]?\d+(?:,\d{3})*(?:\.\d+)?/g)].filter((m) => {
    const tail = text
      .slice(m.index! + m[0].length)
      .trimStart()
      .replace(/^％/, '%');
    return (
      Number(m[0].replaceAll(',', '')) === value &&
      tail.startsWith(rule.unit.replace('％', '%')) &&
      !(rule.unit === '个' && tail.startsWith('个百分点'))
    );
  });
  if (matches.length !== 1) return text;
  const [m] = matches;
  return (
    <>
      {text.slice(0, m.index)}
      <mark>{m[0]}</mark>
      {text.slice(m.index! + m[0].length)}
    </>
  );
}

// 核心优先模式只延后核对方向性表述，保留原计划原文，不生成无效实绩链接。
function isDeferred(item: LedgerItem) {
  return item.status === '方向性' && item.result_page === null && item.result_quote === '';
}

function actualText(item: LedgerItem) {
  if (!isDeferred(item)) return item.actual;
  return item.result_summary || item.actual || '方向性计划，未作逐条实绩核对';
}

function Evidence({
  report,
  page,
  quote,
  rule,
  result,
  empty,
}: {
  rule?: LedgerItem['evaluation'];
  result?: boolean;
  empty?: string;
  report: ReportRef;
  page: number | null;
  quote: string | null;
}) {
  const url = buildPdfPageUrl(report.url, page);
  return (
    <blockquote>
      <a className="more" href={url ?? report.url} target="_blank" rel="noreferrer">
        {report.year} 年报 · {url ? 'PDF 第 ' + page + ' 页 · 查看原文' : '查看年报原件'}{' '}
        <ArrowUpRight size={15} />
      </a>
      {quote ? (
        <p>{highlight(formatQuoteDisplay(quote), rule, result)}</p>
      ) : (
        <small>{empty ?? '暂未找到可直接比较的结果原文'}</small>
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
      <h3>仍需关注的问题</h3>
      <p>{s.question}</p>
    </section>
  );
}

function Progress({ item }: { item: LedgerItem }) {
  const ratio = item.progress?.ratio;
  if (!item.target_type) return null;
  return (
    <div className="progress">
      <span className="kind">
        {
          { 数值: '数值目标', 可验事项: '具体事项', 方向表述: STATUS_META.方向性.label }[
            item.target_type
          ]
        }
      </span>
      {item.due_year && <small>{item.due_year} 年到期</small>}
      {item.parent_id && <small>已计入总项</small>}
      {ratio != null && (
        <>
          <span className="meter">
            <i style={{ width: Math.min(100, ratio * 100) + '%' }} />
          </span>
          <b>完成 {percent(ratio)}</b>
        </>
      )}

      {item.progress?.parts?.map((part) => (
        <small key={part.label}>
          {part.label} · {STATUS_META[part.status].label}{' '}
          {part.ratio != null ? percent(part.ratio) : part.detail}
        </small>
      ))}
      {item.evaluation?.is_approx && <small>目标为约数，按所列数值判断</small>}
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
  const panel = useRef<HTMLDialogElement>(null);
  const item = e.items[index];
  const open = !!item;
  useLayoutEffect(() => {
    if (!open) return;
    const el = panel.current!;
    const narrow = matchMedia('(max-width: 880px)');
    const show = () => {
      el.close();
      if (narrow.matches) el.showModal();
      else el.show();
      el.focus({ preventScroll: true });
    };
    show();
    narrow.addEventListener('change', show);
    return () => {
      narrow.removeEventListener('change', show);
      el.close();
    };
  }, [open]);
  useEffect(() => {
    if (!item) return;
    const keyboard = (event: KeyboardEvent) => {
      if (
        document.querySelector('dialog[open]:not(.inspector)') ||
        event.altKey ||
        event.metaKey ||
        event.ctrlKey
      )
        return;
      if (event.key === 'Escape') {
        event.preventDefault();
        select(-1);
      } else if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
        if (!(event.target instanceof Element && event.target.closest('.inspector,.target')))
          return;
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
    if (document.activeElement === document.body) panel.current?.focus({ preventScroll: true });
    const selected = document.querySelector<HTMLElement>('.target[aria-current=true]');
    selected?.scrollIntoView({ block: 'nearest' });
  }, [item]);
  return (
    <dialog
      ref={panel}
      className="popover inspector"
      aria-label="目标详情"
      onCancel={(event) => {
        event.preventDefault();
        select(-1);
      }}
    >
      {item && (
        <>
          <div className="inspector-header">
            <div className="between">
              <small>
                目标详情 ·{e.execution_year} 年 · 目标 {index + 1} / {e.items.length}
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
                <button aria-label="关闭详情" onClick={() => select(-1)}>
                  <X />
                </button>
              </div>
            </div>
            <div className="between" aria-live="polite">
              <h2>{item.metric}</h2>
              <StatusPill status={item.status} />
            </div>
          </div>
          <div key={item.id}>
            <section className="pair">
              <div>
                <h3>原定目标</h3>
                <p>{item.target}</p>
              </div>
              <div>
                <h3>实际结果</h3>
                <p>{actualText(item)}</p>
              </div>
            </section>
            <p>
              {item.progress?.detail
                ? item.progress.detail + '。'
                : STATUS_META[item.status].description}
            </p>
            <Progress item={item} />
            <h3>计划原文</h3>
            <Evidence
              report={e.plan_report}
              page={item.plan_page}
              quote={item.plan_quote}
              rule={item.evaluation}
            />
            <h3>结果原文</h3>
            {isDeferred(item) ? (
              <blockquote>
                <small>该计划为方向性表述，仅保留原年报计划原文，暂未作逐条实绩核对</small>
              </blockquote>
            ) : (
              <Evidence
                report={e.result_report}
                page={item.result_page}
                quote={item.result_quote}
                rule={item.evaluation}
                result
                empty={
                  item.status === '未到期' || item.status === '方向性'
                    ? STATUS_META[item.status].description
                    : undefined
                }
              />
            )}
            {item.baseline && (
              <details>
                <summary>基期原文</summary>
                <Evidence report={e.plan_report} {...item.baseline} />
              </details>
            )}
            {item.supplement && (
              <details>
                <summary>补充原文</summary>
                <Evidence report={e.result_report} {...item.supplement} />
              </details>
            )}
            {item.table_header && (
              <details>
                <summary>表头原文</summary>
                <Evidence report={e.result_report} {...item.table_header} />
              </details>
            )}
            {item.page_sums && item.table_header && (
              <details className="carry">
                <summary>各页小计（平方米）</summary>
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
    </dialog>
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
  const e =
    source && (!target || source.items.some((i) => i.id === target && matches(i)))
      ? { ...source, items: source.items.filter(matches) }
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
    const url = companyUrl(c, 'ledger', year, e?.items[next]?.id, filter);
    if (index >= 0) location.replace(url);
    else location.hash = url;
  }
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
        <Actions company={c} full />
      </div>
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
                  {e.maturities.length ? '，另有 ' + e.maturities.length + ' 项到期' : ''}
                </small>
                {(status || numeric) && (
                  <button onClick={() => filterLedger()}>
                    {status ? STATUS_META[status].label : '含数值目标'} · {e.items.length} 条 ·
                    清除筛选
                  </button>
                )}
              </div>
              {e.maturities
                .filter((m) => !status || status === m.status)
                .map((m) => (
                  <details className="carry" key={m.id}>
                    <summary>
                      往年计划，本年到期 · {m.metric} · <StatusPill status={m.status} />
                      　计入本年达标率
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
              {target && index < 0 && <p>未找到该目标，请从下方列表重新选择。</p>}
              <div className="group">
                {!e.items.length && <p>本年收录的计划均未列出数值目标</p>}
                {e.items.map((item, i) => (
                  <button
                    key={item.id}
                    aria-current={index === i}
                    className="row target"
                    onClick={(event) => select(i, event.currentTarget)}
                  >
                    <b>{item.metric}</b>
                    <p>
                      <small>原定目标</small>
                      {item.target}
                    </p>
                    <p>
                      <small>实际结果</small>
                      {actualText(item)}
                    </p>
                    <StatusPill status={item.status} />
                  </button>
                ))}
              </div>
            </section>
          ) : (
            <Empty>{missing}</Empty>
          ))}
        {tab === 'shift' && (e ? <Shift entry={e} /> : <Empty>{missing}</Empty>)}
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
      {tab === 'ledger' && e && <Inspector entry={e} index={index} select={select} />}
    </div>
  );
}
