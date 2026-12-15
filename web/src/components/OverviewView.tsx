import { useState } from 'react';
import {
  ArrowUpRight,
  ChevronRight,
  Trophy,
  ArrowLeftRight,
  Globe2,
  Check,
  Plus,
  X,
} from 'lucide-react';
import {
  site,
  activeMarkets,
  boards,
  rank,
  legacy,
  companyUrl,
  ledger,
  percent,
  aggregate,
} from '../model';
import type { CompanyRecord } from '../types/report';
import { Actions, Summary, Trend, Metrics, Bar, Segments, useControls, Empty } from './Shared';

function Ranking({
  companies,
  preview = false,
}: {
  companies: CompanyRecord[];
  preview?: boolean;
}) {
  const { year } = useControls();
  const [name, setName] = useState(boards[0]);
  const board = boards.indexOf(name);
  const rows = rank(companies, year, board);
  const main = rows.filter((r) => r.stats.ranking_eligible);
  const rest = rows.filter((r) => !r.stats.ranking_eligible);
  function list(entries: typeof rows, ranked: boolean) {
    return (
      <div className="group">
        {entries.map(({ c, stats: s }) => (
          <a key={c.code} href={companyUrl(c, 'ledger', year)} className="row rank">
            {ranked && (
              <b className="position">
                {main.findIndex((r) => r.stats.hit_rate === s.hit_rate) + 1}
              </b>
            )}
            <div className="grow">
              <b>{c.name}</b>
              <small>
                {ranked
                  ? c.industry
                  : s.D
                    ? '仅有 1 项已核验'
                    : s.Q
                      ? '有数值目标待核验'
                      : '无到期数值目标'}
              </small>
            </div>
            <div className="rank-data">
              <div>
                <small>数值达标率</small>
                <b>{percent(s.hit_rate)}</b> {s.D ? `${s.H}/${s.D}` : ''}
              </div>
              <div className={(s.D ?? 0) < (s.Q ?? 0) ? 'incomplete' : ''}>
                <small>核验覆盖</small>
                <b>{s.Q ? `${s.D}/${s.Q}` : '—'}</b>
                {(s.D ?? 0) < (s.Q ?? 0) && ` 缺${(s.Q ?? 0) - (s.D ?? 0)}`}
              </div>
              <div>
                <small>数值计划占比</small>
                <b>{percent(s.numeric_plan_rate)}</b>
              </div>
            </div>
            <ChevronRight />
          </a>
        ))}
      </div>
    );
  }
  return (
    <section className="card ranking">
      <div className="between">
        <h2>
          <Trophy />
          红黑榜单 · 试行
        </h2>
        {preview && (
          <a className="more" href="#rankings">
            全部榜单
            <ChevronRight />
          </a>
        )}
      </div>
      {!site.annual[year] ? (
        <p>{legacy}，本年暂不排名。</p>
      ) : (
        <>
          <Segments options={boards} label="榜单" value={name} onChange={setName} />
          <small>至少核验 2 项数值目标才入榜，同率并列。</small>
          {main.length ? list(main, true) : <p>暂无符合门槛的公司</p>}
          {!preview && rest.length > 0 && (
            <>
              <h3>样本不足 / 无到期数值目标（不参与排名）</h3>
              {list(rest, false)}
            </>
          )}
        </>
      )}
    </section>
  );
}

export function OverviewView() {
  const { year } = useControls();
  const companies = site.companies;
  return (
    <>
      <div className="between wrap">
        <div>
          <h1>{year} 年兑现总览</h1>
          <p className="subtitle">
            {companies.length} 家公司 · {aggregate(companies, year).total} 条经营目标 · 对照{' '}
            {year - 1} 与 {year} 年报
          </p>
        </div>
        <div className="flex wrap">
          {activeMarkets.map((m) => (
            <a key={m.id} className="button primary" href={'#market/' + m.id}>
              <Globe2 />
              浏览 {m.label} 市场
              <ArrowUpRight />
            </a>
          ))}
        </div>
      </div>
      <div className="duo">
        <Summary companies={companies} />
        <Trend companies={companies} />
      </div>
      <div className="duo lower">
        <Ranking companies={companies} preview />
        <section className="card shifts">
          <div className="between">
            <h2>
              <ArrowLeftRight />
              目标变脸
            </h2>
            <small>
              {year} → {year + 1} 年计划
            </small>
          </div>
          <div className="group">
            {companies.map((c) => {
              const shift = ledger(c, year)?.target_shift;
              return (
                shift && (
                  <a key={c.code} className="row" href={companyUrl(c, 'shift', year)}>
                    <div className="grow">
                      <b>{c.name}</b> <span>{shift.topic}</span>
                      <p>{shift.summary}</p>
                    </div>
                    <ChevronRight />
                  </a>
                )
              );
            })}
          </div>
        </section>
      </div>
    </>
  );
}

