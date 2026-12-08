import {
  CompanyRecord,
  LedgerStatus,
  STATUS_META,
  STATUS_ORDER,
  SiteData,
  formatPercent,
} from '../types/report';
import { PromiseBar } from './PromiseBar';

interface OverviewViewProps {
  data: SiteData;
  companies: CompanyRecord[];
  executionYear: number;
  selectedIndustry: string;
  onSelectCompany: (code: string) => void;
  onOpenMethod: () => void;
}

export function OverviewView({
  data,
  companies,
  executionYear,
  selectedIndustry,
  onSelectCompany,
  onOpenMethod,
}: OverviewViewProps) {
  const rows = companies
    .map((company) => ({
      company,
      ledger: company.ledgers.find((l) => l.execution_year === executionYear) ?? null,
    }))
    .filter((entry) => entry.ledger !== null);

  const aggregateCounts: Record<LedgerStatus, number> = {
    达标: 0,
    部分兑现: 0,
    未达标: 0,
    方向性: 0,
    待核实: 0,
    未到期: 0,
  };
  let aggregateTotal = 0;

  for (const row of rows) {
    if (!row.ledger) continue;
    aggregateTotal += row.ledger.stats.total;
    for (const status of STATUS_ORDER) {
      aggregateCounts[status] += row.ledger.stats.status_counts[status] ?? 0;
    }
  }

  const aggregateResolved =
    aggregateCounts['达标'] + aggregateCounts['部分兑现'] + aggregateCounts['未达标'];

  const scopeLabel =
    selectedIndustry === 'ALL' ? `全部行业（${data.industries.join(' / ')}）` : selectedIndustry;

  return (
    <div>
      <header className="page-header">
        <div>
          <h1 className="page-title">{executionYear} 年度经营计划兑现总览</h1>
          <p className="page-subtitle">
            {scopeLabel} · 共 {rows.length} 家追踪公司、{aggregateTotal} 条年度承诺对账、
            {data.summary.plan_count} 条 {data.report_year_range[0]}–{data.report_year_range[1]}{' '}
            年历年计划，逐条锚定巨潮公开年报 PDF 原文。
          </p>
        </div>
      </header>

      <section className="audit-strip" aria-label="行业承诺结构汇总">
        <div className="audit-strip-head">
          <span className="audit-strip-title">
            {executionYear} 年承诺结构分布（共 {aggregateTotal} 条）
          </span>
          <span className="audit-strip-meta tabular">
            已有明确兑现结论 {aggregateResolved}/{aggregateTotal}（
            {formatPercent(aggregateResolved, aggregateTotal)}） · 方向性口号{' '}
            {formatPercent(aggregateCounts['方向性'], aggregateTotal)}
          </span>
        </div>

        <PromiseBar counts={aggregateCounts} total={aggregateTotal} size="lg" />

        <div className="status-metrics-grid">
          {STATUS_ORDER.map((status) => {
            const count = aggregateCounts[status];
            const meta = STATUS_META[status];
            return (
              <div key={status} className="status-metric-cell">
                <div className="status-metric-head">
                  <span className={`status-dot status-dot--${meta.tone}`} aria-hidden="true" />
                  <span>{meta.label}</span>
                </div>
                <div className="status-metric-value tabular">
                  <span className="status-metric-num">{count}</span>
                  <span className="status-metric-pct">{formatPercent(count, aggregateTotal)}</span>
                </div>
              </div>
            );
          })}
        </div>
      </section>

      <div className="section-head">
        <h2 className="section-title">各公司横向对账对比</h2>
        <span className="section-hint">点击任意公司行进入逐条原文审计与历年计划</span>
      </div>

      <div className="table-frame">
        <table className="audit-table">
          <thead>
            <tr>
              <th>公司</th>
              <th>{executionYear} 年承诺结构分布</th>
              <th className="num-col">量化有结论</th>
              <th className="num-col">方向性口号</th>
              <th className="num-col">证据待核</th>
              <th>下一年目标动向</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map(({ company, ledger }) => {
              if (!ledger) return null;
              const s = ledger.stats;
              return (
                <tr
                  key={company.code}
                  className="overview-row"
                  tabIndex={0}
                  onClick={() => onSelectCompany(company.code)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter' || e.key === ' ') {
                      e.preventDefault();
                      onSelectCompany(company.code);
                    }
                  }}
                >
                  <td>
                    <span className="firm-cell-name">{company.name}</span>
                    <span className="firm-cell-code mono">{company.code}</span>
                  </td>
                  <td className="bar-cell">
                    <PromiseBar counts={s.status_counts} total={s.total} size="sm" />
                    <div className="bar-cell-caption tabular">
                      <span>达标 {s.reached}</span>
                      <span>部分 {s.partial}</span>
                      {s.missed > 0 && (
                        <span style={{ color: 'var(--status-missed-ink)', fontWeight: 600 }}>
                          未达标 {s.missed}
                        </span>
                      )}
                      <span>共 {s.total} 条</span>
                    </div>
                  </td>
                  <td className="num-col tabular">
                    <strong>
                      {s.resolved} / {s.total}
                    </strong>
                    <div className="firm-cell-code">{formatPercent(s.resolved, s.total)}</div>
                  </td>
                  <td className="num-col tabular">
                    <strong>{formatPercent(s.directional, s.total)}</strong>
                    <div className="firm-cell-code">{s.directional} 条</div>
                  </td>
                  <td className="num-col tabular">
                    <strong>{s.unverified} 条</strong>
                    {s.not_due > 0 && <div className="firm-cell-code">未到期 {s.not_due}</div>}
                  </td>
                  <td>
                    <div className="shift-snippet">{ledger.target_shift.summary}</div>
                  </td>
                  <td className="num-col">
                    <span className="row-action-link">查看审计 ›</span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <aside className="method-banner">
        <span>
          <strong>为什么暂不强行给每家公司打一个总分？</strong>
          不同公司披露颗粒度差异极大（例如保利只列 3 条硬指标，新城拆分 13 条子项，招商蛇口多为定性表态）。试点阶段先以「承诺结构拆解 + 逐条原文证据」确保客观透明，待跨年与跨行业样本扩充后上线可复算评分模型。
        </span>
        <button type="button" className="btn-outline" onClick={onOpenMethod}>
          查看完整判定口径
        </button>
      </aside>
    </div>
  );
}
