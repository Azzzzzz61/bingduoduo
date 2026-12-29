export type LedgerStatus = '达标' | '部分兑现' | '未达标' | '方向性' | '待核实' | '未到期';

export const STATUS_ORDER: LedgerStatus[] = [];

export const RESOLVED_STATUSES: ReadonlySet<LedgerStatus> = new Set(['达标', '部分兑现', '未达标']);

export interface StatusDefinition {
  key: LedgerStatus;
  label: string;
  group: 'resolved' | 'qualitative' | 'pending';
  short_desc: string;
  description: string;
}

export interface ProjectTableRef {
  title: string;
  first_page: number;
  last_page: number;
}

export interface ReportRef {
  announcement_id: string;
  year: number;
  title: string;
  disclosure_date: string;
  url: string;
  pages: number | null;
}

export interface CompanyReport extends ReportRef {
  text_issue?: string;
  project_tables: ProjectTableRef[];
}

export interface LedgerItem {
  target_type?: '数值' | '可验事项' | '方向表述';
  counts_in_summary?: boolean;
  parent_id?: string | null;
  evaluation?:
    | {
        kind: 'group';
        is_approx?: never;
        is_expired: boolean;
      }
    | {
        kind: 'scale' | 'range' | 'growth' | 'reduction' | 'rank';
        operator: '>=' | '<=' | '<' | '>' | 'between';
        target_value?: number;
        target_min?: number;
        target_max?: number;
        unit: string;
        actual_value: number | null;
        is_approx: boolean;
        is_expired: boolean;
      }
    | null;
  progress?: {
    ratio?: number | null;
    detail?: string;
    parts?: { label: string; ratio: number | null; detail: string; status: LedgerStatus }[];
  };
  baseline?: { page: number; quote: string };
  page_sums?: number[];
  supplement?: { page: number; quote: string };
  due_year?: number;
  table_header?: { page: number; quote: string };
  partial_evidence?: { page: number; quote: string };
  id: string;
  metric: string;
  target: string;
  actual: string;
  result_summary?: string;
  status: LedgerStatus;
  plan_page: number;
  plan_quote: string;
  result_page: number | null;
  result_quote: string | null;
}

export interface CompanyMaturity {
  id: string;
  metric: string;
  target: string;
  origin_year: number;
  status: LedgerStatus;
  actual: string;
  plan_report: ReportRef;
  plan_page: number;
  plan_quote: string;
  baseline: { page: number; quote: string };
  result: { page: number; quote: string };
}

export interface TargetShift {
  topic: string;
  summary: string;
  question: string;
  before_page: number;
  before_quote: string;
  next_page: number;
  next_quote: string;
}

export interface LedgerStats {
  schema_version?: '2.0';
  H?: number;
  D?: number;
  Q?: number;
  ranking_eligible?: boolean;
  hit_rate?: number | null;
  coverage_rate?: number | null;
  numeric_plan_rate?: number | null;
  numeric_plan_count?: number;
  total_plan_count?: number;
  equal_weight_rate?: number | null;
  covered_companies?: number;
  company_count?: number;
  recorded_count?: number;
  eligible_count?: number;
  total: number;
  resolved?: number;
  reached?: number;
  partial?: number;
  missed?: number;
  unverified?: number;
  directional?: number;
  not_due?: number;
  resolved_ratio?: number;
  directional_ratio?: number;
  status_counts: Record<LedgerStatus, number>;
}

export interface CompanyLedger {
  schema_version: '2.0';
  execution_year: number;
  plan_report_year: number;
  result_report_year: number;
  plan_report: ReportRef;
  result_report: ReportRef;
  score: { value: number; methodology: string; note?: string } | null;
  stats: LedgerStats;
  target_shift: TargetShift;
  items: LedgerItem[];
  maturities: CompanyMaturity[];
}

export interface PlanEntry {
  topic: string;
  plan_summary: string;
  source_page: number;
  source_quote: string;
}

export interface PlanYearGroup {
  report_year: number;
  planning_year: number;
  report: ReportRef;
  project_tables: ProjectTableRef[];
  items: PlanEntry[];
}

