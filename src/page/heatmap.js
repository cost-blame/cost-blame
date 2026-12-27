const DATA = __DATA__;
const RAMPS = __RAMPS__; // a different one for CPU, memory and dollars
const CHEAPER_STEP = __CHEAPER_STEP__;
const ELSEWHERE = "Time outside the lines of this file";
const byId = (id) => document.getElementById(id);
const files = [DATA, ...(DATA.otherFiles ?? [])];
let shown = DATA;  // the file in the table
let versions = DATA.versions;
const last = versions.length - 1, base = Math.max(0, last - 1);
let mode = versions.some((v) => "cpu" in v.total) ? "cpu" : "mem";
byId("title").textContent = DATA.path;

// Commits often share a subject, such as "Update app.py". Then the id tells them apart.
function nameOf(version) {
  const isShared = versions.filter((v) => v.subject === version.subject).length > 1;
  return isShared ? `"${version.subject}" (${version.label})` : `"${version.subject}"`;
}
byId("billVersion").textContent = nameOf(versions[base]);

// Prices. A machine is [name, CPUs, dollars an hour, watts], with 0 watts for rented ones.
const OWN = "My own price", BILL = "My monthly bill";
const BURST_SIZES = /^(t\d|b\d)/i;
const keyOf = (name) => name.toLowerCase().replaceAll(" ", "-");
let machine = null;
for (const provider of [...Object.keys(DATA.machine.groups), OWN, BILL]) add(byId("provider"), "option", "", provider);
byId("provider").value = DATA.machine.provider;
byId("runs").value = DATA.machine.runs;
function listMachines() {
  const families = DATA.machine.groups[byId("provider").value] ?? {};
  byId("machine").replaceChildren();
  for (const [family, machines] of Object.entries(families)) {
    const parent = family ? add(byId("machine"), "optgroup") : byId("machine");
    if (family) parent.label = family;
    for (const [name] of machines) {
      add(parent, "option", "", name + (keyOf(name) === DATA.machine.detected ? " (detected)" : "")).value = name;
    }
  }
  if (byId("provider").value === DATA.machine.provider) byId("machine").value = DATA.machine.name;
  // Rented machines start on the size most people know, not on the first in the alphabet.
  else for (const name of ["m7i.large", "D2s_v5", "n2-standard-2"]) if (byId("machine").querySelector(`[value="${name}"]`)) byId("machine").value = name;
}
listMachines();
// Dollars for one second of CPU time, or null if something still has to be filled in.
function dollarRate() {
  const provider = byId("provider").value, baseTotal = versions[base].total.cpu;
  if (provider === BILL) { const bill = Number(byId("bill").value); return baseTotal && bill > 0 ? bill / baseTotal : null; }
  const runs = Number(byId("runs").value);
  if (!(runs > 0)) return null;
  if (provider === OWN) { const own = Number(byId("own").value); return own > 0 ? own / 3600 * runs : null; }
  machine = Object.values(DATA.machine.groups[provider]).flat().find(([name]) => name === byId("machine").value);
  return machine[2] / machine[1] / 3600 * runs;
}
function whatIsMissing() {
  const provider = byId("provider").value;
  if (provider === BILL) return versions[base].total.cpu ? "Enter a monthly bill to see dollars." : `CPU was not measured for ${versions[base].label}.`;
  return provider === OWN && Number(byId("runs").value) > 0 ? "Enter what an hour of one CPU costs you to see dollars." : "Enter a number of runs to see dollars.";
}
function priceNote() {
  const provider = byId("provider").value, runs = Number(byId("runs").value).toLocaleString("en-US");
  if (provider === BILL) return `Estimate: assumes your bill follows CPU time, and traffic stays the same as when ${nameOf(versions[base])} cost $${byId("bill").value}.`;
  const rest = "CPU time only, at the measuring computer's speed.";
  if (provider === OWN) return `Estimate: ${runs} runs at your own price. ${rest}`;
  const [name, cpus, hourly, watts] = machine;
  const start = DATA.machine.detected ? "" : `There is no price for the computer that measured this${DATA.machine.computer ? ` (${DATA.machine.computer})` : ""}. `;
  if (watts) return `${start}Estimate: ${runs} runs on ${name}, electricity only: ${watts} W at full load, ${cpus} ${provider === "Mac" ? "cores" : "threads"}, $${DATA.machine.electricity} a kWh. ${rest}`;
  const region = provider === "Serverless" ? "" : `, Linux, paid by the hour, ${provider === "Google Cloud" ? "Iowa" : "eastern US"}`;
  const price = `$${Number(hourly.toPrecision(4))} an hour for ${cpus === 1 ? "one CPU" : cpus + " CPUs"} (official price on ${DATA.pricesReadOn}${region})`;
  const extra = name.startsWith("AWS Lambda") ? " Lambda also charges for time spent waiting."
    : BURST_SIZES.test(name) ? " This size is made for short bursts: steady work is slowed down or costs extra." : "";
  return `${start}Estimate: ${runs} runs on ${name}, ${price}. ${rest}${extra}`;
}
const period = () => mode === "dollars" && byId("provider").value === BILL ? " a month" : "";

