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
  home: "部署总览",
  models: "模型库",
  devices: "设备管理",
  runs: "部署记录",
};
const statusName = {
  starting: "启动中",
  ready: "运行中",
  stopped: "已停止",
  failed: "启动失败",
};
const meta = {
  chat: ["chat", "文本对话"],
  vision: ["image", "视觉问答"],
  classify: ["image", "图像分类"],
  diffusion: ["spark", "图像生成"],
  search: ["book", "文档检索"],
};
let state = { devices: [], models: [], jobs: [] },
  page = "home",
  jobId = "",
  filter = "全部",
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
  if (!result.ok) throw Error(body.error || "请求失败");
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
    '<a class="brand" href="#home"><img src="/assets/mark.svg" width="32" height="32" alt=""><span>FlashRT <b>Desk</b></span></a><div class="railbody"><div class="navcap">工作空间</div><nav>' +
    item("home", "grid") +
    item("runs", "layers") +
    '</nav><div class="navcap second">资源</div><nav>' +
    item("models", "cube") +
    item("devices", "cpu") +
    '</nav></div><div class="railfoot"><span class="appicon">' +
    icon("terminal", 17) +
    "</span><div><strong>本地工作台</strong><small>FlashRT Desk · v0.1.0</small></div></div>";
  $("#top").innerHTML =
    '<span class="crumb">' +
    icon("folder", 16) +
    " 工作空间 <em>/</em> <strong>" +
    names[page] +
    '</strong></span><span class="connection ' +
    (online ? "" : "off") +
    '"><i></i>' +
    (online ? "控制服务在线" : "连接中断") +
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
            ? "Python 内置"
            : m.adapter === "diffusion"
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
    '<section class="hero"><div class="hero-copy"><h1>模型部署工作台<span>.</span></h1><p>选择模型和设备，在自己的硬件上运行推理。</p><div class="actions">' +
    button("新建部署", "deploy", "primary", "plus") +
    '<a href="#models" class="btn ghost">浏览模型库 ' +
    icon("arrow", 15) +
    '</a></div></div><div class="hero-art"><img src="/assets/compute.jpg" alt="" fetchpriority="high"></div></section>'
  );
}
function stats() {
  const entries = [
    ["cpu", "已接入设备", state.devices.length, "台", "devices"],
    [
      "activity",
      "运行中服务",
      state.jobs.filter((j) => j.status === "ready").length,
      "个",
      "runs",
    ],
    ["cube", "已注册模型", state.models.length, "个", "models"],
  ];
  return (
    '<div class="stats">' +
    entries
      .map(
        ([i, n, v, u, p]) =>
          '<a href="#' +
          p +
          '" class="stat"><span class="stat-icon">' +
          icon(i, 22) +
          "</span><div><span>" +
          n +
          "</span><strong>" +
          v +
          " <small>" +
          u +
          "</small></strong></div>" +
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
      "</span><div><strong>暂无部署记录</strong><p>可以先运行内置的 Desk Guide，体验一次离线部署。</p></div>" +
      button("试用 Desk Guide", "deploy", "secondary", "", "desk-guide") +
      "</div>"
    );
  return (
    '<div class="tablewrap"><table><thead><tr><th>模型</th><th>设备</th><th>状态</th><th>创建时间</th><th></th></tr></thead><tbody>' +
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
            new Date(j.created * 1000).toLocaleString("zh-CN", {
              month: "2-digit",
              day: "2-digit",
              hour: "2-digit",
              minute: "2-digit",
            }),
          ) +
          '</td><td><a href="#runs/' +
          j.id +
          '">详情 →</a></td></tr>',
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
    section("模型库", "查看全部", "models") +
    '<div class="cards featured">' +
    cards(state.models.slice(0, 3)) +
    "</div>" +
    section("最近部署", "查看记录", "runs") +
    jobList(state.jobs.slice(0, 4))
  );
}
function catalog() {
  let visible = state.models.filter(
    (m) =>
      (filter === "全部" || m.kind === filter) &&
      (m.name + " " + m.author + " " + m.source)
        .toLowerCase()
        .includes(search.toLowerCase()),
  );
  return (
    '<div class="cards catalog">' +
    cards(visible) +
    "</div>" +
    (!visible.length ? '<div class="empty">没有匹配的模型。</div>' : "")
  );
}
function models() {
  return (
    title(
      "模型库",
      "选择已有模型，或注册使用相同推理接口的自定义模型。",
      button("导入模型", "import", "primary", "plus"),
    ) +
    '<div class="toolbar"><div class="filters">' +
    ["全部", ...new Set(state.models.map((m) => m.kind))]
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
    '<input id="query" placeholder="搜索模型" value="' +
    esc(search) +
    '"></label></div><div id="catalog">' +
    catalog() +
    "</div>"
  );
}
function devices() {
  return (
    title(
      "设备管理",
      "连接本机 Python 环境或已有的 SSH 主机。",
      button("添加设备", "device", "primary", "plus"),
    ) +
    '<div class="devicegrid">' +
    state.devices
      .map(
        (d) =>
          '<article class="devicecard"><div class="cardtop"><span class="devlogo">' +
          icon(d.kind === "local" ? "monitor" : "server", 22) +
          '</span><span class="kind">' +
          (d.kind === "local" ? "本机" : "SSH") +
          "</span></div><h3>" +
          esc(d.name) +
          '</h3><p class="muted">' +
          esc(d.host || "本地 Python 环境") +
          "</p><dl><dt>解释器</dt><dd>" +
          esc(d.python) +
          "</dd><dt>计算设备</dt><dd>" +
          esc(
            d.info?.devices
              ? Object.values(d.info.devices).join(" · ")
              : "尚未检测",
          ) +
          "</dd><dt>系统</dt><dd>" +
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
          button("检测环境", "probe", "secondary", "refresh", d.id) +
          "</article>",
      )
      .join("") +
    "</div>"
  );
}
function deploymentForm(id = "", previous = null) {
  const m = modelOf(id) || state.models[0];
  modal(
    "新建部署",
    "选择模型、运行设备和加载方式。",
    '<label>模型<select name="model">' +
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
      '</select></label><label>运行设备<select name="device">' +
      state.devices
        .map(
          (d) =>
            '<option value="' +
            esc(d.id) +
            '" ' +
            (d.id === previous?.device ? "selected" : "") +
            ">" +
            esc(d.name) +
            " · " +
            esc(d.kind === "local" ? "本机" : "SSH") +
            "</option>",
        )
        .join("") +
      '</select></label><div id="requirements"></div><label>计算后端<select name="target"></select></label><label class="source">模型标识或设备上的权重路径<input name="source" value="' +
      esc(previous?.source || m.source) +
      '" required></label><label class="check"><input name="offline" type="checkbox" ' +
      (previous?.offline ? "checked" : "") +
      ">仅使用本地权重或已缓存的文件</label>",
    "启动部署",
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
  let current = m.id;
  const update = () => {
    const m = modelOf(f.model.value),
      d = deviceOf(f.device.value),
      core = m.adapter === "search",
      info = d.info;
    if (current !== m.id) {
      f.source.value = m.source;
      current = m.id;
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
            auto: "自动选择",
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
          ? "内置检索示例使用 CPU，无需额外依赖。"
          : info?.error
            ? "上次环境检测失败，请到设备管理中重新检测。"
            : missing.length
              ? "此环境缺少 " +
                missing.join("、") +
                "。可在设备管理中添加已准备好的 Python 环境。"
              : info?.devices
                ? "上次检测到 " + Object.values(info.devices).join("、")
                : "尚未检测此设备，启动时会检查可用后端及模型依赖。",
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
    '</p></div><button class="iconbtn" type="button" data-act="dismiss" aria-label="关闭">' +
    icon("close") +
    '</button></div><div class="fields">' +
    fields +
    '</div><p class="error formerror" role="alert"></p><footer>' +
    button("取消", "dismiss") +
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
function deviceForm() {
  modal(
    "添加设备",
    "可为同一台电脑添加多个独立的 Python 环境。",
    '<label>名称<input name="name" placeholder="例如：实验室工作站" required maxlength="60"></label><label>连接方式<select name="kind"><option value="ssh">远程 SSH</option><option value="local">本机 Python 环境</option></select></label><label id="hostfield">SSH 主机<input name="host" placeholder="主机别名或 user@host" required></label><label>Python 解释器<input name="python" value="python3" required></label><p class="formnote">SSH 使用本机已配置的密钥和 known_hosts。跳板机可写入 SSH 配置的 ProxyJump。</p>',
    "保存设备",
    async (f) => {
      const d = await api("devices", {
        name: f.name.value,
        kind: f.kind.value,
        host: f.host.value,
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
    f.host.required = f.kind.value === "ssh";
  };
}
function importForm() {
  modal(
    "导入模型",
    "注册后可在部署时选择运行设备。",
    '<label>显示名称<input name="name" required maxlength="80" placeholder="我的模型"></label><label>推理接口<select name="adapter"><option value="chat">文本对话 · Transformers CausalLM</option><option value="vision">视觉问答 · SmolVLM 兼容接口</option><option value="classify">图像分类 · Transformers</option><option value="diffusion">文生图 · SDXL Turbo 兼容接口</option></select></label><label>模型标识或权重绝对路径<input name="source" required placeholder="组织名/模型名"></label>',
    "导入模型",
    async (f) => {
      await api("models", {
        name: f.name.value,
        adapter: f.adapter.value,
        source: f.source.value,
      });
      return () => {
        filter = "全部";
        search = "";
        nav("models");
        render();
        notify("模型已导入");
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
    b.textContent = "正在检测…";
  }
  try {
    const d = await api("devices/" + id + "/probe", {});
    await refresh(true);
    notify(d.info.error ? "检测失败，请查看设备详情" : "设备检测完成");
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
    '<a class="back" href="#runs">← 返回部署记录</a>' +
    title(
      esc(m.name),
      esc(d.name) + " · " + esc(j.actual || j.target) + " · " + esc(j.source),
      active(j)
        ? button("停止服务", "stop", "secondary", "stop", j.id)
        : button("重新部署", "retry", "primary", "refresh", j.id),
    ) +
    '<div class="detailgrid"><section class="panel"><div class="panhead"><h2>测试推理</h2>' +
    badge(j.status) +
    '</div><form id="infer"><div class="fields">' +
    (needsImage
      ? '<label>输入图片<input name="photo" type="file" accept="image/png,image/jpeg,image/webp" required></label>'
      : "") +
    (m.adapter !== "classify"
      ? '<label>输入内容<textarea name="text" rows="4" required maxlength="8192">' +
        esc(m.example) +
        "</textarea></label>"
      : "") +
    '</div><button class="btn primary" ' +
    (j.status !== "ready" ? "disabled" : "") +
    ">" +
    icon("play", 14) +
    '运行测试</button></form><div id="answer" aria-live="polite"></div></section><section class="panel"><div class="panhead"><h2>运行日志</h2>' +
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
          new Date(l.stamp * 1000).toLocaleTimeString("zh-CN", {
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
  b.textContent = "推理中…";
  const key = jobId,
    el = $("#answer");
  el.textContent = "";
  try {
    const file = f.elements.photo?.files[0];
    if (file && file.size > 6 * 1024 * 1024)
      throw Error("请选择小于 6 MB 的图片");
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
      '<div class="answerhead">推理结果 <span>' +
      out.elapsed_ms +
      " ms</span></div>" +
      (out.output.image
        ? '<img class="resultimg" alt="生成结果" src="data:image/png;base64,' +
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
    b.innerHTML = icon("play", 14) + "运行测试";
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
              : "<p>正在读取部署记录…</p>"
            : title(
                "部署记录",
                "查看各设备上的服务和运行日志。",
                button("新建部署", "deploy", "primary", "plus"),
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
        '<div class="empty">无法连接本地服务。' +
        button("重试", "refresh") +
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
