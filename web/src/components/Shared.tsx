import { createContext, useContext, type ReactNode } from 'react';
import { Star, Check, Plus, ChartSpline, ChartPie, SearchX } from 'lucide-react';
import { aggregate, percent, years } from '../model';
import { STATUS_META, STATUS_ORDER, type CompanyRecord, type LedgerStats } from '../types/report';
import { PromiseBar } from './PromiseBar';

interface Controls {
  year: number;
  selectYear: (year: number) => void;
  watch: string[];
  compare: string[];
  toggle: (code: string, kind: 'watch' | 'compare') => void;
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
  return (
    <div className="segment glass" role="group" aria-label={label}>
      <i
        style={{
          width: 'calc((100% - 8px) / ' + options.length + ')',
          transform: 'translateX(' + options.indexOf(value) * 100 + '%)',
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

export function Actions({ company: c, full = false }: { company: CompanyRecord; full?: boolean }) {
  const { watch, compare, toggle } = useControls();
  const star = watch.includes(c.code),
    pk = compare.includes(c.code);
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
        {full && (star ? '已自选' : '自选')}
      </button>
      <button
        aria-label={(pk ? '移出对比' : '加入对比') + ' ' + c.name}
        aria-pressed={pk}
        className={pk || full ? 'primary' : ''}
        onClick={() => toggle(c.code, 'compare')}
      >
        {pk ? <Check /> : <Plus />}
        {full ? (pk ? '已加入 PK' : '加入 PK') : 'PK'}
      </button>
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return (
    <section className="card empty">
      <SearchX size={30} />
      {children}
    </section>
  );
}

export function Bar({ stats: s, size }: { stats: LedgerStats; size?: 'xs' | 'sm' | 'lg' }) {
  return <PromiseBar counts={s.status_counts} total={s.total} size={size} />;
}

export function Metrics({ stats: s }: { stats: LedgerStats }) {
  return (
    <div className="metrics">
      <div title="（达标 + 部分兑现 × 0.5）÷ 已判定目标">
        <span>硬指标兑现率</span>
        <strong className={s.delivery_rate === null ? 'unknown' : ''}>
          {percent(s.delivery_rate)}
        </strong>
        <small>
          {s.resolved ? (
            <>
              ({s.reached} + {s.partial} × 0.5) ÷ {s.resolved} 已判定
            </>
          ) : (
            '已判定 0 条'
          )}
        </small>
      </div>
      <div title="（全部目标 − 方向性口号）÷ 全部目标">
        <span>量化占比</span>
        <strong>{s.total ? percent(s.quantified_rate) : '—'}</strong>
        <small>
          {s.total - s.directional} 量化 ／ {s.total} 条目标
        </small>
      </div>
    </div>
  );
}

export function Summary({ companies }: { companies: CompanyRecord[] }) {
  const { year } = useControls();
  const s = aggregate(companies, year);
  return (
    <section className="card summary">
      <div className="between">
        <h2>
          <ChartPie />
          承诺结构
        </h2>
        <small>共 {s.total} 条目标</small>
      </div>
      <Metrics stats={s} />
      <Bar stats={s} size="lg" />
      <div className="legend">
        {STATUS_ORDER.map((k) => (
          <div key={k}>
            <i className={'status-dot status-dot--' + STATUS_META[k].tone} />
            {STATUS_META[k].label}
            <b>{s.status_counts[k]}</b>
          </div>
        ))}
      </div>
    </section>
  );
}

export function Trend({
  companies,
  compact = false,
}: {
  companies: CompanyRecord[];
  compact?: boolean;
}) {
  const { year, selectYear } = useControls();
  const series = years.map((y) => aggregate(companies, y));
  const rates = series.map((s) => s.delivery_rate);
  const x = (i: number) => (100 * i) / (years.length - 1);
  const y = (v: number) => 100 - 100 * v;
  return (
    <section className={compact ? 'compact' : 'card trend'}>
      <div className="between">
        <h2>
          <ChartSpline />
          兑现趋势
        </h2>
        {!compact && <small>硬指标兑现率</small>}
      </div>
      <div className="plot">
        {[0, 50, 100].map((v) => (
          <div className="guide" key={v} style={{ bottom: v + '%' }}>
            {!compact && <span>{v}%</span>}
          </div>
        ))}
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          {rates.map((rate, i) => {
            const prev = rates[i - 1];
            if (rate == null || prev == null) return null;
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
          return (
            <button
              key={v}
              aria-pressed={v === year}
              style={{ left: x(i) + '%' }}
              title={v + ' 年 · ' + percent(rate) + ' · 已判定 ' + s.resolved + ' 条'}
              onClick={() => selectYear(v)}
            >
              <span
                className={rate === null ? 'gap' : 'point'}
                style={{ top: y(rate ?? 0.5) + '%' }}
              >
                <b>{rate === null ? '—' : percent(rate)}</b>
              </span>
              <span className="axis">{v}</span>
            </button>
          );
        })}
      </div>
    </section>
  );
}
