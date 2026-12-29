import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ChevronUp, ChevronDown, X } from 'lucide-react';
import {
  STATUS_META,
  type CompanyLedger,
  type CompanyMaturity,
  type LedgerItem,
} from '../types/report';
import { StatusPill } from './PromiseBar';
import { Evidence, Progress, actualText, isDeferred } from './Evidence';

export type InspectorRecord =
  | { kind: 'item'; id: string; item: LedgerItem }
  | { kind: 'maturity'; id: string; maturity: CompanyMaturity };

export function Inspector({
  entry: e,
  records,
  index,
  select,
}: {
  entry: CompanyLedger;
  records: InspectorRecord[];
  index: number;
  select: (index: number) => void;
}) {
  const active = records[index];
  const panel = useRef<HTMLElement>(null);
  const [isNarrow, setIsNarrow] = useState(() =>
    typeof matchMedia === 'function' ? matchMedia('(max-width: 880px)').matches : false,
  );

  useEffect(() => {
    if (typeof matchMedia !== 'function') return;
    const mq = matchMedia('(max-width: 880px)');
    const onChange = () => setIsNarrow(mq.matches);
    onChange();
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);

  useEffect(() => {
    const el = panel.current;
    if (!el || !active) return;
    el.focus({ preventScroll: true });
  }, [!!active]);

  useEffect(() => {
    if (!active) return;
    const keyboard = (event: KeyboardEvent) => {
      if (
        document.querySelector('dialog[open]') ||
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
        if (records[next]) select(next);
      }
    };
    window.addEventListener('keydown', keyboard);
    return () => window.removeEventListener('keydown', keyboard);
  }, [index, select, records, active]);

  useEffect(() => {
    if (!active) return;
    panel.current?.scrollTo(0, 0);
    if (document.activeElement === document.body) panel.current?.focus({ preventScroll: true });
    if (!isNarrow) {
      const selected = document.querySelector<HTMLElement>('.target[aria-current=true]');
      selected?.scrollIntoView({ block: 'nearest' });
    }
  }, [active, isNarrow]);

  if (!active) return null;

  const isMaturity = active.kind === 'maturity';
  const metric = isMaturity ? active.maturity.metric : active.item.metric;
  const status = isMaturity ? active.maturity.status : active.item.status;

  return createPortal(
    <>
      {isNarrow && (
        <div
          className="inspector-backdrop"
          aria-hidden="true"
          onClick={() => select(-1)}
          onWheel={(ev) => ev.preventDefault()}
        />
      )}
      <aside
        ref={panel}
        role="dialog"
        aria-label="目标详情"
        aria-modal={isNarrow || undefined}
        className="popover inspector"
        tabIndex={-1}
      >
        <div className="inspector-header">
          <div className="between">
            <small>
              {isMaturity
                ? `往年到期项 · ${active.maturity.origin_year} 年计划 → ${e.execution_year} 年到期`
                : `目标详情 · ${e.execution_year} 年`}{' '}
              · {index + 1} / {records.length}
            </small>
            <div className="flex">
              <button aria-label="上一条" disabled={!index} onClick={() => select(index - 1)}>
                <ChevronUp />
              </button>
              <button
                aria-label="下一条"
                disabled={index === records.length - 1}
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
            <h2>{metric}</h2>
            <StatusPill status={status} />
          </div>
        </div>

        {isMaturity ? (
          <div key={active.id} className="inspector-body">
            <section className="pair">
              <div>
                <h3>{active.maturity.origin_year} 年原定目标</h3>
                <p>{active.maturity.target}</p>
              </div>
              <div>
                <h3>{e.execution_year} 年实际结果</h3>
                <p>{active.maturity.actual}</p>
              </div>
            </section>
            <p>该跨年目标于 {e.execution_year} 年到期，已计入本年硬目标达标率。</p>
            <h3>计划原文</h3>
            <Evidence
              report={active.maturity.plan_report}
              page={active.maturity.plan_page}
              quote={active.maturity.plan_quote}
            />
            {active.maturity.baseline && (
              <>
                <h3>基期原文</h3>
                <Evidence report={active.maturity.plan_report} {...active.maturity.baseline} />
              </>
            )}
            <h3>结果原文</h3>
            <Evidence report={e.result_report} {...active.maturity.result} />
          </div>
        ) : (
          <div key={active.id} className="inspector-body">
            <section className="pair">
              <div>
                <h3>原定目标</h3>
                <p>{active.item.target}</p>
              </div>
              <div>
                <h3>实际结果</h3>
                <p>{actualText(active.item)}</p>
              </div>
            </section>
            <p>
              {active.item.progress?.detail
                ? active.item.progress.detail + '。'
                : STATUS_META[active.item.status].description}
            </p>
            <Progress item={active.item} />
            <h3>计划原文</h3>
            <Evidence
              report={e.plan_report}
              page={active.item.plan_page}
              quote={active.item.plan_quote}
              rule={active.item.evaluation}
            />
            <h3>结果原文</h3>
            {isDeferred(active.item) ? (
              <blockquote>
                <small>该计划为方向性表述，仅保留原年报计划原文，暂未作逐条实绩核对</small>
              </blockquote>
            ) : (
              <Evidence
                report={e.result_report}
                page={active.item.result_page}
                quote={active.item.result_quote}
                rule={active.item.evaluation}
                result
                empty={
                  active.item.status === '未到期' || active.item.status === '方向性'
                    ? STATUS_META[active.item.status].description
                    : undefined
                }
              />
            )}
            {active.item.baseline && (
              <details>
                <summary>基期原文</summary>
                <Evidence report={e.plan_report} {...active.item.baseline} />
              </details>
            )}
            {active.item.supplement && (
              <details>
                <summary>补充原文</summary>
                <Evidence report={e.result_report} {...active.item.supplement} />
              </details>
            )}
            {active.item.table_header && (
              <details>
                <summary>表头原文</summary>
                <Evidence report={e.result_report} {...active.item.table_header} />
              </details>
            )}
            {active.item.page_sums && active.item.table_header && (
              <details className="carry">
                <summary>各页小计</summary>
                {active.item.page_sums.map((sum, i) => (
                  <small key={i}>
                    第 {active.item.table_header!.page + i} 页 · {sum.toLocaleString('zh-CN')}
                  </small>
                ))}
              </details>
            )}
            {active.item.partial_evidence &&
              active.item.partial_evidence.quote !== active.item.result_quote && (
                <Evidence report={e.result_report} {...active.item.partial_evidence} />
              )}
          </div>
        )}
        <small className="inspector-shortcuts">↑ ↓ 切换目标　Esc 关闭</small>
      </aside>
    </>,
    document.body,
  );
}
