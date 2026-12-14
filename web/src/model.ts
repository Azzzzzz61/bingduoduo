import data from './data/site-data.json';
import {
  STATUS_ORDER,
  formatPercent,
  type CompanyRecord,
  type LedgerStats,
  type SiteData,
} from './types/report';

export const site = data as SiteData;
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

// 先合并目标数量，再计算比率，避免把大小不同的样本等权平均。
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
  return {
    total,
    resolved,
    reached,
    partial,
    missed,
    directional,
    unverified,
    not_due,
    status_counts: counts,
    delivery_rate: resolved ? (reached + partial / 2) / resolved : null,
    quantified_rate: total ? (total - directional) / total : 0,
    resolved_ratio: total ? resolved / total : 0,
    directional_ratio: total ? directional / total : 0,
  };
}

export const percent = (rate: number | null) =>
  rate === null ? '无量化结论' : formatPercent(rate, 1);
export const boards = ['最稳兑现榜', '口号大王榜', '未达标高发榜'];
export const formulas = [
  '（达标 + 部分兑现 × 0.5）÷ 已判定目标',
  '方向性口号 ÷ 全部目标',
  '未达标 ÷ 已判定目标',
];
export function rank(companies: CompanyRecord[], year: number, board: number) {
  return companies
    .map((c) => {
      const stats = aggregate([c], year);
      const { reached, partial, directional, total, missed, resolved } = stats;
      const n = [reached + partial / 2, directional, missed][board],
        d = board === 1 ? total : resolved;
      return { c, stats, n, d, value: d ? n / d : null };
    })
    .sort((a, b) => (b.value ?? -1) - (a.value ?? -1) || b.d - a.d);
}
