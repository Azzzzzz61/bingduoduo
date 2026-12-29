import {
  STATUS_ORDER,
  configureStatuses,
  formatPercent,
  type CompanyDetail,
  type CompanyLifetime,
  type CompanyRecord,
  type IndustryInsight,
  type LedgerItem,
  type LedgerStats,
  type SectorInsight,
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

export function link(
  path: string,
  year: number,
  params: Record<string, string | number | undefined> = {},
) {
  const query = new URLSearchParams({ year: String(year) });
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== '') query.set(key, String(value));
  }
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

export type RouteView = 'overview' | 'industries' | 'market' | 'rankings' | 'compare' | 'company';

export interface ParsedRoute {
  company: CompanyRecord | undefined;
  market: SiteData['markets'][number] | undefined;
  view: RouteView;
  tab: 'ledger' | 'shift' | 'plans' | 'reports';
  year: number;
  path: string;
  params: URLSearchParams;
  back: string;
  target: string | undefined;
  compareCodes: string[] | null;
}

export function parseCompareCodes(params: URLSearchParams): string[] | null {
  const raw = params.get('codes');
  if (raw == null) return null;
  const list = raw
    .split(',')
    .map((s) => s.trim())
    .filter((code, idx, arr) => code && arr.indexOf(code) === idx && byCode.has(code))
    .slice(0, 4);
  return list;
}

