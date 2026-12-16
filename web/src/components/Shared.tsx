import { useState, createContext, useContext, type ReactNode } from 'react';
import { Star, Check, Plus, ChartSpline, ChartPie, SearchX } from 'lucide-react';
import { companyStats, groupStats, conclusions, missing, percent, years } from '../model';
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

export function Empty({ children }: { children: ReactNode }) {
  return (
    <section className="card empty">
      <SearchX size={30} />
      {children}
    </section>
  );
}

export function Bar({ stats: s, size }: { stats?: LedgerStats; size?: 'xs' | 'sm' | 'lg' }) {
  if (!s) return null;
  return <PromiseBar counts={s.status_counts} total={s.total} size={size} />;
}

type Scope =
  { company: CompanyRecord; companies?: never } | { companies: CompanyRecord[]; company?: never };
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
      <div className="metrics">
        <div>
          <span>{group ? '公司平均达标率' : '数值目标达标率'}</span>
          <strong>{percent(group ? s.equal_weight_rate : s.hit_rate)}</strong>
          {group ? (
            <small>
              {s.company_count} 家中 {s.covered_companies} 家参与计算
            </small>
          ) : (
            !!s.D && (
              <small>
                {s.D} 项有结论，其中 {s.H} 项达标
              </small>
            )
          )}
        </div>
        <div>
          <span>含数值目标的计划占比</span>
          <strong>{percent(s.numeric_plan_rate)}</strong>
          <small>
            {s.total} 条计划中 {s.numeric_plan_count} 条有数值目标
          </small>
        </div>
      </div>
      {group && !!s.D && (
        <p>
          按目标合计：{s.D} 项有结论中 {s.H} 项达标（{percent(s.hit_rate)}）
        </p>
      )}
      <small>{s.Q ? conclusions(s) : '本年没有到期且可比较的数值目标'}</small>
      <div className="between wrap distribution">
        <b>计划完成情况</b>
        <small>按全部 {s.total} 条计划统计</small>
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
    </section>
  );
}
export function Trend(props: Scope) {
  const { year, selectYear } = useControls();
  const series = years.map((y) => statsFor(props, y));
  const [mode, setMode] = useState('达标率');
  const group = !!props.companies;
  const rates = series.map((s) => (group ? s?.equal_weight_rate : s?.hit_rate));
  const x = (i: number) => (100 * i) / Math.max(1, years.length - 1);
  const y = (v: number) => 100 - 100 * v;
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
              return (
                <button
                  key={v}
                  aria-pressed={v === year}
                  style={{ left: x(i) + '%' }}
                  title={v + ' 年 · ' + percent(rate) + ' · ' + note}
                  onClick={() => selectYear(v)}
                >
                  {rate != null && (
                    <span className="point" style={{ top: y(rate) + '%' }}>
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
        series.map((s, i) => (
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
        ))
      )}
    </section>
  );
}
