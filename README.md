# A 股年报经营计划跨年追踪

第一阶段覆盖房地产开发行业五家公司，报告期为 2021–2025 年。当前交付公开年报原件清单、经营展望及计划章节切片、一个带原文链接的验收页。万科两项计划用于检查采集质量。承诺分类、人工评测、因子和回测留到后续阶段。

## 直接验收

用浏览器打开 [年报验收页](reports/年报验收.html)。展开万科的两条原句，点「本地 PDF」或「公开原件」。2023 年报 PDF 第 30 页对应年内开复工和竣工计划，2024 年报 PDF 第 20 页对应执行结果。两个复算完成率应为 95.4% 和 107.7%。展开下面的公司名可以检查其他年度。GitHub 文件预览如显示 HTML 源文，下载并用浏览器打开即可。

## 从干净环境复现

Python 3.9 或以上，在项目根目录运行以下命令（macOS / Linux）。安装依赖和首次下载需要网络，无需密钥。

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
export PYTHONPATH=src
python -m promise_tracker.collect --locked
python -m promise_tracker.sections
python -m promise_tracker.preview
```

`--locked` 按仓库中固定的公告 ID、PDF 地址和 SHA-256 重建本次样本。已有校验通过的文件直接复用。要重新查询公开公告目录，使用 `python -m promise_tracker.collect --refresh`。任一年度缺失或附件出错时，采集命令返回失败；查询所得的不完整清单保存在本地缓存，保留上一次成功清单。中断后可重跑。

## 数据怎么读

- [来源清单](data/manifest/reports.json) 保存代码、报告年、公告标题、公告 ID、上海时区披露日期、PDF 地址、总页数和 SHA-256。以 [巨潮公告查询](https://www.cninfo.com.cn/new/commonUrl?location=relation&url=disclosure%2Flist%2Fnotice) 为来源。固定观察截止日和公司身份在 [试点配置](config/pilot.json)。此阶段使用日级披露日期，不推断盘中披露时刻。
- [章节索引](data/processed/sections.json) 含每个公告版本的章节标题、类别和 PDF 物理页码区间。滨江集团 2022 年报及新城控股 2024 年报的不同版本均保留，后续按当时已披露的版本选取。
- 本地的 `data/cache/pdf/<公告ID>.pdf` 是原件，`data/cache/sections/<公告ID>.json` 是完整的已选章节。每个片段限同一物理页，按原文行分块；每行存原文及四个坐标（PDF 点）。索引分为展望、具体经营计划和项目计划表，表格保留原始位置供下一阶段恢复表头与单元格关系。段落边界按真实正文标题识别，书签缺失时在正文查找。封面是 PDF 第 1 页，印刷页码可能不同。
- 缓存保存在本地并由 Git 忽略。验收网页展示片段节选，完整切片由上面的命令生成。该批样本使用 PDF 原生文字层；新样本遇到扫描件或无法定位的章节会报告错误。当前记录说明已定位相关章节，全量逐条承诺的召回率和五类状态准确率尚待评测。
