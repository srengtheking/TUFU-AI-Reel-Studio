// Build docs/guides/user-guide/TUFU_User_Guide_{EN,KM}.docx from docs/guides/USER_GUIDE.md / USER_GUIDE_KM.md.
//
//   npm install --prefix <scratch folder> docx@9
//   set NODE_PATH=<scratch folder>\node_modules   (PowerShell: $env:NODE_PATH = "...")
//   node scripts/maintenance/build_user_guide.js
//
// Then export the PDFs with Word (scripts/maintenance/export_user_guide_pdf.ps1). Handles the Markdown the guides use:
// headings, paragraphs, ---, fenced code, tables, numbered/bullet lists (one nested level), **bold**, *italic*,
// `code` and [links](...).
"use strict";
const fs = require("fs");
const path = require("path");
const d = require("docx");

const ROOT = path.resolve(__dirname, "..", "..");
const OUT = path.join(ROOT, "docs", "guides", "user-guide");
const PAGE_W = 11906, MARGIN = 1134, TEXT_W = PAGE_W - 2 * MARGIN; // A4, 2 cm margins (same as before)
const BLUE = "1F4E79";

const GUIDES = [
  { md: "docs/guides/USER_GUIDE.md", out: "TUFU_User_Guide_EN", km: false,
    sub: "Updated 7 December 2026 · http://localhost:8090", other: "TUFU_User_Guide_KM" },
  { md: "docs/guides/USER_GUIDE_KM.md", out: "TUFU_User_Guide_KM", km: true,
    sub: "កែសម្រួលថ្ងៃទី ៧ ខែធ្នូ ឆ្នាំ ២០២៦ · http://localhost:8090", other: "TUFU_User_Guide_EN" },
];

function fonts(g, mono) {
  const latin = mono ? "Consolas" : "Arial";
  return { ascii: latin, hAnsi: latin, cs: "Khmer OS Siemreap", eastAsia: latin };
}

// ---- inline: **bold**, *italic*, `code`, [text](link)
function inline(text, g, base = {}) {
  const runs = [];
  const re = /(\*\*([^*]+)\*\*|`([^`]+)`|\[([^\]]+)\]\(([^)]+)\)|(?<![\w*])\*([^*\s][^*]*?)\*(?![\w*]))/g;
  let last = 0, m;
  const push = (t, { mono, ...o } = {}) => t && runs.push(new d.TextRun({ text: t, font: fonts(g, mono), ...base, ...o }));
  while ((m = re.exec(text))) {
    push(text.slice(last, m.index));
    if (m[2]) runs.push(...inline(m[2], g, { ...base, bold: true }));
    else if (m[3]) push(m[3], { mono: !/[ក-៿]/.test(m[3]), color: "7A2E0E" }); // Khmer keeps the Khmer font
    else if (m[4]) {
      // links to the other Markdown guide point to the other Word guide
      const label = /USER_GUIDE(_KM)?\.md$/.test(m[5]) ? `${g.other}.docx` : m[4];
      push(label, { color: BLUE, underline: {} });
    } else if (m[6]) runs.push(...inline(m[6], g, { ...base, italics: true }));
    last = re.lastIndex;
  }
  push(text.slice(last));
  return runs;
}

function para(text, g, opts = {}) {
  return new d.Paragraph({ children: inline(text, g), ...opts });
}

// ---- block parser
function parse(md) {
  const lines = md.replace(/\r/g, "").split("\n");
  const blocks = [];
  let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (!l.trim()) { i++; continue; }
    let m;
    if ((m = /^(#{1,3}) (.*)$/.exec(l))) { blocks.push({ t: "h", level: m[1].length, text: m[2] }); i++; continue; }
    if (/^---+\s*$/.test(l)) { blocks.push({ t: "hr" }); i++; continue; }
    if (l.startsWith("```")) {
      const code = [];
      for (i++; i < lines.length && !lines[i].startsWith("```"); i++) code.push(lines[i]);
      blocks.push({ t: "code", lines: code }); i++; continue;
    }
    if (l.startsWith("|")) {
      const rows = [];
      for (; i < lines.length && lines[i].startsWith("|"); i++) {
        const cells = lines[i].trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
        if (!cells.every((c) => /^:?-+:?$/.test(c))) rows.push(cells);
      }
      blocks.push({ t: "table", rows }); continue;
    }
    if (/^> ?/.test(l)) {
      const q = [];
      for (; i < lines.length && /^> ?/.test(lines[i]); i++) q.push(lines[i].replace(/^> ?/, ""));
      blocks.push({ t: "note", text: q.join(" ") }); continue;
    }
    if ((m = /^(\s*)(\d+\.|[-*]) (.*)$/.exec(l))) {
      const items = [];
      for (; i < lines.length; i++) {
        const x = lines[i];
        const im = /^(\s*)(\d+\.|[-*]) (.*)$/.exec(x);
        if (im) items.push({ level: im[1].length >= 2 ? 1 : 0, ordered: /\d/.test(im[2]), text: im[3] });
        else if (x.trim() && /^\s+/.test(x) && items.length) items[items.length - 1].text += " " + x.trim();
        else break;
      }
      blocks.push({ t: "list", items }); continue;
    }
    const p = [];
    for (; i < lines.length && lines[i].trim() && !/^(#{1,3} |```|\||---+\s*$|\s*(\d+\.|[-*]) |> ?)/.test(lines[i]); i++) p.push(lines[i].trim());
    blocks.push({ t: "p", text: p.join(" ") });
  }
  return blocks;
}

