import { useState, useRef, useEffect } from 'react';
import { Search, X } from 'lucide-react';
import { loadTargets, useResource } from '../data/store';
import { Loading } from './Loading';
import { site, companyUrl, byCode, splitHighlight, percent } from '../model';
import { STATUS_META, STATUS_ORDER, type LedgerStatus } from '../types/report';
import { useControls, Actions } from './Shared';
import { StatusPill } from './PromiseBar';

function Mark({ text, query }: { text: string; query: string }) {
  const parts = splitHighlight(text, query);
  return (
    <>
      {parts.map((p, i) => (p.hit ? <mark key={i}>{p.text}</mark> : <span key={i}>{p.text}</span>))}
    </>
  );
}

export function Spotlight({ close }: { close: () => void }) {
  const { watch, recent, year: activeYear } = useControls();
  const [query, setQuery] = useState('');
  const q = query.trim().toLowerCase();
  const matches = (fields: string[]) => fields.some((s) => s.toLowerCase().includes(q));

  // 在线模式默认先拉当前执行年分片（省 75% 带宽），切换「全部年份」时再并发加载其余年份。
  const [yearScope, setYearScope] = useState<'current' | 'all' | number>('current');
  const [statusFilter, setStatusFilter] = useState<LedgerStatus | ''>('');
  const [active, setActive] = useState(0);
  const [companyLimit, setCompanyLimit] = useState(8);
  const [targetLimit, setTargetLimit] = useState(8);

  const input = useRef<HTMLInputElement>(null);
  const results = useRef<HTMLDivElement>(null);

  const saved = [...new Set([...watch, ...recent])];
  const companies = q
    ? site.companies
        .filter((c) =>
          matches([c.code, c.name, c.market, c.sector_name, c.industry_name, c.index_tier]),
        )
        .sort((a, b) => Number(b.code === q) - Number(a.code === q))
    : saved.map((code) => site.companies.find((c) => c.code === code)!).filter(Boolean);
  const shown = companies.slice(0, companyLimit);

  const targetYears =
    yearScope === 'all'
      ? site.execution_years
      : yearScope === 'current'
        ? [activeYear]
        : [yearScope];

  // 输入任意关键词时，命中公司也同步触发经营目标检索，不再隐藏目标。
  const resourceKey = q ? `${targetYears.join(',')}` : '';
  const result = useResource(resourceKey, () => loadTargets(targetYears), 160);

  const rawHits = q
    ? (result.data ?? [])
        .filter((i) => matches([i.metric, i.target, i.actual]))
        .map((i) => ({ i, year: i.year, c: byCode.get(i.code)! }))
        .filter((h) => Boolean(h.c))
    : [];

  const hitStatusCounts = STATUS_ORDER.reduce(
    (acc, s) => {
      acc[s] = 0;
      return acc;
    },
    {} as Record<LedgerStatus, number>,
  );
  for (const h of rawHits) hitStatusCounts[h.i.status] = (hitStatusCounts[h.i.status] ?? 0) + 1;

  const hits = statusFilter ? rawHits.filter((h) => h.i.status === statusFilter) : rawHits;
  const targets = hits.slice(0, targetLimit);
  const total = shown.length + targets.length;

  useEffect(() => {
    results.current?.querySelectorAll('a')[active]?.scrollIntoView({ block: 'nearest' });
  }, [active, q, companyLimit, targetLimit, yearScope, statusFilter]);

  return (
    <>
      <div className="flex">
        <Search />
        <input
          ref={input}
          autoFocus
          className="grow"
          placeholder="搜索公司、代码、行业或经营目标（如 AI、营收、出海）"
          value={query}
          aria-label="全局搜索"
          onChange={(e) => {
            setQuery(e.target.value);
            setCompanyLimit(8);
            setTargetLimit(8);
            setStatusFilter('');
            setActive(0);
          }}
          onKeyDown={(e) => {
            if (e.nativeEvent.isComposing || !total) return;
            if (e.key === 'Enter') results.current?.querySelectorAll('a')[active]?.click();
            if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
              e.preventDefault();
              setActive((active + (e.key === 'ArrowDown' ? 1 : -1) + total) % total);
            }
          }}
        />
        <button onClick={close} aria-label="关闭搜索">
          <X />
        </button>
      </div>

      {q && (
        <div className="spotlight-controls">
          <div className="spotlight-chips" role="group" aria-label="目标检索年份">
            <button
              type="button"
              className="chip"
              aria-pressed={yearScope === 'current'}
              onClick={() => {
                setYearScope('current');
                setTargetLimit(8);
              }}
            >
              {activeYear} 年
            </button>
            <button
              type="button"
              className="chip"
              aria-pressed={yearScope === 'all'}
              onClick={() => {
                setYearScope('all');
                setTargetLimit(8);
              }}
            >
              全部年份（{site.execution_years.at(-1)}–{site.execution_years[0]}）
            </button>
            {site.execution_years
              .filter((y) => y !== activeYear)
              .map((y) => (
                <button
                  type="button"
                  key={y}
                  className="chip"
                  aria-pressed={yearScope === y}
                  onClick={() => {
                    setYearScope(y);
                    setTargetLimit(8);
                  }}
                >
                  {y} 年
                </button>
              ))}
          </div>

          {rawHits.length > 0 && (
            <div className="spotlight-summary">
              <span>
                命中 <b>{rawHits.length}</b> 条经营目标
                {hitStatusCounts['达标'] > 0 && ` · 达标 ${hitStatusCounts['达标']}`}
                {hitStatusCounts['未达标'] > 0 && ` · 未达标 ${hitStatusCounts['未达标']}`}
                {hitStatusCounts['方向性'] > 0 &&
                  ` · 方向性 ${hitStatusCounts['方向性']}（${percent(hitStatusCounts['方向性'] / rawHits.length)}）`}
                {hitStatusCounts['待核实'] > 0 && ` · 待核实 ${hitStatusCounts['待核实']}`}
              </span>
              <div className="spotlight-chips" role="group" aria-label="按状态筛选目标">
                <button
                  type="button"
                  className="chip"
                  aria-pressed={statusFilter === ''}
                  onClick={() => setStatusFilter('')}
                >
                  全部 {rawHits.length}
                </button>
                {STATUS_ORDER.filter((s) => hitStatusCounts[s] > 0).map((s) => (
                  <button
                    type="button"
                    key={s}
                    className="chip"
                    aria-pressed={statusFilter === s}
                    onClick={() => setStatusFilter(statusFilter === s ? '' : s)}
                  >
                    {STATUS_META[s].label} {hitStatusCounts[s]}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      <div ref={results} className="dialog-body results" key={q + String(yearScope) + statusFilter}>
        {!!companies.length && (
          <small>
            {q ? '公司' : '自选公司与最近访问'} · {companies.length}
          </small>
        )}
        {shown.map((c, i) => (
          <div className="row" key={c.code}>
            <a className="grow" aria-current={active === i} href={companyUrl(c)} onClick={close}>
              <b>
                <Mark text={c.name} query={query} />
              </b>
              <small>
                <Mark text={c.code} query={query} /> · {c.market} ·{' '}
                <Mark text={c.industry_name} query={query} />
              </small>
            </a>
            <Actions company={c} />
          </div>
        ))}
        {shown.length < companies.length && (
          <button
            className="load-more-btn"
            onClick={() => {
              setCompanyLimit((n) => n + 20);
              input.current?.focus({ preventScroll: true });
            }}
          >
            显示更多公司（剩余 {companies.length - shown.length} 家）
          </button>
        )}

        {q && !result.data && <Loading {...result} />}

        {!!hits.length && (
          <small>
            经营目标 · {hits.length} 条
            {yearScope === 'current' && '（仅当前执行年，可上方切「全部年份」）'}
          </small>
        )}
        {targets.map(({ c, i, year }, index) => (
          <a
            aria-current={active === shown.length + index}
            key={c.code + year + i.id}
            className="row"
            href={companyUrl(c, 'ledger', year, i.id)}
            onClick={close}
          >
            <div className="grow">
              <small>
                {c.name} · {year} 年
              </small>
              <b>
                <Mark text={i.metric} query={query} />
              </b>
              <p>
                <Mark text={matches([i.metric, i.target]) ? i.target : i.actual} query={query} />
              </p>
            </div>
            <StatusPill status={i.status} />
          </a>
        ))}
        {targets.length < hits.length && (
          <button
            className="load-more-btn"
            onClick={() => {
              setTargetLimit((n) => n + 20);
              input.current?.focus({ preventScroll: true });
            }}
          >
            显示更多目标（剩余 {hits.length - targets.length} 条）
          </button>
        )}

        {q && result.data && !hits.length && companies.length > 0 && (
          <p className="empty-inline">
            {yearScope === 'current'
              ? `${activeYear} 年未找到相关经营目标，可点击上方「全部年份」跨四年搜索。`
              : '未找到相关经营目标'}
          </p>
        )}

        {(!q || result.data) && !companies.length && !hits.length && (
          <p className="empty">
            {q
              ? yearScope === 'current'
                ? `未在公司名录和 ${activeYear} 年目标中找到相关内容，可尝试切换到「全部年份」。`
                : '未找到相关内容，可按代码或关键词搜索。'
              : '暂无自选公司或最近访问记录'}
          </p>
        )}
      </div>

      <div className="search-shortcuts">
        <span>↑ ↓ 选择</span>
        <span>
          <kbd>Enter</kbd> 打开所选结果
        </span>
        <span>
          <kbd>Esc</kbd> 关闭
        </span>
      </div>
    </>
  );
}