export function Browse({ market }: { market?: string }) {
  const { year } = useControls();
  const [tier, setTier] = useState('全部'),
    [industry, setIndustry] = useState('全部行业'),
    [region, setRegion] = useState(market ?? '全部市场');
  const companies = site.companies.filter(
    (c) =>
      (region === '全部市场' || c.market === region) &&
      (tier === '全部' || c.cap_tier === tier) &&
      (industry === '全部行业' || c.industry === industry),
  );
  const industries = activeMarkets.find((m) => m.id === region)?.industries ?? site.industries;
  return (
    <>
      <div className="between wrap">
        <h1>{market ? market + ' 市场' : '红黑榜单'}</h1>
        {!market && (
          <Segments
            label="市场"
            options={['全部市场', ...activeMarkets.map((m) => m.id)]}
            value={region}
            onChange={(v) => {
              setRegion(v);
              setIndustry('全部行业');
            }}
          />
        )}
      </div>
      <div className="filters">
        <Segments
          label="盘口"
          value={tier}
          options={['全部', ...site.cap_tiers]}
          onChange={setTier}
        />
        <div className="flex wrap">
          <small>行业</small>
          {['全部行业', ...industries].map((i) => (
            <button
              key={i}
              className={i === industry ? 'primary' : ''}
              aria-pressed={industry === i}
              onClick={() => setIndustry(i)}
            >
              {i}
            </button>
          ))}
        </div>
      </div>
      {!companies.length ? (
        <Empty>
          当前筛选下暂无收录公司
          <button
            onClick={() => {
              setTier('全部');
              setIndustry('全部行业');
            }}
          >
            清除筛选
          </button>
        </Empty>
      ) : market ? (
        <>
          <Summary companies={companies} />
          <section className="card">
            <div className="between">
              <h2>公司列表</h2>
              <small>{companies.length} 家公司</small>
            </div>
            <div className="group">
              {companies.map((c) => {
                const s = aggregate([c], year);
                return (
                  <div className="row market" key={c.code}>
                    <a href={companyUrl(c)}>
                      <div>
                        <b>{c.name}</b>
                        <small>
                          {c.code} · {c.cap_tier} · {c.industry}
                        </small>
                      </div>
                      <Metrics stats={s} />
                      <Bar stats={s} />
                      <ChevronRight />
                    </a>
                    <Actions company={c} />
                  </div>
                );
              })}
            </div>
          </section>
        </>
      ) : (
        <Ranking companies={companies} />
      )}
    </>
  );
}

export function Compare() {
  const { year, compare, toggle } = useControls();
  const selected = compare.flatMap((code) => site.companies.filter((c) => c.code === code));
  return (
    <>
      <div>
        <h1>横向对比</h1>
        <p className="subtitle">
          选择 2–4 家公司，比较 {year} 年的经营目标。已选 {selected.length} 家
        </p>
      </div>
      <div className="flex wrap">
        {site.companies.map((c) => {
          const checked = compare.includes(c.code);
          return (
            <button
              key={c.code}
              className={checked ? 'primary' : 'button'}
              aria-pressed={checked}
              onClick={() => toggle(c.code, 'compare')}
            >
              {checked ? <Check /> : <Plus />}
              {c.name}
            </button>
          );
        })}
      </div>
      {selected.length < 2 ? (
        <Empty>再选 {2 - selected.length} 家公司开始对比</Empty>
      ) : (
        <div
          className="comparison"
          style={{ gridTemplateColumns: 'repeat(' + selected.length + ', minmax(215px,1fr))' }}
        >
          {selected.map((c) => {
            const stats = aggregate([c], year);
            return (
              <section key={c.code} className="card">
                <div className="between">
                  <a href={companyUrl(c)}>
                    <h2>
                      {c.name}
                      <ArrowUpRight />
                    </h2>
                  </a>
                  <button aria-label={'移除' + c.name} onClick={() => toggle(c.code, 'compare')}>
                    <X />
                  </button>
                </div>
                <small>
                  {c.market} · {c.cap_tier} · {c.industry}
                </small>
                <Metrics stats={stats} />
                <Bar stats={stats} size="lg" />
                <Trend companies={[c]} compact />
                <a className="more" href={companyUrl(c, 'shift', year)}>
                  目标变脸
                  <ChevronRight />
                </a>
                <p>{ledger(c, year)?.target_shift.summary}</p>
              </section>
            );
          })}
        </div>
      )}
    </>
  );
}
