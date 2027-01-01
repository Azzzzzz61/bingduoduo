import { describe, it, expect, beforeAll } from 'vitest';
import manifestJson from '../../public/data/manifest.json';
import directoryJson from '../../public/data/directory.json';
import {
  initialize,
  parseHash,
  pageTitle,
  companyLifetimeRows,
  companyRows,
  filterIndustriesList,
  filterSectorsList,
  splitHighlight,
  splitNumericHighlight,
  rateTone,
  site,
} from '../model';
import type { CompanyRecord, SiteData } from '../types/report';

const realSiteData: SiteData = {
  ...(manifestJson as unknown as Omit<SiteData, 'companies'>),
  companies: directoryJson as unknown as CompanyRecord[],
};

beforeAll(() => {
  initialize(realSiteData);
});

describe('manifest & directory 真实契约兼容性', () => {
  it('完整加载 280 家公司、19 门类、83 行业大类与 insights 聚合块', () => {
    expect(site.companies.length).toBe(site.summary.company_count);
    expect(site.companies.length).toBeGreaterThanOrEqual(280);
    expect(site.insights).toBeDefined();
    expect(site.insights!.sectors.length).toBe(19);
    expect(site.insights!.industries.length).toBe(83);
    expect(site.insights!.index_tiers.length).toBe(4);
    expect(site.insights!.topics.length).toBe(10);
    expect(site.insights!.unverified_reasons.length).toBe(4);
  });

  it('每家公司均具备完整的 lifetime 字段且状态计数守恒', () => {
    for (const c of site.companies) {
      expect(c.lifetime).toBeDefined();
      const lt = c.lifetime!;
      const sumStatus = Object.values(lt.status_counts).reduce((a, b) => a + b, 0);
      expect(sumStatus).toBe(lt.total_items);
      expect(lt.D).toBeLessThanOrEqual(lt.Q);
      expect(lt.H).toBeLessThanOrEqual(lt.D);
    }
  });

  it('首页各年 previews.shifts 不包含纯方向性占位文案', () => {
    for (const y of site.execution_years) {
      const shifts = site.previews[y]?.shifts ?? [];
      for (const s of shifts) {
        expect(s.topic).not.toBe('方向性计划');
      }
    }
  });
});

describe('深链路由解析与动态页面标题', () => {
  it('解析 #compare?codes=603993,601088,000002&year=2025 并去重校验', () => {
    const r = parseHash('#compare?codes=603993,601088,000002,603993,INVALID&year=2025');
    expect(r.view).toBe('compare');
    expect(r.year).toBe(2025);
    expect(r.compareCodes).toEqual(['603993', '601088', '000002']);
    expect(pageTitle(r)).toBe('公司对比 · 饼多多');
  });

  it('对比深链最多截取 4 家有效公司', () => {
    const r = parseHash('#compare?codes=603993,601088,000002,600048,601658&year=2025');
    expect(r.compareCodes).toEqual(['603993', '601088', '000002', '600048']);
  });

  it('解析 #industries 视图并生成含真实大类数的标题', () => {
    const r = parseHash('#industries?year=2024');
    expect(r.view).toBe('industries');
    expect(r.year).toBe(2024);
    expect(pageTitle(r)).toBe('行业全景（83 大类）· 饼多多');
  });

  it('解析 #company/{code}/ledger/{target} 及来自 #industries 的返回上下文', () => {
    const r = parseHash(
      '#company/601088/ledger/601088-2025-01?year=2025&back=%23industries%3Fyear%3D2025',
    );
    expect(r.view).toBe('company');
    expect(r.company?.code).toBe('601088');
    expect(r.tab).toBe('ledger');
    expect(r.target).toBe('601088-2025-01');
    expect(r.back).toBe('#industries?year=2025');
    expect(pageTitle(r)).toBe('中国神华 (601088) · 饼多多');
  });

  it('解析 #market/A股 携带 sector 参数', () => {
    const r = parseHash('#market/A%E8%82%A1?sector=%E9%87%87%E7%9F%BF%E4%B8%9A&year=2025');
    expect(r.view).toBe('market');
    expect(r.market?.id).toBe('A股');
    expect(r.params.get('sector')).toBe('采矿业');
    expect(pageTitle(r)).toBe('A股 市场 · 饼多多');
  });
});

describe('四年累计与单年榜单排序、入榜门槛', () => {
  it('四年累计高兑现榜入榜家数与 manifest.insights.lifetime_previews 精确一致', () => {
    const { rows } = companyLifetimeRows(site.companies, 'hit_rate', true, 'high');
    expect(rows.length).toBe(site.insights!.lifetime_previews.ranking_eligible_count);
    // 榜首应为 100% 达标且同分并列第 1
    expect(rows[0].position).toBe(1);
    expect(rows[0].lt?.hit_rate).toBe(1);
    const tiedFirst = rows.filter((r) => r.position === 1);
    expect(tiedFirst.length).toBeGreaterThan(1);
  });

  it('四年累计低兑现观察按达标率升序、未达标项数降序排列', () => {
    const { rows } = companyLifetimeRows(site.companies, 'hit_rate', false, 'low');
    expect(rows.length).toBeGreaterThan(0);
    for (let i = 1; i < rows.length; i++) {
      expect(rows[i].lt!.hit_rate!).toBeGreaterThanOrEqual(rows[i - 1].lt!.hit_rate!);
    }
    expect(rows[0].lt!.D).toBeGreaterThan(rows[0].lt!.H);
  });

  it('四年累计纯方向观察家数与 directional_only_count 精确一致', () => {
    const { rows } = companyLifetimeRows(site.companies, 'hit_rate', true, 'directional');
    expect(rows.length).toBe(site.insights!.lifetime_previews.directional_only_count);
    for (const r of rows) {
      expect(r.lt?.archetype).toBe('directional_only');
    }
  });

  it('单年低兑现观察与纯方向观察正确过滤', () => {
    const low2025 = companyRows(site.companies, 2025, 'hit_rate', false, true, 'low');
    expect(low2025.rows.length).toBeGreaterThan(0);
    for (const r of low2025.rows) {
      expect(r.s?.ranking_eligible).toBe(true);
      expect((r.s?.D ?? 0) > (r.s?.H ?? 0)).toBe(true);
    }

    const dir2025 = companyRows(site.companies, 2025, 'hit_rate', true, true, 'directional');
    expect(dir2025.rows.length).toBeGreaterThan(0);
    for (const r of dir2025.rows) {
      expect(r.s?.status_counts['方向性']).toBe(r.s?.total);
    }
  });
});

