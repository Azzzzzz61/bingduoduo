import { useResource, loadDetail } from '../data/store';
import type { CompanyDetail, CompanyRecord } from '../types/report';
import type { ReactNode } from 'react';

export function Loading({ failed, retry }: { failed?: boolean; retry: () => void }) {
  const isOffline = typeof window !== 'undefined' && Boolean(window.__BINGDUODUO_BUNDLE__);
  return (
    <section className="card loading" role="status" aria-live="polite">
      {failed ? (
        <>
          <span>数据加载失败，请检查网络或离线包。</span>
          <button onClick={retry}>重试</button>
        </>
      ) : (
        <>
          <span>{isOffline ? '正在解压离线年报档案…' : '正在加载年报数据…'}</span>
          <i />
          <i />
          <i />
        </>
      )}
    </section>
  );
}

export function Details({
  companies,
  children,
}: {
  companies: CompanyRecord[];
  children: (data: CompanyDetail[]) => ReactNode;
}) {
  const result = useResource(companies.map((c) => c.code).join(','), () =>
    Promise.all(companies.map(loadDetail)),
  );
  if (!companies.length) return children([]);
  return result.data ? children(result.data) : <Loading {...result} />;
}
