import { useState, useRef, useEffect, type ReactNode } from 'react';
import { Search, X } from 'lucide-react';
import { loadTargets, useResource } from '../data/store';
import { Loading } from './Loading';
import { site, companyUrl, byCode } from '../model';
import { useControls, Actions } from './Shared';
import { StatusPill } from './PromiseBar';

function Spotlight({ close }: { close: () => void }) {
  const [query, setQuery] = useState('');
  const q = query.trim().toLowerCase();
  const matches = (fields: string[]) => fields.some((s) => s.toLowerCase().includes(q));
  const { watch, recent } = useControls();
  const [active, setActive] = useState(0);
  const [more, setMore] = useState({ companies: false, targets: false });
  const input = useRef<HTMLInputElement>(null);
  const results = useRef<HTMLDivElement>(null);
  const saved = [...new Set([...watch, ...recent])];
  const companies = q
    ? site.companies
        .filter((c) =>
          matches([c.code, c.name, c.market, c.sector_name, c.industry_name, c.index_tier]),
        )
        .sort((a, b) => Number(b.code === q) - Number(a.code === q))
    : saved.map((code) => site.companies.find((c) => c.code === code)!);
  const shown = companies.slice(0, more.companies ? undefined : 8);
  const [includeTargets, searchTargets] = useState(false);
  const requested = q && (!companies.length || includeTargets) ? q : '';
  const result = useResource(requested, () => loadTargets(site.execution_years), 180);
  const hits = (result.data ?? [])
    .filter((i) => matches([i.metric, i.target, i.actual]))
    .map((i) => ({ i, year: i.year, c: byCode.get(i.code)! }));
  const targets = hits.slice(0, more.targets ? undefined : 8);
  const total = shown.length + targets.length;
  function showMore(group: 'companies' | 'targets') {
    setMore({ ...more, [group]: true });
    setActive(group === 'companies' ? shown.length : shown.length + targets.length);
    input.current?.focus({ preventScroll: true });
  }
  useEffect(() => {
    results.current?.querySelectorAll('a')[active]?.scrollIntoView({ block: 'nearest' });
  }, [active, q, more]);
  return (
    <>
      <div className="flex">
        <Search />
        <input
          ref={input}
          autoFocus
          className="grow"
          placeholder="搜索公司、代码、行业或目标"
          value={query}
          aria-label="全局搜索"
          onChange={(e) => {
            setQuery(e.target.value);
            searchTargets(false);
            setMore({ companies: false, targets: false });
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
      <div ref={results} className="dialog-body results" key={q}>
        {!!companies.length && (
          <small>
            {q ? '公司' : '自选公司与最近访问'} · {companies.length}
          </small>
        )}
        {shown.map((c, i) => (
          <div className="row" key={c.code}>
            <a className="grow" aria-current={active === i} href={companyUrl(c)} onClick={close}>
              <b>{c.name}</b>
              <small>
                {c.code} · {c.market} · {c.industry_name}
              </small>
            </a>
            <Actions company={c} />
          </div>
        ))}
        {shown.length < companies.length && (
          <button onClick={() => showMore('companies')}>查看更多公司</button>
        )}
        {q && !requested && (
          <button onClick={() => searchTargets(true)}>在历年经营目标中搜索“{query}”</button>
        )}
        {requested && !result.data && <Loading {...result} />}
        {requested && result.data && companies.length > 0 && !hits.length && (
          <p className="empty">未找到相关经营目标</p>
        )}
        {!!hits.length && <small>经营目标 · {hits.length}</small>}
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
              <b>{i.metric}</b>
              <p>{matches([i.metric, i.target]) ? i.target : i.actual}</p>
            </div>
            <StatusPill status={i.status} />
          </a>
        ))}
        {targets.length < hits.length && (
          <button onClick={() => showMore('targets')}>查看更多目标</button>
        )}
        {(!q || result.data) && !companies.length && !hits.length && (
          <p className="empty">
            {q ? '未找到相关内容，可按代码或关键词搜索。' : '暂无自选公司或最近访问记录'}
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

export function Modal({
  label,
  close,
  children,
}: {
  label: string;
  close: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    dialog.querySelector('input')?.focus();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      className={label === '判定方法' ? 'popover methodology' : 'popover'}
      ref={ref}
      aria-label={label}
      onCancel={close}
      onClick={(e) => {
        if (e.target === ref.current) {
          const box = e.currentTarget.getBoundingClientRect();
          if (
            e.clientX < box.left ||
            e.clientX > box.right ||
            e.clientY < box.top ||
            e.clientY > box.bottom
          )
            close();
        }
      }}
    >
      {children}
    </dialog>
  );
}
export function Dialog({ mode, close }: { mode: 'search' | 'method'; close: () => void }) {
  return (
    <Modal close={close} label={mode === 'search' ? '全局搜索' : '判定方法'}>
      {mode === 'search' ? (
        <Spotlight close={close} />
      ) : (
        <>
          <div className="between">
            <h2>判定方法</h2>
            <button aria-label="关闭说明" onClick={close}>
              <X />
            </button>
          </div>
          <div className="dialog-body">
            <p>
              <b>数值目标达标率</b>　达标项数 ÷
              有结论的项数。只有达标和未达标计入分母。无法判断是否达标时显示“—”。
            </p>
            <p>
              <b>有结论项数</b>
              　斜线前是有结论的项数，斜线后是已到期且有明确判断标准的数值目标总数。总项与明细只计一次。
            </p>
            <p>
              <b>含数值目标的计划占比</b>　含数值目标的计划条数 ÷
              全部计划条数，包括明细、约数和远期目标。六色条也按全部计划统计，包含具体事项和方向性计划。
            </p>
            <p>
              <b>比较规则</b>
              　约数按所列数值判断。增长目标给出范围时按最低要求判断。明确规定上限或上下限时，须满足相应限制。
            </p>
            <p>
              <b>单项进度</b>
              　对要求达到一定规模的目标，完成比例为实际值除以目标值。部分兑现不折算分数。
            </p>
            <p>
              <b>公司平均达标率</b>
              　先算每家公司的达标率，再取平均。只有一项有结论的公司参与平均，不参与排名。按目标合计时，直接用各公司的达标项数之和除以有结论的项数之和。
            </p>
            <p>
              同一条计划中，互相独立的产品目标分别判断。跨年目标到期时计入达标率，计划条数只在首次收录年统计。
            </p>
            <div className="group">
              {site.status_definitions.map((s) => (
                <div key={s.key} className="row">
                  <StatusPill status={s.key} />
                  <p>{s.description}</p>
                </div>
              ))}
            </div>
            <small>
              用上年年报中的计划核对当年年报中的结果。PDF 封面为第 1 页。 行业采用中国上市公司协会{' '}
              {site.classifications.capco.as_of} 的门类和大类。 指数分组按中证指数{' '}
              {site.classifications.csi.as_of} 的沪深300、中证500、中证1000
              成分划分，三者之外归入“其他”。各年均使用这两份快照。
            </small>
          </div>
        </>
      )}
    </Modal>
  );
}
