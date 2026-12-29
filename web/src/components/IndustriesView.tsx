import { useState } from 'react';
import { Building2, ChevronRight, Filter, Layers } from 'lucide-react';
import {
  activeMarkets,
  filterIndustriesList,
  filterSectorsList,
  link,
  percent,
  site,
  type IndustrySortKey,
} from '../model';
import { PromiseBar } from './PromiseBar';
import {
  CopyLinkButton,
  Empty,
  RateValue,
  Segments,
  UnverifiedExplain,
  useControls,
} from './Shared';

const sortOptions: { key: IndustrySortKey; label: string }[] = [
  { key: 'hit_rate_desc', label: '兑现率高 → 低' },
  { key: 'hit_rate_asc', label: '兑现率低 → 高' },
  { key: 'numeric_rate_desc', label: '给硬数率高 → 低' },
  { key: 'directional_rate_desc', label: '纯方向占比高 → 低' },
  { key: 'company_count_desc', label: '收录家数高 → 低' },
];

export function IndustriesView() {
  const { year } = useControls();
  const insights = site.insights;
  const sectors = insights?.sectors ?? [];
  const industries = insights?.industries ?? [];
  const primaryCount = industries.filter((i) => i.sample_tier === 'primary').length;
  const marketId = activeMarkets[0]?.id ?? 'A股';

  const [level, setLevel] = useState<'industries' | 'sectors'>('industries');
  const [showAll, setShowAll] = useState(false);
  const [query, setQuery] = useState('');
  const [sortKey, setSortKey] = useState<IndustrySortKey>('hit_rate_desc');

  const visibleIndustries = filterIndustriesList(industries, { showAll, query, sortKey });
  const visibleSectors = filterSectorsList(sectors, { query, sortKey });

  const levelOptions = [
    `${industries.length} 个行业大类`,
    `${sectors.length} 个门类`,
  ];
  const currentLevelLabel = level === 'industries' ? levelOptions[0] : levelOptions[1];

  return (
    <>
      <div className="between wrap">
        <div>
          <h1>行业全景</h1>
          <p className="subtitle">
            {site.report_year_range[0]}–{site.report_year_range[1]} 年四年汇总口径 · 覆盖{' '}
            {sectors.length} 个中上协门类与 {industries.length} 个行业大类
          </p>
        </div>
        <div className="flex wrap">
          <Segments
            label="行业层级"
            options={levelOptions}
            value={currentLevelLabel}
            onChange={(label) => setLevel(label === levelOptions[0] ? 'industries' : 'sectors')}
          />
          <CopyLinkButton />
        </div>
      </div>

      <section className="card industries-controls">
        <div className="industries-bar">
          <input
            type="search"
            aria-label="筛选行业或门类"
            placeholder={level === 'industries' ? '搜索行业大类、门类或代码' : '搜索门类名称或代码'}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <div className="sort-select">
            <Filter size={15} />
            <select
              aria-label="排序方式"
              value={sortKey}
              onChange={(e) => setSortKey(e.target.value as IndustrySortKey)}
            >
              {sortOptions.map((o) => (
                <option key={o.key} value={o.key}>
                  {o.label}
                </option>
              ))}
            </select>
          </div>
          {level === 'industries' && (
            <button
              type="button"
              className={showAll ? 'primary' : ''}
              aria-pressed={showAll}
              onClick={() => setShowAll((v) => !v)}
            >
              <Layers size={15} />
              {showAll
                ? `已展开全部 ${industries.length} 大类（收起至主榜）`
                : `显示全部 ${industries.length} 大类（含单公司/暂无结论样本）`}
            </button>
          )}
        </div>

        <div className="between wrap industries-guardrail">
          <small>
            {level === 'industries' ? (
              showAll ? (
                <>
                  当前展示全部符合关键词的行业大类（共 {visibleIndustries.length} /{' '}
                  {industries.length} 个）；单公司样本与暂无到期硬目标行业已显式标注。
                </>
              ) : (
                <>
                  样本护栏：默认主榜仅展示四年已决硬目标 D ≥ 5 的行业大类（共 {primaryCount} /{' '}
                  {industries.length} 个），避免 1 家公司或极小样本造成误导。
                </>
              )
            ) : (
              <>
                展示全部 {sectors.length} 个中上协行业门类（共命中 {visibleSectors.length} 个），点击门类直达对应公司列表。
              </>
            )}
          </small>
          <UnverifiedExplain compact />
        </div>
      </section>

      {level === 'industries' ? (
        !visibleIndustries.length ? (
          <Empty
            action={
              <button
                className="primary"
                onClick={() => {
                  setQuery('');
                  setShowAll(true);
                }}
              >
                重置筛选并查看全部 {industries.length} 大类
              </button>
            }
          >
            当前筛选条件下暂无匹配的行业大类
          </Empty>
        ) : (
          <section className="card industries-table-card">
            <div className="between wrap">
              <h2>
                <Building2 />
                行业大类对比（{visibleIndustries.length}）
              </h2>
              <small>点击任意行业直达该行业公司明细</small>
            </div>
            <table className="industries-table">
              <thead>
                <tr>
                  <th>行业大类 / 所属门类</th>
                  <th>收录 / 有硬数</th>
                  <th>给硬数率</th>
                  <th>四年硬目标兑现率</th>
                  <th>纯方向占比</th>
                  <th>待核实占比</th>
                  <th>全部计划构成</th>
                </tr>
              </thead>
              <tbody>
                {visibleIndustries.map((ind) => (
                  <tr key={ind.sector_code + ind.industry_code}>
                    <td>
                      <a
                        className="industry-link"
                        href={link('market/' + marketId, year, { industry: ind.industry_name })}
                      >
                        <div className="grow">
                          <div className="industry-title">
                            <b>{ind.industry_name}</b>
                            {ind.single_company && <span className="badge">仅 1 家样本</span>}
                            {ind.sample_tier === 'no_resolved' && (
                              <span className="badge badge--muted">暂无到期硬目标</span>
                            )}
                            {ind.sample_tier === 'small' && (
                              <span className="badge badge--muted">小样本 D&lt;5</span>
                            )}
                          </div>
                          <small>
                            {ind.sector_code}
                            {ind.industry_code} · {ind.sector_name}
                          </small>
                        </div>
                        <ChevronRight size={16} />
                      </a>
                    </td>
                    <td data-title="收录 / 有硬数">
                      <b>{ind.company_count} 家</b>
                      <small>{ind.companies_with_D} 家有结论</small>
                    </td>
                    <td data-title="给硬数率">
                      <b>{percent(ind.numeric_rate)}</b>
                      <small>{ind.total_items} 条计划</small>
                    </td>
                    <td data-title="四年兑现率">
                      <RateValue rate={ind.hit_rate} h={ind.H} d={ind.D} showFraction />
                      {ind.hit_rate != null && (
                        <span className="micro-bar" aria-hidden="true">
                          <i style={{ width: Math.round(ind.hit_rate * 100) + '%' }} />
                        </span>
                      )}
                    </td>
                    <td data-title="纯方向占比">{percent(ind.directional_rate)}</td>
                    <td data-title="待核实占比">{percent(ind.unverified_rate)}</td>
                    <td data-title="计划构成">
                      <PromiseBar counts={ind.status_counts} total={ind.total_items} size="sm" />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )
      ) : !visibleSectors.length ? (
        <Empty
          action={
            <button className="primary" onClick={() => setQuery('')}>
              重置搜索词
            </button>
          }
        >
          未找到匹配的行业门类
        </Empty>
      ) : (
        <section className="card industries-table-card">
          <div className="between wrap">
            <h2>
              <Building2 />
              中上协门类对比（{visibleSectors.length}）
            </h2>
            <small>点击任意门类直达对应公司明细</small>
          </div>
          <table className="industries-table">
            <thead>
              <tr>
                <th>门类名称</th>
                <th>收录 / 有硬数</th>
                <th>给硬数率</th>
                <th>四年硬目标兑现率</th>
                <th>纯方向占比</th>
                <th>待核实占比</th>
                <th>全部计划构成</th>
              </tr>
            </thead>
            <tbody>
              {visibleSectors.map((s) => (
                <tr key={s.sector_code}>
                  <td>
                    <a
                      className="industry-link"
                      href={link('market/' + marketId, year, { sector: s.sector_name })}
                    >
                      <div className="grow">
                        <div className="industry-title">
                          <b>
                            {s.sector_code} · {s.sector_name}
                          </b>
                          {s.company_count === 1 && <span className="badge">仅 1 家样本</span>}
                          {s.D === 0 && <span className="badge badge--muted">暂无到期硬目标</span>}
                        </div>
                        <small>{s.total_items} 条四年对账记录</small>
                      </div>
                      <ChevronRight size={16} />
                    </a>
                  </td>
                  <td data-title="收录 / 有硬数">
                    <b>{s.company_count} 家</b>
                    <small>{s.companies_with_D} 家有结论</small>
                  </td>
                  <td data-title="给硬数率">
                    <b>{percent(s.numeric_rate)}</b>
                  </td>
                  <td data-title="四年兑现率">
                    <RateValue rate={s.hit_rate} h={s.H} d={s.D} showFraction />
                    {s.hit_rate != null && (
                      <span className="micro-bar" aria-hidden="true">
                        <i style={{ width: Math.round(s.hit_rate * 100) + '%' }} />
                      </span>
                    )}
                  </td>
                  <td data-title="纯方向占比">{percent(s.directional_rate)}</td>
                  <td data-title="待核实占比">{percent(s.unverified_rate)}</td>
                  <td data-title="计划构成">
                    <PromiseBar counts={s.status_counts} total={s.total_items} size="sm" />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
    </>
  );
}
