import data from './data/site-data.json';
import {
  STATUS_ORDER,
  formatPercent,
  type CompanyRecord,
  type LedgerStats,
  type SiteData,
} from './types/report';

export const site = data as unknown as SiteData;
export const activeMarkets = site.markets.filter((m) => m.status === 'active');
export const years = [...site.execution_years].reverse();
export const ledger = (company: CompanyRecord, year: number) =>
  company.ledgers.find((l) => l.execution_year === year);
export const companyUrl = (c: CompanyRecord, tab = 'ledger', year?: number, item?: string) =>
  ['#company', c.code, tab, year, item && encodeURIComponent(item)].filter(Boolean).join('/');

export function readRoute() {
  const [view, id, tab, y, target] = location.hash
    .replace(/^#\/?/, '')
    .split('/')
    .map((s) => {
      try {
        return decodeURIComponent(s);
      } catch {
        return '';
      }
    });
  const company = site.companies.find((c) => c.code === (view === 'company' ? id : view));
  const market = view === 'market' ? activeMarkets.find((m) => m.id === id) : undefined;
  return {
    company,
    market,
    view: company
      ? 'company'
      : market
        ? 'market'
        : view === 'rankings' || view === 'compare'
          ? view
          : 'overview',
    tab: ['shift', 'plans', 'reports'].includes(tab) ? tab : 'ledger',
    year: years.includes(Number(y)) ? Number(y) : undefined,
    target,
  };
}

// 汇总按公司等权，另保留全部已判定项的合计。
export function aggregate(companies: CompanyRecord[], year: number): LedgerStats {
  const rows = companies.flatMap((c) => ledger(c, year)?.stats ?? []);
  if (rows.length === 1) return rows[0];
  const counts = {} as LedgerStats['status_counts'];
  for (const key of STATUS_ORDER) counts[key] = rows.reduce((n, s) => n + s.status_counts[key], 0);
  const total = rows.reduce((n, s) => n + s.total, 0);
  const {
    达标: reached,
    部分兑现: partial,
    未达标: missed,
    方向性: directional,
    待核实: unverified,
    未到期: not_due,
  } = counts;
  const resolved = reached + partial + missed;
  const stats: LedgerStats = {
    schema_version: rows[0]?.schema_version ?? '1.0',
    total,
    resolved,
    reached,
    partial,
    missed,
    directional,
    unverified,
    not_due,
    status_counts: counts,
    resolved_ratio: total ? resolved / total : 0,
    directional_ratio: total ? directional / total : 0,
  };
  if (stats.schema_version === '1.0') return stats;
  if (companies === site.companies) return { ...stats, ...site.annual[year] };
  const rates = rows.flatMap((s) => s.hit_rate ?? []);
  const sum = (key: 'H' | 'D' | 'Q' | 'numeric_plan_count') =>
    rows.reduce((n, s) => n + (s[key] ?? 0), 0);
  const H = sum('H'),
    D = sum('D'),
    Q = sum('Q');
  return {
    ...stats,
    H,
    D,
    Q,
    company_count: companies.length,
    covered_companies: rates.length,
    equal_weight_rate: rates.length ? rates.reduce((a, b) => a + b, 0) / rates.length : null,
    hit_rate: D ? H / D : null,
    coverage_rate: Q ? D / Q : null,
    numeric_plan_count: sum('numeric_plan_count'),
    total_plan_count: total,
    numeric_plan_rate: total ? sum('numeric_plan_count') / total : null,
  };
}

export const percent = (rate?: number | null) => (rate == null ? '—' : formatPercent(rate, 1));
export const legacy = '2022–2024 沿用 v1 历史口径，待第二步回填';
export const boards = ['达标率从高到低', '达标率从低到高'];
export function rank(companies: CompanyRecord[], year: number, board: number) {
  return companies
    .map((c) => ({ c, stats: aggregate([c], year) }))
    .sort(
      ({ stats: a, c }, { stats: b, c: next }) =>
        ((a.hit_rate ?? -1) - (b.hit_rate ?? -1)) * (board ? 1 : -1) ||
        (b.D ?? 0) - (a.D ?? 0) ||
        c.code.localeCompare(next.code),
    );
}
