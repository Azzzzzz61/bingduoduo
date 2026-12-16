import { execFileSync } from 'node:child_process';
import { parseArgs } from 'node:util';
import { fileURLToPath } from 'node:url';
import { writeFile } from 'node:fs/promises';
import { build } from 'vite';
import { viteSingleFile } from 'vite-plugin-singlefile';

const root = fileURLToPath(new URL('.', import.meta.url));
const {
  values: { out, ...filters },
} = parseArgs({
  options: Object.fromEntries(
    ['sector', 'industry', 'tier', 'codes', 'out'].map((k) => [k, { type: 'string' }]),
  ),
});
const args = Object.entries(filters).flatMap(([k, v]) => {
  if (!v.trim()) throw new Error('筛选条件不能为空');
  return ['--' + k, v.trim()];
});
const bundle = execFileSync(
  process.env.PYTHON || 'python3',
  ['-m', 'bingduoduo.offline', ...args],
  {
    cwd: root,
    env: { ...process.env, PYTHONPATH: '../src' },
    encoding: 'utf8',
    maxBuffer: 512 * 1024 * 1024,
  },
)
  .trim()
  .replaceAll('<', '\\u003c');

// 在内存中打包，避免清空常规部署目录或向项目根目录写入其他资源。
const { output } = await build({
  root,
  plugins: [viteSingleFile()],
  build: { write: false, modulePreload: false },
});

const [page] = output;
if (output.length !== 1 || page.fileName !== 'index.html' || page.type !== 'asset') {
  throw new Error('离线版必须只生成一份 HTML，请检查未内联的资源。');
}
const html = page.source.replace(
  '<head>',
  () => '<head><script>window.__BINGDUODUO_BUNDLE__=' + bundle + '</script>',
);
if (/<script\b[^>]*\bsrc\s*=|<link\b[^>]*\brel=["'](?:stylesheet|modulepreload)["']/i.test(html)) {
  throw new Error('离线版仍引用外部脚本或样式。');
}
const dest =
  out ||
  fileURLToPath(new URL(args.length ? '../饼多多精选.html' : '../饼多多.html', import.meta.url));
await writeFile(dest, html);
console.log(`已生成 ${dest}（${Buffer.byteLength(html)} 字节）`);
