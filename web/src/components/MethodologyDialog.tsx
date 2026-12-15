import { useState, useRef, useEffect } from 'react';
import { Search, ChevronRight, X } from 'lucide-react';
import { site, companyUrl } from '../model';
import { StatusPill } from './PromiseBar';

function Spotlight({ close }: { close: () => void }) {
  const [query, setQuery] = useState('');
  const q = query.trim().toLowerCase();
  const matches = (fields: string[]) => fields.some((s) => s.toLowerCase().includes(q));
  const companies = site.companies.filter((c) => matches([c.code, c.name, c.market, c.industry]));
  const hits = q
    ? site.companies.flatMap((c) =>
        c.ledgers.flatMap((l) =>
          l.items
            .filter((i) =>
              matches([i.metric, i.target, i.actual, i.plan_quote, i.result_quote ?? '']),
            )
            .map((i) => ({ c, i, year: l.execution_year })),
        ),
      )
    : [];
  return (
    <>
      <div className="flex">
        <Search />
        <input
          autoFocus
          className="grow"
          placeholder="搜索公司、代码、行业或经营目标"
          value={query}
          aria-label="全局搜索"
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={(e) => {
            if (!e.nativeEvent.isComposing && e.key === 'Enter')
              document.querySelector<HTMLAnchorElement>('dialog a')?.click();
          }}
        />
        <button onClick={close} aria-label="关闭搜索">
          <X />
        </button>
      </div>
      <div className="dialog-body results" key={q}>
        {!!companies.length && <small>公司 · {companies.length}</small>}
        {companies.map((c) => (
          <a className="row" href={companyUrl(c)} key={c.code} onClick={close}>
            <b>{c.name}</b>
            <small className="grow">
              {c.code} · {c.market} · {c.industry}
            </small>
            <ChevronRight />
          </a>
        ))}
        {!!hits.length && <small>经营目标 · {hits.length}</small>}
        {hits.map(({ c, i, year }) => (
          <a
            key={year + i.id}
            className="row"
            href={companyUrl(c, 'ledger', year, i.id)}
            onClick={close}
          >
            <div className="grow">
              <small>
                {c.name} · {year} 年
              </small>
              <b>{i.metric}</b>
              <p>
                {matches([i.metric, i.target])
                  ? i.target
                  : matches([i.actual])
                    ? i.actual
                    : matches([i.plan_quote])
                      ? i.plan_quote
                      : i.result_quote}
              </p>
            </div>
            <StatusPill status={i.status} />
          </a>
        ))}
        {!companies.length && !hits.length && (
          <p className="empty">未找到匹配内容，试试公司代码或更短的关键词。</p>
        )}
      </div>
      <div className="search-shortcuts">
        <span>
          <kbd>Enter</kbd> 打开首项
        </span>
        <span>
          <kbd>Esc</kbd> 关闭
        </span>
      </div>
    </>
  );
}

export function Dialog({ mode, close }: { mode: 'search' | 'method'; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current!;
    dialog.showModal();
    dialog.querySelector('input')?.focus();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      className={mode === 'method' ? 'popover methodology' : 'popover'}
      ref={ref}
      aria-label={mode === 'search' ? '全局搜索' : '判定口径'}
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
      {mode === 'search' ? (
        <Spotlight close={close} />
      ) : (
        <>
          <div className="between">
            <h2>判定口径</h2>
            <button aria-label="关闭口径" onClick={close}>
              <X />
            </button>
          </div>
          <div className="dialog-body">
            <p>
              <b>数值达标率</b>　已达标 ÷ 已核验。没有可判结果时显示 —。
            </p>
            <p>
              <b>核验覆盖</b>　已核验 ÷ 到期且有比较规则的独立数值目标。总量和明细只计一次。
            </p>
            <p>
              <b>数值计划占比</b>　含数值目标的条目 ÷ 全部收录计划，含约数及远期目标。
            </p>
            <p>
              <b>比较规则</b>　约数看中心值，增长区间看下沿，压降看上限，明确双限看两端。
            </p>
            <p>
              <b>单项进度</b>　仅正向规模显示实绩 ÷ 目标。部分兑现不计半分。
            </p>
            <p>
              <b>总览与榜单</b>　有核验结果的公司等权平均。至少核验两项才排名。
            </p>
            <p>
              同一条计划中，互相独立的产品目标分开核验。跨年目标到期时计入达标率，计划条数只在首次收录年统计。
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
              执行年对照上年计划与当年实绩。PDF 从封面第 1 页起计。盘口为静态分类，不随行情更新。
            </small>
          </div>
        </>
      )}
    </dialog>
  );
}