function format(value) {
  if (mode === "dollars") {
    if (value > 0 && value < 0.000001) return "<$0.000001";
    // Two digits that are not zero, so that cheap lines still differ.
    const digits = value >= 10 ? 0 : value >= 1 || value <= 0 ? 2 : Math.max(2, 1 - Math.floor(Math.log10(value)));
    return "$" + value.toLocaleString("en-US", {minimumFractionDigits: digits, maximumFractionDigits: digits});
  }
  // Two digits below 10, so that nothing small shows as 0.
  const few = (number) => number >= 10 || number <= 0 ? String(Math.round(number)) : number.toFixed(1 - Math.floor(Math.log10(number)));
  if (mode === "mem") return value >= 1048576 ? (value / 1048576).toFixed(1) + " MB" : value > 0 && value < 1024 ? Math.round(value) + " B" : few(value / 1024) + " KB";
  return value >= 1 ? value.toFixed(2) + " s" : few(value * 1000) + " ms";
}
function mix(from, to, amount) {
  const part = (hex, at) => parseInt(hex.slice(at, at + 2), 16);
  return "rgb(" + [1, 3, 5].map((at) => Math.round(part(from, at) + (part(to, at) - part(from, at)) * amount)).join(",") + ")";
}
function inkOn(color) {
  const rgb = color.startsWith("#") ? [1, 3, 5].map((at) => parseInt(color.slice(at, at + 2), 16)) : color.match(/\d+/g).map(Number);
  const [r, g, b] = rgb.map((c) => (c / 255) <= 0.04045 ? c / 255 / 12.92 : ((c / 255 + 0.055) / 1.055) ** 2.4);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.18 ? "#0b0b0b" : "#ffffff";
}
const notCaught = (code) => /^\s*($|#|\/\/)/.test(code) ? "" : "–"; // nothing to run on a blank line or comment
function paint(cell, color) { cell.style.background = color; cell.style.color = inkOn(color); }
function add(parent, tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  parent.append(node);
  return node;
}
function addCode(tr, code) {
  const cell = add(tr, "td", "code");
  const text = code.trimStart();
  add(cell, "span", "indent", code.slice(0, code.length - text.length)); // narrower on small screens
  cell.append(text);
  cell.title = code.trim();
}
function draw() {
  drawTable();
  byId("jump").hidden = !document.querySelector("td.heaviest") || byId("table").offsetHeight < 1.5 * innerHeight;
}
function drawTable() {
  const kind = mode === "mem" ? "mem" : "cpu";
  const provider = byId("provider").value;
  const rate = mode === "dollars" ? dollarRate() : 1;
  document.querySelectorAll("[data-mode]").forEach((b) => b.setAttribute("aria-pressed", b.dataset.mode === mode));
  byId("prices").hidden = mode !== "dollars";
  byId("billBox").hidden = provider !== BILL;
  byId("runsBox").hidden = provider === BILL;
  byId("ownBox").hidden = provider !== OWN;
  byId("machineBox").hidden = provider === BILL || provider === OWN;
  const table = byId("table");
  table.replaceChildren();
  byId("summary").textContent = "";
  byId("note").textContent = "";
  const costliest = rate === null ? [] : costliestLines(kind, rate);
  drawTop(costliest);
  byId("share").hidden = costliest.length === 0;
  if (rate === null) { add(add(table, "tr"), "td", "code message", whatIsMissing()); return; }

  if (!versions.some((v) => kind in v.total)) {
    add(add(table, "tr"), "td", "code message", kind === "mem" ? "Memory was not measured. Run it again with --mem." : "CPU was not measured.");
    return;
  }

  const totals = versions.map((v) => kind in v.total ? v.total[kind] * rate : null);
  const costs = shown.rows.map((row) => row[kind].map((c) => c === null ? null : c * rate));
  const highest = Math.max(1e-9, ...costs.flat().filter((c) => c !== null));
  const heaviest = versions.map((_, at) => Math.max(...costs.map((c) => c[at] ?? 0)));
  const compared = last > 0 && totals[last] !== null && totals[last - 1] !== null;
  const changes = costs.map((c) => (c[last] ?? 0) - (c[last - 1] ?? 0));
  const biggestChange = Math.max(1e-9, ...changes.map(Math.abs));
  const threshold = compared ? 0.05 * Math.max(totals[last], totals[last - 1]) : Infinity;

  // In big programs no line may reach 5%, so being close to the most expensive line counts too.
  const isBig = (cost, at) => cost > 0 && (cost >= 0.05 * totals[at] || (cost >= 0.01 * totals[at] && cost >= 0.25 * heaviest[at]));
  const isHot = (rowCosts) => rowCosts.some((cost, at) => cost !== null && isBig(cost, at));
  const ramp = RAMPS[mode];
  const colorOf = (cost) => ramp[Math.round(Math.sqrt(cost / highest) * (ramp.length - 1))]; // square root keeps small costs distinguishable from zero

  byId("ramp").style.background = `linear-gradient(90deg, ${ramp.join(",")})`;
  table.style.setProperty("--glow", ramp[ramp.length - 1] + "88");
  byId("changeKey").textContent = last > 0 ? `▲ More ▼ Less than the commit before` : "";
  byId("note").textContent = mode === "dollars"
    ? priceNote()
    : mode === "mem" ? "Peak memory held by each line" : "CPU time for one run";

  const head = add(add(table, "thead"), "tr");
  add(head, "th", "number", "");
  add(head, "th", "code", "Line of code");
  versions.forEach((v) => add(add(head, "th", "", v.subject), "small", "", [v.author, v.label].filter(Boolean).join(" · ")));
  if (last > 0) add(add(head, "th", "", "Change"), "small", "", "latest commit");

  const body = add(table, "tbody");
  shown.rows.forEach((row, rowIndex) => {
    const rowCosts = costs[rowIndex];
    if (byId("hot").checked && !isHot(rowCosts)) return;
    const tr = add(body, "tr", row.number === null ? "removed" : "");
    tr.dataset.row = rowIndex;
    add(tr, "td", "number", row.number ?? "–");
    addCode(tr, row.code);
    rowCosts.forEach((cost, at) => {
      if (totals[at] === null) { add(tr, "td", "cell", "–").title = "Not measured for this commit"; return; }
      if (cost === null) { add(tr, "td", "cell absent"); return; }
      const cell = add(tr, "td", "cell");
      const isHeaviest = cost > 0 && cost === heaviest[at];
      cell.textContent = (isHeaviest ? "★ " : "") + (cost > 0 ? format(cost) : notCaught(row.code));
      if (isHeaviest) cell.classList.add("heaviest");
      paint(cell, colorOf(cost));
      const percent = Math.round(cost / (totals[at] || 1) * 100);
      cell.dataset.tip = `${format(cost)}, ${percent}% of ${nameOf(versions[at])}. Line by ${row.owner}.`;
      cell.tabIndex = 0;
    });
    if (last > 0) {
      const cell = add(tr, "td", "cell");
      const change = changes[rowIndex];
      if (compared && Math.abs(change) >= threshold) {
        cell.textContent = (change > 0 ? "▲ " : "▼ ") + format(Math.abs(change));
        const strength = 0.25 + 0.75 * Math.abs(change) / biggestChange;
        paint(cell, mix("#383838", change > 0 ? ramp[ramp.length - 1] : ramp[CHEAPER_STEP], strength));
      }
    }
  });
  const footer = add(table, "tfoot");
  const elsewhere = totals.map((t, at) => t === null ? null : Math.max(0, t - costs.reduce((sum, c) => sum + (c[at] ?? 0), 0)));
  if (elsewhere.some((cost, at) => cost > 0.05 * totals[at])) {
    const tr = add(footer, "tr", "elsewhere");
    add(tr, "td", "");
    add(tr, "td", "code", "Elsewhere").title = ELSEWHERE;
    elsewhere.forEach((cost) => {
      const cell = add(tr, "td", "", cost === null ? "–" : format(cost).replace(/^0 (ms|KB)$/, "0"));
      cell.dataset.tip = ELSEWHERE;
      cell.tabIndex = 0;
    });
    if (last > 0) add(tr, "td", "");
  }
  const foot = add(footer, "tr");
  add(foot, "td", "");
  add(foot, "td", "code", "Whole run");
  totals.forEach((t, at) => add(foot, "td", "", t === null ? "–" : format(t)));
  if (last > 0) {
    const change = compared ? totals[last] - totals[last - 1] : null;
    add(foot, "td", "", change === null ? "–" : (change > 0 ? "▲ " : "▼ ") + format(Math.abs(change)));
  }
  if (compared) {
    const percent = Math.round((totals[last] / totals[last - 1] - 1) * 100);
    const word = percent > 0 ? "more" : "less";
    byId("summary").textContent = Math.abs(percent) < 3 ? `${nameOf(versions[last])} costs about the same as ${nameOf(versions[last - 1])}.`
      : `${nameOf(versions[last])} costs ${Math.abs(percent)}% ${word} than ${nameOf(versions[last - 1])}: ${format(totals[last - 1])} → ${format(totals[last])}${period()}.`;
  }
}

function showFile(index) {
  shown = files[index];
  versions = shown.versions;
  byId("title").textContent = shown.path;
  byId("file").value = index;
  draw();
  document.querySelector(".scroll").scrollLeft = 1e6;
}
// The costliest lines of every file, in the newest commit that was measured this way.
function costliestLines(kind, rate) {
  const lines = [];
  files.forEach((file, fileIndex) => {
    const at = file.versions.findLastIndex((v) => kind in v.total);
    file.rows.forEach((row, rowIndex) => {
      const cost = at < 0 || row.number === null ? 0 : (row[kind][at] ?? 0) * rate;
      if (cost > 0) lines.push({file, fileIndex, row, rowIndex, cost, total: file.versions[at].total[kind] * rate});
    });
  });
  return lines.sort((a, b) => b.cost - a.cost);
}
const percentOf = (line) => Math.round(line.cost / (line.total || 1) * 100) + "%";
function drawTop(lines) {
  const list = byId("topLines");
  list.replaceChildren();
  byId("top").hidden = files.length < 2 || lines.length === 0;
  for (const line of byId("top").hidden ? [] : lines.slice(0, 5)) {
    const button = add(add(list, "li"), "button");
    add(button, "span", "cost", format(line.cost));
    add(button, "span", "share", percentOf(line));
    add(button, "span", "place", `${line.file.path}:${line.row.number}`);
    add(button, "code", "", line.row.code.trim());
    button.addEventListener("click", () => {
      byId("hot").checked = false;
      showFile(line.fileIndex);
      const tr = byId("table").querySelector(`tr[data-row="${line.rowIndex}"]`);
      tr.classList.add("picked");
      tr.scrollIntoView({block: "center"});
    });
  }
}

// A picture of the most expensive line, made to be posted.
function pictureOf(line, kind, rate) {
  const canvas = document.createElement("canvas");
  [canvas.width, canvas.height] = [1200, 630];
  const pen = canvas.getContext("2d"), ramp = RAMPS[mode], accent = ramp[ramp.length - 1];
  const sans = "system-ui,-apple-system,sans-serif", mono = "ui-monospace,Menlo,Consolas,monospace";
  const write = (text, x, y, size, color, weight = 400, font = sans) => {
    pen.font = `${weight} ${size}px ${font}`;
    pen.fillStyle = color;
    let shownText = text;
    while (shownText.length > 1 && pen.measureText(shownText).width > 1200 - x - 70) shownText = shownText.slice(0, -2) + "…";
    pen.fillText(shownText, x, y);
    return pen.measureText(shownText).width;
  };
  pen.fillStyle = "#0b0b0b";
  pen.fillRect(0, 0, 1200, 630);
  write(`The most expensive line in ${line.file.project}`, 70, 90, 30, "#9c9c9c");
  const costWidth = write(format(line.cost) + period(), 66, 230, 120, accent, 800);
  const what = mode === "mem" ? "of peak memory" : mode === "dollars" ? "of the cost" : "of the CPU time";
  write(`${percentOf(line)} ${what}`, 100 + costWidth, 230, 34, "#efefef");
  pen.fillStyle = "#171717";
  pen.fillRect(70, 280, 1060, 110);
  pen.fillStyle = accent;
  pen.fillRect(70, 280, 8, 110);
  write(line.row.code.trim(), 104, 346, 32, "#efefef", 500, mono);
  write(`${line.file.path}:${line.row.number}  ·  ${line.row.owner}`, 70, 440, 26, "#9c9c9c");
  const totals = line.file.versions.filter((v) => kind in v.total).map((v) => v.total[kind] * rate);
  if (totals.length > 1) write(`Whole run: ${format(totals[0])} → ${format(totals[totals.length - 1])} over ${totals.length} commits`, 70, 490, 26, "#efefef");
  if (mode === "dollars") write(byId("provider").value === BILL ? "Estimate from a monthly bill" : `Estimate: ${Number(byId("runs").value).toLocaleString("en-US")} runs${byId("provider").value === OWN ? "" : " on " + machine[0]}`, 70, 535, 22, "#9c9c9c");
  ramp.forEach((color, index) => {
    pen.fillStyle = color;
    pen.fillRect(70 + index * 240 / ramp.length, 570, 240 / ramp.length + 1, 14);
  });
  write("cost-blame · git blame for what code costs to run", 330, 585, 22, "#9c9c9c");
  return canvas;
}
byId("share").addEventListener("click", () => {
  const kind = mode === "mem" ? "mem" : "cpu", rate = mode === "dollars" ? dollarRate() : 1;
  const link = document.createElement("a");
  link.download = `${DATA.project}-cost-blame.png`;
  link.href = pictureOf(costliestLines(kind, rate)[0], kind, rate).toDataURL("image/png");
  link.click();
});
if (files.length > 1) {
  files.forEach((file, index) => { add(byId("file"), "option", "", file.path).value = index; });
  byId("fileBox").hidden = false;
}
if (DATA.waiting) {
  byId("waiting").hidden = false;
  byId("waitingTitle").textContent = `Also waited ${DATA.waiting.total.toFixed(2)} s, not counted as CPU time`;
  for (const line of DATA.waiting.lines) {
    const row = add(add(byId("waitingLines"), "li"), "div");
    add(row, "span", "cost", line.seconds.toFixed(2) + " s");
    add(row, "span", "share", Math.round(line.seconds / DATA.waiting.total * 100) + "%");
    add(row, "span", "place", `${line.path}:${line.line}`);
    add(row, "code", "", line.code);
  }
}
byId("file").addEventListener("change", () => showFile(Number(byId("file").value)));
const tip = byId("tip");
function showTip(event) {
  const cell = event.target.closest?.("[data-tip]");
  tip.hidden = !cell;
  if (!cell) return;
  tip.textContent = cell.dataset.tip;
  const box = cell.getBoundingClientRect();
  tip.style.left = Math.max(8, Math.min(box.left, innerWidth - tip.offsetWidth - 8)) + "px";
  const below = box.bottom + 6;
  tip.style.top = (below + tip.offsetHeight > innerHeight ? box.top - tip.offsetHeight - 6 : below) + "px";
}
document.addEventListener("pointerover", showTip);
document.addEventListener("focusin", showTip);
document.addEventListener("scroll", () => { tip.hidden = true; }, true);
document.querySelectorAll("[data-mode]").forEach((b) => b.addEventListener("click", () => { mode = b.dataset.mode; draw(); }));
byId("provider").addEventListener("change", () => { listMachines(); draw(); });
byId("machine").addEventListener("change", draw);
for (const id of ["bill", "own", "runs"]) byId(id).addEventListener("input", draw);
byId("hot").addEventListener("change", draw);
byId("jump").addEventListener("click", () => {
  const stars = [...document.querySelectorAll("td.heaviest")];
  // The newest commit's star, which is the one furthest to the right.
  const star = stars.reduce((best, cell) => cell.cellIndex > best.cellIndex ? cell : best, stars[0]);
  star.scrollIntoView({block: "center", inline: "nearest"});
  star.focus({preventScroll: true});
});
draw();
document.querySelector(".scroll").scrollLeft = 1e6; // newest commit first on small screens
