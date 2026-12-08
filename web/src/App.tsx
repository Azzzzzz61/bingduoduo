import { useEffect, useMemo, useState } from 'react';
import rawSiteData from './data/site-data.json';
import { CompanyTab, CompanyView } from './components/CompanyView';
import { MethodologyDialog } from './components/MethodologyDialog';
import { OverviewView } from './components/OverviewView';
import { PromiseBar } from './components/PromiseBar';
import { SiteData } from './types/report';

const siteData = rawSiteData as SiteData;

interface RouteState {
  view: 'overview' | 'company';
  code: string | null;
  tab: CompanyTab;
}

function parseHash(companies: SiteData['companies']): RouteState {
  const hash = window.location.hash.replace(/^#\/?/, '');
  if (!hash || hash === 'overview') {
    return { view: 'overview', code: null, tab: 'ledger' };
  }
  const parts = hash.split('/');
  if (parts[0] === 'company' && parts[1]) {
    const match = companies.find((c) => c.code === parts[1]);
    if (match) {
      const tab: CompanyTab =
        parts[2] === 'plans' || parts[2] === 'reports' ? parts[2] : 'ledger';
      return { view: 'company', code: match.code, tab };
    }
  }
  // 兼容旧版 #000002 直链
  const direct = companies.find((c) => c.code === hash);
  if (direct) {
    return { view: 'company', code: direct.code, tab: 'ledger' };
  }
  return { view: 'overview', code: null, tab: 'ledger' };
}

function toHash(route: RouteState): string {
  if (route.view === 'overview' || !route.code) return '#overview';
  if (route.tab === 'ledger') return `#company/${route.code}`;
  return `#company/${route.code}/${route.tab}`;
}

export function App() {
  const [route, setRoute] = useState<RouteState>(() => parseHash(siteData.companies));
  const [executionYear, setExecutionYear] = useState<number>(
    siteData.execution_years[0] ?? 2024
  );
  const [selectedIndustry, setSelectedIndustry] = useState<string>('ALL');
  const [searchQuery, setSearchQuery] = useState('');
  const [methodOpen, setMethodOpen] = useState(false);

  useEffect(() => {
    const handleHashChange = () => setRoute(parseHash(siteData.companies));
    window.addEventListener('hashchange', handleHashChange);
    return () => window.removeEventListener('hashchange', handleHashChange);
  }, []);

  const navigate = (next: RouteState) => {
    setRoute(next);
    const nextHash = toHash(next);
    if (window.location.hash !== nextHash) {
      window.location.hash = nextHash;
    }
    window.scrollTo({ top: 0, behavior: 'auto' });
  };

  const industryCompanies = useMemo(() => {
    if (selectedIndustry === 'ALL') return siteData.companies;
    return siteData.companies.filter((c) => c.industry === selectedIndustry);
  }, [selectedIndustry]);

  const filteredCompanies = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return industryCompanies;
    return industryCompanies.filter(
      (c) => c.name.toLowerCase().includes(q) || c.code.toLowerCase().includes(q)
    );
  }, [industryCompanies, searchQuery]);

  const activeCompany = useMemo(
    () => siteData.companies.find((c) => c.code === route.code) ?? null,
    [route.code]
  );

  return (
    <div>
      <header className="topbar">
        <div className="topbar-left">
          <button
            type="button"
            className="brand-button"
            onClick={() => navigate({ view: 'overview', code: null, tab: 'ledger' })}
          >
            <BrandMark />
            <span className="brand-name">饼多多</span>
          </button>
          <span className="brand-divider" aria-hidden="true" />
          <span className="brand-tagline">A 股年报经营计划跨年追踪与证据审计</span>
        </div>

        <div className="topbar-controls">
          <select
            aria-label="选择执行年份"
            className="select-control tabular"
            value={executionYear}
            onChange={(e) => setExecutionYear(Number(e.target.value))}
          >
            {siteData.execution_years.map((year) => (
              <option key={year} value={year}>
                {year} 执行年
              </option>
            ))}
          </select>

          {siteData.industries.length > 1 && (
            <select
              aria-label="筛选行业"
              className="select-control"
              value={selectedIndustry}
              onChange={(e) => setSelectedIndustry(e.target.value)}
            >
              <option value="ALL">全部行业</option>
              {siteData.industries.map((ind) => (
                <option key={ind} value={ind}>
                  {ind}
                </option>
              ))}
            </select>
          )}

          <button type="button" className="btn-outline" onClick={() => setMethodOpen(true)}>
            判定口径
          </button>
        </div>
      </header>

      <div className="app-shell">
        <aside className="sidebar" aria-label="公司目录导航">
          <button
            type="button"
            className="nav-overview-btn"
            aria-current={route.view === 'overview' ? 'page' : undefined}
            onClick={() => navigate({ view: 'overview', code: null, tab: 'ledger' })}
          >
            <span>行业总览对比</span>
            <span className="nav-count-badge tabular">{industryCompanies.length} 家</span>
          </button>

          <label className="search-box">
            <span className="search-icon" aria-hidden="true">
              <svg width="14" height="14" viewBox="0 0 16 16" fill="none">
                <circle cx="7" cy="7" r="5" stroke="currentColor" strokeWidth="1.5" />
                <path
                  d="M11 11L14 14"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                />
              </svg>
            </span>
            <input
              type="search"
              className="search-input"
              aria-label="搜索公司简称或股票代码"
              placeholder="搜索公司或代码"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
          </label>

          <div className="sidebar-group-label">
            <span>{selectedIndustry === 'ALL' ? siteData.industries.join(' / ') : selectedIndustry}</span>
            <span className="tabular">{filteredCompanies.length} 家</span>
          </div>

          <nav className="company-nav-list" aria-label="追踪公司列表">
            {filteredCompanies.length === 0 ? (
              <div className="sidebar-empty">未找到匹配的公司简称或代码</div>
            ) : (
              filteredCompanies.map((company) => {
                const ledger = company.ledgers.find((l) => l.execution_year === executionYear);
                const isCurrent = route.view === 'company' && route.code === company.code;
                return (
                  <button
                    key={company.code}
                    type="button"
                    className="company-nav-item"
                    aria-current={isCurrent ? 'page' : undefined}
                    onClick={() =>
                      navigate({ view: 'company', code: company.code, tab: 'ledger' })
                    }
                  >
                    <div className="company-nav-top">
                      <span className="company-nav-name">{company.name}</span>
                      <span className="company-nav-code mono">{company.code}</span>
                    </div>
                    {ledger && (
                      <PromiseBar
                        counts={ledger.stats.status_counts}
                        total={ledger.stats.total}
                        size="xs"
                      />
                    )}
                  </button>
                );
              })
            )}
          </nav>

          <div className="sidebar-footer tabular">
            <span>数据源：巨潮公开年报</span>
            <span>
              涵盖 {siteData.report_year_range[0]}–{siteData.report_year_range[1]} 年报 ·{' '}
              {siteData.summary.report_count} 份原件
            </span>
            <span>观察截止：{siteData.as_of}</span>
          </div>
        </aside>

        <main className="main-content" id="main">
          {route.view === 'company' && activeCompany ? (
            <CompanyView
              key={`${activeCompany.code}-${executionYear}`}
              company={activeCompany}
              executionYear={executionYear}
              onSelectYear={setExecutionYear}
              activeTab={route.tab}
              onTabChange={(tab) =>
                navigate({ view: 'company', code: activeCompany.code, tab })
              }
              onBackOverview={() =>
                navigate({ view: 'overview', code: null, tab: 'ledger' })
              }
            />
          ) : (
            <OverviewView
              data={siteData}
              companies={industryCompanies}
              executionYear={executionYear}
              onSelectYear={setExecutionYear}
              selectedIndustry={selectedIndustry}
              onSelectCompany={(code, year) => {
                if (year !== undefined) setExecutionYear(year);
                navigate({ view: 'company', code, tab: 'ledger' });
              }}
              onOpenMethod={() => setMethodOpen(true)}
            />
          )}
        </main>
      </div>

      <MethodologyDialog
        open={methodOpen}
        onClose={() => setMethodOpen(false)}
        definitions={siteData.status_definitions}
        executionYear={executionYear}
      />
    </div>
  );
}

function BrandMark() {
  return (
    <svg width="24" height="24" viewBox="0 0 24 24" fill="none" aria-hidden="true">
      <circle cx="11" cy="13" r="8.5" fill="var(--primary)" />
      <path d="M11 13L11 4.5A8.5 8.5 0 0 1 19.5 13Z" fill="var(--bg)" />
      <path d="M13 11L13 3A8 8 0 0 1 21 11Z" fill="var(--accent)" />
    </svg>
  );
}
