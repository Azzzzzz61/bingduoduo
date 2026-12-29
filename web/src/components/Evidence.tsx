import { ArrowUpRight } from 'lucide-react';
import { percent, splitNumericHighlight } from '../model';
import {
  STATUS_META,
  buildPdfPageUrl,
  formatQuoteDisplay,
  type LedgerItem,
  type ReportRef,
} from '../types/report';

// 核心优先模式只延后核对方向性表述，保留原计划原文，不生成无效实绩链接。
export function isDeferred(item: LedgerItem) {
  return item.status === '方向性' && item.result_page === null && item.result_quote === '';
}

export function actualText(item: LedgerItem) {
  if (!isDeferred(item)) return item.actual;
  return item.result_summary || item.actual || '方向性计划，未作逐条实绩核对';
}

export function HighlightedQuote({
  text,
  rule,
  result = false,
}: {
  text: string;
  rule?: LedgerItem['evaluation'];
  result?: boolean;
}) {
  const segments = splitNumericHighlight(text, rule, result);
  return (
    <>
      {segments.map((seg, i) =>
        seg.hit ? <mark key={i}>{seg.text}</mark> : <span key={i}>{seg.text}</span>,
      )}
    </>
  );
}

export function Evidence({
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
        <p>
          <HighlightedQuote text={formatQuoteDisplay(quote)} rule={rule} result={result} />
        </p>
      ) : (
        <small>{empty ?? '暂未找到可直接比较的结果原文'}</small>
      )}
    </blockquote>
  );
}

export function Progress({ item }: { item: LedgerItem }) {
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
