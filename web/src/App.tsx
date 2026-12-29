import { Details } from './components/Loading';
import { loadDetail } from './data/store';
import { useState, useEffect, useRef, useLayoutEffect, useCallback } from 'react';
import {
  PanelsTopLeft,
  Building2,
  Trophy,
  Columns2,
  Globe2,
  Search,
  BookOpen,
  ChartPie,
  Menu,
  Star,
} from 'lucide-react';
import { OverviewView } from './components/OverviewView';
import { IndustriesView } from './components/IndustriesView';
import { Browse } from './components/Browse';
import { Compare } from './components/Compare';
import { CompanyView } from './components/CompanyView';
import { Dialog } from './components/MethodologyDialog';
import { ErrorBoundary } from './components/ErrorBoundary';
import { ControlsContext, Bar, Segments } from './components/Shared';
import {
  byCode,
  site,
  years,
  companyUrl,
  readRoute,
  companyStats,
  link,
  activeMarkets,
  pageTitle,
} from './model';

const nav = [
  { id: 'overview', name: '年度总览', Icon: PanelsTopLeft },
  { id: 'industries', name: '行业全景', Icon: Building2 },
  { id: 'rankings', name: '达标率排名', Icon: Trophy },
  { id: 'compare', name: '公司对比', Icon: Columns2 },
];

function useSaved(key: string, limit = Infinity) {
  function read() {
    try {
      const stored: unknown = JSON.parse(localStorage.getItem(key) ?? '[]');
      if (Array.isArray(stored))
        return [...new Set(stored)].filter((v): v is string => typeof v === 'string');
    } catch {
      /* 禁用存储时仍可在当前页面使用 */
    }
    return [];
  }
  const [all, setAll] = useState(read);
  const visible = all.filter((v) => byCode.has(v)).slice(0, limit);

  const save = useCallback(
    (updater: string[] | ((prevVisible: string[]) => string[])) => {
      setAll((prevAll) => {
        const prevVisible = prevAll.filter((v) => byCode.has(v)).slice(0, limit);
        const next = typeof updater === 'function' ? updater(prevVisible) : updater;
        const preserved = [...new Set([...prevAll, ...read()])].filter(
          (v) => !prevVisible.includes(v) && !next.includes(v),
        );
        const merged = [...next, ...preserved];
        try {
          localStorage.setItem(key, JSON.stringify(merged));
        } catch {
          /* 保留内存状态 */
        }
        return merged;
      });
    },
    [key, limit],
  );

  return [visible, save, all.filter((v) => !byCode.has(v)).length] as const;
}

