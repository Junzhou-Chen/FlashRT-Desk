const $ = (q) => document.querySelector(q);
const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const paths = {
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.4"/><rect x="14" y="3" width="7" height="7" rx="1.4"/><rect x="3" y="14" width="7" height="7" rx="1.4"/><rect x="14" y="14" width="7" height="7" rx="1.4"/>',
  cube: '<path d="m12 2 9 5v10l-9 5-9-5V7l9-5Zm0 10 9-5M3 7l9 5v10"/>',
  cpu: '<rect x="5" y="5" width="14" height="14" rx="2.5"/><rect x="9" y="9" width="6" height="6" rx=".8"/><path d="M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3"/>',
  layers: '<path d="m12 3 9 5-9 5-9-5 9-5Zm-9 9 9 5 9-5M3 16l9 5 9-5"/>',
  monitor:
    '<rect x="2.5" y="4" width="19" height="13" rx="2"/><path d="M12 17v4m-4 0h8"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  arrow: '<path d="M4 12h15m-6-6 6 6-6 6"/>',
  chevron: '<path d="m9 5 7 7-7 7"/>',
  close: '<path d="m6 6 12 12M18 6 6 18"/>',
  play: '<path d="m8 5 11 7-11 7z"/>',
  activity: '<path d="M2 12h5l3-8 4 16 3-8h5"/>',
  search: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
  server:
    '<rect x="3" y="3" width="18" height="7" rx="2"/><rect x="3" y="14" width="18" height="7" rx="2"/><path d="M7 6.5h.1m-.1 11h.1m7-11h3m-3 11h3"/>',
  chat: '<path d="M21 15a3 3 0 0 1-3 3H9l-5 3v-5a3 3 0 0 1-1-2V7a3 3 0 0 1 3-3h12a3 3 0 0 1 3 3v8Z"/><path d="M7 9h10m-10 4h6"/>',
  image:
    '<rect x="3" y="3" width="18" height="18" rx="3"/><circle cx="9" cy="9" r="1.5"/><path d="m4 17 5-4 3 2 4-6 5 7"/>',
  spark:
    '<path d="m12 3 2.3 6.7L21 12l-6.7 2.3L12 21l-2.3-6.7L3 12l6.7-2.3L12 3Z"/>',
  book: '<path d="M12 6c-3-2-6-2-10-1v14c4-1 7-1 10 1 3-2 6-2 10-1V5c-4-1-7-1-10 1v14"/>',
  terminal: '<path d="m4 6 6 6-6 6m9 0h7"/>',
  link: '<path d="m9 15 6-6m-7 4-2 2a3 3 0 0 0 4 4l3-3m-2-8 3-3a3 3 0 1 1 4 4l-2 2"/>',
  upload: '<path d="M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="1"/>',
  refresh: '<path d="M20 10a8 8 0 1 0-1 7m1-13v6h-6"/>',
  bolt: '<path d="m14 2-11 12h8l-1 8 11-13h-8l1-7Z"/>',
  folder: '<path d="M3 6h6l2 2h10v11H3V6Z"/>',
  route:
    '<circle cx="5" cy="7" r="2"/><circle cx="19" cy="17" r="2"/><path d="M7 7h7a3 3 0 0 1 0 6h-4a2 2 0 0 0 0 4h7"/>',
};
function icon(name, size = 18) {
  return (
    '<svg class="icon" width="' +
    size +
    '" height="' +
    size +
    '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.65" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
    (paths[name] || paths.cube) +
    "</svg>"
  );
}
const names = {
  home: "Overview",
  models: "Model library",
  devices: "Devices",
  runs: "Deployments",
};
const statusName = {
  starting: "Starting",
  ready: "Running",
  stopped: "Stopped",
  failed: "Failed",
};
const meta = {
  chat: ["chat", "Chat"],
  vision: ["image", "Visual question answering"],
  classify: ["image", "Image classification"],
  diffusion: ["spark", "Image generation"],
  video: ["play", "Video generation"],
  search: ["book", "Guide search"],
};
let state = { devices: [], models: [], jobs: [] },
  page = "home",
  jobId = "",
  filter = "All",
  search = "",
  online = false,
  polling = false,
  activeDetail = null;
