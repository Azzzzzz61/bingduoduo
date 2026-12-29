import { useState, useEffect, createContext, useContext, type ReactNode } from 'react';
import {
  Star,
  Check,
  Plus,
  ChartSpline,
  ChartPie,
  SearchX,
  Link2,
  Info,
} from 'lucide-react';
import {
  companyStats,
  groupStats,
  conclusions,
  missing,
  percent,
  rateTone,
  site,
  years,
} from '../model';
import {
  STATUS_META,
  STATUS_ORDER,
  type LedgerStatus,
  type CompanyRecord,
  type LedgerStats,
} from '../types/report';
import { PromiseBar } from './PromiseBar';

interface Controls {
  year: number;
  selectYear: (year: number) => void;
  recent: string[];
  setCompare: (codes: string[]) => void;
  watch: string[];
  compare: string[];
  toggle: (code: string, kind: 'watch' | 'compare') => void;
  notify: (message: string) => void;
}
export const ControlsContext = createContext<Controls | null>(null);
export const useControls = () => useContext(ControlsContext)!;

export function Segments({
  options,
  value,
  onChange,
  label,
}: {
  options: string[];
  value: string;
  onChange: (next: string) => void;
  label: string;
}) {
  const idx = Math.max(0, options.indexOf(value));
  return (
    <div className="segment glass" role="group" aria-label={label}>
      <i
        style={{
          width: 'calc((100% - 8px) / ' + options.length + ')',
          transform: 'translateX(' + idx * 100 + '%)',
        }}
      />
      {options.map((o) => (
        <button key={o} aria-pressed={value === o} onClick={() => onChange(o)}>
          {o}
        </button>
      ))}
    </div>
  );
}

export function RateValue({
  rate,
  h,
  d,
  showFraction = false,
}: {
  rate?: number | null;
  h?: number;
  d?: number;
  showFraction?: boolean;
}) {
  const tone = rateTone(rate);
  return (
    <span className="rate-value">
      {rate != null && <i className={'rate-dot rate-dot--' + tone} aria-hidden="true" />}
      <b>{percent(rate)}</b>
      {showFraction && !!d && <small className="rate-frac">{h}/{d}</small>}
    </span>
  );
}

export function CopyLinkButton({ label = '复制链接' }: { label?: string }) {
  const { notify } = useControls();
  const [copied, setCopied] = useState(false);

  async function handleCopy() {
    const url = location.href;
    let ok = false;
    try {
      if (navigator.clipboard?.writeText) {
        await navigator.clipboard.writeText(url);
        ok = true;
      }
    } catch {
      ok = false;
    }
    if (!ok) {
      try {
        const ta = document.createElement('textarea');
        ta.value = url;
        ta.style.position = 'fixed';
        ta.style.opacity = '0';
        document.body.appendChild(ta);
        ta.select();
        ok = document.execCommand('copy');
        document.body.removeChild(ta);
      } catch {
        ok = false;
      }
    }
    if (ok) {
      setCopied(true);
      notify('已复制当前页面链接');
      setTimeout(() => setCopied(false), 1800);
    } else {
      notify('请直接从浏览器地址栏复制链接');
    }
  }

  return (
    <button type="button" className="copy-link-btn" onClick={() => void handleCopy()}>
      {copied ? <Check size={15} /> : <Link2 size={15} />}
      <span>{copied ? '已复制' : label}</span>
    </button>
  );
}

