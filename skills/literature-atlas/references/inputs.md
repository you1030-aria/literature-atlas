# 输入与运行格式

以下命令从技能目录运行。SKILL 指技能所在目录，PLAN、WORK、OUT 指本次项目里的路径。Python 脚本只用标准库（Python 3.9+）。输入和输出均为 UTF-8。收集和构建脚本在最后一行打印实际目录，目标已存在时会另存为带数字后缀的版本。

## 1. 检索计划

```json
{
  "topic": "职业新人如何向同事寻求反馈",
  "language": "zh",
  "scope": "工作场所中主动寻求反馈的行为，区分入职阶段与一般在职样本。",
  "queries": [
    {"id":"OA1","source":"openalex","query":"(\"feedback seeking\" OR \"feedback inquiry\") AND (newcomer OR onboarding)","pages":2,"per_page":50},
    {"id":"CR1","source":"crossref","query":"newcomer employee feedback seeking onboarding","pages":2,"per_page":50}
  ],
  "imports": []
}
```

按需要添加以下来源。示例页数只是起步预算，日志会标出到达上限的检索。

- 指定期刊。Crossref 查询可带 `"issn":"0021-9010"`，也可仅给 ISSN 与起止日期，拉取期刊记录后再筛。可用 `"from":"YYYY-MM-DD"` 和 `"until":"YYYY-MM-DD"` 限制两种提供方的日期范围。每个来源的 id 唯一。OpenAlex 对标题与摘要运行查询，Crossref 使用书目字段搜索。
- 已知论文。`{"id":"S1","source":"crossref","doi":"<已核实的 DOI>"}` 逐项查询元数据。OpenAlex 读取已配置的 OPENALEX_API_KEY；无密钥时尝试公开首个游标页，其余来源独立工作。Crossref 可选读取用户已配置的 CROSSREF_MAILTO。密钥和联系方式不会写入检索日志。接口变动时优先查 [OpenAlex 检索](https://help.openalex.org/api/searching/)、[OpenAlex 翻页](https://help.openalex.org/api/paging/) 和 [Crossref 接口](https://www.crossref.org/documentation/retrieve-metadata/rest-api/)。
- 本地论文、学科数据库导出或旧图谱。将书目映射为 UTF-8 JSON 数组，或直接使用本技能上次生成的 atlas-data.json。imports 中加入 `{"id":"I1","file":"seeds.json","label":"已核实的种子论文"}`。相对路径以 plan.json 所在目录为起点。属性包括 title、authors（字符串数组，顺序与来源相同）、first_family、year（整数或 null）、venue、kind、doi、url、open_url、abstract、verified_by。只提供真实可核对的信息。无 DOI 时用作品专页作 url。期刊首页、检索结果页和个人电脑路径不能代替作品原文。手工核对时在 verified_by 记录具体来源及核对依据，例如“出版社页面的题名和作者一致”。可将成功检索的元数据与原始摘要保存在本地工作目录。
- 本技能导出的 atlas-data.json 以 works 数组保存规范记录。不附带原版摘要。载入旧卡片时会建议沿用先前编码，初始决定仍是 pending。补齐当前问题需要的证据位置和来源再纳入。当其他格式的旧库包含审核过的结论时，映射到 finding、basis、locator 等同名字段并标明原始来源。先解析用户给的 RIS、BibTeX、CSV 或 Excel，再将候选作为 JSON 导入。

```sh
python3 "$SKILL/scripts/collect.py" "$PLAN" --out "$WORK" --batch-size 60
```

输出 corpus.json、review/batch-*.jsonl 和 narrative.json。corpus 中保留完整可得摘要、来源记录及 possible_versions。版本建议基于相似题名，只用于复核。对补查得到的新条目可更新 plan 并另存新一轮，按照固定 ID 移接已有决定。没有可用结果时查看 corpus.json 的 searches 字段，调整失效的检索或从核实过的资料导入。

## 2. 筛选、校订与证据

编辑每个批次的 JSONL。每行对应一个候选，保留该行 ID。正文编译使用 corpus.json 的书目字段及审阅行的编码字段。题名、作者、DOI 或来源网址需要更正时，在检索输入或候选主表中订正。若 DOI 本身有误，优先从正确 DOI 重新取书目，再将错误版本排除并记录理由。

| decision | 需要填写 |
|---|---|
| include | group、stream、tier、design、setting、finding、basis、verified_by。全文依据用 locator 指明页码或章节。若主表没有保存摘要而实际读过摘要，填摘要来源及位置。 |
| exclude | reason，说明排除依据。 |
| merge | into 指向最终保留的 include ID，reason 说明识别为同一作品不同版本的依据。不同研究、研究方案与研究结果分别编码。 |
| unresolved | reason，说明欠缺的书目信息、文本或来源。 |
| pending | 尚待筛选。明确交付阶段性版本时可保留，方法页自动显示数量。正常交付前处理约定范围内的候选。 |

tier 取 key、core、context 之一。basis 取 full_text、abstract、metadata 之一。design、setting 用可解释的自然语言，概念论文可写“理论研究／无实证样本”。用户关心的随机分配、分期实施等重要差异应写进 design 或 finding。相同主题使用一致的 group 和 stream 名称。遇到可疑的题名差异，可在主表的 title_variants 查看来自各渠道的写法。

narrative.json 的结构如下。将示例 ID 换成审阅后实际纳入的 ID。每段是一段普通文本，支持同段内多个引文。HTML 自动转义；每个综述小节至少含一个实际引用。

```json
{
  "title":"职场新人如何寻求反馈",
  "scope":"此处交代对象、范围与实际检索截止日期。",
  "limits":["此处交代缺少的数据库、未解决的范围问题或文献版本。"],
  "sections":[{"heading":"反馈来源如何影响求助选择","paragraphs":["将这一段换成有证据支持的具体论点。[[W123456789abc]]"]}]
}
```

## 3. 构建与导出

```sh
python3 "$SKILL/scripts/build.py" "$WORK" --out "$OUT"
```

index.html 包含页面样式、检索逻辑、年份统计和文献卡片，可以单独离线打开。联网时点击引文旁的 ↗、论文题名或「论文原文」都能打开原始来源，开放版本另有链接。works.csv、library.ris、library.bib 来自同一批纳入记录。atlas-data.json 保存编码、叙述与方法。screening.csv 记录所有决定，search-log.json 给出每路检索的取回量、分页状态和新增记录。导入本技能既有文献库时，方法页还会展示原库检索日志，每项文献保留分来源的原检索 ID。多个来源有交集，provider_total 不可跨检索式直接相加。不同版本间的主键按 DOI 或作品 URL 稳定生成。

如需 Excel，使用本机工作区依赖提供的 Node 和 node_modules 路径。若项目中已安装 @oai/artifact-tool，可省略最后一个参数。运行后会生成文献、方法、检索记录三张表。

```sh
"$NODE" "$SKILL/scripts/export_workbook.mjs" "$OUT/atlas-data.json" "$OUT/atlas.xlsx" "$MODULES"
```

在浏览器验收正文引用、检索、筛选与跳转。数据量很小时照样保留真实的检索及筛选口径，并在页面范围中说明这是一份试用版、种子集或完整任务交付。历史 Atlas 的记录数与分类不能用作新主题的配额。