export type Market = 'A股' | '港股' | '美股' | '日股' | '欧股';
export type Tier = '沪深300' | '中证500' | '中证1000' | '其他';
export type Archetype = 'steady_doer' | 'low_delivery' | 'directional_only' | 'mixed';
export type SampleTier = 'primary' | 'small' | 'no_resolved';

export type SearchHit = Pick<LedgerItem, 'metric' | 'id' | 'target' | 'actual' | 'status'> & {
  code: string;
};

export interface CompanyLifetime {
  years_covered: number;
  years_with_D: number;
  total_items: number;
  status_counts: Record<LedgerStatus, number>;
  Q: number;
  D: number;
  H: number;
  hit_rate: number | null;
  numeric_plan_count: number;
  numeric_plan_rate: number | null;
  directional_rate: number | null;
  unverified_rate: number | null;
  ranking_eligible: boolean;
  archetype: Archetype;
  downgrade_years: number;
  real_shift_years: number[];
}

export interface CompanyRecord {
  market: Market;
  index_tier: Tier;
  code: string;
  name: string;
  industry_name: string;
  industry_code: string;
  sector_name: string;
  sector_code: string;
  stats: Record<number, LedgerStats>;
  shifts: Record<number, Pick<TargetShift, 'topic' | 'summary'>>;
  lifetime?: CompanyLifetime;
  exchange: 'sse' | 'szse' | 'bse';
}

export interface CompanyDetail extends CompanyRecord {
  reports: CompanyReport[];
  ledgers: CompanyLedger[];
  plans_by_year: PlanYearGroup[];
}

export interface PreviewRankingHighItem {
  code: string;
  name: string;
  industry_name: string;
  position: number;
  hit_rate: number;
  H: number;
  D: number;
  Q: number;
  tied_count: number;
}

export interface PreviewRankingLowItem {
  code: string;
  name: string;
  industry_name: string;
  hit_rate: number;
  H: number;
  D: number;
  Q: number;
  missed: number;
  tied_count: number;
}

export interface PreviewRankingMeta {
  eligible_count: number;
  full_score_count: number;
  zero_score_count: number;
  top_tied_count: number;
}

export interface PreviewShiftItem {
  code: string;
  topic?: string;
  summary?: string;
}

export interface YearPreview {
  ranking: { code: string; position: number }[];
  ranking_high?: PreviewRankingHighItem[];
  ranking_low?: PreviewRankingLowItem[];
  ranking_meta?: PreviewRankingMeta;
  shifts: PreviewShiftItem[];
}

export interface SectorInsight {
  sector_code: string;
  sector_name: string;
  company_count: number;
  companies_with_D: number;
  total_items: number;
  Q: number;
  D: number;
  H: number;
  hit_rate: number | null;
  numeric_rate: number | null;
  directional_rate: number | null;
  unverified_rate: number | null;
  status_counts: Record<LedgerStatus, number>;
}

export interface IndustryInsight extends SectorInsight {
  industry_code: string;
  industry_name: string;
  sample_tier: SampleTier;
  single_company: boolean;
}

export interface IndexTierInsight {
  tier: Tier;
  company_count: number;
  companies_with_D: number;
  zero_numeric_companies: number;
  total_items: number;
  Q: number;
  D: number;
  H: number;
  hit_rate: number | null;
  equal_weight_hit_rate: number | null;
  numeric_rate: number | null;
  directional_rate: number | null;
  unverified_rate: number | null;
}

export interface TopicInsight {
  topic: string;
  total_items: number;
  numeric_rate: number | null;
  Q: number;
  D: number;
  H: number;
  hit_rate: number | null;
  unverified_rate: number | null;
  directional_rate: number | null;
}

export interface UnverifiedReason {
  reason: string;
  count: number;
  share: number;
}

export interface LifetimeRankingHighItem {
  code: string;
  name: string;
  industry_name: string;
  sector_name: string;
  position: number;
  hit_rate: number;
  H: number;
  D: number;
  Q: number;
  years_with_D: number;
  tied_count: number;
  archetype: Archetype;
}

export interface LifetimeRankingLowItem {
  code: string;
  name: string;
  industry_name: string;
  sector_name: string;
  hit_rate: number;
  H: number;
  D: number;
  Q: number;
  missed: number;
  years_with_D: number;
  tied_count: number;
  archetype: Archetype;
}

