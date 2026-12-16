import { Details } from './components/Loading';
import { loadDetail } from './data/store';
import { useState, useEffect, useRef, useLayoutEffect } from 'react';
import {
  PanelsTopLeft,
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
import { Browse } from './components/Browse';
import { Compare } from './components/Compare';
import { CompanyView } from './components/CompanyView';
import { Dialog } from './components/MethodologyDialog';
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
} from './model';

const nav = [
  { id: 'overview', name: '年度总览', Icon: PanelsTopLeft },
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
  function save(next: string[]) {
    // 仅替换本包可见部分，保留包外代码及超过本视图容量的旧记录。
    const preserved = [...new Set([...all, ...read()])].filter(
      (v) => !visible.includes(v) && !next.includes(v),
    );
    const merged = [...next, ...preserved];
    setAll(merged);
    try {
      localStorage.setItem(key, JSON.stringify(merged));
    } catch {
      /* 保留内存状态 */
    }
  }
  return [visible, save, all.filter((v) => !byCode.has(v)).length] as const;
}

export function App() {
  const [route, setRoute] = useState(readRoute);
  const { year } = route;
  const [recent, setRecent] = useSaved('bingduoduo.recent', 12);
  const [watch, setWatch, outsideWatch] = useSaved('bingduoduo.watch');
  const [compare, saveCompare, outsideCompare] = useSaved('bingduoduo.compare', 4);
  function setCompare(next: string[]) {
    for (const code of next)
      if (!compare.includes(code))
        void loadDetail(byCode.get(code)!).catch(() => {
          /* 对比页可重试 */
        });
    saveCompare(next);
  }
  const [dialog, setDialog] = useState<'search' | 'method' | null>(null);
  const [menu, setMenu] = useState(false);
  const [notice, setNotice] = useState('');
  const { view, company, market, tab, target } = route;
  const title = company?.name ?? market?.label ?? nav.find((n) => n.id === view)?.name;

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
  useEffect(() => {
    if (company)
      setRecent([company.code, ...recent.filter((v) => v !== company.code)].slice(0, 12));
  }, [company]);
  const origin = useRef<{ hash: string; top: number } | undefined>(undefined);
  useLayoutEffect(() => {
    if (target) return;
    const last = origin.current;
    scrollTo(0, last?.hash === location.hash ? last.top : 0);
    if (!company) origin.current = undefined;
  }, [company, view, market, year]);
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
    const [list, save] = kind === 'watch' ? [watch, setWatch] : [compare, setCompare];
    if (list.includes(code)) save(list.filter((v) => v !== code));
    else if (kind === 'compare' && list.length >= 4) setNotice('已选满 4 家，可在公司对比页替换。');
    else save([...list, code]);
  }
  const favorites = watch.slice(0, 5).map((code) => site.companies.find((c) => c.code === code)!);
  return (
    <ControlsContext.Provider
      value={{ watch, compare, year, selectYear, toggle, recent, setCompare }}
    >
      <nav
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
          <a key={id} href={link(id, year)} aria-current={view === id ? 'page' : undefined}>
            <Icon />
            {name}
            {id === 'compare' && <em>{compare.length}</em>}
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
            aria-label="导航"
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
              <b>离线精选包范围（共 {site.companies.length} 家）</b>　{site.scope}
              <small>
                包外自选 {outsideWatch} 家 · 包外对比 {outsideCompare} 家，已保留在本机
              </small>
            </div>
          )}
          {company ? (
            <Details companies={[company]}>
              {([detail]) => (
                <CompanyView
                  key={company.code + year + tab}
                  company={detail}
                  tab={tab}
                  target={tab === 'ledger' ? target : undefined}
                />
              )}
            </Details>
          ) : market || view === 'rankings' ? (
            <Browse key={market?.id ?? view} route={route} />
          ) : view === 'compare' ? (
            <Compare />
          ) : (
            <OverviewView />
          )}
        </div>
      </main>
      {dialog && <Dialog key={dialog} mode={dialog} close={() => setDialog(null)} />}
      {notice && (
        <div className="popover toast" role="status">
          {notice}
        </div>
      )}
    </ControlsContext.Provider>
  );
}