const border = { style: d.BorderStyle.SINGLE, size: 4, color: "BFBFBF" };
const borders = { top: border, bottom: border, left: border, right: border };

function table(rows, g) {
  const n = rows[0].length;
  // width per column from the longest cell (bounded), so short label columns stay narrow
  const len = Array.from({ length: n }, (_, c) => Math.min(60, Math.max(8, ...rows.map((r) => (r[c] || "").length))));
  const total = len.reduce((a, b) => a + b, 0);
  const widths = len.map((x) => Math.round((x / total) * TEXT_W));
  widths[n - 1] += TEXT_W - widths.reduce((a, b) => a + b, 0);
  return new d.Table({
    width: { size: TEXT_W, type: d.WidthType.DXA },
    columnWidths: widths,
    rows: rows.map((r, ri) => new d.TableRow({
      tableHeader: ri === 0,
      cantSplit: true,
      children: widths.map((w, c) => new d.TableCell({
        width: { size: w, type: d.WidthType.DXA },
        borders,
        shading: ri === 0 ? { fill: BLUE, type: d.ShadingType.CLEAR, color: "auto" } : (ri % 2 === 0 ? { fill: "F2F6FA", type: d.ShadingType.CLEAR, color: "auto" } : undefined),
        margins: { top: 60, bottom: 60, left: 100, right: 100 },
        children: [new d.Paragraph({
          spacing: { before: 0, after: 0 },
          children: ri === 0 ? inline(r[c] || "", g, { bold: true, color: "FFFFFF" }) : inline(r[c] || "", g),
        })],
      })),
    })),
  });
}