export function App() {
  const [route, setRoute] = useState(readRoute);
  const { year, view, company, market, tab, target, compareCodes } = route;
  const [recent, setRecent] = useSaved('bingduoduo.recent', 12);
  const [watch, setWatch, outsideWatch] = useSaved('bingduoduo.watch');
  const [savedCompare, saveCompare, outsideCompare] = useSaved('bingduoduo.compare', 4);

  // 对比页 URL 的 codes 参数优先于 localStorage，缺省回落本机已存列表。
  const activeCompare = view === 'compare' && compareCodes !== null ? compareCodes : savedCompare;

  const setCompare = useCallback(
    (next: string[]) => {
      for (const code of next) {
        const c = byCode.get(code);
        if (c && !activeCompare.includes(code)) {
          void loadDetail(c).catch(() => {
            /* 对比页可重试 */
          });
        }
      }
      saveCompare(next);
      if (readRoute().view === 'compare') {
        const current = readRoute();
        const url = link('compare', current.year, { codes: next.join(',') });
        history.replaceState(null, '', url);
        setRoute(readRoute());
      }
    },
    [activeCompare, saveCompare],
  );

  const [dialog, setDialog] = useState<'search' | 'method' | null>(null);
  const [menu, setMenu] = useState(false);
  const [notice, setNotice] = useState('');
  const title = company?.name ?? market?.label ?? nav.find((n) => n.id === view)?.name;

  // 若进入 #compare 未携带 codes 但本机有已选对比公司，自动回写 URL 以便随时复制分享。
  useEffect(() => {
    if (view === 'compare' && compareCodes === null && savedCompare.length > 0) {
      const url = link('compare', year, { codes: savedCompare.join(',') });
      history.replaceState(null, '', url);
      setRoute(readRoute());
    }
  }, [view, compareCodes, savedCompare, year]);

  // 动态同步页面标题
  useEffect(() => {
    document.title = pageTitle(route);
  }, [route]);

  // 移动端展开侧栏时锁定背景滚动
  useEffect(() => {
    document.body.classList.toggle('nav-open', menu);
    return () => document.body.classList.remove('nav-open');
  }, [menu]);

  useEffect(() => {
    const navigate = () => {
      const next = readRoute();
      setRoute(next);
      setDialog(null);
      setMenu(false);
      setNotice('');
    };
    const keyboard = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setDialog('search');
        setMenu(false);
      }
      if (e.key === 'Escape') setMenu(false);
    };
    window.addEventListener('hashchange', navigate);
    window.addEventListener('keydown', keyboard);
    return () => {
      window.removeEventListener('hashchange', navigate);
      window.removeEventListener('keydown', keyboard);
    };
  }, []);

  // 修复原 App.tsx:100 依赖数组问题，使用函数式更新避免闭包陈旧。
  useEffect(() => {
    if (!company) return;
    setRecent((prev) => [company.code, ...prev.filter((v) => v !== company.code)].slice(0, 12));
  }, [company, setRecent]);

  const origin = useRef<{ hash: string; top: number } | undefined>(undefined);
  useLayoutEffect(() => {
    if (target) return;
    const last = origin.current;
    scrollTo(0, last?.hash === location.hash ? last.top : 0);
    if (!company) origin.current = undefined;
  }, [company, view, market, year, target]);

  useEffect(() => {
    if (!notice) return;
    const id = setTimeout(() => setNotice(''), 2800);
    return () => clearTimeout(id);
  }, [notice]);

  function selectYear(y: number) {
    if (company) location.hash = companyUrl(company, tab, y);
    else
      location.hash = link(route.path || 'overview', y, {
        ...Object.fromEntries(route.params),
        year: y,
        page: '',
      });
  }

  function toggle(code: string, kind: 'watch' | 'compare') {
    if (kind === 'watch') {
      setWatch((prev) => (prev.includes(code) ? prev.filter((v) => v !== code) : [...prev, code]));
      return;
    }
    if (activeCompare.includes(code)) {
      setCompare(activeCompare.filter((v) => v !== code));
    } else if (activeCompare.length >= 4) {
      setNotice('已选满 4 家，可在公司对比页替换。');
    } else {
      setCompare([...activeCompare, code]);
    }
  }

  const favorites = watch
    .slice(0, 5)
    .map((code) => site.companies.find((c) => c.code === code))
    .filter((c): c is NonNullable<typeof c> => Boolean(c));

  const industryCount =
    site.insights?.industries.length ??
    site.sectors.reduce((sum, s) => sum + s.industries.length, 0);

  return (
    <ControlsContext.Provider
      value={{
        watch,
        compare: activeCompare,
        year,
        selectYear,
        toggle,
        recent,
        setCompare,
        notify: setNotice,
      }}
    >
      <a className="skip-link" href="#main-content">
        跳至主内容
      </a>

      {menu && (
        <div
          className="sidebar-backdrop"
          aria-hidden="true"
          onClick={() => setMenu(false)}
        />
      )}

      <nav
        aria-label="主导航"
        className={'glass sidebar ' + (menu ? 'open' : '')}
        onClick={(e) => {
          if ((e.target as Element).closest('button,a')) setMenu(false);
        }}
      >
        <a className="brand flex" href={link('overview', year)}>
          <span>
            <ChartPie size={24} />
          </span>
          饼多多
        </a>
        <small>浏览</small>
        {nav.map(({ id, name, Icon }) => (
          <a
            key={id}
            href={
              id === 'compare' && activeCompare.length
                ? link(id, year, { codes: activeCompare.join(',') })
                : link(id, year)
            }
            aria-current={view === id ? 'page' : undefined}
          >
            <Icon />
            {name}
            {id === 'compare' && <em>{activeCompare.length}</em>}
            {id === 'industries' && <em>{industryCount}</em>}
          </a>
        ))}
        <small>市场</small>
        {activeMarkets.map((m) => (
          <a
            key={m.id}
            href={link('market/' + m.id, year)}
            aria-current={market?.id === m.id ? 'page' : undefined}
          >
            <Globe2 />
            {m.label}
            <em>{m.company_count}</em>
          </a>
        ))}
        {site.markets.some((m) => m.status === 'planned') && (
          <div className="hint">海外市场暂未开放</div>
        )}
        <small>自选公司 · {watch.length}</small>
        {!watch.length ? (
          <div className="hint">
            <Star size={16} />
            点击星标加入自选
          </div>
        ) : (
          <div className="favorites">
            {favorites.map((c) => (
              <a
                key={c.code}
                href={companyUrl(c)}
                aria-current={company === c ? 'page' : undefined}
              >
                {c.name}
                <Bar stats={companyStats(c, year)} size="xs" />
              </a>
            ))}
          </div>
        )}
        {watch.length > 0 && (
          <a className="more" href={link('market/' + activeMarkets[0].id, year, { watch: 1 })}>
            查看全部自选
          </a>
        )}
        <footer>
          巨潮资讯 · {site.summary.report_count} 份年报
          <br />
          数据截至 {site.as_of}
        </footer>
      </nav>

      <main
        id="main-content"
        tabIndex={-1}
        onClickCapture={(event) => {
          if (
            !company &&
            event.target instanceof Element &&
            event.target.closest('a[href^="#company/"]')
          )
            origin.current = { hash: location.hash || link('overview', year), top: scrollY };
        }}
      >
        <header className="glass toolbar">
          <button
            className="menu"
            aria-label="主导航菜单"
            aria-expanded={menu}
            onClick={() => setMenu(!menu)}
          >
            <Menu />
          </button>
          <b>{title}</b>
          <button className="search grow" onClick={() => setDialog('search')}>
            <Search />
            搜索<span>公司、代码、行业或目标</span>
            <kbd>⌘ K</kbd>
          </button>
          <div className="flex year-picker">
            <small>目标执行年</small>
            {years.length > 4 ? (
              <select
                aria-label="目标执行年"
                value={year}
                onChange={(e) => selectYear(+e.target.value)}
              >
                {years.map((y) => (
                  <option key={y}>{y}</option>
                ))}
              </select>
            ) : (
              <Segments
                label="目标执行年"
                value={String(year)}
                options={years.map(String)}
                onChange={(v) => selectYear(Number(v))}
              />
            )}
          </div>
          <button onClick={() => setDialog('method')}>
            <BookOpen />
            判定方法
          </button>
        </header>

        <div className="stack content">
          {site.scope && (
            <div className="package-note">
              <b>离线精选包范围（共 {site.companies.length} 家）</b>
              {'　'}
              {site.scope}
              <small>
                包外自选 {outsideWatch} 家 · 包外对比 {outsideCompare} 家，已保留在本机
              </small>
            </div>
          )}
          <ErrorBoundary>
            {company ? (
              <Details companies={[company]}>
                {([detail]) => (
                  <CompanyView
                    key={company.code}
                    company={detail}
                    tab={tab}
                    target={tab === 'ledger' ? target : undefined}
                  />
                )}
              </Details>
            ) : view === 'industries' ? (
              <IndustriesView />
            ) : market || view === 'rankings' ? (
              <Browse key={market?.id ?? view} route={route} />
            ) : view === 'compare' ? (
              <Compare />
            ) : (
              <OverviewView />
            )}
          </ErrorBoundary>
        </div>
      </main>

      {dialog && <Dialog key={dialog} mode={dialog} close={() => setDialog(null)} />}
      {notice && (
        <div className="popover toast" role="status" aria-live="polite">
          {notice}
        </div>
      )}
    </ControlsContext.Provider>
  );
}
