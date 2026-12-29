import { useEffect, useState } from 'react';
import type { CompanyDetail, CompanyRecord, SiteData, SearchHit } from '../types/report';

declare global {
  interface Window {
    __BINGDUODUO_BUNDLE__?: Record<string, unknown> | Promise<Record<string, unknown>>;
    __BINGDUODUO_UNSUPPORTED__?: boolean;
    __BINGDUODUO_DECOMPRESS_MS__?: number;
  }
}

const requests = new Map<string, Promise<unknown>>();
const derivedSearches = new WeakMap<Record<string, unknown>, Map<string, SearchHit[]>>();

function deriveSearchIndex(bundle: Record<string, unknown>): Map<string, SearchHit[]> {
  const cached = derivedSearches.get(bundle);
  if (cached) return cached;
  const index = new Map<string, SearchHit[]>();
  const manifest = bundle['manifest.json'] as { execution_years?: number[] } | undefined;
  const directory = bundle['directory.json'] as CompanyRecord[] | undefined;
  for (const year of manifest?.execution_years ?? []) {
    index.set(`search/${year}.json`, []);
  }
  for (const company of directory ?? []) {
    const detail = bundle[`companies/${company.code}.json`] as
      | { ledgers?: CompanyDetail['ledgers'] }
      | undefined;
    if (!detail?.ledgers) continue;
    for (const entry of detail.ledgers) {
      const key = `search/${entry.execution_year}.json`;
      let list = index.get(key);
      if (!list) {
        list = [];
        index.set(key, list);
      }
      for (const item of entry.items) {
        list.push({
          code: company.code,
          id: item.id,
          metric: item.metric,
          target: item.target,
          actual: item.actual,
          status: item.status,
        });
      }
    }
  }
  derivedSearches.set(bundle, index);
  return index;
}

async function read(path: string) {
  const rawBundle = window.__BINGDUODUO_BUNDLE__;
  if (rawBundle) {
    const bundle = await rawBundle;
    if (Object.hasOwn(bundle, path)) return bundle[path];
    if (/^search\/\d+\.json$/.test(path)) {
      const index = deriveSearchIndex(bundle);
      if (index.has(path)) return index.get(path);
    }
    throw Error('离线包缺少分片');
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
