# 文献 Atlas

给 Codex 一个研究主题，它会检索文献、逐篇筛选和编码，再生成一个可离线阅读和搜索的 HTML。读综述时，点作者和年份可定位到对应的文献卡片，点旁边的 ↗ 可打开论文来源页。有开放全文的文献另附入口。

## 安装

用有权访问本仓库的 GitHub 账号登录后，在 Codex 里输入下面这句话。

```text
请用 $skill-installer 从 GitHub 仓库 you1030-aria/literature-atlas 安装 skills/literature-atlas。
```

## 使用

```text
用 $literature-atlas 做一份关于「职场新人如何向同事寻求反馈」的文献 Atlas。
```

可以只给主题，也可以指定检索年限、语言、研究情境，或提供一份已有文献库。制作过程中会保留检索式、筛选决定和版本合并记录，并标出每篇文献的判断依据来自全文、摘要还是书目信息。

## 交付内容

- `index.html` 可以在浏览器里单独打开，按作者、题名、DOI 或发现搜索，按主题、研究设计或阅读依据筛选。
- `works.csv`、`library.ris` 和 `library.bib` 供分析和文献管理使用。需要 Excel 时可导出工作簿。
- `screening.csv` 和 `search-log.json` 记录检索和筛选过程，`atlas-data.json` 可用于扩充已有 Atlas。

检索和网页构建脚本使用 Python 3.9 及以上的标准库。Excel 导出另需 Node.js 和 `@oai/artifact-tool`。详细操作见[技能定义](skills/literature-atlas/SKILL.md)和[输入格式与构建命令](skills/literature-atlas/references/inputs.md)。