export function UnverifiedExplain({ compact = false }: { compact?: boolean }) {
  const [open, setOpen] = useState(false);
  const reasons = site.insights?.unverified_reasons ?? [];
  if (!reasons.length) return null;
  return (
    <div className={'unverified-explain' + (compact ? ' compact' : '')}>
      <button
        type="button"
        className="unverified-trigger"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <Info size={14} />
        <span>待核实 ≠ 造假</span>
      </button>
      {open && (
        <div className="unverified-panel" role="note">
          <b>为什么会有「待核实」？</b>
          <p>
            仅当次年年报能找到同口径实绩数字时才下达标/未达标结论；缺少可比实绩时一律记为「待核实」，不代表造假或未完成。全库待核实成因拆分：
          </p>
          <ul>
            {reasons.map((r) => (
              <li key={r.reason}>
                <span>{r.reason}</span>
                <b>
                  {r.count.toLocaleString('zh-CN')} 条（{percent(r.share)}）
                </b>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export function Actions({ company: c, full = false }: { company: CompanyRecord; full?: boolean }) {
  const { watch, compare, toggle } = useControls();
  const star = watch.includes(c.code),
    selected = compare.includes(c.code);
  const title = star ? '取消自选' : '加入自选';
  return (
    <div className="flex actions">
      <button
        title={title}
        aria-label={title + ' ' + c.name}
        aria-pressed={star}
        onClick={() => toggle(c.code, 'watch')}
      >
        <Star fill={star ? 'currentColor' : 'none'} />
        {full && (star ? '已自选' : '加入自选')}
      </button>
      <button
        aria-label={(selected ? '移出对比' : '加入对比') + ' ' + c.name}
        aria-pressed={selected}
        className={selected || full ? 'primary' : ''}
        onClick={() => toggle(c.code, 'compare')}
      >
        {selected ? <Check /> : <Plus />}
        {full ? (selected ? '已加入对比' : '加入对比') : '对比'}
      </button>
    </div>
  );
}

export function Empty({ children, action }: { children: ReactNode; action?: ReactNode }) {
  return (
    <section className="card empty">
      <SearchX size={30} />
      <div>{children}</div>
      {action}
    </section>
  );
}

export function Bar({ stats: s, size }: { stats?: LedgerStats; size?: 'xs' | 'sm' | 'lg' }) {
  if (!s) return null;
  return <PromiseBar counts={s.status_counts} total={s.total} size={size} />;
}

type Scope =
  | { company: CompanyRecord; companies?: never }
  | { companies: CompanyRecord[]; company?: never };

function statsFor(scope: Scope, year: number) {
  return scope.company ? companyStats(scope.company, year) : groupStats(scope.companies, year);
}

export function Summary(
  props: Scope & { status?: LedgerStatus; filter?: (status?: LedgerStatus) => void },
) {
  const { year } = useControls(),
    s = statsFor(props, year);
  if (!s || s.recorded_count === 0) return <Empty>{missing}</Empty>;
  const group = !!props.companies;
  const pendingCount = (s.Q ?? 0) - (s.D ?? 0);
  return (
    <section className="card summary">
      <div className="between wrap">
        <h2>
          <ChartPie />
          年度目标概况
        </h2>
        {group && (
          <small>
            已收录 {s.recorded_count} 家 · 可排名 {s.eligible_count} 家
          </small>
        )}
      </div>

      <div className="kpi-tier">
        <div className="kpi-tier-head between wrap">
          <span className="kpi-tier-label">硬目标考核口径（到期独立数值项）</span>
          {(pendingCount > 0 || (s.status_counts['待核实'] ?? 0) > 0) && <UnverifiedExplain compact />}
        </div>
        <div className="metrics">
          <div>
            <span>{group ? '公司平均达标率' : '数值目标达标率'}</span>
            <strong>{percent(group ? s.equal_weight_rate : s.hit_rate)}</strong>
            {group ? (
              <small>
                {s.company_count} 家中 {s.covered_companies} 家有到期结论
              </small>
            ) : !!s.D ? (
              <small>
                {s.D} 项有结论，其中 {s.H} 项达标
              </small>
            ) : (
              <small>本年无到期可比硬目标结论</small>
            )}
          </div>
          <div>
            <span>含数值目标的计划占比</span>
            <strong>{percent(s.numeric_plan_rate)}</strong>
            <small>
              {s.total} 条计划中 {s.numeric_plan_count} 条含数值
            </small>
          </div>
        </div>
        <div className="kpi-tier-foot">
          {group && !!s.D && (
            <small>
              按目标合计：{s.D} 项有结论中 {s.H} 项达标（{percent(s.hit_rate)}）
            </small>
          )}
          <small>{s.Q ? conclusions(s) : '本年没有到期且可比较的数值目标'}</small>
        </div>
      </div>

      <div className="kpi-tier kpi-tier--all">
        <div className="between wrap distribution">
          <span className="kpi-tier-label">本年全部计划构成（含细分项、具体事项与方向性计划）</span>
          <small>共 {s.total} 条</small>
        </div>
        <Bar stats={s} size="lg" />
        <div className="legend">
          {STATUS_ORDER.map((k) => {
            const content = (
              <>
                <i className={'status-dot status-dot--' + STATUS_META[k].tone} />
                {STATUS_META[k].label}
                <b>{s.status_counts[k]}</b>
              </>
            );
            return props.filter ? (
              <button
                key={k}
                aria-pressed={props.status === k}
                disabled={!s.status_counts[k]}
                onClick={() => props.filter?.(props.status === k ? undefined : k)}
              >
                {content}
              </button>
            ) : (
              <div key={k}>{content}</div>
            );
          })}
        </div>
      </div>
    </section>
  );
}

export function Trend(props: Scope) {
  const { year, selectYear } = useControls();
  const series = years.map((y) => statsFor(props, y));
  const group = !!props.companies;
  const rates = series.map((s) => (group ? s?.equal_weight_rate : s?.hit_rate));
  const hasAnyRate = rates.some((r) => r != null);
  const scopeKey = props.company ? props.company.code : 'group';

  const [modeState, setModeState] = useState<{ scope: string; mode: '达标率' | '计划状态' }>(() => ({
    scope: scopeKey,
    mode: hasAnyRate ? '达标率' : '计划状态',
  }));

  useEffect(() => {
    setModeState((prev) =>
      prev.scope === scopeKey
        ? prev
        : { scope: scopeKey, mode: hasAnyRate ? '达标率' : '计划状态' },
    );
  }, [scopeKey, hasAnyRate]);

  const mode = modeState.scope === scopeKey ? modeState.mode : hasAnyRate ? '达标率' : '计划状态';
  const setMode = (next: string) =>
    setModeState({ scope: scopeKey, mode: next === '计划状态' ? '计划状态' : '达标率' });

  const x = (i: number) => (100 * i) / Math.max(1, years.length - 1);
  const y = (v: number) => 100 - 100 * v;

  // 在陡降谷点将数值标签放在圆点下方，避免斜线穿透文字。
  function shouldPlaceLabelBelow(i: number): boolean {
    const r = rates[i];
    if (r == null) return false;
    const prev = rates[i - 1];
    const next = rates[i + 1];
    const sharpDropIn = prev != null && prev - r >= 0.3;
    const sharpDropOut = next != null && next - r >= 0.3;
    return (sharpDropIn || sharpDropOut) && r <= 0.45;
  }

  return (
    <section className="card trend">
      <div className="between wrap">
        <h2>
          <ChartSpline />
          {mode === '达标率' ? '历年达标率' : '各年计划完成情况'}
        </h2>
        <Segments
          options={['达标率', '计划状态']}
          label="趋势指标"
          value={mode}
          onChange={setMode}
        />
      </div>
      {!hasAnyRate && (
        <small className="plot-auto-note">
          历年暂无到期可比数值目标，已自动切换至计划状态构成（仍可手动切换）
        </small>
      )}
      {mode === '达标率' ? (
        <>
          <small className="plot-label">
            {group ? '每家公司权重相同，参与家数可能逐年变化' : '达标项数 ÷ 有结论的项数'} ·
            选择年份查看详情
          </small>
          <div className="plot">
            {[0, 50, 100].map((v) => (
              <div className="guide" key={v} style={{ bottom: v + '%' }}>
                <span>{v}%</span>
              </div>
            ))}
            <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
              {rates.map((rate, i) => {
                const prev = rates[i - 1];
                if (rate == null || prev == null || years[i] !== years[i - 1] + 1) return null;
                return (
                  <line
                    key={i}
                    x1={x(i - 1)}
                    x2={x(i)}
                    y1={y(prev)}
                    y2={y(rate)}
                    stroke="currentColor"
                    strokeWidth="2"
                    vectorEffect="non-scaling-stroke"
                  />
                );
              })}
            </svg>
            {years.map((v, i) => {
              const rate = rates[i],
                s = series[i];
              const note =
                !s || s.recorded_count === 0
                  ? '未收录'
                  : group
                    ? s.covered_companies + ' 家参与'
                    : s.D
                      ? s.H + '/' + s.D
                      : s.Q
                        ? '待核实'
                        : '无可比项';
              const below = shouldPlaceLabelBelow(i);
              return (
                <button
                  key={v}
                  aria-pressed={v === year}
                  style={{ left: x(i) + '%' }}
                  title={v + ' 年 · ' + percent(rate) + ' · ' + note}
                  onClick={() => selectYear(v)}
                >
                  {rate != null && (
                    <span
                      className={'point' + (below ? ' point--below' : '')}
                      style={{ top: y(rate) + '%' }}
                    >
                      <b>{percent(rate)}</b>
                    </span>
                  )}
                  <span className="axis">{v}</span>
                  <small className="plot-note">{note}</small>
                </button>
              );
            })}
          </div>
        </>
      ) : (
        <div className="year-lines">
          {series.map((s, i) => (
            <button
              className="year-line"
              key={years[i]}
              aria-pressed={years[i] === year}
              onClick={() => selectYear(years[i])}
            >
              <b>{years[i]}</b>
              <Bar stats={s} />
              <small>{s && s.recorded_count !== 0 ? s.total + ' 条' : '未收录'}</small>
            </button>
          ))}
        </div>
      )}
    </section>
  );
}