let timer,
  returnFocus = null;
const modelOf = (id) => state.models.find((m) => m.id === id);
const deviceOf = (id) => state.devices.find((d) => d.id === id);
const active = (j) => ["ready", "starting"].includes(j.status);
function notify(text) {
  const t = $("#toast");
  t.textContent = text;
  t.classList.add("show");
  clearTimeout(timer);
  timer = setTimeout(() => t.classList.remove("show"), 4200);
}
async function api(path, data) {
  const result = await fetch(
    "/api/" + path,
    data === undefined
      ? {}
      : {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-Desk-Client": "1" },
          body: JSON.stringify(data),
        },
  );
  const body = await result.json();
  if (!result.ok) throw Error(body.error || "Request failed");
  return body;
}
function nav(p, id = "") {
  location.hash = p + (id ? "/" + id : "");
}
function badge(status) {
  return (
    '<span class="badge ' +
    esc(status) +
    '"><i></i>' +
    esc(statusName[status] || status) +
    "</span>"
  );
}
function logo(m) {
  return (
    '<span class="model-logo ' +
    esc(m.group) +
    '">' +
    icon(meta[m.adapter][0], 24) +
    "</span>"
  );
}
function button(text, action, style = "secondary", symbol = "", id = "") {
  return (
    '<button type="button" class="btn ' +
    style +
    '" data-act="' +
    action +
    '" data-id="' +
    esc(id) +
    '">' +
    (symbol ? icon(symbol, 16) : "") +
    esc(text) +
    "</button>"
  );
}
function frame() {
  const item = (key, symbol) =>
    '<a href="#' +
    key +
    '" aria-label="' +
    names[key] +
    '" class="navitem ' +
    (page === key ? "selected" : "") +
    '" ' +
    (page === key ? 'aria-current="page"' : "") +
    ">" +
    icon(symbol) +
    "<span>" +
    names[key] +
    "</span></a>";
  $("#rail").innerHTML =
    '<a class="brand" href="#home"><img src="/assets/mark.svg" width="32" height="32" alt=""><span>FlashRT <b>Desk</b></span></a><div class="railbody"><div class="navcap">Workspace</div><nav>' +
    item("home", "grid") +
    item("runs", "layers") +
    '</nav><div class="navcap second">Resources</div><nav>' +
    item("models", "cube") +
    item("devices", "cpu") +
    '<a class="navitem" href="/guide.html" aria-label="User guide">' +
    icon("book") +
    '<span>User guide</span></a>' +
    '</nav></div><div class="railfoot"><span class="appicon">' +
    icon("terminal", 17) +
    "</span><div><strong>Local workspace</strong><small>FlashRT Desk · v0.1.0</small></div></div>";
  $("#top").innerHTML =
    '<span class="crumb">' +
    icon("folder", 16) +
    " Workspace <em>/</em> <strong>" +
    names[page] +
    '</strong></span><span class="connection ' +
    (online ? "" : "off") +
    '"><i></i>' +
    (online ? "Service online" : "Disconnected") +
    "</span>";
}
function section(title, link, act) {
  return (
    '<div class="section-head"><div><h2>' +
    title +
    "</h2></div>" +
    (link
      ? '<button class="link" data-act="' +
        act +
        '">' +
        link +
        icon("arrow", 15) +
        "</button>"
      : "") +
    "</div>"
  );
}
function cards(models) {
  return models
    .map(
      (m) =>
        '<button class="model-card ' +
        esc(m.group) +
        '" data-act="deploy" data-id="' +
        esc(m.id) +
        '"><div class="cardtop">' +
        logo(m) +
        '<span class="kind">' +
        esc(m.kind) +
        "</span></div><strong>" +
        esc(m.name) +
        '</strong><span class="publisher">' +
        esc(m.author) +
        '</span><div class="cardbottom"><span>' +
        esc(
          m.adapter === "search"
            ? "Built-in Python"
            : ["video", "diffusion"].includes(m.adapter)
              ? "Diffusers"
              : "Transformers",
        ) +
        "</span>" +
        icon("arrow", 16) +
        "</div></button>",
    )
    .join("");
}
function hero() {
  return (
    '<section class="hero"><div class="hero-copy"><h1>Model deployment<span>.</span></h1><p>Choose a model and run it on your own hardware.</p><div class="actions">' +
    button("New deployment", "deploy", "primary", "plus") +
    '<a href="#models" class="btn ghost">Browse models ' +
    icon("arrow", 15) +
    '</a></div></div><div class="hero-art"><img src="/assets/compute.jpg" alt="" fetchpriority="high"></div></section>'
  );
}
function stats() {
  const entries = [
    ["cpu", "Registered devices", state.devices.length, "devices"],
    [
      "activity",
      "Running services",
      state.jobs.filter((j) => j.status === "ready").length,
      "runs",
    ],
    ["cube", "Registered models", state.models.length, "models"],
  ];
  return (
    '<div class="stats">' +
    entries
      .map(
        ([i, n, v, p]) =>
          '<a href="#' +
          p +
          '" class="stat"><span class="stat-icon">' +
          icon(i, 22) +
          "</span><div><span>" +
          n +
          "</span><strong>" +
          v +
          "</strong></div>" +
          icon("chevron", 15) +
          "</a>",
      )
      .join("") +
    "</div>"
  );
}
function jobList(rows) {
  if (!rows.length)
    return (
      '<div class="empty"><span class="emptyicon">' +
      icon("layers", 23) +
      "</span><div><strong>No deployments yet</strong><p>Try Desk Guide to run your first deployment offline.</p></div>" +
      button("Try Desk Guide", "deploy", "secondary", "", "desk-guide") +
      "</div>"
    );
  return (
    '<div class="tablewrap"><table><thead><tr><th>Model</th><th>Device</th><th>Status</th><th>Created</th><th></th></tr></thead><tbody>' +
    rows
      .map(
        (j) =>
          "<tr><td><b>" +
          esc(modelOf(j.model)?.name || j.model) +
          "</b></td><td>" +
          esc(deviceOf(j.device)?.name || j.device) +
          "</td><td>" +
          badge(j.status) +
          '</td><td class="mono">' +
          esc(
            new Date(j.created * 1000).toLocaleString("en-US", {
              month: "2-digit",
              day: "2-digit",
              hour: "2-digit",
              minute: "2-digit",
            }),
          ) +
          '</td><td><a href="#runs/' +
          j.id +
          '">Details →</a></td></tr>',
      )
      .join("") +
    "</tbody></table></div>"
  );
}
function title(title, desc, btn = "") {
  return (
    '<div class="pagehead"><div><h1>' +
    title +
    "</h1><p>" +
    desc +
    "</p></div>" +
    btn +
    "</div>"
  );
}
function home() {
  return (
    hero() +
    stats() +
    section("Model library", "View all", "models") +
    '<div class="cards featured">' +
    cards(state.models.slice(0, 3)) +
    "</div>" +
    section("Recent deployments", "View history", "runs") +
    jobList(state.jobs.slice(0, 4))
  );
}
function catalog() {
  let visible = state.models.filter(
    (m) =>
      (filter === "All" || m.kind === filter) &&
      (m.name + " " + m.author + " " + m.source)
        .toLowerCase()
        .includes(search.toLowerCase()),
  );
  return (
    '<div class="cards catalog">' +
    cards(visible) +
    "</div>" +
    (!visible.length ? '<div class="empty">No matching models.</div>' : "")
  );
}
function models() {
  return (
    title(
      "Model library",
      "Choose a model or import one that works with an available adapter.",
      button("Import model", "import", "primary", "plus"),
    ) +
    '<div class="toolbar"><div class="filters">' +
    ["All", ...new Set(state.models.map((m) => m.kind))]
      .map(
        (k) =>
          '<button class="' +
          (k === filter ? "on" : "") +
          '" data-act="filter" data-id="' +
          esc(k) +
          '">' +
          esc(k) +
          "</button>",
      )
      .join("") +
    '</div><label class="search">' +
    icon("search", 16) +
    '<input id="query" placeholder="Search models" value="' +
    esc(search) +
    '"></label></div><div id="catalog">' +
    catalog() +
    "</div>"
  );
}
function memoryDetails(memory) {
  if (!memory?.accelerator_total) return "";
  const gib = (bytes) => (bytes / 2 ** 30).toFixed(1) + " GiB";
  return (
    "</dd><dt>GPU at last check</dt><dd>" +
    gib(memory.accelerator_free) +
    " free / " +
    gib(memory.accelerator_total) +
    (memory.host_available == null
      ? ""
      : "</dd><dt>Host memory available</dt><dd>" + gib(memory.host_available))
  );
}
function devices() {
  return (
    title(
      "Devices",
      "Connect a local Python environment or a remote host over SSH.",
      button("Add device", "device", "primary", "plus"),
    ) +
    '<div class="devicegrid">' +
    state.devices
      .map(
        (d) =>
          '<article class="devicecard"><div class="cardtop"><span class="devlogo">' +
          icon(d.kind === "local" ? "monitor" : "server", 22) +
          '</span><span class="kind">' +
          (d.kind === "local" ? "Local" : "SSH") +
          (d.id === state.default_device ? " · Default" : "") +
          "</span></div><h3>" +
          esc(d.name) +
          '</h3><p class="muted">' +
          esc(
            d.host
              ? d.host + (d.jump_host ? " via " + d.jump_host : "")
              : "Local Python environment",
          ) +
          "</p><dl><dt>Interpreter</dt><dd>" +
          esc(d.python) +
          "</dd><dt>Compute device</dt><dd>" +
          esc(
            d.info?.devices
              ? Object.values(d.info.devices).join(" · ")
              : "Not checked yet",
          ) +
          memoryDetails(d.info?.memory) +
          "</dd><dt>System</dt><dd>" +
          esc(
            d.info?.system
              ? d.info.system +
                  " · " +
                  d.info.arch +
                  " · Python " +
                  d.info.python
              : "—",
          ) +
          "</dd></dl>" +
          (d.info?.error
            ? '<p class="error">' + esc(d.info.error) + "</p>"
            : "") +
          (d.jump_host
            ? '<details class="ssh-help"><summary>SSH password sign-in</summary><p>Run this in a local terminal and keep it open while using this device.</p><code>' +
              esc(
                "ssh -MN -J " + d.jump_host + " -S ~/.ssh/flashrt-%C " + d.host,
              ) +
              "</code></details>"
            : "") +
          '<div class="device-actions">' +
          button("Check environment", "probe", "secondary", "refresh", d.id) +
          button("Settings", "device-settings", "secondary", "", d.id) +
          "</div>" +
          "</article>",
      )
      .join("") +
    "</div>"
  );
}
function deploymentForm(id = "", previous = null) {
  const m = modelOf(id) || state.models[0];
  modal(
    "New deployment",
    "Choose a model, a device and a source for its weights.",
    '<label>Model<select name="model" aria-label="Model">' +
      state.models
        .map(
          (x) =>
            '<option value="' +
            esc(x.id) +
            '" ' +
            (x.id === m.id ? "selected" : "") +
            ">" +
            esc(x.name) +
            " · " +
            esc(x.kind) +
            "</option>",
        )
        .join("") +
      '</select></label><label>Device<select name="device" aria-label="Device">' +
      state.devices
        .map(
          (d) =>
            '<option value="' +
            esc(d.id) +
            '" ' +
            (d.id === (previous?.device || state.default_device)
              ? "selected"
              : "") +
            ">" +
            esc(d.name) +
            " · " +
            esc(d.kind === "local" ? "Local" : "SSH") +
            "</option>",
        )
        .join("") +
      '</select></label><div id="requirements"></div><label>Compute backend<select name="target" aria-label="Compute backend"></select></label><label class="source">Model ID or weights path on the device<input name="source" value="' +
      esc(previous?.source || m.source) +
      '" required></label><label class="check"><input name="offline" type="checkbox" ' +
      (previous?.offline ? "checked" : "") +
      '>Use only local weights or cached files</label><p class="formnote"><a href="/guide.html#browser" target="_blank" rel="noopener">Deployment walkthrough ↗</a></p>',
    "Start deployment",
    async (f) => {
      const j = await api("deployments", {
        model: f.model.value,
        device: f.device.value,
        target: f.target.value,
        source: f.source.value,
        offline: f.offline.checked,
      });
      return () => nav("runs", j.id);
    },
  );
  const f = $("#dialog form").elements;
  let current;
  const update = () => {
    const m = modelOf(f.model.value),
      d = deviceOf(f.device.value),
      core = m.adapter === "search",
      info = d.info;
    const selection = m.id + "/" + d.id;
    if (current !== selection) {
      const saved =
        (!current && previous) ||
        (d.weight_paths?.[m.id] && {
          source: d.weight_paths[m.id],
          offline: true,
        }) ||
        state.jobs.find(
          (j) => j.model === m.id && j.device === d.id && j.actual,
        );
      f.source.value = saved?.source || m.source;
      f.offline.checked = Boolean(saved?.offline);
      current = selection;
    }
    const target = f.target.value || previous?.target || "auto";
    const choices = core
      ? ["auto", "cpu"]
      : info?.devices
        ? ["auto", ...Object.keys(info.devices)]
        : ["auto", "cpu", "cuda", "rocm", "mps"];
    f.target.innerHTML = choices
      .map(
        (v) =>
          '<option value="' +
          v +
          '" ' +
          (v === target ? "selected" : "") +
          ">" +
          {
            auto: "Automatic",
            cpu: "CPU",
            cuda: "NVIDIA CUDA",
            rocm: "AMD ROCm",
            mps: "Apple MPS",
          }[v] +
          "</option>",
      )
      .join("");
    f.source.readOnly = core;
    f.offline.disabled = core;
    const deps = state.requirements?.[m.adapter] || [];
    const missing = info?.packages ? deps.filter((n) => !info.packages[n]) : [];
    $("#requirements").innerHTML =
      '<div class="hint">' +
      icon("cpu", 16) +
      "<span>" +
      esc(
        core
          ? "Desk Guide runs on the CPU using the Python standard library."
          : info?.error
            ? "The last environment check failed. Open Devices to try again."
            : missing.length
              ? "Missing packages: " +
                missing.join(", ") +
                ". Open Devices to add a Python environment with these packages."
              : info?.devices
                ? "Last detected: " + Object.values(info.devices).join(", ")
                : "The worker will check available backends and packages when it starts.",
      ) +
      "</span></div>";
  };
  f.model.onchange = update;
  f.device.onchange = update;
  update();
}
function modal(heading, desc, fields, submit, handle) {
  if ($("#dialog").open) $("#dialog").close();
  returnFocus = document.activeElement;
  const dialog = $("#dialog");
  dialog.innerHTML =
    '<form><div class="dialogtop"><div><h2>' +
    heading +
    "</h2><p>" +
    desc +
    '</p></div><button class="iconbtn" type="button" data-act="dismiss" aria-label="Close">' +
    icon("close") +
    '</button></div><div class="fields">' +
    fields +
    '</div><p class="error formerror" role="alert"></p><footer>' +
    button("Cancel", "dismiss") +
    '<button type="submit" class="btn primary">' +
    submit +
    icon("arrow", 15) +
    "</button></footer></form>";
  dialog.showModal();
  dialog.querySelector("form").onsubmit = async (e) => {
    e.preventDefault();
    const f = e.target,
      b = f.querySelector("[type=submit]");
    b.disabled = true;
    try {
      const next = await handle(f.elements);
      dialog.close();
      await refresh(true);
      next?.();
    } catch (err) {
      f.querySelector(".formerror").textContent = err.message;
    } finally {
      b.disabled = false;
    }
  };
}
function deviceSettings(id) {
  const d = deviceOf(id),
    models = state.models.filter((m) => m.adapter !== "search");
  const paths = models
    .map(
      (m) =>
        "<label>" +
        esc(m.name) +
        '<input name="weights-' +
        esc(m.id) +
        '" value="' +
        esc(d.weight_paths?.[m.id] || "") +
        '" placeholder="Path on this device"></label>',
    )
    .join("");
  modal(
    "Device settings",
    d.name,
    '<label>Worker directory (optional)<input name="directory" placeholder="Path on the device" value="' +
      esc(d.directory) +
      '"></label><label class="check"><input type="checkbox" name="preferred" ' +
      (state.default_device === id ? "checked" : "") +
      ">Use this device for new deployments</label>" +
      '<details class="weight-paths"><summary>Model weights on this device</summary><p>Set a directory to load a preset offline. Leave it blank to use the model library source.</p>' +
      paths +
      "</details>",
    "Save settings",
    async (f) => {
      const weight_paths = Object.fromEntries(
        models
          .map((m) => [m.id, f.namedItem("weights-" + m.id).value.trim()])
          .filter(([, value]) => value),
      );
      await api("devices/" + id + "/settings", {
        directory: f.directory.value,
        default: f.preferred.checked,
        weight_paths,
      });
      return () => notify("Device settings saved");
    },
  );
}
function deviceForm() {
  modal(
    "Add device",
    "You can register a separate device entry for each Python environment.",
    '<label>Name<input name="name" placeholder="e.g. Lab workstation" required maxlength="60"></label><label>Connection<select name="kind" aria-label="Connection"><option value="ssh">Remote SSH</option><option value="local">Local Python environment</option></select></label><label id="hostfield">SSH host<input name="host" placeholder="Host alias or user@host" required></label><label id="jumpfield">Jump host (optional)<input name="jump_host" placeholder="SSH alias for a gateway"></label><label>Python interpreter<input name="python" value="python3" required></label><p class="formnote">SSH uses your local keys and known_hosts file. Enter a jump host above or use ProxyJump in your SSH config.</p>',
    "Save device",
    async (f) => {
      const d = await api("devices", {
        name: f.name.value,
        kind: f.kind.value,
        host: f.host.value,
        jump_host: f.jump_host.value,
        python: f.python.value,
      });
      return () => {
        nav("devices");
        probe(d.id);
      };
    },
  );
  const f = $("#dialog form").elements;
  f.kind.onchange = () => {
    $("#hostfield").hidden = f.kind.value !== "ssh";
    $("#jumpfield").hidden = f.kind.value !== "ssh";
    f.host.required = f.kind.value === "ssh";
  };
}
function importForm() {
  modal(
    "Import model",
    "Choose the device when you deploy the model.",
    '<label>Display name<input name="name" required maxlength="80" placeholder="My model"></label><label>Compatible preset<select name="preset" aria-label="Compatible preset">' +
      state.models
        .filter((m) => m.adapter !== "search" && m.author !== "Custom model")
        .map(
          (m) =>
            '<option value="' +
            esc(m.id) +
            '">' +
            esc(m.name) +
            " · " +
            esc(m.kind) +
            "</option>",
        )
        .join("") +
      '</select></label><label>Model ID or absolute weights path<input name="source" required placeholder="organization/model-name"></label><p class="formnote"><a href="/guide.html#model" target="_blank" rel="noopener">How to choose a compatible preset ↗</a></p>',
    "Import model",
    async (f) => {
      await api("models", {
        name: f.name.value,
        adapter: modelOf(f.preset.value).adapter,
        preset: f.preset.value,
        source: f.source.value,
      });
      return () => {
        filter = "All";
        search = "";
        nav("models");
        render();
        notify("Model imported");
      };
    },
  );
}
async function probe(id) {
  const b = [...document.querySelectorAll("[data-act=probe]")].find(
    (x) => x.dataset.id === id,
  );
  if (b) {
    b.disabled = true;
    b.textContent = "Checking…";
  }
  try {
    const d = await api("devices/" + id + "/probe", {});
    await refresh(true);
    notify(
      d.info.error
        ? "Environment check failed. See the device details."
        : "Environment check complete",
    );
  } catch (err) {
    notify(err.message);
  } finally {
    if (b) b.disabled = false;
  }
}
function detail(j) {
  const m = modelOf(j.model),
    d = deviceOf(j.device),
    needsImage = ["classify", "vision"].includes(m.adapter);
  return (
    '<a class="back" href="#runs">← Back to deployments</a>' +
    title(
      esc(m.name),
      esc(d.name) + " · " + esc(j.actual || j.target) + " · " + esc(j.source),
      active(j)
        ? button("Stop service", "stop", "secondary", "stop", j.id)
        : button("Redeploy", "retry", "primary", "refresh", j.id),
    ) +
    '<div class="detailgrid"><section class="panel"><div class="panhead"><h2>Test inference</h2>' +
    badge(j.status) +
    '</div><form id="infer"><div class="fields">' +
    (needsImage
      ? '<label>Input image<input name="photo" type="file" accept="image/png,image/jpeg,image/webp" required></label>'
      : "") +
    (m.adapter !== "classify"
      ? '<label>Prompt<textarea name="text" rows="4" required maxlength="8192">' +
        esc(m.example) +
        "</textarea></label>"
      : "") +
    '</div><button class="btn primary" ' +
    (j.status !== "ready" ? "disabled" : "") +
    ">" +
    icon("play", 14) +
    'Run test</button></form><div id="answer" aria-live="polite"></div></section><section class="panel"><div class="panhead"><h2>Logs</h2>' +
    icon("terminal") +
    "</div>" +
    (j.error ? '<p class="error">' + esc(j.error) + "</p>" : "") +
    '<div id="logs" class="logs">' +
    logs(j) +
    "</div></section></div>"
  );
}
function logs(j) {
  return j.logs
    .slice(-65)
    .map(
      (l) =>
        "<div><time>" +
        esc(
          new Date(l.stamp * 1000).toLocaleTimeString("en-US", {
            hour12: false,
          }),
        ) +
        "</time><span>" +
        esc(l.line) +
        "</span></div>",
    )
    .join("");
}
async function infer(e) {
  e.preventDefault();
  const f = e.target,
    b = f.querySelector("button");
  b.disabled = true;
  b.textContent = "Running…";
  const key = jobId,
    el = $("#answer");
  el.textContent = "";
  try {
    const file = f.elements.photo?.files[0];
    if (file && file.size > 6 * 1024 * 1024)
      throw Error("Choose an image of 6 MB or less.");
    const image = file
      ? await new Promise((res, rej) => {
          const r = new FileReader();
          r.onload = () => res(r.result.split(",")[1]);
          r.onerror = rej;
          r.readAsDataURL(file);
        })
      : "";
    const out = await api("deployments/" + key + "/infer", {
      text: f.elements.text?.value || "",
      image,
    });
    if (jobId !== key) return;
    el.innerHTML =
      '<div class="answerhead">Output <span>' +
      out.elapsed_ms +
      " ms</span></div>" +
      (out.output.animation
        ? '<img class="resultimg" alt="Generated video preview" src="data:image/webp;base64,' +
          esc(out.output.animation) +
          '"><p>' +
          esc(out.output.frames) +
          " frames · " +
          esc(out.output.fps) +
          " fps</p>"
        : out.output.image
          ? '<img class="resultimg" alt="Generated image" src="data:image/png;base64,' +
            esc(out.output.image) +
            '">'
          : out.output.labels
            ? "<ol>" +
              out.output.labels
                .map(
                  (x) =>
                    "<li>" +
                    esc(x.name) +
                    " <small>" +
                    Math.round(x.score * 100) +
                    "%</small></li>",
                )
                .join("") +
              "</ol>"
            : "<p>" + esc(out.output.text) + "</p>");
  } catch (err) {
    el.textContent = err.message;
  } finally {
    b.disabled = activeDetail?.status !== "ready";
    b.innerHTML = icon("play", 14) + "Run test";
  }
}
function render() {
  frame();
  $("#main").innerHTML =
    page === "home"
      ? home()
      : page === "models"
        ? models()
        : page === "devices"
          ? devices()
          : jobId
            ? activeDetail
              ? detail(activeDetail)
              : "<p>Loading deployment…</p>"
            : title(
                "Deployments",
                "View services and logs across your devices.",
                button("New deployment", "deploy", "primary", "plus"),
              ) + jobList(state.jobs);
  if ($("#infer")) $("#infer").onsubmit = infer;
  if ($("#query"))
    $("#query").oninput = (e) => {
      search = e.target.value;
      $("#catalog").innerHTML = catalog();
    };
}
async function refresh(force = false) {
  const hash = location.hash;
  let s;
  try {
    s = await api("state");
  } catch (err) {
    online = false;
    frame();
    if (!state.models.length)
      $("#main").innerHTML =
        '<div class="empty">Could not reach the local service. ' +
        button("Retry", "refresh") +
        "</div>";
    return;
  }
  if (hash !== location.hash) return;
  const changed = JSON.stringify(state) !== JSON.stringify(s) || !online;
  state = s;
  online = true;
  if (page === "runs" && jobId) {
    const id = jobId;
    try {
      const d = await api("deployments/" + id);
      if (jobId !== id) return;
      let prev = activeDetail;
      activeDetail = d;
      if (force || !prev || prev.status !== d.status || !$("#logs")) render();
      else if (
        prev.logs.length !== d.logs.length ||
        prev.logs.at(-1)?.stamp !== d.logs.at(-1)?.stamp
      )
        $("#logs").innerHTML = logs(d);
      return;
    } catch (err) {
      if (id === jobId) {
        notify(err.message);
        nav("runs");
      }
      return;
    }
  }
  if (force || changed) render();
}
async function route() {
  const [p, id] = (location.hash.slice(1) || "home").split("/");
  page = Object.hasOwn(names, p) ? p : "home";
  jobId = page === "runs" && id ? id : "";
  activeDetail = null;
  window.scrollTo(0, 0);
  await refresh(true);
}
document.addEventListener("click", async (e) => {
  const el = e.target.closest("[data-act]");
  if (!el) return;
  const a = el.dataset.act,
    id = el.dataset.id;
  try {
    if (a === "deploy") deploymentForm(id);
    else if (a === "dismiss") $("#dialog").close();
    else if (a === "import") importForm();
    else if (a === "device") deviceForm();
    else if (a === "device-settings") deviceSettings(id);
    else if (a === "probe") await probe(id);
    else if (a === "filter") {
      filter = id;
      render();
    } else if (a === "refresh") await refresh(true);
    else if (a === "retry") {
      const j = state.jobs.find((x) => x.id === id);
      deploymentForm(j.model, j);
    } else if (a === "stop") {
      el.disabled = true;
      await api("deployments/" + id + "/stop", {});
      await refresh(true);
    } else if (names[a]) nav(a);
  } catch (err) {
    notify(err.message);
  }
});
$("#dialog").addEventListener(
  "close",
  () => returnFocus?.isConnected && returnFocus.focus(),
);
window.addEventListener("hashchange", route);
route();
setInterval(async () => {
  if (polling || document.hidden || $("#dialog").open) return;
  polling = true;
  try {
    await refresh();
  } finally {
    polling = false;
  }
}, 2500);
