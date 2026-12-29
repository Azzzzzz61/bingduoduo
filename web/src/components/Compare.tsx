import { useState, type ReactNode } from 'react';
import { Plus, X } from 'lucide-react';
import {
  site,
  ledger,
  companyUrl,
  companyStats,
  percent,
  missing,
  conclusions,
  years,
} from '../model';
import { Details } from './Loading';
import type { CompanyDetail, CompanyRecord, LedgerStats } from '../types/report';
import { Bar, CopyLinkButton, Empty, RateValue, useControls } from './Shared';
import { Modal } from './Modal';

const SERIES_COLORS = ['#1d1d1f', '#2b8ea3', '#d97706', '#c81e1e'];

function Picker({ selected, close }: { selected: CompanyRecord[]; close: () => void }) {
  const { watch, recent, compare, setCompare } = useControls();
  const [query, setQuery] = useState('');
  const [replace, setReplace] = useState('');
  const full = selected.length === 4;
  const q = query.trim().toLowerCase();
  const priority = (c: CompanyRecord) =>
    c.code === q
      ? -1
      : watch.includes(c.code)
        ? 0
        : recent.includes(c.code)
          ? 1
          : selected.some((s) => s.industry_name === c.industry_name)
            ? 2
            : 3;
  const choices = site.companies
    .filter(
      (c) =>
        !compare.includes(c.code) &&
        [c.name, c.code, c.industry_name].some((v) => v.toLowerCase().includes(q)),
    )
    .sort(
      (a, b) =>
        priority(a) - priority(b) ||
        recent.indexOf(a.code) - recent.indexOf(b.code) ||
        a.code.localeCompare(b.code),
    );
  return (
    <Modal label="添加公司" close={close}>
      <div className="between">
        <h2>添加公司</h2>
        <button aria-label="关闭选股" onClick={close}>
          <X />
        </button>
      </div>
      {full && (
        <label>
          已选满 4 家，选择要替换的公司{' '}
          <select
            aria-label="替换公司"
            value={replace}
            onChange={(e) => setReplace(e.target.value)}
          >
            <option value="">请选择</option>
            {selected.map((c) => (
              <option value={c.code} key={c.code}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
      )}
      <input
        className="picker-input"
        type="search"
        aria-label="搜索待对比公司"
        placeholder="公司、代码或行业"
        value={query}
        onChange={(e) => setQuery(e.target.value)}
      />
      <div className="dialog-body choices" key={q}>
        {!choices.length && <p>暂无符合条件的公司</p>}
        {choices.map((c) => (
          <button
            key={c.code}
            disabled={full && !replace}
            onClick={() => {
              setCompare(
                full
                  ? compare.map((code) => (code === replace ? c.code : code))
                  : [...compare, c.code],
              );
              close();
            }}
          >
            <span>
              <b>{c.name}</b> · {c.code}
              <small>{c.industry_name}</small>
            </span>
            <small>{['自选', '最近访问', '同行业'][priority(c)]}</small>
            <Plus />
          </button>
        ))}
      </div>
    </Modal>
  );
}

function Sparkline({ company, color }: { company: CompanyRecord; color: string }) {
  const rates = years.map((y) => companyStats(company, y)?.hit_rate);
  const padL = 24;
  const padR = 12;
  const padT = 14;
  const padB = 18;
  const w = 180;
  const h = 88;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;
  const x = (i: number) => padL + (plotW * i) / Math.max(1, years.length - 1);
  const y = (r: number) => padT + plotH * (1 - r);
  const hasAny = rates.some((r) => r != null);

  return (
    <svg
      className="spark"
      viewBox={`0 0 ${w} ${h}`}
      role="img"
      aria-label={years.map((yr, i) => yr + ' 年 ' + percent(rates[i])).join('，')}
    >
      {[0, 0.5, 1].map((v) => (
        <g key={v}>
          <line
            x1={padL}
            x2={w - padR}
            y1={y(v)}
            y2={y(v)}
            stroke="rgba(60,60,67,0.16)"
            strokeDasharray="2 2"
            strokeWidth="0.8"
          />
          <text
            x={padL - 4}
            y={y(v) + 3}
            textAnchor="end"
            fontSize="7.5"
            fill="#636366"
          >
            {Math.round(v * 100)}%
          </text>
        </g>
      ))}

      {years.map((yr, i) => (
        <text
          key={yr}
          x={x(i)}
          y={h - 4}
          textAnchor="middle"
          fontSize="8"
          fill="#636366"
        >
          {yr}
        </text>
      ))}

      {!hasAny && (
        <text
          x={padL + plotW / 2}
          y={padT + plotH / 2 + 3}
          textAnchor="middle"
          fontSize="8.5"
          fill="#636366"
        >
          历年暂无可比硬目标
        </text>
      )}

      {rates.map((r, i) => {
        if (r == null) return null;
        const prev = rates[i - 1];
        const py = y(r);
        const labelY = r > 0.82 ? py + 11 : py - 6;
        return (
          <g key={years[i]}>
            {prev != null && years[i] === years[i - 1] + 1 && (
              <line
                x1={x(i - 1)}
                y1={y(prev)}
                x2={x(i)}
                y2={py}
                stroke={color}
                strokeWidth="1.8"
              />
            )}
            <circle cx={x(i)} cy={py} r="2.8" fill={color} stroke="#fff" strokeWidth="1">
              <title>
                {years[i]} 年 · {percent(r)}
              </title>
            </circle>
            <text
              x={x(i)}
              y={labelY}
              textAnchor="middle"
              fontSize="7.8"
              fontWeight="600"
              fill="#1d1d1f"
            >
              {percent(r)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

function MultiTrendChart({ selected }: { selected: CompanyDetail[] }) {
  const padL = 44;
  const padR = 24;
  const padT = 18;
  const padB = 28;
  const w = 640;
  const h = 196;
  const plotW = w - padL - padR;
  const plotH = h - padT - padB;
  const x = (i: number) => padL + (plotW * i) / Math.max(1, years.length - 1);
  const y = (r: number) => padT + plotH * (1 - r);

  const anySeries = selected.some((c) => years.some((yr) => companyStats(c, yr)?.hit_rate != null));

  return (
    <section className="card multi-chart-card">
      <div className="between wrap">
        <h2>历年达标率同图叠加</h2>
        <div className="multi-chart-legend">
          {selected.map((c, idx) => (
            <span key={c.code} className="multi-legend-item">
              <i style={{ background: SERIES_COLORS[idx % SERIES_COLORS.length] }} />
              {c.name}
            </span>
          ))}
        </div>
      </div>
      {!anySeries ? (
        <p className="subtitle">所选公司历年均无到期可比硬目标，可查看下方计划状态条对比。</p>
      ) : (
        <div className="multi-chart-wrap">
          <svg
            className="multi-chart"
            viewBox={`0 0 ${w} ${h}`}
            role="img"
            aria-label="多公司历年达标率叠加趋势图"
          >
            {[0, 0.5, 1].map((v) => (
              <g key={v}>
                <line
                  x1={padL}
                  x2={w - padR}
                  y1={y(v)}
                  y2={y(v)}
                  stroke="rgba(60,60,67,0.16)"
                  strokeDasharray="4 4"
                  strokeWidth="1"
                />
                <text
                  x={padL - 8}
                  y={y(v) + 4}
                  textAnchor="end"
                  fontSize="11"
                  fill="#636366"
                >
                  {Math.round(v * 100)}%
                </text>
              </g>
            ))}

            {years.map((yr, i) => (
              <text
                key={yr}
                x={x(i)}
                y={h - 8}
                textAnchor="middle"
                fontSize="12"
                fontWeight="500"
                fill="#48484a"
              >
                {yr}
              </text>
            ))}

            {selected.map((c, sIdx) => {
              const color = SERIES_COLORS[sIdx % SERIES_COLORS.length];
              const rates = years.map((yr) => companyStats(c, yr)?.hit_rate);
              return (
                <g key={c.code}>
                  {rates.map((r, i) => {
                    if (r == null) return null;
                    const prev = rates[i - 1];
                    return (
                      <g key={years[i]}>
                        {prev != null && years[i] === years[i - 1] + 1 && (
                          <line
                            x1={x(i - 1)}
                            y1={y(prev)}
                            x2={x(i)}
                            y2={y(r)}
                            stroke={color}
                            strokeWidth="2.4"
                          />
                        )}
                        <circle
                          cx={x(i)}
                          cy={y(r)}
                          r="4.2"
                          fill={color}
                          stroke="#fff"
                          strokeWidth="1.5"
                        >
                          <title>
                            {c.name} · {years[i]} 年 · {percent(r)}
                          </title>
                        </circle>
                      </g>
                    );
                  })}
                </g>
              );
            })}
          </svg>
        </div>
      )}
    </section>
  );
}

export function Compare() {
  const { year, compare, toggle } = useControls();
  const selected = compare
    .map((code) => site.companies.find((c) => c.code === code))
    .filter((c): c is CompanyRecord => Boolean(c));
  const [open, setOpen] = useState(false);

  return (
    <>
      <div className="between wrap">
        <div>
          <h1>公司对比</h1>
          <p className="subtitle">
            选择 2–4 家公司，并排比较 {year} 年及四年累计兑现表现。已选 {selected.length} 家
          </p>
        </div>
        <CopyLinkButton label="复制对比链接" />
      </div>

      <div className="flex wrap">
        {selected.map((c, idx) => (
          <button
            key={c.code}
            aria-label={'移除' + c.name}
            onClick={() => toggle(c.code, 'compare')}
          >
            <i
              className="compare-swatch"
              style={{ background: SERIES_COLORS[idx % SERIES_COLORS.length] }}
              aria-hidden="true"
            />
            {c.name}
            <X size={16} />
          </button>
        ))}
        <button className="primary" onClick={() => setOpen(true)}>
          <Plus />
          添加公司
        </button>
        {selected.length === 4 && <small>已选满 4 家，可在添加公司时替换</small>}
      </div>

      {open && <Picker selected={selected} close={() => setOpen(false)} />}

      <Details companies={selected}>{(details) => <Comparison selected={details} />}</Details>
    </>
  );
}

function Comparison({ selected }: { selected: CompanyDetail[] }) {
  const { year } = useControls();
  function row(title: string, render: (c: CompanyDetail, s?: LedgerStats, idx?: number) => ReactNode) {
    return (
      <tr>
        <th scope="row">{title}</th>
        {selected.map((c, idx) => (
          <td key={c.code}>{render(c, companyStats(c, year), idx)}</td>
        ))}
      </tr>
    );
  }
  return selected.length < 2 ? (
    <Empty>还需选择 {2 - selected.length} 家公司即可生成并排对比与分享链接</Empty>
  ) : (
    <>
      <MultiTrendChart selected={selected} />
      <section className="card comparison">
        <div className="comparison-scroll">
          <table>
            <tbody>
              {row('公司', (c) => (
                <a href={companyUrl(c)}>
                  <b>{c.name}</b>
                  <small>{c.code}</small>
                  <small>
                    {c.industry_name} · {c.index_tier}
                  </small>
                </a>
              ))}
              {row(`${year} 年达标率`, (_, s) =>
                s ? <RateValue rate={s.hit_rate} h={s.H} d={s.D} showFraction /> : missing,
              )}
              {row('四年累计达标率', (c) =>
                c.lifetime ? (
                  <>
                    <RateValue
                      rate={c.lifetime.hit_rate}
                      h={c.lifetime.H}
                      d={c.lifetime.D}
                      showFraction
                    />
                    <small>{c.lifetime.years_with_D} 年有结论</small>
                  </>
                ) : (
                  '—'
                ),
              )}
              {row('有结论项数', (_, s) => (s?.Q ? conclusions(s) : s ? '无到期可比项' : '—'))}
              {row('含数值占比', (_, s) => (
                <>
                  {percent(s?.numeric_plan_rate)}
                  {s && (
                    <small>
                      {s.numeric_plan_count}/{s.total}
                    </small>
                  )}
                </>
              ))}
              {row('计划完成情况', (_, s) =>
                s ? (
                  <>
                    <Bar stats={s} />
                    <small>共 {s.total} 条</small>
                  </>
                ) : (
                  '—'
                ),
              )}
              {row('历年达标率', (c, _, idx = 0) => (
                <Sparkline company={c} color={SERIES_COLORS[idx % SERIES_COLORS.length]} />
              ))}
            </tbody>
          </table>
        </div>
        <small className="comparison-footnote">
          {years[0]}–{years.at(-1)} 年 · 各图范围均为 0%–100%，缺少结论的年份留空；窄屏支持左右滑动对比
        </small>
        <details className="carry">
          <summary>目标变化（{year} → {year + 1} 年）</summary>
          <div className="group">
            {selected.map((c) => (
              <a key={c.code} className="row" href={companyUrl(c, 'shift')}>
                <div>
                  <b>{c.name}</b>
                  <p>{ledger(c, year)?.target_shift.summary ?? missing}</p>
                </div>
              </a>
            ))}
          </div>
        </details>
      </section>
    </>
  );
}
