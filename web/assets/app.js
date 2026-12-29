// Tieout showcase. Plain modules, no build step. Data comes from `tieout site`.

const $ = (sel, root = document) => root.querySelector(sel);
const el = (tag, attrs = {}, ...kids) => {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const kid of kids.flat()) if (kid !== null && kid !== undefined) node.append(kid);
  return node;
};

const STATEMENTS = [
  ["income", "Income statement"],
  ["balance", "Balance sheet"],
  ["cashflow", "Cash flow"],
];
const UNIT_LABEL = { units: "", thousands: "thousand", millions: "m", billions: "bn" };
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const pointVerb = window.matchMedia("(hover: none)").matches ? "Tap" : "Hover";
const nf1 = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 1, minimumFractionDigits: 1 });
const nf0 = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });
const pct = (x, d = 0) => `${(x * 100).toFixed(d)}%`;

const state = { summary: null, cache: new Map(), slug: null, statement: "income", active: null, sweep: null, swept: new Set() };

function tickSvg(kind, draw) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("class", `tick ${kind}${draw ? " draw" : ""}`);
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", kind === "ok" ? "M4 13.5l4.2 4.2L20 6" : "M12 5v9M12 18.5v.5");
  svg.append(path);
  return svg;
}

// Same rule as tieout.numbers.appears_on_page: whole numbers only, sign style ignored,
// stray spaces from PDF text extraction tolerated.
function figurePattern(printed) {
  const core = printed.replace(/[\u2212\u2013\u2014\u2012]/g, "-").replace(/\s+/g, "").replace(/^\(|\)$/g, "").replace(/^[-+]/, "");
  if (!/\d/.test(core)) return null;
  const body = [...core].map((ch) => ch.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("\\s?");
  return new RegExp(`(?<!\\d)(?<!\\d[.,])[(\\-\u2212\u2013]?${body}\\)?(?!\\d)(?![.,]\\d)`, "g");
}

function rowStatus(detail, row) {
  const values = ["current", "prior"].map((p) => row[p]).filter((v) => v.printed);
  if (!values.length) return "none";
  const failed = detail.checks.some((c) => c.status === "fail" && c.severity === "hard" && (c.fields || []).includes(row.key));
  return values.every((v) => v.grounded) && !failed ? "ok" : "flag";
}

async function getDetail(slug) {
  if (!state.cache.has(slug)) {
    const res = await fetch(`data/${slug}.json`);
    if (!res.ok) throw new Error(`Could not load ${slug}`);
    state.cache.set(slug, await res.json());
  }
  return state.cache.get(slug);
}

function renderTabs(container, items, selected, onSelect) {
  container.replaceChildren(
    ...items.map(([value, label]) =>
      el("button", {
        class: "tab", role: "tab", type: "button", "aria-selected": String(value === selected),
        tabindex: value === selected ? "0" : "-1", text: label, onclick: () => onSelect(value),
        onkeydown: (e) => {
          if (!["ArrowRight", "ArrowLeft"].includes(e.key)) return;
          const i = items.findIndex(([v]) => v === selected);
          const next = items[(i + (e.key === "ArrowRight" ? 1 : items.length - 1)) % items.length][0];
          onSelect(next);
          requestAnimationFrame(() => container.querySelector('[aria-selected="true"]')?.focus());
        },
      }),
    ),
  );
}

function renderSheet(detail, row) {
  const body = $(".sheet-body");
  const page = row ? (row.current.page ?? row.prior.page) : detail.locations.find((l) => l.statement === state.statement)?.pages[0];
  $(".sheet-file").textContent = detail.file;
  $(".sheet-page").textContent = page ? `Page ${page} of ${detail.total_pages}` : "";
  const text = page ? detail.pages[String(page)] : null;
  if (!text) {
    body.replaceChildren(el("p", { class: "sheet-empty", text: "This line isn't printed in the statements, so there is no page to show." }));
    return;
  }
  const printed = row ? ["current", "prior"].map((p) => row[p].printed).filter(Boolean) : [];
  const patterns = printed.map(figurePattern).filter(Boolean);
  const lines = text.split("\n");
  const label = (row?.row_label || "").toLowerCase().slice(0, 24);
  let target = -1;
  if (patterns.length) {
    const hits = lines.map((ln, i) => [i, patterns.filter((re) => (re.lastIndex = 0, re.test(ln))).length, ln.toLowerCase().includes(label) && label ? 1 : 0]);
    hits.sort((a, b) => b[1] + b[2] - (a[1] + a[2]));
    if (hits[0] && hits[0][1] > 0) target = hits[0][0];
  }
  const nodes = lines.map((ln, i) => {
    const div = el("div", { class: `ln${i === target ? " active" : ""}` });
    if (i !== target) { div.textContent = ln || " "; return div; }
    // Wrap each matched figure on the target line in a highlighter mark.
    const spans = [];
    for (const re of patterns) { re.lastIndex = 0; let m; while ((m = re.exec(ln))) spans.push([m.index, m.index + m[0].length]); }
    spans.sort((a, b) => a[0] - b[0]);
    let pos = 0;
    for (const [s, e] of spans) {
      if (s < pos) continue;
      div.append(ln.slice(pos, s), el("mark", { text: ln.slice(s, e) }));
      pos = e;
    }
    div.append(ln.slice(pos));
    return div;
  });
  body.replaceChildren(...nodes);
  if (target >= 0) {
    const line = body.children[target];
    body.scrollTop = Math.max(0, line.offsetTop - body.clientHeight / 2.5);
  } else body.scrollTop = 0;
}

function setActive(detail, key, { focusRow = false } = {}) {
  state.active = key;
  const rows = detail.rows.filter((r) => r.statement === state.statement);
  const row = rows.find((r) => r.key === key) || null;
  for (const tr of document.querySelectorAll(".figures tbody tr")) {
    tr.classList.toggle("active", tr.dataset.key === key);
    if (focusRow && tr.dataset.key === key) tr.focus();
  }
  renderSheet(detail, row);
}

function stopSweep() {
  if (state.sweep) { clearInterval(state.sweep); state.sweep = null; }
}

function renderLedger(detail) {
  stopSweep();
  const ext = detail.extraction || {};
  const unit = `${ext.currency || ""}${UNIT_LABEL[ext.unit] ? " " + UNIT_LABEL[ext.unit] : ""}`;
  $(".figures .cy").textContent = ext.fiscal_year || "Current";
  $(".figures .py").textContent = ext.prior_year || "Prior";
  const rows = detail.rows.filter((r) => r.statement === state.statement);
  const sweepKey = `${detail.slug}:${state.statement}`;
  const animate = !reduceMotion && !state.swept.has(sweepKey);
  const tbody = $(".figures tbody");
  tbody.replaceChildren(
    ...rows.map((row) => {
      const status = rowStatus(detail, row);
      const page = row.current.page ?? row.prior.page;
      const showReportLabel = row.row_label && row.row_label.toLowerCase() !== row.label.toLowerCase();
      const tr = el("tr", {
        "data-key": row.key, "data-status": status, tabindex: "0", class: status === "none" ? "missing" : null,
        onmouseenter: () => { stopSweep(); setActive(detail, row.key); },
        onfocus: () => { stopSweep(); setActive(detail, row.key); },
        onclick: () => { stopSweep(); setActive(detail, row.key); },
        onkeydown: (e) => {
          if (!["ArrowDown", "ArrowUp"].includes(e.key)) return;
          e.preventDefault();
          const sib = e.key === "ArrowDown" ? tr.nextElementSibling : tr.previousElementSibling;
          sib?.focus();
        },
      },
        el("td", { class: "label" }, row.label, showReportLabel ? el("small", { text: `"${row.row_label}"` }) : null),
        el("td", { class: "num", text: row.current.printed || "-" }),
        el("td", { class: "num", text: row.prior.printed || "-" }),
        el("td", { class: "pg", text: page ? `p.${page}` : "" }),
        el("td", { class: "tk" }, status === "none" || animate ? null : tickSvg(status, false)),
      );
      tr.setAttribute("aria-label", `${row.label}: ${row.current.printed || "not printed"}${status === "ok" ? ", tied to page " + page : status === "flag" ? ", needs review" : ""}`);
      return tr;
    }),
  );
  const flagged = rows.filter((r) => rowStatus(detail, r) === "flag").length;
  $(".ledger-note").textContent = `Figures as printed in the report, ${unit}. ${flagged ? `${flagged} flagged for review.` : `${pointVerb} a line to see it on the page.`}`;

  const firstKey = rows.find((r) => r.current.printed)?.key || rows[0]?.key;
  setActive(detail, firstKey);
  if (!animate) return;
  state.swept.add(sweepKey);
  let i = 0;
  const trs = [...tbody.children];
  state.sweep = setInterval(() => {
    const tr = trs[i];
    if (!tr) { stopSweep(); setActive(detail, firstKey); return; }
    setActive(detail, tr.dataset.key);
    if (tr.dataset.status !== "none") tr.lastElementChild.replaceChildren(tickSvg(tr.dataset.status, true));
    i += 1;
  }, 520);
}

function renderFacts(detail) {
  const checks = detail.checks.filter((c) => c.status === "pass" || c.status === "fail");
  const passed = checks.filter((c) => c.status === "pass").length;
  const figs = detail.rows.flatMap((r) => [r.current, r.prior]).filter((v) => v.printed);
  const grounded = figs.filter((v) => v.grounded).length;
  const time = detail.attempts.reduce((s, a) => s + a.latency_s, 0);
  const facts = [
    ["Checks passed", `${passed} of ${checks.length}`, passed === checks.length ? "good" : "flag"],
    ["Found on cited page", `${grounded} of ${figs.length}`, grounded === figs.length ? "good" : "flag"],
    ["Pages sent to the model", `${detail.pages_sent.length} of ${detail.total_pages}`],
    ["Model calls", String(detail.attempts.length)],
    ["Model time", `${time.toFixed(1)} s`],
    ["Model", detail.model],
  ];
  $(".run-facts").replaceChildren(...facts.map(([k, v, cls]) => el("div", {}, el("dt", { text: k }), el("dd", { class: cls, text: v }))));
  $(".check-list").replaceChildren(
    ...detail.checks.map((c) => el("li", { class: c.status }, el("strong", { text: `${c.name}: ${c.status}` }), el("span", { text: c.detail }))),
  );
}

async function selectCompany(slug) {
  state.slug = slug;
  renderTabs($(".company-tabs"), state.summary.reports.map((r) => [r.slug, r.short || r.company]), slug, selectCompany);
  const detail = await getDetail(slug);
  if (state.slug !== slug) return;
  renderStatementTabs(detail);
  renderLedger(detail);
  renderFacts(detail);
}

function renderStatementTabs(detail) {
  const pick = (s) => { state.statement = s; renderStatementTabs(detail); renderLedger(detail); };
  renderTabs($(".statement-tabs"), STATEMENTS, state.statement, pick);
}

function renderScorecard(summary) {
  const t = summary.totals;
  $(".section-lede", $("#scorecard")).textContent =
    `${t.correct_values} of ${t.gold_values} printed figures extracted exactly, ${t.hallucinated} made up, and ${pct(t.grounding_rate, 1)} found on the page the model cited. Model: ${summary.model}.`;
  $(".score tbody").replaceChildren(
    ...summary.reports.map((r) =>
      el("tr", {},
        el("td", { class: "company" }, r.company, el("small", { text: `Annual report ${r.fiscal_year}${r.sector ? ", " + r.sector.toLowerCase() : ""}` })),
        el("td", { class: "num", text: nf0.format(r.total_pages) }),
        el("td", { class: "num", text: r.gold_values ? `${r.exact} of ${r.gold_values}` : "-" }),
        el("td", { class: "num", text: r.grounding_rate != null ? pct(r.grounding_rate) : "-" }),
        el("td", { class: "num", text: r.checks_total ? `${r.checks_passed} of ${r.checks_total}` : "-" }),
        el("td", { class: "num", text: String(r.attempts ?? "-") }),
        el("td", { class: "num", text: r.latency_s != null ? `${nf1.format(r.latency_s)} s` : "-" }),
      ),
    ),
  );
  const pages = summary.reports.reduce((s, r) => s + (r.total_pages || 0), 0);
  const calls = summary.reports.reduce((s, r) => s + (r.attempts || 0), 0);
  $(".score tfoot").replaceChildren(
    el("tr", {},
      el("td", { text: `${t.reports} reports` }),
      el("td", { class: "num", text: nf0.format(pages) }),
      el("td", { class: "num", text: `${t.correct_values} of ${t.gold_values}` }),
      el("td", { class: "num", text: pct(t.grounding_rate) }),
      el("td", { class: "num", text: `${t.checks_passed} of ${t.checks_total}` }),
      el("td", { class: "num", text: String(calls) }),
      el("td", { class: "num", text: `${nf1.format(t.latency_s)} s` }),
    ),
  );
}

function renderProofs(summary) {
  const t = summary.totals;
  const first = summary.reports[0];
  const proofs = {
    locate: first ? `${first.short || first.company}: ${first.pages_sent} of ${nf0.format(first.total_pages)} pages sent to the model.` : "",
    extract: t.reports ? `About ${nf0.format(Math.round(t.input_tokens / t.reports / 100) * 100)} tokens of input per report.` : "",
    checks: `${t.checks_passed} of ${t.checks_total} checks passed across all ${t.reports} reports.`,
    repair: t.repaired ? `Needed on ${t.repaired} of ${t.reports} reports.` : `Not needed on any of the ${t.reports} reports. The test suite forces it with a deliberately wrong figure.`,
  };
  for (const node of document.querySelectorAll("[data-proof]")) node.textContent = proofs[node.dataset.proof] || "";
}

function renderDownloads(summary) {
  const items = summary.reports.map((r) =>
    el("li", {}, el("a", { href: `downloads/tieout-${r.slug}.xlsx`, download: true, text: `${r.company}, ${r.fiscal_year}` }),
      el("span", { text: "Summary, sources, checks" })));
  items.push(el("li", {}, el("a", { href: "downloads/tieout-peer-snapshot.xlsx", download: true, text: "Peer snapshot, all four companies" }),
    el("span", { text: "One row per company, live ratio formulas" })));
  $(".dl-list").replaceChildren(...items);
}

async function main() {
  try {
    const res = await fetch("data/summary.json");
    state.summary = await res.json();
  } catch {
    $(".demo-grid").replaceChildren(el("p", { text: "The results didn't load. Refresh the page to try again." }));
    return;
  }
  renderScorecard(state.summary);
  renderProofs(state.summary);
  renderDownloads(state.summary);
  await selectCompany(state.summary.reports[0].slug);
}

main();
