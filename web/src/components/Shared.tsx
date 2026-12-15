import { useState, createContext, useContext, type ReactNode } from 'react';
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
  const group = s.company_count != null;
  return (
    <div className="metrics">
      <div>
        <span>数值达标率{group && ' · 公司等权'}</span>
        <strong>{percent(group ? s.equal_weight_rate : s.hit_rate)}</strong>
        {group && (
          <small>
            覆盖 {s.covered_companies} / {s.company_count} 家公司
          </small>
        )}
        <small>
          {s.D
            ? group
              ? `合计 ${s.H} / ${s.D}（${percent(s.hit_rate)}）`
              : `已达标 ${s.H} / 已核验 ${s.D}`
            : s.Q
              ? '有目标待核验'
              : '无到期数值目标'}
          {!!s.Q && (
            <>
              {' '}
              <span className="coverage">核验覆盖 {s.D}/{s.Q}</span>
            </>
          )}
        </small>
      </div>
      <div>
        <span>数值计划占比</span>
        <strong>{percent(s.numeric_plan_rate)}</strong>
        <small className="numeric-count">
          {s.numeric_plan_count} 数值 / {s.total} 条计划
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
          收录计划结构
        </h2>
        <small>共 {s.total} 条计划</small>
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
  const [mode, setMode] = useState('达标率');
  const group = companies.length !== 1;
  const rates = series.map((s) => (group ? s.equal_weight_rate : s.hit_rate));
  const x = (i: number) => (100 * i) / Math.max(1, years.length - 1);
  const y = (v: number) => 100 - 100 * v;
  return (
    <section className={compact ? 'compact' : 'card trend'}>
      <div className="between wrap">
        <h2>
          <ChartSpline />
          {mode === '达标率' ? '兑现趋势' : '历年计划分布'}
        </h2>
        {!compact && (
          <Segments
            options={['达标率', '计划分布']}
            label="历年视角"
            value={mode}
            onChange={setMode}
          />
        )}
      </div>
      {mode === '达标率' ? (
        <>
          {!compact && (
            <small className="plot-label">
              数值达标率 · {group ? '公司等权' : '已达标 / 已核验'} · 点击切换年份
            </small>
          )}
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
              const note = group
                ? `覆盖 ${s.covered_companies} 家`
                : s.D
                  ? `${s.H}/${s.D}`
                  : s.Q
                    ? '待核验'
                    : '无样本';
              return (
                <button
                  key={v}
                  aria-pressed={v === year}
                  style={{ left: x(i) + '%' }}
                  title={v + ' 年 · ' + percent(rate) + ' · ' + note}
                  onClick={() => selectYear(v)}
                >
                  <span
                    className={rate == null ? 'gap' : 'point'}
                    style={{ top: y(rate ?? 0.5) + '%' }}
                  >
                    <b>{rate == null ? '—' : percent(rate)}</b>
                  </span>
                  <span className="axis">{v}</span>
                  {!compact && <small className="plot-note">{note}</small>}
                </button>
              );
            })}
          </div>
        </>
      ) : (
        series.map((s, i) => (
          <button
            className="year-line"
            key={years[i]}
            aria-pressed={years[i] === year}
            onClick={() => selectYear(years[i])}
          >
            <b>{years[i]}</b>
            <Bar stats={s} />
            <small>{s.total} 条</small>
          </button>
        ))
      )}
    </section>
  );
}
