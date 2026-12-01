/** Export the published atlas to an Excel workbook using the Codex spreadsheet runtime. */
import fs from "node:fs/promises";
import path from "node:path";
import { createRequire } from "node:module";
import { pathToFileURL } from "node:url";

const [dataset, destination, moduleDirectory] = process.argv.slice(2);
if (!dataset || !destination) {
  throw new Error("Usage: node export_workbook.mjs atlas-data.json atlas.xlsx [bundled-node_modules]");
}
const packageURL = moduleDirectory
  ? pathToFileURL(createRequire(path.join(path.resolve(moduleDirectory), "..", "atlas-resolver.cjs")).resolve("@oai/artifact-tool")).href
  : "@oai/artifact-tool";
const { Workbook, SpreadsheetFile } = await import(packageURL);
const atlas = JSON.parse(await fs.readFile(dataset,"utf8"));
const workbook = Workbook.create();
const zh = atlas.language.toLowerCase().startsWith("zh");
const choose = (cn,en) => zh ? cn : en;
const fields = [
  ["id","ID","ID",19],["year","年份","Year",9],["authors","作者","Authors",28],["title","题名","Title",52],
  ["venue","期刊或来源","Venue",28],["group","主题组","Group",22],["stream","主题","Stream",24],
  ["tier","重要性","Priority",13],["design","研究设计","Design",23],["setting","情境与样本","Setting and sample",36],
  ["finding","发现或贡献","Finding or contribution",64],["basis","阅读依据","Evidence basis",17],
  ["locator","证据位置","Evidence locator",32],["doi","DOI","DOI",36],["url","原文链接","Original source",48],
  ["open_url","开放版本","Open copy",43],["verified_by","来源核对","Verification",28],["kind","出版类型","Publication type",19],
  ["queries","检索来源","Search sources",21],["upstream_queries","原库检索来源","Inherited search IDs",26]
];
function cell(v) {
  if (v === null || v === undefined) return "";
  if (Array.isArray(v)) v=v.join(" | ");
  if (typeof v === "number") return v;
  const text=String(v);
  return (/^\s*[=+\-@]/.test(text) ? "'" : "") + text.slice(0,32760);
}
function addSheet(name, headers, data, widths) {
  const sheet=workbook.worksheets.add(name);
  const rows=[headers,...data.map(row=>row.map(cell))];
  const range=sheet.getRangeByIndexes(0,0,rows.length,headers.length);
  range.values=rows;
  range.format.font={name:"Calibri",size:11};
  range.format.verticalAlignment="center";
  range.format.wrapText=true;
  for (let i=0;i<widths.length;i++) sheet.getRangeByIndexes(0,i,rows.length,1).format.columnWidth=widths[i];
  if(rows.length>1) sheet.getRangeByIndexes(1,0,rows.length-1,headers.length).format.autofitRows();
  const header=sheet.getRangeByIndexes(0,0,1,headers.length);
  header.format.fill="#214B43";
  header.format.font={name:"Calibri",size:11,color:"#FFFFFF",bold:true};
  header.format.rowHeight=25;
  sheet.freezePanes.freezeRows(1);
}
addSheet(choose("文献","Works"),fields.map(f=>choose(f[1],f[2])),
         atlas.works.map(w=>fields.map(f=>w[f[0]])),fields.map(f=>f[3]));
addSheet(choose("方法","Methods"),[choose("项目","Field"),choose("说明","Detail")],[
  [choose("主题","Topic"),atlas.title],[choose("范围","Scope"),atlas.scope],[choose("制作日期","Built"),atlas.generated],
  ...Object.entries(atlas.decisions), ...atlas.limits.map(note=>[choose("覆盖说明","Coverage"),note])],[24,90]);
addSheet(choose("检索记录","Search log"),["ID",choose("来源","Source"),choose("检索内容","Search or import"),
  choose("日期","Date"),choose("取回","Fetched"),choose("新增","Unique added"),choose("状态","Status"),choose("备注","Note")],
  atlas.searches.map(q=>[q.id,q.source,[q.query,q.doi,q.label,q.issn,q.from,q.until].filter(Boolean).join(" | "),
    q.date,q.retrieved,q.new_unique,q.status,q.note||""]),[18,18,72,16,14,16,16,58]);

const bytes=await SpreadsheetFile.exportXlsx(workbook);
const temp=await fs.mkdtemp(path.join(path.dirname(path.resolve(destination)),".atlas-xlsx-"));
try {
  const staged=path.join(temp,"atlas.xlsx");
  await bytes.save(staged);
  await fs.copyFile(staged,destination,fs.constants.COPYFILE_EXCL);
} finally {
  await fs.rm(temp,{recursive:true,force:true});
}
console.log(path.resolve(destination));
