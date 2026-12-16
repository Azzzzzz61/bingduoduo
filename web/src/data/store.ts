import { useEffect, useState } from 'react';
import type { CompanyDetail, CompanyRecord, SiteData, SearchHit } from '../types/report';

declare global {
  interface Window {
    __BINGDUODUO_BUNDLE__?: Record<string, unknown>;
  }
}

const requests = new Map<string, Promise<unknown>>();
async function read(path: string) {
  const bundle = window.__BINGDUODUO_BUNDLE__;
  if (bundle) {
    if (!Object.hasOwn(bundle, path)) throw Error('离线包缺少分片');
    return bundle[path];
  }
  const response = await fetch('./data/' + path);
  if (!response.ok) throw Error('读取失败');
  return response.json();
}

// 复用正在进行的请求，失败时移除，允许用户重试。
function load<T>(path: string): Promise<T> {
  if (!requests.has(path))
    requests.set(
      path,
      read(path).catch((error) => {
        requests.delete(path);
        throw error;
      }),
    );
  return requests.get(path)! as Promise<T>;
}

export async function loadSite(): Promise<SiteData> {
  const [manifest, companies] = await Promise.all([
    load<Omit<SiteData, 'companies'>>('manifest.json'),
    load<CompanyRecord[]>('directory.json'),
  ]);
  return { ...manifest, companies };
}

export function loadDetail(company: CompanyRecord) {
  return load<Omit<CompanyDetail, 'stats' | 'shifts'>>('companies/' + company.code + '.json').then(
    (detail) => ({ ...company, ...detail }),
  );
}

export function loadTargets(years: number[]) {
  return Promise.all(
    years.map(async (year) =>
      (await load<SearchHit[]>('search/' + year + '.json')).map((item) => ({ ...item, year })),
    ),
  ).then((parts) => parts.flat());
}

// 切换公司、对比组合或关键词后，旧请求可以填充缓存，但不能更新当前视图。
export function useResource<T>(key: string, request: () => Promise<T>, delay = 0) {
  const [attempt, retry] = useState(0);
  const [state, set] = useState<{ key: string; data?: T; failed?: boolean }>();
  useEffect(() => {
    if (!key) return;
    let live = true;
    const timer = setTimeout(() => {
      request().then(
        (data) => {
          if (live) set({ key, data });
        },
        () => {
          if (live) set({ key, failed: true });
        },
      );
    }, delay);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [key, attempt, delay]);
  return {
    ...(key && key === state?.key ? state : {}),
    retry: () => {
      set(undefined);
      retry((v) => v + 1);
    },
  };
}
