import { useMemo, useState } from 'react';
import {
  CompanyLedger,
  CompanyRecord,
  LedgerItem,
  LedgerStatus,
  RESOLVED_STATUSES,
  STATUS_META,
  STATUS_ORDER,
  buildPdfPageUrl,
  formatPercent,
  formatQuoteDisplay,
} from '../types/report';
import { PromiseBar, StatusPill } from './PromiseBar';

export type CompanyTab = 'ledger' | 'plans' | 'reports';

interface CompanyViewProps {
  company: CompanyRecord;
  executionYear: number;
  onSelectYear: (year: number) => void;
  activeTab: CompanyTab;
  onTabChange: (tab: CompanyTab) => void;
  onBackOverview: () => void;
}

type StatusFilter = 'ALL' | 'RESOLVED' | LedgerStatus;

export function CompanyView({
  company,
  executionYear,
  onSelectYear,
  activeTab,
  onTabChange,
  onBackOverview,
}: CompanyViewProps) {
  const ledger =
    company.ledgers.find((l) => l.execution_year === executionYear) ?? company.ledgers[0] ?? null;
  const chronologicalLedgers = useMemo(
    () => [...company.ledgers].sort((a, b) => a.execution_year - b.execution_year),
    [company.ledgers]
  );

  const [statusFilter, setStatusFilter] = useState<StatusFilter>('ALL');
  const [expandedIds, setExpandedIds] = useState<Set<string>>(() => new Set());
  const [showShiftQuotes, setShowShiftQuotes] = useState(false);
  const [expandedPlanKeys, setExpandedPlanKeys] = useState<Set<string>>(() => new Set());
  const [selectedPlanYear, setSelectedPlanYear] = useState<number | 'ALL'>('ALL');

  const filteredItems = useMemo(() => {
    if (!ledger) return [];
    if (statusFilter === 'ALL') return ledger.items;
    if (statusFilter === 'RESOLVED') {
      return ledger.items.filter((item) => RESOLVED_STATUSES.has(item.status));
    }
    return ledger.items.filter((item) => item.status === statusFilter);
  }, [ledger, statusFilter]);

  const allExpanded =
    filteredItems.length > 0 && filteredItems.every((item) => expandedIds.has(item.id));

  const toggleItem = (id: string) => {
    setExpandedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const toggleExpandAll = () => {
    if (allExpanded) {
      setExpandedIds(new Set());
    } else {
      setExpandedIds(new Set(filteredItems.map((item) => item.id)));
    }
  };

  const togglePlanQuote = (key: string) => {
    setExpandedPlanKeys((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const totalPlans = company.plans_by_year.reduce((acc, g) => acc + g.items.length, 0);
  const visiblePlanGroups =
    selectedPlanYear === 'ALL'
      ? company.plans_by_year
      : company.plans_by_year.filter((g) => g.planning_year === selectedPlanYear);

  return (
    <div>
      <nav className="breadcrumb" aria-label="页面路径">
        <button type="button" className="breadcrumb-btn" onClick={onBackOverview}>
          行业总览
        </button>
        <span aria-hidden="true">/</span>
        <span>{company.industry}</span>
        <span aria-hidden="true">/</span>
        <span>{company.name}</span>
      </nav>

      <header className="page-header">
        <div>
          <div className="company-hero-title">
            <h1 className="page-title">{company.name}</h1>
            <span className="ticker-tag mono">{company.code}</span>
            <span className="industry-tag">{company.industry}</span>
          </div>
          {ledger && (
            <p className="page-subtitle">
              {ledger.execution_year} 年度经营计划对账：原计划取自 {ledger.plan_report_year}{' '}
              年报（{ledger.plan_report.disclosure_date} 披露），实绩对照取自{' '}
              {ledger.result_report_year} 年报（{ledger.result_report.disclosure_date} 披露）。
            </p>
          )}
        </div>

        {ledger && (
          <div className="pdf-quick-links">
            <a
              className="btn-outline"
              href={ledger.plan_report.url}
              target="_blank"
              rel="noopener noreferrer"
            >
              {ledger.plan_report_year} 年报 PDF ↗
            </a>
            <a
              className="btn-outline"
              href={ledger.result_report.url}
              target="_blank"
              rel="noopener noreferrer"
            >
              {ledger.result_report_year} 年报 PDF ↗
            </a>
          </div>
        )}
      </header>

      {chronologicalLedgers.length > 1 && (
        <section className="year-switcher-strip" aria-label="切换执行年度">
          {chronologicalLedgers.map((entry) => {
            const isSelected = ledger?.execution_year === entry.execution_year;
            const s = entry.stats;
            return (
              <button
                key={entry.execution_year}
                type="button"
                className={`year-tile${isSelected ? ' year-tile--active' : ''}`}
                aria-pressed={isSelected}
                onClick={() => onSelectYear(entry.execution_year)}
              >
                <div className="year-tile-top tabular">
                  <span className="year-tile-year">{entry.execution_year} 执行年</span>
                  <span className="year-tile-count">{s.total} 条</span>
                </div>
                <PromiseBar counts={s.status_counts} total={s.total} size="xs" />
                <div className="year-tile-meta tabular">
                  <span>达标 {s.reached}</span>
                  <span>部分 {s.partial}</span>
                  {s.missed > 0 ? (
                    <span style={{ color: 'var(--status-missed-ink)', fontWeight: 600 }}>
                      未达 {s.missed}
                    </span>
                  ) : (
                    <span>口号 {s.directional}</span>
                  )}
                </div>
              </button>
            );
          })}
        </section>
      )}

      {ledger && (
        <section className="audit-strip" aria-label="该公司承诺结构拆解">
          <div className="audit-strip-head">
            <span className="audit-strip-title">
              {ledger.execution_year} 年承诺结构拆解（共 {ledger.stats.total} 条）
            </span>
            <span className="audit-strip-meta tabular">
              有明确兑现结论 {ledger.stats.resolved}/{ledger.stats.total}（
              {formatPercent(ledger.stats.resolved, ledger.stats.total)}） · 综合评分：指标建设中
            </span>
          </div>

          <PromiseBar counts={ledger.stats.status_counts} total={ledger.stats.total} size="lg" />

          <div className="status-metrics-grid">
            {STATUS_ORDER.map((status) => {
              const count = ledger.stats.status_counts[status];
              const meta = STATUS_META[status];
              const isActive = activeTab === 'ledger' && statusFilter === status;
              return (
                <button
                  key={status}
                  type="button"
                  className={`status-metric-cell status-metric-cell--interactive${
                    isActive ? ' status-metric-cell--active' : ''
                  }`}
                  onClick={() => {
                    onTabChange('ledger');
                    setStatusFilter((prev) => (prev === status ? 'ALL' : status));
                  }}
                >
                  <div className="status-metric-head">
                    <span className={`status-dot status-dot--${meta.tone}`} aria-hidden="true" />
                    <span>{meta.label}</span>
                  </div>
                  <div className="status-metric-value tabular">
                    <span className="status-metric-num">{count}</span>
                    <span className="status-metric-pct">
                      {formatPercent(count, ledger.stats.total)}
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        </section>
      )}

      <div className="tabs-bar" role="tablist" aria-label="公司审计视图">
        <button
          type="button"
          role="tab"
          className="tab-btn"
          aria-selected={activeTab === 'ledger'}
          onClick={() => onTabChange('ledger')}
        >
          {executionYear} 年度对账
          <span className="tab-count tabular">{ledger?.items.length ?? 0}</span>
        </button>
        <button
          type="button"
          role="tab"
          className="tab-btn"
          aria-selected={activeTab === 'plans'}
          onClick={() => onTabChange('plans')}
        >
          2021–2025 历年计划
          <span className="tab-count tabular">{totalPlans}</span>
        </button>
        <button
          type="button"
          role="tab"
          className="tab-btn"
          aria-selected={activeTab === 'reports'}
          onClick={() => onTabChange('reports')}
        >
          年报原件清单
          <span className="tab-count tabular">{company.reports.length}</span>
        </button>
      </div>

      {activeTab === 'ledger' && ledger && (
        <div role="tabpanel" aria-label={`${executionYear} 年度对账`}>
          <LedgerSection
            ledger={ledger}
            filteredItems={filteredItems}
            statusFilter={statusFilter}
            onFilterChange={setStatusFilter}
            expandedIds={expandedIds}
            onToggleItem={toggleItem}
            allExpanded={allExpanded}
            onToggleExpandAll={toggleExpandAll}
            showShiftQuotes={showShiftQuotes}
            onToggleShiftQuotes={() => setShowShiftQuotes((v) => !v)}
          />
        </div>
      )}

      {activeTab === 'plans' && (
        <section role="tabpanel" aria-label="历年经营计划时间轴">
          <div className="year-jump-bar">
            <button
              type="button"
              className={`filter-pill${selectedPlanYear === 'ALL' ? ' filter-pill--active' : ''}`}
              onClick={() => setSelectedPlanYear('ALL')}
            >
              全部年份（{totalPlans}）
            </button>
            {company.plans_by_year.map((group) => (
              <button
                key={group.planning_year}
                type="button"
                className={`filter-pill tabular${
                  selectedPlanYear === group.planning_year ? ' filter-pill--active' : ''
                }`}
                onClick={() => setSelectedPlanYear(group.planning_year)}
              >
                {group.planning_year} 年计划（{group.items.length}）
              </button>
            ))}
          </div>

          {visiblePlanGroups.map((group) => (
            <article key={`${group.report_year}-${group.report.announcement_id}`} className="plan-year-block">
              <div className="plan-year-head">
                <h2 className="plan-year-title">
                  {group.planning_year} 年经营计划
                  <span className="plan-year-meta" style={{ marginLeft: 10 }}>
                    取自 {group.report.title}（{group.report.disclosure_date} 披露）
                  </span>
                </h2>
                <a
                  className="evidence-link"
                  href={group.report.url}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  打开完整年报 PDF ↗
                </a>
              </div>

              <div className="plan-item-list">
                {group.items.map((item, idx) => {
                  const key = `${group.report.announcement_id}-${idx}`;
                  const isOpen = expandedPlanKeys.has(key);
                  const pdfHref = buildPdfPageUrl(group.report.url, item.source_page);
                  return (
                    <div key={key} className="plan-item">
                      <div className="plan-item-head">
                        <span className="plan-item-topic">{item.topic}</span>
                        <span className="plan-year-meta tabular">PDF 第 {item.source_page} 页</span>
                      </div>
                      <p className="plan-item-summary">{item.plan_summary}</p>
                      <button
                        type="button"
                        className="plan-quote-btn"
                        aria-expanded={isOpen}
                        onClick={() => togglePlanQuote(key)}
                      >
                        {isOpen ? '收起年报原句' : '查看年报原句'}
                      </button>

                      {isOpen && (
                        <div className="plan-quote-box">
                          <p className="evidence-quote">{formatQuoteDisplay(item.source_quote)}</p>
                          {pdfHref && (
                            <a
                              className="evidence-link"
                              style={{ marginTop: 8 }}
                              href={pdfHref}
                              target="_blank"
                              rel="noopener noreferrer"
                            >
                              直达公开 PDF 第 {item.source_page} 页 ↗
                            </a>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>

              {group.project_tables.length > 0 && (
                <div className="plan-tables-footer">
                  {group.project_tables.map((tbl) => {
                    const href = buildPdfPageUrl(group.report.url, tbl.first_page);
                    return (
                      <div key={`${tbl.title}-${tbl.first_page}`}>
                        <strong>项目明细表：</strong>
                        {tbl.title}（第 {tbl.first_page}–{tbl.last_page} 页）{' '}
                        {href && (
                          <a href={href} target="_blank" rel="noopener noreferrer">
                            查看 PDF 第 {tbl.first_page} 页 ↗
                          </a>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </article>
          ))}
        </section>
      )}

      {activeTab === 'reports' && (
        <section role="tabpanel" aria-label="年报原件清单">
          <div className="table-frame">
            <table className="audit-table">
              <thead>
                <tr>
                  <th>报告期</th>
                  <th>公告标题</th>
                  <th>披露日期</th>
                  <th className="num-col">页数</th>
                  <th>项目计划表页码</th>
                  <th className="num-col">原件</th>
                </tr>
              </thead>
              <tbody>
                {company.reports.map((report) => (
                  <tr key={report.announcement_id}>
                    <td className="tabular">
                      <strong>{report.year} 年报</strong>
                    </td>
                    <td>{report.title}</td>
                    <td className="mono">{report.disclosure_date}</td>
                    <td className="num-col tabular">{report.pages ?? '—'} 页</td>
                    <td>
                      {report.project_tables.length > 0 ? (
                        report.project_tables.map((t) => (
                          <div key={`${t.title}-${t.first_page}`} style={{ fontSize: 'var(--text-xs)' }}>
                            {t.title}（第 {t.first_page}–{t.last_page} 页）
                          </div>
                        ))
                      ) : (
                        <span style={{ color: 'var(--muted)', fontSize: 'var(--text-xs)' }}>—</span>
                      )}
                    </td>
                    <td className="num-col">
                      <a href={report.url} target="_blank" rel="noopener noreferrer">
                        公开 PDF ↗
                      </a>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}

interface LedgerSectionProps {
  ledger: CompanyLedger;
  filteredItems: LedgerItem[];
  statusFilter: StatusFilter;
  onFilterChange: (next: StatusFilter) => void;
  expandedIds: Set<string>;
  onToggleItem: (id: string) => void;
  allExpanded: boolean;
  onToggleExpandAll: () => void;
  showShiftQuotes: boolean;
  onToggleShiftQuotes: () => void;
}

function LedgerSection({
  ledger,
  filteredItems,
  statusFilter,
  onFilterChange,
  expandedIds,
  onToggleItem,
  allExpanded,
  onToggleExpandAll,
  showShiftQuotes,
  onToggleShiftQuotes,
}: LedgerSectionProps) {
  const beforeHref = buildPdfPageUrl(ledger.plan_report.url, ledger.target_shift.before_page);
  const nextHref = buildPdfPageUrl(ledger.result_report.url, ledger.target_shift.next_page);

  return (
    <div>
      <div className="ledger-toolbar">
        <div className="filter-pills" role="group" aria-label="按兑现状态筛选">
          <button
            type="button"
            className={`filter-pill tabular${statusFilter === 'ALL' ? ' filter-pill--active' : ''}`}
            onClick={() => onFilterChange('ALL')}
          >
            全部 {ledger.stats.total}
          </button>
          <button
            type="button"
            className={`filter-pill tabular${
              statusFilter === 'RESOLVED' ? ' filter-pill--active' : ''
            }`}
            onClick={() => onFilterChange('RESOLVED')}
          >
            量化有结论 {ledger.stats.resolved}
          </button>
          {STATUS_ORDER.map((status) => {
            const count = ledger.stats.status_counts[status];
            if (count === 0) return null;
            return (
              <button
                key={status}
                type="button"
                className={`filter-pill tabular${
                  statusFilter === status ? ' filter-pill--active' : ''
                }`}
                onClick={() => onFilterChange(status)}
              >
                {STATUS_META[status].label} {count}
              </button>
            );
          })}
        </div>

        <button type="button" className="btn-outline" onClick={onToggleExpandAll}>
          {allExpanded ? '全部收起原文' : '全部展开原文'}
        </button>
      </div>

      <section className="ledger-list" aria-label="年度计划对账明细">
        <div className="ledger-head" aria-hidden="true">
          <span>经营指标</span>
          <span>{ledger.plan_report_year} 年报原计划</span>
          <span>{ledger.result_report_year} 年报披露实绩</span>
          <span>判定</span>
          <span />
        </div>

        {filteredItems.length === 0 ? (
          <div style={{ padding: '28px 18px', color: 'var(--muted)', fontSize: 'var(--text-sm)' }}>
            当前筛选条件下暂无条目。点击「全部」可恢复查看该公司的全部 {ledger.stats.total} 条记录。
          </div>
        ) : (
          filteredItems.map((item) => {
            const isOpen = expandedIds.has(item.id);
            const planHref = buildPdfPageUrl(ledger.plan_report.url, item.plan_page);
            const resultHref = buildPdfPageUrl(ledger.result_report.url, item.result_page);
            return (
              <div key={item.id} className="ledger-entry">
                <button
                  type="button"
                  className="ledger-row-btn"
                  aria-expanded={isOpen}
                  onClick={() => onToggleItem(item.id)}
                >
                  <span className="ledger-metric">{item.metric}</span>
                  <span className="ledger-target">
                    <span className="mobile-col-label">原计划</span>
                    {item.target}
                  </span>
                  <span className="ledger-actual">
                    <span className="mobile-col-label">实际结果</span>
                    {item.actual}
                  </span>
                  <span className="ledger-status-cell">
                    <StatusPill status={item.status} />
                  </span>
                  <span className="ledger-chevron" aria-hidden="true">
                    ›
                  </span>
                </button>

                {isOpen && (
                  <div className="evidence-panel">
                    <div className="evidence-box">
                      <div className="evidence-box-head">
                        <span>原计划摘录 · {ledger.plan_report_year} 年报</span>
                        <span className="tabular">PDF 第 {item.plan_page} 页</span>
                      </div>
                      <p className="evidence-quote">{formatQuoteDisplay(item.plan_quote)}</p>
                      {planHref && (
                        <a
                          className="evidence-link"
                          href={planHref}
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          查看公开 PDF 第 {item.plan_page} 页 ↗
                        </a>
                      )}
                    </div>

                    <div className="evidence-box">
                      <div className="evidence-box-head">
                        <span>实绩进展摘录 · {ledger.result_report_year} 年报</span>
                        <span className="tabular">
                          {item.result_page ? `PDF 第 ${item.result_page} 页` : '未披露直接对应原句'}
                        </span>
                      </div>
                      {item.result_quote ? (
                        <p className="evidence-quote">{formatQuoteDisplay(item.result_quote)}</p>
                      ) : (
                        <p className="evidence-empty">
                          次年年报中未检索到与该条原计划同口径直接对齐的量化或验收原文。
                        </p>
                      )}
                      {resultHref && item.result_page && (
                        <a
                          className="evidence-link"
                          href={resultHref}
                          target="_blank"
                          rel="noopener noreferrer"
                        >
                          查看公开 PDF 第 {item.result_page} 页 ↗
                        </a>
                      )}
                    </div>
                  </div>
                )}
              </div>
            );
          })
        )}
      </section>

      <div className="shift-grid">
        <section className="shift-panel">
          <h3>
            跨年目标变化（{ledger.execution_year} → {ledger.execution_year + 1}）
          </h3>
          <p>{ledger.target_shift.summary}</p>
          <button
            type="button"
            className="shift-compare-toggle"
            aria-expanded={showShiftQuotes}
            onClick={onToggleShiftQuotes}
          >
            {showShiftQuotes ? '收起两年原句对照' : '展开两年计划原句对照'}
          </button>

          {showShiftQuotes && (
            <div className="shift-quotes">
              <div className="evidence-box">
                <div className="evidence-box-head">
                  <span>{ledger.plan_report_year} 年报（原目标）</span>
                  <span className="tabular">第 {ledger.target_shift.before_page} 页</span>
                </div>
                <p className="evidence-quote">{formatQuoteDisplay(ledger.target_shift.before_quote)}</p>
                {beforeHref && (
                  <a
                    className="evidence-link"
                    href={beforeHref}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    查看 PDF 第 {ledger.target_shift.before_page} 页 ↗
                  </a>
                )}
              </div>

              <div className="evidence-box">
                <div className="evidence-box-head">
                  <span>{ledger.result_report_year} 年报（新目标）</span>
                  <span className="tabular">第 {ledger.target_shift.next_page} 页</span>
                </div>
                <p className="evidence-quote">{formatQuoteDisplay(ledger.target_shift.next_quote)}</p>
                {nextHref && (
                  <a
                    className="evidence-link"
                    href={nextHref}
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    查看 PDF 第 {ledger.target_shift.next_page} 页 ↗
                  </a>
                )}
              </div>
            </div>
          )}
        </section>

        <section className="shift-panel shift-panel--question">
          <h3>值得继续追问</h3>
          <p>{ledger.target_shift.question}</p>
        </section>
      </div>
    </div>
  );
}
