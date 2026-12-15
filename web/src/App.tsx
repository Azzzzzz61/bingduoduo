import { useState, useEffect } from 'react';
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
import { OverviewView, Browse, Compare } from './components/OverviewView';
import { CompanyView } from './components/CompanyView';
import { Dialog } from './components/MethodologyDialog';
import { ControlsContext, Bar, Segments } from './components/Shared';
import { site, years, companyUrl, readRoute, aggregate } from './model';

const nav = [
  { id: 'overview', name: '发现总览', Icon: PanelsTopLeft },
  { id: 'rankings', name: '红黑榜单', Icon: Trophy },
  { id: 'compare', name: '横向对比', Icon: Columns2 },
];

function useSaved(key: string, limit = Infinity) {
  const [codes, setCodes] = useState<string[]>(() => {
    try {
      const stored: unknown = JSON.parse(localStorage.getItem(key) ?? '[]');
      if (Array.isArray(stored))
        return [...new Set(stored)]
          .filter((v) => site.companies.some((c) => c.code === v))
          .slice(0, limit);
    } catch {
      /* 禁用存储时仍可在当前页面使用 */
    }
    return [];
  });
  useEffect(() => {
    try {
      localStorage.setItem(key, JSON.stringify(codes));
    } catch {
      /* 保留内存状态 */
    }
  }, [codes, key]);
  return [codes, setCodes] as const;
}

export function App() {
  const [route, setRoute] = useState(readRoute);
  const [year, setYear] = useState(route.year ?? site.execution_years[0]);
  const [watch, setWatch] = useSaved('bingduoduo.watch');
  const [compare, setCompare] = useSaved('bingduoduo.compare', 4);
  const [dialog, setDialog] = useState<'search' | 'method' | null>(null);
  const [menu, setMenu] = useState(false);
  const [notice, setNotice] = useState('');
  const { view, company, market, tab, target } = route;
  const title = company?.name ?? market?.label ?? nav.find((n) => n.id === view)?.name;

  useEffect(() => {
    const navigate = () => {
      const next = readRoute();
      setRoute(next);
      if (next.year) setYear(next.year);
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
    if (!target) scrollTo(0, 0);
  }, [company, view, market, year]);
  useEffect(() => {
    if (!notice) return;
    const id = setTimeout(() => setNotice(''), 2800);
    return () => clearTimeout(id);
  }, [notice]);
  function selectYear(y: number) {
    if (company) location.hash = companyUrl(company, tab, y);
    else setYear(y);
  }
  function toggle(code: string, kind: 'watch' | 'compare') {
    const [list, save] = kind === 'watch' ? [watch, setWatch] : [compare, setCompare];
    if (list.includes(code)) save(list.filter((v) => v !== code));
    else if (kind === 'compare' && list.length >= 4) setNotice('最多对比 4 家公司，请先移除一家。');
    else save([...list, code]);
  }
  const favorites = site.companies.filter((c) => watch.includes(c.code));
  return (
    <ControlsContext.Provider value={{ watch, compare, year, selectYear, toggle }}>
      <nav
        className={'glass sidebar ' + (menu ? 'open' : '')}
        onClick={(e) => {
          if ((e.target as Element).closest('button,a')) setMenu(false);
        }}
      >
        <a className="brand flex" href="#overview">
          <span>
            <ChartPie size={24} />
          </span>
          饼多多
        </a>
        <small>探索</small>
        {nav.map(({ id, name, Icon }) => (
          <a key={id} href={'#' + id} aria-current={view === id ? 'page' : undefined}>
            <Icon />
            {name}
            {id === 'compare' && <em>{compare.length}</em>}
          </a>
        ))}
        <small>全球市场</small>
        {site.markets.map((m) =>
          m.status === 'active' ? (
            <a
              key={m.id}
              href={'#market/' + m.id}
              aria-current={market?.id === m.id ? 'page' : undefined}
            >
              <Globe2 />
              {m.label}
              <em>{m.company_count}</em>
            </a>
          ) : (
            <button
              key={m.id}
              onClick={() => setNotice(m.label + ' 正在筹备，年报核验完成后开放。')}
            >
              <Globe2 />
              {m.label}
              <small>筹备中</small>
            </button>
          ),
        )}
        <small>我的自选 · {watch.length}</small>
        {!watch.length ? (
          <div className="hint">
            <Star size={16} />
            点星标收藏公司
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
                <Bar stats={aggregate([c], year)} size="xs" />
              </a>
            ))}
          </div>
        )}
        <footer>
          巨潮资讯 · {site.summary.report_count} 份年报
          <br />
          观察截至 {site.as_of}
        </footer>
      </nav>
      <main>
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
            搜索<span>公司、代码或目标</span>
            <kbd>⌘ K</kbd>
          </button>
          <Segments
            label="执行年份"
            value={String(year)}
            options={years.map(String)}
            onChange={(v) => selectYear(Number(v))}
          />
          <button onClick={() => setDialog('method')}>
            <BookOpen />
            判定口径
          </button>
        </header>
        <div className="stack content">
          {company ? (
            <CompanyView
              key={company.code + year + tab}
              company={company}
              tab={tab}
              target={tab === 'ledger' ? target : undefined}
            />
          ) : market || view === 'rankings' ? (
            <Browse key={market?.id ?? view} market={market?.id} />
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
