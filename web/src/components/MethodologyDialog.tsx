import { X } from 'lucide-react';
import { site, percent } from '../model';
import { StatusPill } from './PromiseBar';
import { Modal } from './Modal';
import { Spotlight } from './Spotlight';

export { Modal } from './Modal';

export function Dialog({ mode, close }: { mode: 'search' | 'method'; close: () => void }) {
  const unverifiedReasons = site.insights?.unverified_reasons ?? [];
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
              <b>数值目标达标率</b>
              {'　'}达标项数 ÷ 有结论的项数。只有达标和未达标计入分母。无法判断是否达标时显示“—”。
            </p>
            <p>
              <b>有结论项数</b>
              {'　'}斜线前是有结论的项数，斜线后是已到期且有明确判断标准的数值目标总数。总项与明细只计一次。
            </p>
            <p>
              <b>含数值目标的计划占比</b>
              {'　'}含数值目标的计划条数 ÷ 全部计划条数，包括明细、约数和远期目标。六色条也按全部计划统计，包含具体事项和方向性计划。
            </p>
            <p>
              <b>比较规则</b>
              {'　'}约数按所列数值判断。增长目标给出范围时按最低要求判断。明确规定上限或上下限时，须满足相应限制。
            </p>
            <p>
              <b>单项进度</b>
              {'　'}对要求达到一定规模的目标，完成比例为实际值除以目标值。部分兑现不折算分数。
            </p>
            <p>
              <b>公司平均达标率</b>
              {'　'}先算每家公司的达标率，再取平均。只有一项有结论的公司参与平均，不参与排名。按目标合计时，直接用各公司的达标项数之和除以有结论的项数之和。
            </p>
            <p>
              <b>待核实 ≠ 造假</b>
              {'　'}只有当次年年报披露了同口径实绩数字时才下结论；若未单独披露、口径变化或仅给定性描述，则诚实记为「待核实」。
              {unverifiedReasons.length > 0 && (
                <>
                  当前全库待核实成因分布：
                  {unverifiedReasons
                    .map((r) => `${r.reason} ${percent(r.share)}`)
                    .join('，')}
                  。
                </>
              )}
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
              用上年年报中的计划核对当年年报中的结果。PDF 封面为第 1 页。行业采用中国上市公司协会{' '}
              {site.classifications.capco.as_of} 的门类和大类。指数分组按中证指数{' '}
              {site.classifications.csi.as_of} 的沪深300、中证500、中证1000
              成分划分，三者之外归入“其他”。各年均使用这两份快照。
            </small>
          </div>
        </>
      )}
    </Modal>
  );
}