export function parseHash(hash: string): ParsedRoute {
  const [path, query] = hash.replace(/^#\/?/, '').split('?');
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
  const resolvedView: RouteView = company
    ? 'company'
    : market
      ? 'market'
      : view === 'rankings' || view === 'compare' || view === 'industries'
        ? view
        : 'overview';
  const resolvedTab: ParsedRoute['tab'] =
    tab === 'shift' || tab === 'plans' || tab === 'reports' ? tab : 'ledger';
  return {
    company,
    market,
    view: resolvedView,
    tab: resolvedTab,
    year: years.includes(year) ? year : site.execution_years[0],
    path,
    params,
    back: /^#(?:market\/|rankings|overview|compare|industries)/.test(back) ? back : '',
    target: legacy ? item : y || undefined,
    compareCodes: resolvedView === 'compare' ? parseCompareCodes(params) : null,
  };
}

export function readRoute(): ParsedRoute {
  return parseHash(typeof location !== 'undefined' ? location.hash : '');
}

export function pageTitle(route: ParsedRoute): string {
  if (route.company) return `${route.company.name} (${route.company.code}) · 饼多多`;
  if (route.view === 'industries') {
    const n = site.insights?.industries.length ?? site.sectors.reduce((acc, s) => acc + s.industries.length, 0);
    return `行业全景（${n} 大类）· 饼多多`;
  }
  if (route.view === 'rankings') return `达标率排名 · 饼多多`;
  if (route.view === 'compare') return `公司对比 · 饼多多`;
  if (route.market) return `${route.market.label} 市场 · 饼多多`;
  return `${route.year} 年经营目标完成情况 · 饼多多`;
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

export function rateTone(rate?: number | null): 'reached' | 'partial' | 'missed' | 'neutral' {
  if (rate == null) return 'neutral';
  if (rate >= 0.75) return 'reached';
  if (rate >= 0.4) return 'partial';
  return 'missed';
}

export const missing = '暂未收录本年对账数据';

export function reason(s?: LedgerStats) {
  if (!s) return missing;
  if (s.D === 1) return '仅 1 项有结论';
  return s.Q ? '到期目标均待核实' : '本年没有到期且可比较的数值目标';
}

export function lifetimeReason(lt?: CompanyLifetime) {
  if (!lt) return '暂无四年汇总数据';
  if (lt.D === 1) return '四年合计仅 1 项有结论';
  if (lt.Q) return '四年到期数值目标均待核实';
  if (lt.archetype === 'directional_only') return '四年全部为方向性计划';
  return '四年均无到期且可比较的数值目标';
}

export function conclusions(s: Pick<LedgerStats, 'Q' | 'D'>) {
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
export type RankingPerspective = 'high' | 'low' | 'directional';

export function companyRows(
  companies: CompanyRecord[],
  year: number,
  key: SortKey,
  desc: boolean,
  ranking: boolean,
  perspective: RankingPerspective = 'high',
) {
  const rows = companies.map((c) => ({ c, s: companyStats(c, year), position: 0 }));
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

  if (perspective === 'directional') {
    const matched = rows.filter(
      (r) => r.s && r.s.total > 0 && r.s.status_counts['方向性'] === r.s.total,
    );
    const rest = rows.filter(
      (r) => !(r.s && r.s.total > 0 && r.s.status_counts['方向性'] === r.s.total),
    );
    matched.sort((a, b) => (b.s?.total ?? 0) - (a.s?.total ?? 0) || codeOrder(a, b));
    matched.forEach((row, i) => {
      row.position = i + 1;
    });
    if (key === 'code') matched.sort(compare('code', desc));
    return { rows: matched, rest: rest.sort(codeOrder) };
  }

  if (perspective === 'low') {
    const eligible = rows.filter((r) => r.s?.ranking_eligible && (r.s.D ?? 0) > (r.s.H ?? 0));
    const rest = rows.filter((r) => !(r.s?.ranking_eligible && (r.s.D ?? 0) > (r.s.H ?? 0)));
    eligible.sort(
      (a, b) =>
        (a.s?.hit_rate ?? 1) - (b.s?.hit_rate ?? 1) ||
        ((b.s?.D ?? 0) - (b.s?.H ?? 0)) - ((a.s?.D ?? 0) - (a.s?.H ?? 0)) ||
        (b.s?.D ?? 0) - (a.s?.D ?? 0) ||
        codeOrder(a, b),
    );
    eligible.forEach((row, i) => {
      const prev = eligible[i - 1];
      row.position = prev && prev.s?.hit_rate === row.s?.hit_rate ? prev.position : i + 1;
    });
    if (key !== 'hit_rate' || desc) eligible.sort(compare(key, desc));
    return { rows: eligible, rest: rest.sort(codeOrder) };
  }

  // high: 先在筛选全集按未舍入的达标率定名次，展示顺序和页码不改变名次。
  const eligible = rows.filter((r) => r.s?.ranking_eligible);
  const rest = rows.filter((r) => !r.s?.ranking_eligible);
  eligible.sort(compare('hit_rate', true));
  eligible.forEach((row, i) => {
    const prev = eligible[i - 1];
    row.position = prev && prev.s?.hit_rate === row.s?.hit_rate ? prev.position : i + 1;
  });
  if (key !== 'hit_rate' || !desc) eligible.sort(compare(key, desc));
  return { rows: eligible, rest: rest.sort(codeOrder) };
}

export interface LifetimeRow {
  c: CompanyRecord;
  lt: CompanyLifetime | undefined;
  position: number;
}

export function companyLifetimeRows(
  companies: CompanyRecord[],
  key: SortKey,
  desc: boolean,
  perspective: RankingPerspective = 'high',
): { rows: LifetimeRow[]; rest: LifetimeRow[] } {
  const rows: LifetimeRow[] = companies.map((c) => ({ c, lt: c.lifetime, position: 0 }));
  const codeOrder = (a: LifetimeRow, b: LifetimeRow) => a.c.code.localeCompare(b.c.code);

  function compare(field: SortKey, reverse: boolean) {
    const sign = reverse ? -1 : 1;
    return (a: LifetimeRow, b: LifetimeRow) => {
      if (field === 'code') return sign * codeOrder(a, b);
      const x = a.lt?.[field],
        y = b.lt?.[field];
      if ((x == null) !== (y == null)) return x == null ? 1 : -1;
      return sign * ((x ?? 0) - (y ?? 0)) || (b.lt?.D ?? -1) - (a.lt?.D ?? -1) || codeOrder(a, b);
    };
  }

  if (perspective === 'directional') {
    const matched = rows.filter((r) => r.lt?.archetype === 'directional_only');
    const rest = rows.filter((r) => r.lt?.archetype !== 'directional_only');
    matched.sort((a, b) => (b.lt?.total_items ?? 0) - (a.lt?.total_items ?? 0) || codeOrder(a, b));
    matched.forEach((row, i) => {
      row.position = i + 1;
    });
    if (key === 'code') matched.sort(compare('code', desc));
    return { rows: matched, rest: rest.sort(codeOrder) };
  }

  if (perspective === 'low') {
    const eligible = rows.filter((r) => r.lt?.ranking_eligible && r.lt.D > r.lt.H);
    const rest = rows.filter((r) => !(r.lt?.ranking_eligible && r.lt.D > r.lt.H));
    eligible.sort(
      (a, b) =>
        (a.lt?.hit_rate ?? 1) - (b.lt?.hit_rate ?? 1) ||
        ((b.lt?.D ?? 0) - (b.lt?.H ?? 0)) - ((a.lt?.D ?? 0) - (a.lt?.H ?? 0)) ||
        (b.lt?.D ?? 0) - (a.lt?.D ?? 0) ||
        codeOrder(a, b),
    );
    eligible.forEach((row, i) => {
      const prev = eligible[i - 1];
      row.position = prev && prev.lt?.hit_rate === row.lt?.hit_rate ? prev.position : i + 1;
    });
    if (key !== 'hit_rate' || desc) eligible.sort(compare(key, desc));
    return { rows: eligible, rest: rest.sort(codeOrder) };
  }

  const eligible = rows.filter((r) => r.lt?.ranking_eligible);
  const rest = rows.filter((r) => !r.lt?.ranking_eligible);
  eligible.sort(compare('hit_rate', true));
  eligible.forEach((row, i) => {
    const prev = eligible[i - 1];
    row.position = prev && prev.lt?.hit_rate === row.lt?.hit_rate ? prev.position : i + 1;
  });
  if (key !== 'hit_rate' || !desc) eligible.sort(compare(key, desc));
  return { rows: eligible, rest: rest.sort(codeOrder) };
}

export type IndustrySortKey =
  | 'hit_rate_desc'
  | 'hit_rate_asc'
  | 'numeric_rate_desc'
  | 'directional_rate_desc'
  | 'company_count_desc';

export function sortInsightRows<T extends SectorInsight>(
  items: T[],
  sortKey: IndustrySortKey,
): T[] {
  const copy = [...items];
  const tieCode = (a: T, b: T) => {
    const ac = 'industry_code' in a ? `${a.sector_code}${(a as unknown as IndustryInsight).industry_code}` : a.sector_code;
    const bc = 'industry_code' in b ? `${b.sector_code}${(b as unknown as IndustryInsight).industry_code}` : b.sector_code;
    return ac.localeCompare(bc);
  };
  const numCmp = (x: number | null, y: number | null, desc: boolean) => {
    if ((x == null) !== (y == null)) return x == null ? 1 : -1;
    if (x == null && y == null) return 0;
    return (desc ? -1 : 1) * ((x ?? 0) - (y ?? 0));
  };
  return copy.sort((a, b) => {
    switch (sortKey) {
      case 'hit_rate_desc':
        return numCmp(a.hit_rate, b.hit_rate, true) || b.D - a.D || tieCode(a, b);
      case 'hit_rate_asc':
        return numCmp(a.hit_rate, b.hit_rate, false) || b.D - a.D || tieCode(a, b);
      case 'numeric_rate_desc':
        return numCmp(a.numeric_rate, b.numeric_rate, true) || b.company_count - a.company_count || tieCode(a, b);
      case 'directional_rate_desc':
        return numCmp(a.directional_rate, b.directional_rate, true) || b.total_items - a.total_items || tieCode(a, b);
      case 'company_count_desc':
        return b.company_count - a.company_count || b.D - a.D || tieCode(a, b);
    }
  });
}

export function filterIndustriesList(
  industries: IndustryInsight[],
  options: { showAll: boolean; query: string; sortKey: IndustrySortKey },
): IndustryInsight[] {
  const q = options.query.trim().toLowerCase();
  const filtered = industries.filter((ind) => {
    if (!options.showAll && ind.sample_tier !== 'primary') return false;
    if (!q) return true;
    return (
      ind.industry_name.toLowerCase().includes(q) ||
      ind.sector_name.toLowerCase().includes(q) ||
      (ind.sector_code + ind.industry_code).toLowerCase().includes(q)
    );
  });
  return sortInsightRows(filtered, options.sortKey);
}

export function filterSectorsList(
  sectors: SectorInsight[],
  options: { query: string; sortKey: IndustrySortKey },
): SectorInsight[] {
  const q = options.query.trim().toLowerCase();
  const filtered = sectors.filter((s) => {
    if (!q) return true;
    return s.sector_name.toLowerCase().includes(q) || s.sector_code.toLowerCase().includes(q);
  });
  return sortInsightRows(filtered, options.sortKey);
}

export interface TextSegment {
  text: string;
  hit: boolean;
}

/**
 * 纯函数关键词拆分，用于全局搜索高亮，兼容正则特殊字符与大小写不敏感匹配。
 */
export function splitHighlight(text: string, query: string): TextSegment[] {
  const q = query.trim();
  if (!q || !text) return [{ text, hit: false }];
  const lowerText = text.toLowerCase();
  const lowerQuery = q.toLowerCase();
  const segments: TextSegment[] = [];
  let cursor = 0;
  let pos = lowerText.indexOf(lowerQuery, cursor);
  while (pos !== -1) {
    if (pos > cursor) segments.push({ text: text.slice(cursor, pos), hit: false });
    segments.push({ text: text.slice(pos, pos + q.length), hit: true });
    cursor = pos + q.length;
    pos = lowerText.indexOf(lowerQuery, cursor);
  }
  if (cursor < text.length) segments.push({ text: text.slice(cursor), hit: false });
  return segments.length ? segments : [{ text, hit: false }];
}

/**
 * 在原句中唯一定位与比较规则数值、单位均一致的数字位置，返回拆分片段。
 */
export function splitNumericHighlight(
  text: string,
  rule?: LedgerItem['evaluation'],
  result = false,
): TextSegment[] {
  if (!rule || rule.kind === 'group' || !rule.unit) return [{ text, hit: false }];
  const value = result ? rule.actual_value : rule.target_value;
  if (value == null) return [{ text, hit: false }];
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
  if (matches.length !== 1) return [{ text, hit: false }];
  const [m] = matches;
  const start = m.index!;
  const end = start + m[0].length;
  const out: TextSegment[] = [];
  if (start > 0) out.push({ text: text.slice(0, start), hit: false });
  out.push({ text: m[0], hit: true });
  if (end < text.length) out.push({ text: text.slice(end), hit: false });
  return out;
}
