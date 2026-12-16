import { ArrowLeftRight, ChevronRight, Globe2, Trophy } from 'lucide-react';
import { site, activeMarkets, byCode, companyUrl, link, percent } from '../model';
import type { CompanyRecord } from '../types/report';
import { Summary, Trend, useControls } from './Shared';

function previewShifts(year: number, watch: string[]) {
  if (!watch.length) return site.previews[year].shifts.map((s) => byCode.get(s.code)!);
  const sorted = site.companies
    .filter((c) => c.shifts[year])
    .sort((a, b) => a.code.localeCompare(b.code));
  const selected = sorted.filter((c) => watch.includes(c.code)).slice(0, 3);
  const groups = new Map<string, CompanyRecord[]>();
  for (const c of sorted) {
    if (watch.includes(c.code)) continue;
    if (!groups.has(c.industry_name)) groups.set(c.industry_name, []);
    groups.get(c.industry_name)!.push(c);
  }
  for (let round = 0; round < 3 && selected.length < 3; round++) {
    for (const group of groups.values()) {
      if (group[round]) selected.push(group[round]);
      if (selected.length === 3) break;
    }
  }
  return selected;
}
export function ShiftList({ companies }: { companies: CompanyRecord[] }) {
  const { year } = useControls();
  return (
    <div className="group shifts">
      {companies.map((c) => {
        const shift = c.shifts[year];
        return (
          <a key={c.code} className="row" href={companyUrl(c, 'shift', year)}>
            <div className="grow">
              <b>{c.name}</b> <span>{shift?.topic ?? '暂无可比较的两年计划'}</span>
              <p>{shift?.summary}</p>
            </div>
            <ChevronRight />
          </a>
        );
      })}
    </div>
  );
}
export function OverviewView() {
  const { year, watch } = useControls();
  const companies = site.companies;
  const rows = site.previews[year].ranking.map(({ code, position }) => {
    const c = byCode.get(code)!;
    return { c, position, s: c.stats[year] };
  });
  const eligible = site.annual_summary[year].eligible_count ?? 0;
  const changes = previewShifts(year, watch);
  return (
    <>
      <div className="between wrap">
        <div>
          <h1>{year} 年经营目标完成情况</h1>
          <p className="subtitle">根据上年年报中的计划和当年年报中的结果核对</p>
        </div>
        {activeMarkets.map((m) => (
          <a key={m.id} className="button primary" href={link('market/' + m.id, year)}>
            <Globe2 />
            浏览 {m.label} 市场
          </a>
        ))}
      </div>
      <div className="duo">
        <Summary companies={companies} />
        <Trend companies={companies} />
      </div>
      <div className="duo lower">
        <section className="card ranking">
          <div className="between wrap">
            <h2>
              <Trophy />
              达标率排名
            </h2>
            <a className="more" href={link('rankings', year)}>
              查看完整排名
              <ChevronRight />
            </a>
          </div>
          <small className="subtitle">
            {rows.length
              ? '展示前 ' +
                Math.min(5, rows.length) +
                ' 家，共 ' +
                eligible +
                ' 家符合条件，达标率相同则并列'
              : '暂无公司符合排名条件'}
          </small>
          <div className="group">
            {rows.slice(0, 5).map(({ c, position, s }) => (
              <a key={c.code} className="row rank" href={companyUrl(c)}>
                <b className="position">{position}</b>
                <div className="grow">
                  <b>{c.name}</b>
                  <small>{c.industry_name}</small>
                </div>
                <div className="right">
                  <b>{percent(s?.hit_rate)}</b>　{s?.H}/{s?.D}
                  <small>
                    {s?.D}/{s?.Q} 项有结论
                  </small>
                </div>
                <ChevronRight />
              </a>
            ))}
          </div>
        </section>
        <section className="card">
          <div className="between wrap">
            <h2>
              <ArrowLeftRight />
              目标变化
            </h2>
            <a
              className="more"
              href={link('market/' + activeMarkets[0].id, year, { mode: 'shift' })}
            >
              查看全部
              <ChevronRight />
            </a>
          </div>
          <small className="subtitle">
            {year} → {year + 1} 年计划 · 自选公司优先，其余按行业轮换
          </small>
          {changes.length ? <ShiftList companies={changes} /> : <p>暂无可比较的两年计划</p>}
        </section>
      </div>
    </>
  );
}
