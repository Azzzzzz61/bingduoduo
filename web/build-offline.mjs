import { execFileSync } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { chmod, mkdir, rename, unlink, writeFile } from 'node:fs/promises';
import { basename, dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseArgs } from 'node:util';
import { gzipSync } from 'node:zlib';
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
const bundleJson = execFileSync(
  process.env.PYTHON || 'python3',
  ['-m', 'bingduoduo.offline', '--omit-search', ...args],
  {
    cwd: root,
    env: { ...process.env, PYTHONPATH: '../src' },
    encoding: 'utf8',
    maxBuffer: 512 * 1024 * 1024,
  },
).trim();

// 使用 gzip level 9 压缩，并将 RFC 1952 头部 MTIME(4..7) 与 OS(9) 固定为确定值，确保构建产物 SHA-256 字节一致。
const gz = gzipSync(Buffer.from(bundleJson, 'utf8'), { level: 9 });
if (gz.length < 10 || gz[0] !== 0x1f || gz[1] !== 0x8b || (gz[3] & 0x02) !== 0) {
  throw new Error('离线包 gzip 头部异常。');
}
gz[4] = 0;
gz[5] = 0;
gz[6] = 0;
gz[7] = 0;
gz[9] = 0xff;
const gzBase64 = gz.toString('base64');

const bootstrap =
  '(function(){' +
  'var el=document.getElementById("__bingduoduo_gz__");' +
  'if(typeof DecompressionStream!=="function"){' +
  'if(el&&el.parentNode)el.parentNode.removeChild(el);' +
  'window.__BINGDUODUO_UNSUPPORTED__=true;' +
  'function showNotice(){' +
  'var root=document.getElementById("root")||document.body;' +
  'if(!root)return;' +
  'root.innerHTML=\'<div style="max-width:520px;margin:12vh auto;padding:28px 24px;font-family:-apple-system,BlinkMacSystemFont,PingFang SC,Microsoft YaHei,sans-serif;background:#fff;border:1px solid #e5e7eb;border-radius:16px;box-shadow:0 8px 30px rgba(0,0,0,.06);color:#1d1d1f;line-height:1.7"><h1 style="margin:0 0 12px;font-size:20px;font-weight:600">当前浏览器版本过旧，无法打开离线版「饼多多」</h1><p style="margin:0 0 12px;font-size:14px;color:#52525b">本离线单文件采用浏览器原生 gzip 流式解压（DecompressionStream）以大幅减小体积并加快首屏加载，当前浏览器内核暂不支持该标准能力。</p><p style="margin:0;font-size:14px;color:#1d1d1f"><strong>请改用新版浏览器打开：</strong>Chrome（80+）、Safari（16.4+）、Edge（80+）或 Firefox（113+）。</p></div>\';' +
  '}' +
  'if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",showNotice);' +
  'else showNotice();' +
  'return;' +
  '}' +
  'window.__BINGDUODUO_BUNDLE__=Promise.resolve().then(function(){' +
  'var t0=performance.now();' +
  'var b64=el?(el.textContent||""):"";' +
  'if(el&&el.parentNode)el.parentNode.removeChild(el);' +
  'el=null;' +
  'var bin=atob(b64);' +
  'b64="";' +
  'var len=bin.length;' +
  'var bytes=new Uint8Array(len);' +
  'for(var i=0;i<len;i++)bytes[i]=bin.charCodeAt(i);' +
  'bin="";' +
  'var stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream("gzip"));' +
  'bytes=null;' +
  'return new Response(stream).text().then(function(text){' +
  'var data=JSON.parse(text);' +
  'text="";' +
  'window.__BINGDUODUO_DECOMPRESS_MS__=+(performance.now()-t0).toFixed(2);' +
  'window.__BINGDUODUO_BUNDLE__=data;' +
  'return data;' +
  '});' +
  '});' +
  '})();';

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
  () =>
    '<head><script type="application/x-bingduoduo-gz" id="__bingduoduo_gz__">' +
    gzBase64 +
    '</script><script>' +
    bootstrap +
    '</script>',
);
if (/<script\b[^>]*\bsrc\s*=|<link\b[^>]*\brel=["'](?:stylesheet|modulepreload)["']/i.test(html)) {
  throw new Error('离线版仍引用外部脚本或样式。');
}
const dest =
  out ||
  fileURLToPath(new URL(args.length ? '../饼多多精选.html' : '../饼多多.html', import.meta.url));
const destDir = dirname(dest);
await mkdir(destDir, { recursive: true });
const tmpPath = join(
  destDir,
  `.${basename(dest)}.${process.pid}.${randomBytes(6).toString('hex')}.tmp`,
);
try {
  await writeFile(tmpPath, html, { encoding: 'utf8', mode: 0o644 });
  await chmod(tmpPath, 0o644);
  await rename(tmpPath, dest);
} catch (err) {
  await unlink(tmpPath).catch(() => {});
  throw err;
}
console.log(`已生成 ${dest}（${Buffer.byteLength(html)} 字节）`);
