import { useState } from 'react';
import {
  ArrowLeftRight,
  ChevronRight,
  Globe2,
  Trophy,
  Building2,
  TrendingDown,
  Layers,
  Scale,
} from 'lucide-react';
import { site, activeMarkets, byCode, companyUrl, link, percent, years } from '../model';
import type { CompanyRecord } from '../types/report';
import { RateValue, Segments, Summary, Trend, useControls } from './Shared';

function previewShifts(year: number, watch: string[]) {
  const backendShifts = site.previews[year]?.shifts ?? [];
  const fromBackend = backendShifts
    .map((s) => byCode.get(s.code))
    .filter((c): c is CompanyRecord => Boolean(c));

  if (!watch.length) return fromBackend;

  const watchedWithShift = site.companies
    .filter((c) => watch.includes(c.code) && c.shifts[year])
    .sort((a, b) => a.code.localeCompare(b.code));

  const picked = [...watchedWithShift.slice(0, 3)];
  for (const c of fromBackend) {
    if (picked.length >= Math.max(3, fromBackend.length)) break;
    if (!picked.some((p) => p.code === c.code)) picked.push(c);
  }
  return picked.slice(0, 5);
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
              <div className="shift-head">
                <b>{c.name}</b>
                <small>{c.industry_name}</small>
                <span>{shift?.topic ?? '暂无实质跨年目标对比'}</span>
              </div>
              {shift?.summary && <p>{shift.summary}</p>}
            </div>
            <ChevronRight />
          </a>
        );
      })}
    </div>
  );
}

function InsightsStrip({ year }: { year: number }) {
  const insights = site.insights;
  if (!insights) return null;

  const marketId = activeMarkets[0]?.id ?? 'A股';
  const topics = insights.topics;
  const revTopic = topics.find((t) => t.topic.includes('营收'));
  const rdTopic = topics.find((t) => t.topic.includes('研发'));
  const globalTopic = topics.find((t) => t.topic.includes('出海'));

  const multiCompanySectors = insights.sectors.filter((s) => s.company_count >= 5);
  const topNumericSector = [...multiCompanySectors].sort(
    (a, b) => (b.numeric_rate ?? 0) - (a.numeric_rate ?? 0),
  )[0];
  const topDirSector = [...multiCompanySectors].sort(
    (a, b) => (b.directional_rate ?? 0) - (a.directional_rate ?? 0),
  )[0];

  const downgrades = insights.lifetime_previews.consistent_downgrades;
  const hs300 = insights.index_tiers.find((t) => t.tier === '沪深300');
  const otherTier = insights.index_tiers.find((t) => t.tier === '其他');
  const topUnverified = insights.unverified_reasons[0];

  return (
    <section aria-label="数据洞察速览" className="insights-grid">
      {revTopic && rdTopic && (
        <a className="card insight-card" href={link('rankings', year, { period: 'lifetime' })}>
          <div className="insight-head">
            <Scale size={16} />
            <span>不同话题，立规矩的意愿差十倍</span>
          </div>
          <strong>
            营收 {percent(revTopic.numeric_rate)} 给硬数，兑现仅 {percent(revTopic.hit_rate)}
          </strong>
          <p>
            写进年报的{revTopic.topic}计划大多带具体数字，但一半以上没能达标；而{rdTopic.topic}
            （仅 {percent(rdTopic.numeric_rate)} 给硬数）
            {globalTopic ? `与${globalTopic.topic}（${percent(globalTopic.numeric_rate)} 给硬数）` : ''}
            几乎都是方向性表态。
          </p>
          <span className="insight-link">
            查看四年累计榜单 <ChevronRight size={14} />
          </span>
        </a>
      )}

      {topNumericSector && topDirSector && (
        <a className="card insight-card" href={link('industries', year)}>
          <div className="insight-head">
            <Building2 size={16} />
            <span>行业两极：硬指标派 vs 纯方向派</span>
          </div>
          <strong>
            {topNumericSector.sector_name} {percent(topNumericSector.numeric_rate)} 给硬数 ·{' '}
            {topDirSector.sector_name} {percent(topDirSector.directional_rate)} 写方向
          </strong>
          <p>
            全库 {site.summary.company_count} 家中，{insights.lifetime_previews.directional_only_count}{' '}
            家连续四年全是方向性计划、{insights.lifetime_previews.zero_numeric_count} 家零硬数值目标。
          </p>
          <span className="insight-link">
            浏览 {insights.industries.length} 大行业全景 <ChevronRight size={14} />
          </span>
        </a>
      )}

      {downgrades && (
        <a
          className="card insight-card"
          href={link('market/' + marketId, year, { mode: 'shift' })}
        >
          <div className="insight-head">
            <TrendingDown size={16} />
            <span>管理层预期风向标</span>
          </div>
          <strong>
            {downgrades.all_4_years_count} 家连续四年调降目标，{downgrades.ge_2_years_count}{' '}
            家至少两年收缩
          </strong>
          <p>
            {downgrades.all_4_years_companies
              .slice(0, 4)
              .map((c) => c.name)
              .join('、')}
            {downgrades.all_4_years_count > 4 ? '等' : ''}
            连续四年在新一年报里主动下调或收缩目标口径，是观察周期压力的直接窗口。
          </p>
          <span className="insight-link">
            查看跨年目标变化 <ChevronRight size={14} />
          </span>
        </a>
      )}

      {hs300 && otherTier && topUnverified && (
        <a className="card insight-card" href={link('rankings', year, { period: 'lifetime', view: 'low' })}>
          <div className="insight-head">
            <Layers size={16} />
            <span>大盘更稳 · 待核实 ≠ 造假</span>
          </div>
          <strong>
            沪深300 兑现率 {percent(hs300.hit_rate)}，高于其他板块 {percent(otherTier.hit_rate)}
          </strong>
          <p>
            另有大量计划标为「待核实」，其中 {percent(topUnverified.share)} 因“{topUnverified.reason}
            ”，仅代表年报未给同口径实绩，不代表失信。
          </p>
          <span className="insight-link">
            查看低兑现观察 <ChevronRight size={14} />
          </span>
        </a>
      )}
    </section>
  );
}

