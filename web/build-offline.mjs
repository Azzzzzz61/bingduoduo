import { writeFile } from 'node:fs/promises';
import { build } from 'vite';
import { viteSingleFile } from 'vite-plugin-singlefile';

// 在内存中打包，避免清空常规部署目录或向项目根目录写入其他资源。
const { output } = await build({
  plugins: [viteSingleFile()],
  build: { write: false, modulePreload: false },
});

const [page] = output;
if (output.length !== 1 || page.fileName !== 'index.html' || page.type !== 'asset') {
  throw new Error('离线版必须只生成一份 HTML，请检查未内联的资源。');
}
const html = page.source;
if (/<script\b[^>]*\bsrc\s*=|<link\b[^>]*\brel=["'](?:stylesheet|modulepreload)["']/i.test(html)) {
  throw new Error('离线版仍引用外部脚本或样式。');
}
await writeFile(new URL('../饼多多.html', import.meta.url), html);
console.log(`已生成饼多多.html（${Buffer.byteLength(html)} 字节）`);