describe('行业全景样本护栏过滤与排序', () => {
  it('默认仅返回 sample_tier === primary（D >= 5）的行业大类', () => {
    const industries = site.insights!.industries;
    const primary = filterIndustriesList(industries, {
      showAll: false,
      query: '',
      sortKey: 'hit_rate_desc',
    });
    expect(primary.length).toBeGreaterThan(0);
    expect(primary.length).toBeLessThan(industries.length);
    for (const ind of primary) {
      expect(ind.sample_tier).toBe('primary');
      expect(ind.D).toBeGreaterThanOrEqual(5);
    }
  });

  it('开启 showAll 返回全部 83 大类，且空兑现率始终排在最后', () => {
    const industries = site.insights!.industries;
    const asc = filterIndustriesList(industries, {
      showAll: true,
      query: '',
      sortKey: 'hit_rate_asc',
    });
    expect(asc.length).toBe(83);
    const firstNullIdx = asc.findIndex((i) => i.hit_rate == null);
    expect(firstNullIdx).toBeGreaterThan(0);
    for (let i = firstNullIdx; i < asc.length; i++) {
      expect(asc[i].hit_rate).toBeNull();
    }
  });

  it('关键词过滤支持行业名称、门类名称与代码', () => {
    const byName = filterIndustriesList(site.insights!.industries, {
      showAll: true,
      query: '房地产',
      sortKey: 'hit_rate_desc',
    });
    expect(byName.some((i) => i.industry_name.includes('房地产'))).toBe(true);

    const sectors = filterSectorsList(site.insights!.sectors, {
      query: '采矿',
      sortKey: 'numeric_rate_desc',
    });
    expect(sectors.length).toBe(1);
    expect(sectors[0].sector_code).toBe('B');
  });
});

describe('文本高亮与语义色调边界测试', () => {
  it('splitHighlight 处理大小写不敏感、多次命中与正则特殊字符', () => {
    const segs = splitHighlight('推进AI大模型与ai算力建设', 'ai');
    expect(segs.filter((s) => s.hit).map((s) => s.text)).toEqual(['AI', 'ai']);

    const special = splitHighlight('预算(A+B)*[100]元', '(a+b)*');
    expect(special.some((s) => s.hit && s.text === '(A+B)*')).toBe(true);

    expect(splitHighlight('原文不变', '   ')).toEqual([{ text: '原文不变', hit: false }]);
    expect(splitHighlight('', 'AI')).toEqual([{ text: '', hit: false }]);
  });

  it('splitNumericHighlight 精准唯一匹配数值与单位并规避歧义', () => {
    const ok = splitNumericHighlight(
      '力争全年实现营业收入 1,250 亿元。',
      {
        kind: 'scale',
        operator: '>=',
        target_value: 1250,
        unit: '亿元',
        actual_value: 1300,
        is_approx: false,
        is_expired: true,
      },
      false,
    );
    expect(ok.filter((s) => s.hit).map((s) => s.text)).toEqual(['1,250']);

    // 重复出现两次同数值时不高亮
    const dup = splitNumericHighlight(
      '目标 50 亿元，上半年已达 50 亿元。',
      {
        kind: 'scale',
        operator: '>=',
        target_value: 50,
        unit: '亿元',
        actual_value: 50,
        is_approx: false,
        is_expired: true,
      },
      false,
    );
    expect(dup.every((s) => !s.hit)).toBe(true);

    // 单位为「个」时不能误匹配「个百分点」
    const pctPt = splitNumericHighlight(
      '毛利率提升 2 个百分点，新增网点 2 个。',
      {
        kind: 'scale',
        operator: '>=',
        target_value: 2,
        unit: '个',
        actual_value: 2,
        is_approx: false,
        is_expired: true,
      },
      false,
    );
    expect(pctPt.filter((s) => s.hit).map((s) => s.text)).toEqual(['2']);
    expect(pctPt[0].text).toContain('2 个百分点');
  });

  it('rateTone 映射语义色调边界', () => {
    expect(rateTone(null)).toBe('neutral');
    expect(rateTone(1)).toBe('reached');
    expect(rateTone(0.75)).toBe('reached');
    expect(rateTone(0.5)).toBe('partial');
    expect(rateTone(0.39)).toBe('missed');
    expect(rateTone(0)).toBe('missed');
  });
});