export interface ConsistentDowngradeCompany {
  code: string;
  name: string;
  industry_name: string;
  downgrade_years: number;
  real_shift_years: number[];
  hit_rate: number | null;
  H: number;
  D: number;
}

export interface LifetimePreviews {
  ranking_eligible_count: number;
  top_delivery: LifetimeRankingHighItem[];
  low_delivery: LifetimeRankingLowItem[];
  directional_only_count: number;
  zero_numeric_count: number;
  archetype_counts: Record<Archetype, number>;
  consistent_downgrades: {
    ge_2_years_count: number;
    all_4_years_count: number;
    all_4_years_companies: ConsistentDowngradeCompany[];
  };
}

export interface SiteInsights {
  sectors: SectorInsight[];
  industries: IndustryInsight[];
  index_tiers: IndexTierInsight[];
  topics: TopicInsight[];
  unverified_reasons: UnverifiedReason[];
  lifetime_previews: LifetimePreviews;
}

export interface SiteData {
  version: string;
  annual_summary: Record<number, LedgerStats>;
  previews: Record<number, YearPreview>;
  insights?: SiteInsights;
  scope?: string;
  classifications: Record<'capco' | 'csi', { standard: string; as_of: string }>;
  sectors: { code: string; name: string; industries: { code: string; name: string }[] }[];
  markets: {
    id: Market;
    label: string;
    status: 'active' | 'planned';
    company_count: number;
    industries: string[];
  }[];
  tiers: Tier[];
  schema_version: string;
  as_of: string;
  report_year_range: [number, number];
  execution_years: number[];
  status_definitions: StatusDefinition[];
  summary: {
    company_count: number;
    report_count: number;
    plan_count: number;
    ledger_item_count: number;
    status_counts: Record<LedgerStatus, number>;
  };
  companies: CompanyRecord[];
}

const tones: Record<LedgerStatus, string> = {
  达标: 'reached',
  部分兑现: 'partial',
  未达标: 'missed',
  方向性: 'directional',
  待核实: 'unverified',
  未到期: 'not-due',
};

export const STATUS_META = {} as Record<LedgerStatus, StatusDefinition & { tone: string }>;

export function configureStatuses(definitions: StatusDefinition[]) {
  STATUS_ORDER.splice(0, STATUS_ORDER.length, ...definitions.map((s) => s.key));
  for (const s of definitions) STATUS_META[s.key] = { ...s, tone: tones[s.key] };
}

export function buildPdfPageUrl(url: string, page: number | null): string | null {
  if (!url || !page) return null;
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') return null;
    parsed.hash = `page=${encodeURIComponent(page)}`;
    return parsed.toString();
  } catch {
    return null;
  }
}

export function formatPercent(numerator: number, denominator: number): string {
  if (!denominator) return '—';
  const pct = (numerator / denominator) * 100;
  const rounded = Math.round(pct * 10 + Number.EPSILON * 1000) / 10;
  return `${Number.isInteger(rounded) ? rounded : rounded.toFixed(1)}%`;
}

/**
 * 清理 PDF 抽取时产生的句中断行（如「完成年初计划的\n95.4%」），
 * 同时保留真正的多段换行与财务明细表格的逐行排版。
 */
export function formatQuoteDisplay(raw: string): string {
  const lines = raw
    .split('\n')
    .map((l) => l.trim())
    .filter(Boolean);
  if (lines.length <= 1) return raw.trim();

  // 若包含大量短单元格行（典型财务附注/项目表），保留原始换行以便对照
  const shortLines = lines.filter((l) => l.length <= 18).length;
  if (lines.length >= 5 && shortLines / lines.length >= 0.6) {
    return lines.join('\n');
  }

  const out: string[] = [];
  for (const line of lines) {
    if (out.length === 0) {
      out.push(line);
      continue;
    }
    const prev = out[out.length - 1];
    const endsParagraph = /[。！？：；]$/.test(prev);
    const startsNewSection =
      /^(?:[一二三四五六七八九十]+[、.．]|[（(][一二三四五六七八九十0-9]+[）)]|\d+(?:[、．]|\.(?!\d)))/.test(
        line,
      );
    if (endsParagraph || startsNewSection) {
      out.push(line);
    } else {
      out[out.length - 1] = `${prev}${line}`;
    }
  }
  return out.join('\n');
}