export function OverviewView() {
  const { year, watch } = useControls();
  const companies = site.companies;
  const industryCount =
    site.insights?.industries.length ??
    site.sectors.reduce((sum, s) => sum + s.industries.length, 0);

  const [rankPeriod, setRankPeriod] = useState<'四年累计' | '当年'>('四年累计');
  const [rankSide, setRankSide] = useState<'高兑现榜' | '低兑现观察'>('高兑现榜');

  const lifetimePreviews = site.insights?.lifetime_previews;
  const yearPreview = site.previews[year];
  const yearMeta = yearPreview?.ranking_meta;
  const changes = previewShifts(year, watch);

  // 构建左下角排名预览列表（完全消费后端预计算预览，不重写统计公式）
  const isLifetime = rankPeriod === '四年累计' && Boolean(lifetimePreviews);
  const isLow = rankSide === '低兑现观察';

  type PreviewRow = {
    code: string;
    name: string;
    industry_name: string;
    position?: number;
    hit_rate: number;
    H: number;
    D: number;
    Q: number;
    tied_count?: number;
    subline: string;
  };

  let previewRows: PreviewRow[] = [];
  let previewCaption = '';
  if (isLifetime && lifetimePreviews) {
    if (isLow) {
      previewRows = lifetimePreviews.low_delivery.slice(0, 5).map((item, idx) => ({
        code: item.code,
        name: item.name,
        industry_name: item.industry_name,
        position: idx + 1,
        hit_rate: item.hit_rate,
        H: item.H,
        D: item.D,
        Q: item.Q,
        tied_count: item.tied_count,
        subline: `未达标 ${item.missed} 项 · ${item.years_with_D} 年有结论`,
      }));
      previewCaption = `${years[0]}–${years.at(-1)} 年累计已决项 D ≥ 4 的低兑现样本 · 共 ${lifetimePreviews.ranking_eligible_count} 家符合累计入榜门槛`;
    } else {
      previewRows = lifetimePreviews.top_delivery.slice(0, 5).map((item) => ({
        code: item.code,
        name: item.name,
        industry_name: item.industry_name,
        position: item.position,
        hit_rate: item.hit_rate,
        H: item.H,
        D: item.D,
        Q: item.Q,
        tied_count: item.tied_count,
        subline: `${item.D}/${item.Q} 项有结论 · ${item.years_with_D} 年有结论`,
      }));
      const topTied = previewRows[0]?.tied_count ?? 0;
      previewCaption =
        `${years[0]}–${years.at(-1)} 年累计共 ${lifetimePreviews.ranking_eligible_count} 家入榜` +
        (topTied > 1 ? ` · 榜首共 ${topTied} 家并列` : '');
    }
  } else if (isLow && yearPreview?.ranking_low) {
    previewRows = yearPreview.ranking_low.slice(0, 5).map((item, idx) => ({
      code: item.code,
      name: item.name,
      industry_name: item.industry_name,
      position: idx + 1,
      hit_rate: item.hit_rate,
      H: item.H,
      D: item.D,
      Q: item.Q,
      tied_count: item.tied_count,
      subline: `未达标 ${item.missed} 项 · ${item.D}/${item.Q} 项有结论`,
    }));
    previewCaption =
      `${year} 年可排名 ${yearMeta?.eligible_count ?? 0} 家中` +
      (yearMeta?.zero_score_count ? ` ${yearMeta.zero_score_count} 家 0% 达标` : '存在未达标记录');
  } else {
    const highList = yearPreview?.ranking_high;
    if (highList?.length) {
      previewRows = highList.slice(0, 5).map((item) => ({
        code: item.code,
        name: item.name,
        industry_name: item.industry_name,
        position: item.position,
        hit_rate: item.hit_rate,
        H: item.H,
        D: item.D,
        Q: item.Q,
        tied_count: item.tied_count,
        subline: `${item.D}/${item.Q} 项有结论`,
      }));
    } else {
      previewRows = (yearPreview?.ranking ?? []).slice(0, 5).map(({ code, position }) => {
        const c = byCode.get(code)!;
        const s = c.stats[year];
        return {
          code: c.code,
          name: c.name,
          industry_name: c.industry_name,
          position,
          hit_rate: s?.hit_rate ?? 0,
          H: s?.H ?? 0,
          D: s?.D ?? 0,
          Q: s?.Q ?? 0,
          subline: `${s?.D ?? 0}/${s?.Q ?? 0} 项有结论`,
        };
      });
    }
    const eligible = yearMeta?.eligible_count ?? site.annual_summary[year]?.eligible_count ?? 0;
    const topTied = yearMeta?.top_tied_count ?? 0;
    previewCaption =
      `${year} 年共 ${eligible} 家符合入榜条件` +
      (topTied > 1 ? ` · 第 1 名共 ${topTied} 家并列` : '，达标率相同则并列');
  }

  return (
    <>
      <div className="between wrap hero-head">
        <div>
          <p className="masthead-meta">
            {site.summary.company_count} 家 A 股代表公司 · {site.sectors.length} 门类 {industryCount}{' '}
            行业全覆盖 · {site.summary.report_count.toLocaleString('zh-CN')} 份官方年报逐页核验
          </p>
          <h1>{year} 年经营目标完成情况</h1>
          <p className="subtitle">
            逐字对照上年年报立下的经营计划与次年年报披露的实绩，区分可核验硬目标与方向性表态
          </p>
        </div>
        <div className="flex wrap">
          <a className="button" href={link('industries', year)}>
            <Building2 size={16} />
            行业全景
          </a>
          {activeMarkets.map((m) => (
            <a key={m.id} className="button primary" href={link('market/' + m.id, year)}>
              <Globe2 size={16} />
              浏览 {m.label} 市场
            </a>
          ))}
        </div>
      </div>

      <InsightsStrip year={year} />

      <div className="duo">
        <Summary companies={companies} />
        <Trend companies={companies} />
      </div>

      <div className="duo lower">
        <section className="card ranking">
          <div className="between wrap">
            <h2>
              <Trophy />
              {rankSide}
            </h2>
            <a
              className="more"
              href={link('rankings', year, {
                period: isLifetime ? 'lifetime' : 'year',
                view: isLow ? 'low' : 'high',
              })}
            >
              查看完整榜单
              <ChevronRight size={16} />
            </a>
          </div>
          <div className="ranking-controls">
            <Segments
              label="榜单方向"
              options={['高兑现榜', '低兑现观察']}
              value={rankSide}
              onChange={(v) => setRankSide(v as '高兑现榜' | '低兑现观察')}
            />
            <Segments
              label="统计周期"
              options={['四年累计', '当年']}
              value={rankPeriod}
              onChange={(v) => setRankPeriod(v as '四年累计' | '当年')}
            />
          </div>
          <small className="subtitle">{previewCaption || '暂无公司符合排名条件'}</small>
          <div className="group">
            {previewRows.length ? (
              previewRows.map((item) => {
                const c = byCode.get(item.code);
                if (!c) return null;
                return (
                  <a key={c.code} className="row rank" href={companyUrl(c)}>
                    <b className="position">{item.position}</b>
                    <div className="grow">
                      <b>{item.name}</b>
                      <small>{item.industry_name}</small>
                    </div>
                    <div className="right">
                      <RateValue rate={item.hit_rate} h={item.H} d={item.D} showFraction />
                      <small>{item.subline}</small>
                    </div>
                    <ChevronRight />
                  </a>
                );
              })
            ) : (
              <p className="empty-inline">当前口径暂无符合条件的样本</p>
            )}
          </div>
        </section>

        <section className="card">
          <div className="between wrap">
            <h2>
              <ArrowLeftRight />
              跨年目标变化
            </h2>
            <a
              className="more"
              href={link('market/' + activeMarkets[0].id, year, { mode: 'shift' })}
            >
              查看全部
              <ChevronRight size={16} />
            </a>
          </div>
          <small className="subtitle">
            {year} → {year + 1} 年实质目标调整（已剔除纯方向占位）· 自选优先，不同行业轮换
          </small>
          {changes.length ? (
            <ShiftList companies={changes} />
          ) : (
            <p className="empty-inline">本年暂无实质跨年目标变化样本</p>
          )}
        </section>
      </div>
    </>
  );
}