function build(g) {
  const blocks = parse(fs.readFileSync(path.join(ROOT, g.md), "utf8"));
  const children = [];
  let listNo = 0;
  for (const [bi, b] of blocks.entries()) {
    if (b.t === "h" && b.level === 1) {
      children.push(new d.Paragraph({ style: "Title", children: inline(b.text, g) }));
      children.push(new d.Paragraph({ style: "Subtitle", children: inline(g.sub, g) }));
    } else if (b.t === "h") {
      children.push(new d.Paragraph({ heading: b.level === 2 ? d.HeadingLevel.HEADING_1 : d.HeadingLevel.HEADING_2, children: inline(b.text, g) }));
    } else if (b.t === "hr") {
      // section breaks are shown by the headings; a rule only after the introduction
      if (!blocks.slice(0, bi).some((x) => x.t === "hr")) {
        children.push(new d.Paragraph({ border: { bottom: { style: d.BorderStyle.SINGLE, size: 6, color: "BFBFBF", space: 1 } }, spacing: { after: 120 }, children: [] }));
      }
    } else if (b.t === "code") {
      for (const [k, line] of b.lines.entries()) {
        children.push(new d.Paragraph({ style: "Code", spacing: { before: k ? 0 : 60, after: k === b.lines.length - 1 ? 120 : 0 },
          children: [new d.TextRun({ text: line, font: fonts(g, true) })] }));
      }
    } else if (b.t === "table") {
      children.push(table(b.rows, g));
      children.push(new d.Paragraph({ spacing: { after: 60 }, children: [] }));
    } else if (b.t === "note") {
      children.push(para(b.text, g, { style: "Note" }));
    } else if (b.t === "list") {
      const ref = `num${listNo++}`;
      for (const it of b.items) {
        children.push(para(it.text, g, it.ordered ? { numbering: { reference: ref, level: it.level } } : { numbering: { reference: "bullets", level: it.level } }));
      }
    } else {
      children.push(para(b.text, g));
    }
  }

  const listLevels = (fmt, texts) => texts.map((text, level) => ({
    level, format: fmt[level], text, alignment: d.AlignmentType.LEFT,
    style: { paragraph: { indent: { left: 400 + level * 400, hanging: 300 }, spacing: { after: 60 } } },
  }));
  const numbered = Array.from({ length: listNo }, (_, k) => ({
    reference: `num${k}`,
    levels: listLevels([d.LevelFormat.DECIMAL, d.LevelFormat.BULLET], ["%1.", "–"]),
  }));

  const font = fonts(g);
  const doc = new d.Document({
    creator: "TUFU AI Reel Studio",
    title: blocks.find((b) => b.t === "h")?.text || "TUFU AI Reel Studio — User Guide",
    styles: {
      default: { document: { run: { font, size: 20, language: g.km ? { value: "en-US", bidirectional: "km-KH" } : { value: "en-US" } }, paragraph: { spacing: { after: 100, line: g.km ? 300 : 264 } } } },
      paragraphStyles: [
        { id: "Title", name: "Title", basedOn: "Normal", next: "Normal", run: { font: { ...font, cs: "Khmer OS Battambang" }, size: 40, bold: true, color: BLUE },
          paragraph: { spacing: { before: 0, after: 80 }, keepNext: true } },
        { id: "Subtitle", name: "Subtitle", basedOn: "Normal", next: "Normal", run: { font, size: 18, color: "595959" }, paragraph: { spacing: { before: 0, after: 240 } } },
        { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
          run: { font: { ...font, cs: "Khmer OS Battambang" }, size: 30, bold: true, color: BLUE },
          paragraph: { spacing: { before: 360, after: 120 }, keepNext: true, keepLines: true, outlineLevel: 0,
            border: { bottom: { style: d.BorderStyle.SINGLE, size: 6, color: BLUE, space: 2 } } } },
        { id: "Heading2", name: "Heading 2", basedOn: "Normal", next: "Normal", quickFormat: true,
          run: { font: { ...font, cs: "Khmer OS Battambang" }, size: 24, bold: true, color: "2E74B5" },
          paragraph: { spacing: { before: 220, after: 80 }, keepNext: true, keepLines: true, outlineLevel: 1 } },
        { id: "Code", name: "Code", basedOn: "Normal", run: { font: fonts(g, true), size: 18 },
          paragraph: { indent: { left: 200 }, shading: { fill: "F2F2F2", type: d.ShadingType.CLEAR, color: "auto" } } },
        { id: "Note", name: "Note", basedOn: "Normal", run: { font, size: 18, italics: true, color: "404040" },
          paragraph: { indent: { left: 200 }, border: { left: { style: d.BorderStyle.SINGLE, size: 12, color: BLUE, space: 6 } } } },
      ],
    },
    numbering: { config: [{ reference: "bullets", levels: listLevels([d.LevelFormat.BULLET, d.LevelFormat.BULLET], ["•", "–"]) }, ...numbered] },
    sections: [{
      properties: { page: { size: { width: PAGE_W, height: 16838 }, margin: { top: MARGIN, bottom: MARGIN, left: MARGIN, right: MARGIN } } },
      footers: { default: new d.Footer({ children: [new d.Paragraph({ alignment: d.AlignmentType.RIGHT,
        children: [new d.TextRun({ text: "TUFU AI Reel Studio · ", size: 16, color: "808080", font }), new d.TextRun({ children: [d.PageNumber.CURRENT], size: 16, color: "808080", font })] })] }) },
      children,
    }],
  });
  return d.Packer.toBuffer(doc).then((buf) => {
    const file = path.join(OUT, `${g.out}.docx`);
    fs.writeFileSync(file, buf);
    console.log("wrote", file, buf.length, "bytes,", blocks.length, "blocks");
  });
}

(async () => { for (const g of GUIDES) await build(g); })().catch((e) => { console.error(e); process.exit(1); });
