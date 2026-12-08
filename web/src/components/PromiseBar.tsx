import {
  LedgerStatus,
  STATUS_META,
  STATUS_ORDER,
  formatPercent,
} from '../types/report';

interface PromiseBarProps {
  counts: Record<LedgerStatus, number>;
  total: number;
  size?: 'xs' | 'sm' | 'lg';
}

export function PromiseBar({ counts, total, size = 'sm' }: PromiseBarProps) {
  if (!total) {
    return <div className={`promise-bar promise-bar--${size}`} aria-hidden="true" />;
  }

  return (
    <div
      className={`promise-bar promise-bar--${size}`}
      role="img"
      aria-label={STATUS_ORDER.filter((s) => counts[s] > 0)
        .map((s) => `${STATUS_META[s].label} ${counts[s]} 条`)
        .join('，')}
    >
      {STATUS_ORDER.map((status) => {
        const count = counts[status] ?? 0;
        if (count <= 0) return null;
        const pct = (count / total) * 100;
        const meta = STATUS_META[status];
        return (
          <div
            key={status}
            className={`promise-bar-seg promise-bar-seg--${meta.tone}`}
            style={{ width: `${pct}%` }}
            title={`${meta.label}：${count} 条（${formatPercent(count, total)}）`}
          />
        );
      })}
    </div>
  );
}

interface StatusPillProps {
  status: LedgerStatus;
}

export function StatusPill({ status }: StatusPillProps) {
  const meta = STATUS_META[status];
  return (
    <span className={`status-pill status-pill--${meta.tone}`}>
      <span className={`status-dot status-dot--${meta.tone}`} aria-hidden="true" />
      {meta.label}
    </span>
  );
}
