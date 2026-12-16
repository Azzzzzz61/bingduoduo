import {
  STATUS_ORDER,
  configureStatuses,
  type CompanyDetail,
  formatPercent,
  type CompanyRecord,
  type LedgerStats,
  type SiteData,
} from './types/report';

export let site: SiteData;
export let activeMarkets: SiteData['markets'];
export let years: number[];
export const byCode = new Map<string, CompanyRecord>();
export function initialize(data: SiteData) {
  configureStatuses(data.status_definitions);
  site = data;
  activeMarkets = site.markets.filter((m) => m.status === 'active');
  years = [...site.execution_years].reverse();
  byCode.clear();
  for (const c of site.companies) byCode.set(c.code, c);
}
export const ledger = (company: CompanyDetail, year: number) =>
  company.ledgers.find((l) => l.execution_year === year);
export function link(path: string, year: number, params: Record<string, string | number> = {}) {
  const query = new URLSearchParams({ year: String(year) });
  for (const [key, value] of Object.entries(params)) if (value) query.set(key, String(value));
  return '#' + path + '?' + query;
}
export function companyUrl(
  c: CompanyRecord,
  tab = 'ledger',
  year?: number,
  item?: string,
  filter?: string,
) {
  const route = readRoute();
  const back = route.company ? route.back : location.hash || link('overview', route.year);
  return link(
    ['company', c.code, tab, ...(item ? [encodeURIComponent(item)] : [])].join('/'),
    year ?? route.year,
    { back, filter: filter ?? '' },
  );
}

export function readRoute() {
  const [path, query] = location.hash.replace(/^#\/?/, '').split('?');
  const params = new URLSearchParams(query);
  const [view, id, tab, y, item] = path.split('/').map((s) => {
    try {
      return decodeURIComponent(s);
    } catch {
      return '';
    }
  });
  // 兼容早期把年份放在路径中的链接。
  const legacy = years.includes(Number(y)) && !params.has('year');
  const year = Number(params.get('year') ?? y);
  const back = params.get('back') ?? '';
  const company = byCode.get(view === 'company' ? id : view);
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
    year: years.includes(year) ? year : site.execution_years[0],
    path,
    params,
    back: /^#(?:market\/|rankings|overview|compare)/.test(back) ? back : '',
    target: legacy ? item : y,
  };
}

export const companyStats = (company: CompanyRecord, year: number) => company.stats[year];
// 只命中一份账本时也保留完整的筛选范围。
export function groupStats(companies: CompanyRecord[], year: number): LedgerStats {
  if (companies === site.companies) return site.annual_summary[year];
  const rows = companies.flatMap((c) => companyStats(c, year) ?? []);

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
    schema_version: '2.0',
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
    recorded_count: rows.length,
    eligible_count: rows.filter((s) => s.ranking_eligible).length,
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

export const missing = '暂未收录本年对账数据';
export function reason(s?: LedgerStats) {
  if (!s) return missing;
  if (s.D === 1) return '仅 1 项有结论';
  return s.Q ? '到期目标均待核实' : '本年没有到期且可比较的数值目标';
}
export function conclusions(s: LedgerStats) {
  if (!s.Q) return '—';
  const pending = s.Q - (s.D ?? 0);
  return s.D + '/' + s.Q + ' 项有结论' + (pending ? '（' + pending + ' 项待核实）' : '');
}

export const sortLabels = {
  code: '公司与代码',
  hit_rate: '达标率',
  D: '有结论项数',
  numeric_plan_rate: '含数值占比',
};
export type SortKey = keyof typeof sortLabels;
export function companyRows(
  companies: CompanyRecord[],
  year: number,
  key: SortKey,
  desc: boolean,
  ranking: boolean,
) {
  const rows = companies.map((c) => ({ c, s: companyStats(c, year), position: 0 }));
  const eligible = rows.filter((r) => r.s?.ranking_eligible);
  const rest = rows.filter((r) => !r.s?.ranking_eligible);
  const codeOrder = (a: (typeof rows)[number], b: (typeof rows)[number]) =>
    a.c.code.localeCompare(b.c.code);
  function compare(field: SortKey, reverse: boolean) {
    const sign = reverse ? -1 : 1;
    return (a: (typeof rows)[number], b: (typeof rows)[number]) => {
      if (field === 'code') return sign * codeOrder(a, b);
      const x = a.s?.[field],
        y = b.s?.[field];
      if ((x == null) !== (y == null)) return x == null ? 1 : -1;
      return sign * ((x ?? 0) - (y ?? 0)) || (b.s?.D ?? -1) - (a.s?.D ?? -1) || codeOrder(a, b);
    };
  }
  if (!ranking) return { rows: rows.sort(compare(key, desc)), rest: [] };
  // 先在筛选全集按未舍入的达标率定名次，展示顺序和页码不改变名次。
  eligible.sort(compare('hit_rate', true));
  eligible.forEach((row, i) => {
    const prev = eligible[i - 1];
    row.position = prev && prev.s?.hit_rate === row.s?.hit_rate ? prev.position : i + 1;
  });
  if (key !== 'hit_rate' || !desc) eligible.sort(compare(key, desc));
  return { rows: eligible, rest: rest.sort(codeOrder) };
}
