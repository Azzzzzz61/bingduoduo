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
  onSelectYear: (year: number) => void;
  selectedIndustry: string;
  onSelectCompany: (code: string, year?: number) => void;
  onOpenMethod: () => void;
}

export function OverviewView({
  data,
  companies,
  executionYear,
  onSelectYear,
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

  const chronologicalYears = [...data.execution_years].sort((a, b) => a - b);
  const yearRangeLabel =
    chronologicalYears.length > 1
      ? `${chronologicalYears[0]}–${chronologicalYears[chronologicalYears.length - 1]}`
      : String(executionYear);

  return (
    <div>
      <header className="page-header">
        <div>
          <h1 className="page-title">{executionYear} 年度经营计划兑现总览</h1>
          <p className="page-subtitle">
            {scopeLabel} · 当前 {executionYear} 执行年共 {aggregateTotal} 条对账（
            {yearRangeLabel} 累计 {data.summary.ledger_item_count} 条对账、
            {data.summary.plan_count} 条 {data.report_year_range[0]}–{data.report_year_range[1]}{' '}
            年历年计划），逐条锚定巨潮公开年报 PDF 原文。
          </p>
        </div>

        {data.execution_years.length > 1 && (
          <div className="year-pill-group" role="group" aria-label="快速切换执行年份">
            {data.execution_years.map((year) => (
              <button
                key={year}
                type="button"
                className={`filter-pill tabular${
                  year === executionYear ? ' filter-pill--active' : ''
                }`}
                onClick={() => onSelectYear(year)}
              >
                {year} 年
              </button>
            ))}
          </div>
        )}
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
        <h2 className="section-title">{executionYear} 年各公司横向对账对比</h2>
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

      {chronologicalYears.length > 1 && (
        <section aria-label="跨年兑现趋势矩阵">
          <div className="section-head">
            <h2 className="section-title">{yearRangeLabel} 跨年兑现结构演变</h2>
            <span className="section-hint">点击任意年份单元格直达该公司对应年度对账</span>
          </div>

          <div className="table-frame">
            <table className="audit-table trend-matrix-table">
              <thead>
                <tr>
                  <th>公司</th>
                  {chronologicalYears.map((year) => (
                    <th
                      key={year}
                      className={`tabular${year === executionYear ? ' trend-col-active' : ''}`}
                    >
                      {year} 执行年
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {companies.map((company) => (
                  <tr key={company.code}>
                    <td>
                      <span className="firm-cell-name">{company.name}</span>
                      <span className="firm-cell-code mono">{company.code}</span>
                    </td>
                    {chronologicalYears.map((year) => {
                      const yearLedger = company.ledgers.find((l) => l.execution_year === year);
                      if (!yearLedger) {
                        return (
                          <td key={year} className="trend-cell-empty">
                            —
                          </td>
                        );
                      }
                      const s = yearLedger.stats;
                      const isActiveCol = year === executionYear;
                      return (
                        <td
                          key={year}
                          className={`trend-cell${isActiveCol ? ' trend-col-active' : ''}`}
                        >
                          <button
                            type="button"
                            className="trend-cell-btn"
                            onClick={() => onSelectCompany(company.code, year)}
                          >
                            <PromiseBar counts={s.status_counts} total={s.total} size="xs" />
                            <div className="trend-cell-stats tabular">
                              <span>
                                达标 {s.reached} · 部分 {s.partial}
                                {s.missed > 0 ? (
                                  <strong style={{ color: 'var(--status-missed-ink)' }}>
                                    {' '}
                                    · 未达 {s.missed}
                                  </strong>
                                ) : null}
                              </span>
                              <span className="trend-cell-total">
                                口号 {s.directional} / 共 {s.total}
                              </span>
                            </div>
                          </button>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <aside className="method-banner">
        <span>
          <strong>为什么暂不强行给每家公司打一个总分？</strong>
          不同公司披露颗粒度差异极大（例如保利每年稳定 3 条硬指标，新城拆至 10–13 条子项，招商蛇口 2024 年起取消了全部量化指标）。现阶段先以「跨年承诺结构拆解 + 逐条原文证据」确保客观透明，待扩充更多行业后再发布公开可复算评分模型。
        </span>
        <button type="button" className="btn-outline" onClick={onOpenMethod}>
          查看完整判定口径
        </button>
      </aside>
    </div>
  );
}
