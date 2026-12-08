import { useEffect, useRef } from 'react';
import { StatusDefinition } from '../types/report';
import { StatusPill } from './PromiseBar';

interface MethodologyDialogProps {
  open: boolean;
  onClose: () => void;
  definitions: StatusDefinition[];
  executionYear: number;
}

export function MethodologyDialog({
  open,
  onClose,
  definitions,
  executionYear,
}: MethodologyDialogProps) {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  return (
    <dialog
      ref={ref}
      className="method-dialog"
      aria-labelledby="method-dialog-title"
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        if (e.target === ref.current) onClose();
      }}
    >
      <div className="dialog-header">
        <h2 id="method-dialog-title">判定口径与溯源规则</h2>
        <button
          type="button"
          className="dialog-close"
          aria-label="关闭判定口径说明"
          onClick={onClose}
        >
          ×
        </button>
      </div>

      <div className="dialog-body">
        <p className="dialog-intro">
          当前默认执行年份为 <strong>{executionYear} 年</strong>：原目标取自{' '}
          {executionYear - 1} 年报，实际进展取自 {executionYear}{' '}
          年报。所有引用页码均为 <strong>PDF 物理页码（封面计第 1 页）</strong>
          ，并经过自动化脚本与原件文本逐字核验。
        </p>

        <div className="dialog-rules-list">
          {definitions.map((def) => (
            <div key={def.key} className="dialog-rule-row">
              <div>
                <StatusPill status={def.key} />
              </div>
              <p className="dialog-rule-desc">{def.description}</p>
            </div>
          ))}
        </div>

        <div className="dialog-note">
          <strong>关于「年度画饼值」综合评分：</strong>
          现阶段优先保证逐条证据零幻觉、状态分布透明可查。不同公司在计划拆分粒度和量化比例上差异明显，因此暂以「承诺结构拆解」代替黑箱总分，后续扩展跨年与跨行业样本后再发布公开可复算的评分模型。
        </div>
      </div>
    </dialog>
  );
}
