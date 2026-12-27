const $ = (s) => document.querySelector(s);
const paths = {
  calendar:
    "M5 5h14q2 0 2 2v12q0 2-2 2H5q-2 0-2-2V7q0-2 2-2M3 10h18M8 3v4m8-4v4M8 14h2m4 0h2m-8 3h2",
  history: "M3 11a9 9 0 1 1 2 7M3 5v6h6m3-4v6l4 2",
  help: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M9 9a3 3 0 1 1 4 3l-1 1v1m0 3v.1",
  spark: "M10 4Q11 13 19 14Q11 15 10 23Q9 15 1 14Q9 13 10 4ZM19 1v7m-3.5-3.5h7",
  arrow: "M4 12h16m-7-7 7 7-7 7",
  check: "M4 13l5 5L20 6",
  close: "M6 6l12 12M6 18 18 6",
  db: "M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0M4 6v12a8 3 0 0 0 16 0V6M4 12a8 3 0 0 0 16 0",
  people:
    "M12 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M1 20q0-6 7-6t7 6m1-15q6 3 0 7m1 3q5 0 5 5",
  video: "M3 5h12v14H3zM15 10l6-3v10l-6-3",
  lock: "M5 10h14v11H5zM8 10V7a4 4 0 1 1 8 0v3m-4 4v3",
  warn: "M12 3 1 21h22zM12 10v4m0 3v.3",
  code: "M7 7l-5 5 5 5m10-10 5 5-5 5m-3-14-4 18",
  clock: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2",
  up: "M6 14l6-6 6 6",
};
const icon = (k) =>
  `<svg aria-hidden="true" viewBox="0 0 24 24"><path d="${paths[k]}"/></svg>`;
const esc = (x) =>
  String(x)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
const time = (n) =>
  String(Math.floor(n / 60)).padStart(2, "0") +
  ":" +
  String(n % 60).padStart(2, "0");
const range = (k, s) =>
  time(s.start) + " – " + time(s.start + data.talks[k].duration);
const loc = (s) => data.rooms[s.room].name + " · " + time(s.start);
const roles = { planner: "調整担当", lead: "運営責任者" };
let data,
  key = "orbit",
  preview = true,
  actor = "planner",
  busy = false,
  dirty = false,
  finished = false;
const modal = $("dialog");
const active = () =>
  data.plan?.state === "done" && finished ? null : data.plan;
const request = (k) =>
  data.talks[k].title + "を" + (k === "orbit" ? 30 : 15) + "分遅らせて";
function calendar(plan) {
  const before = plan?.base || data.board,
    moves = plan?.changes || {};
  const after = plan && preview,
    board = after ? { ...before, ...moves } : before;
  const issues = after ? plan.issues : [];
  const lanes = {};
  for (const [k, s] of Object.entries(board).sort(
    (a, b) => a[1].start - b[1].start,
  )) {
    const taken = new Set(
      issues
        .filter((i) => i.code === "room" && i.keys.includes(k))
        .flatMap((i) => i.keys.map((j) => lanes[j])),
    );
    let lane = 0;
    while (taken.has(lane)) lane++;
    lanes[k] = lane;
  }
  const card = (k, s, ghost = false) => {
    const t = data.talks[k],
      selected = plan ? k in moves : k === key;
    const bad = issues.some((i) => i.keys.includes(k));
    const conflicts = issues.filter(
      (i) => i.code === "room" && i.keys.includes(k),
    );
    const lane = ghost ? 0 : lanes[k];
    const count =
      !ghost && conflicts.length
        ? 1 + Math.max(...conflicts.flatMap((i) => i.keys.map((j) => lanes[j])))
        : 1;
    const top = Math.max(780, s.start),
      bottom = Math.min(1080, s.start + t.duration);
    if (top >= bottom) return "";
    const style = `--lane:${lane};--count:${count};top:${(top - 780) / 3}%;height:calc(${(bottom - top) / 3}% - 5px)`;
    if (ghost) return `<div class="ghost" style="${style}"></div>`;
    return `<button data-slot="${k}" class="slot ${selected ? "selected" : ""} ${bad ? "bad" : ""} ${count > 1 ? "split" : ""}" style="${style}" aria-pressed="${selected}" title="${t.title} · ${range(k, s)} · ${t.speaker} · ${t.announced ? "告知済み" : "未告知"}"><span class="when">${count > 1 ? time(s.start) : range(k, s)} ${t.announced ? icon("lock") : ""}</span><strong>${t.title}</strong><small>${t.speaker}${t.stream ? icon("video") : ""}</small></button>`;
  };
  return (
    `<div class="axis"><div>JST</div><section>${Array.from({ length: 6 }, (_, i) => `<time style="top:${i * 20}%">${13 + i}:00</time>`).join("")}</section></div>` +
    Object.entries(data.rooms)
      .map(
        ([r, v]) =>
          `<div class="col ${r}"><div class="room"><b><i></i>${v.name}</b><small>${icon("people")}${v.seats} ${v.stream ? icon("video") : ""}</small></div><section>${
            after
              ? Object.keys(moves)
                  .filter((k) => before[k].room === r)
                  .map((k) => card(k, before[k], true))
                  .join("")
              : ""
          }${Object.entries(board)
            .filter(([, s]) => s.room === r)
            .map(([k, s]) => card(k, s))
            .join("")}</section></div>`,
      )
      .join("")
  );
}
let chainMode = true,
  automatic = false,
  group = false;
function checkedLocks(name) {
  return Array.from(
    document.querySelectorAll(
      `[data-bound]:not([hidden]) input[name=${name}]:checked`,
    ),
    (x) => x.value,
  );
}
function batchForm() {
  const selected = key === "grid" ? ["grid", "orbit"] : [key, "grid"];
  return `<fieldset><legend>動かす枠を選択 · 2〜4件</legend>${Object.keys(
    data.board,
  )
    .sort((a, b) => data.board[a].start - data.board[b].start)
    .map(
      (k) =>
        `<label><input type="checkbox" name="scope" value="${k}" ${selected.includes(k) ? "checked" : ""}><span>${data.board[k].room} ${time(data.board[k].start)}</span>${data.talks[k].title}</label>`,
    )
    .join("")}</fieldset>
 <div class="filters"><select aria-label="移動幅" id="shift">${[15, 30, 45, -15, -30, -45].map((n) => `<option value="${n}" ${n === 30 ? "selected" : ""}>${Math.abs(n)}分${n > 0 ? "遅らせる" : "早める"}</option>`).join("")}</select><select aria-label="優先条件" id="priority"><option value="ask">迷ったら聞く</option><option value="time">時刻優先</option><option value="room">会場優先</option></select></div>
 <details class="bounds"><summary>固定条件 · 優先より先に適用</summary>
 <select id="tolerance" aria-label="全枠の許容幅"><option value="15">希望時刻の前後15分まで</option><option value="0">全枠の希望時刻を固定</option></select>
 <div id="locks">${Object.keys(data.board)
   .map(
     (k) =>
       `<div data-bound="${k}" ${selected.includes(k) ? "" : "hidden"}><span>${data.talks[k].title}</span><label><input type="checkbox" name="fixed" value="${k}">会場固定</label><label><input type="checkbox" name="exact" value="${k}">時刻固定</label></div>`,
   )
   .join("")}</div></details>
 <small>優先だけでは固定されません。移動方向は維持します。</small>
 <button class="primary" id="batch">${icon("spark")}組み合わせを探す</button>`;
}
function goalForm() {
  const s = data.board[key],
    [next, third] = Object.keys(data.board)
      .filter(
        (k) => data.board[k].room === s.room && data.board[k].start > s.start,
      )
      .sort((a, b) => data.board[a].start - data.board[b].start);
  const regular =
    time(s.start + 30) + "開始にして、必要なら次の枠を15分まで遅らせて";
  const triple =
    time(s.start + 45) +
    "開始にして、必要なら後続2枠を順に30分、15分まで遅らせて";
  const line = (k, id, n) =>
    `<label class="allow-title" ${k ? "" : "hidden"}><span>${k ? time(data.board[k].start) + " " + esc(data.talks[k].title) : ""}</span><select aria-label="後続${n}枠目の許可" id="${id}"><option value="0">先に聞く</option><option value="15">+15分</option><option value="30">+30分</option></select></label>`;
  return `<div class="goalhead"><label for="query">どう調整しますか？</label><small>${data.online ? esc(shortName(data.provider)) : "端末内"}</small></div>
 <div class="input goalbox"><textarea id="query" rows="3" maxlength="1024">${regular}</textarea>
 <div class="presets"><button data-template="${regular}">2枠の例</button>${third ? `<button data-template="${triple}" id="triple">3枠の例</button>` : ""}${data.online ? '<button data-prompt="今の開始から半時間遅くして。後続の登壇も必要なら15分まで後ろへ。">自由文の例</button>' : ""}</div>
 <div class="permissions"><div class="allow-title">${icon("lock")} 同室のみ · 選択枠は最大 +45分</div>
 ${line(next, "nextLimit", 1)}${line(third, "thirdLimit", 2)}
 <label class="allow-title"><span>希望時刻からの前倒し</span><select id="earlier"><option value="0">なし</option><option value="15">15分以内</option><option value="30">30分以内</option></select></label>
 <details class="ranking"><summary>複数案の優先条件</summary>
 <label>希望のみ · 制約は上の欄で設定<input id="preference" maxlength="180" placeholder="例　変更枠を最小化"></label>
 <div class="presets"><button data-ranking="希望時刻を優先">希望時刻</button><button data-ranking="変更枠を最小化">変更枠を最小化</button></div>
 <small>前倒しを許すと別の開始時刻も比較します。</small></details>
 ${data.online ? `<label class="model"><input type="checkbox" id="online">今回だけ AI で解釈・比較</label><small hidden id="permissions">${data.provider.startsWith("OpenAI") ? "必要時に依頼・時刻・所要時間・希望・競合種別・候補の数値を外部送信。" : "この端末で推論。"}委任範囲を再選択してください。</small>` : '<details class="offline"><summary>モデルなしで利用中</summary>定型文と優先条件で動作します。自由文は起動時に --mlx-path または --openai-model を指定してください。</details>'}</div>
 <button id="planGoal" class="primary">${icon("spark")}候補を探して試行</button><small class="quiet">許可が足りない場合は試行前に確認します</small></div>`;
}
function retries(p) {
  const times = p.chain?.alternatives || [];
  if (!times.length)
    return p.chain && !p.permissions?.next
      ? "<small>現在の許可範囲に空きがありません。案を取り下げ、単枠調整で別の時刻を指定できます。</small>"
      : "";
  return `<div class="retime"><small>後続は固定し、開始時刻を変更して再試行</small><div class="presets">${times.map((t) => `<button data-retime="${t}">${t} に変更</button>`).join("")}</div></div>`;
}
function trail(p) {
  if (!p.chain) return "";
  const { attempts, comparison } = p.chain;
  const rows = attempts
    .map(
      (x, i) =>
        `<div><b>${i + 1}</b><span>${Object.values(x.moves)
          .map((v) => time(v.start))
          .sort()
          .join(
            " → ",
          )}<small>${esc(x.issues.join(" ") || "競合なし")}</small></span></div>`,
    )
    .join("");
  return `<details class="explore" ${attempts.length <= 2 ? "open" : ""}><summary>${attempts.length}案を検証 · ${attempts.filter((x) => !x.issues.length).length}案が競合なし</summary><div class="steps">${rows}</div></details>
 ${rankedPlans(p, comparison)}`;
}
function rerankControls(plan) {
  if (
    actor !== "planner" ||
    plan.chain.unverified ||
    !["ready", "review"].includes(plan.state)
  )
    return "";
  return `<details><summary>優先条件を変えて再試行</summary>
    <section class="presets">
      <button data-rerank="start_gap">希望時刻</button>
      <button data-rerank="moves">変更枠を最小化</button>
      <button data-rerank="announced">告知済みを最小化</button>
    </section></details>`;
}
function rankedPlans(plan, ranking) {
  if (!ranking?.metric) return "";
  const rows = ranking.plans.map((moves, index) => {
    const selected = index === ranking.selected;
    const start = moves[plan.scope[0]].start;
    return `<div class="${selected ? "is-picked" : ""}">${selected ? "✓" : "　"} ${time(start)}
      <span>${Object.keys(moves).length}枠 · 告知済み ${ranking.candidates[index].announced}枠</span></div>`;
  });
  const preference = ranking.default
    ? "指定なし · 既定の優先条件"
    : "希望　" + esc(ranking.preference);
  return `<div class="picked"><strong>${ranking.calls ? "AI が比較" : "優先条件"} · ${esc(ranking.label)}</strong>
    <small>${preference}</small>${rows.join("")}${rerankControls(plan)}</div>`;
}
function comparison(p, possibilities) {
  const rows = Object.entries(possibilities);
  if (!rows.length) return "";
  const ids = [...new Set(rows.flatMap(([, m]) => Object.keys(m)))].sort(
    (a, b) => p.base[a].start - p.base[b].start,
  );
  return `<details class="compare"><summary>配置を比較 · ${rows.length}案</summary>
 <div class="toggle"><button data-see="0" aria-pressed="true">元配置</button>${rows.map((_, i) => `<button data-see="${i + 1}" aria-pressed="false">案 ${i + 1}</button>`).join("")}</div>
 ${[p.base, ...rows.map(([, m]) => m)].map((m, n) => `<div data-preview="${n}" ${n ? "hidden" : ""}>${ids.map((k) => `<div class="diff"><strong>${esc(data.talks[k].title)}</strong><small>${loc(m[k] || p.base[k])}</small></div>`).join("")}</div>`).join("")}</details>`;
}
function permitPanel(p) {
  return (
    version(p) +
    permissionCard(p) +
    trail(p) +
    comparison(
      p,
      Object.fromEntries(
        Object.entries(p.permissions).map(([id, c]) => [
          id,
          c.moves || { [p.scope[0]]: c },
        ]),
      ),
    ) +
    `<div class="decision"><strong>${icon("help")}追加で許可する変更を選択</strong><p>${p.chain ? "後続の枠と重なります。" : "指定の条件では移動できません。"}まだ試行していません。</p></div>
 ${Object.entries(p.permissions)
   .map(
     ([id, c]) =>
       `<button class="answer" data-permit="${esc(id)}"><strong>${
         id === "next"
           ? Object.entries(c.extra || { [c.key]: c.minutes })
               .map(([k, v]) => esc(data.talks[k].title) + " +" + v + "分")
               .join(" / ") + " を許可"
           : id === "room"
             ? "この別室を許可"
             : "この時刻を許可"
       }${icon("arrow")}</strong>${Object.entries(
         c.moves || { [p.scope[0]]: c },
       )
         .sort(([a], [b]) => p.base[a].start - p.base[b].start)
         .map(
           ([k, v]) =>
             `<span>${esc(data.talks[k].title)} · ${p.base[k].room === v.room ? time(p.base[k].start) : loc(p.base[k])} → ${loc(v)}</span>`,
         )
         .join("")}</button>`,
   )
   .join("")}
 <small>選んだ変更だけを再検証し、コピーで試行します。</small><details><summary>現在の YAML と委任条件</summary><pre>${esc(p.yaml)}</pre></details>` +
    retries(p) +
    back(p)
  );
}
function progress(p) {
  if (!p.batch) return "";
  const b = p.batch;
  return `<div class="progress">${icon("spark")} ${b.checked} 通りを探索 · ${b.valid} 件が適合</div>`;
}
function question(p) {
  if (p.manual)
    return (
      version(p) +
      permissionCard(p) +
      decisionNote(p) +
      diff(p) +
      `<div class="decision"><strong>再確認</strong><p>${esc(p.question_text)}</p></div><button class="primary" data-answer="confirm">この変更で試行</button><details><summary>変更後の YAML</summary><pre>${esc(p.yaml)}</pre></details>` +
      back(p)
    );
  if (p.chain)
    return (
      version(p) +
      permissionCard(p) +
      trail(p) +
      diff(p) +
      `<div class="decision"><strong>AI の解釈を確認</strong><p>${esc(p.question_text)}</p></div><button class="primary" data-answer="accept">この内容で試行</button><details><summary>判断前の YAML</summary><pre>${esc(p.yaml)}</pre></details>` +
      back(p)
    );
  if (!p.batch) return requestDecision(p);
  const tie = p.batch.options.some((o) => o.mode === "alternate");
  return `${version(p)}${permissionCard(p)}${progress(p)}${diff(p)}
 <div class="notice red">${p.issues.map((i) => esc(i.message)).join(" ") || "同じ評価の候補があります。"}</div>
 ${comparison(p, Object.fromEntries(p.batch.options.map((o) => [o.mode, o.destinations])))}<h4>${tie ? "同点の2案です。どの配置にしますか？" : "どちらを優先しますか？"}</h4>
 ${p.batch.options
   .map(
     (o) =>
       `<button class="answer" data-answer="${o.mode}"><strong>${tie ? (o.mode === "time" ? "配置 A" : "配置 B") : o.mode === "time" ? "希望時刻を優先" : "会場維持を優先"}${icon("arrow")}</strong>${p.scope
         .filter((k) =>
           p.batch.options.some(
             (other) => loc(other.destinations[k]) !== loc(o.destinations[k]),
           ),
         )
         .map(
           (k) =>
             `<span>${data.talks[k].title} · ${loc(p.base[k])} → ${loc(o.destinations[k])}</span>`,
         )
         .join(
           "",
         )}<small>会場変更 ${o.rooms} 件　希望との差 計 ${o.delay} 分</small></button><details class="candidate"><summary>候補の YAML</summary><pre>${esc(o.yaml)}</pre></details>`,
   )
   .join("")}
 <small>選ぶと再検証し、DB で試行します。</small><button class="plain" id="cancel">案を取り下げる</button>`;
}
const drafts = new Map();
const draftKey = () =>
  [key, chainMode, automatic, active()?.sequence || 0].join("/");
function remember() {
  const input = $("#follow") || $("#query");
  if (input)
    drafts.set(draftKey(), {
      value: input.value,
      preference: $("#preference")?.value,
      limit: $("#limit")?.value,
      rooms: $("#rooms")?.checked,
      flex: $("#flex")?.checked,
    });
}
function origin(p) {
  const id = p.source || p.owner;
  if (id === "local") return "限定文法";
  if (id === "model") return "AI 提案";
  return id === "agent" ? "MCP" : id === "planner" ? "調整担当" : id;
}
function shortName(value) {
  return (value || "提案")
    .replace(/^MLX · /, "")
    .replace(/-4bit@[0-9a-f]+$/, "");
}
function back(p) {
  return `${p.parent && p.state === "question" ? `<button id="restore">版 ${p.parent} を今の制約で再検証</button>` : ""}<button class="plain" id="cancel">案を取り下げる</button>`;
}
function version(p) {
  const source = origin(p);
  const step =
    p.event === "permit"
      ? "追加許可を反映"
      : p.event === "restore"
        ? "前案を再検証"
        : p.event === "assist"
          ? p.trace?.source || "目的から計画"
          : p.event === "answer"
            ? "条件を選択"
            : p.event === "edit"
              ? "手動で編集"
              : source;
  return `<div class="lineage"><b>版 ${p.sequence}</b> ${esc(shortName(step))}${step !== source && !p.parent ? " · " + esc(shortName(source)) : ""}${p.parent ? `<span>版 ${p.parent} から更新</span>` : ""}</div>
 <small class="req">提案　${esc(shortName(source))}　更新　${esc(roles[p.owner] || p.owner)}${p.selection ? "　判断 " + esc(p.selection_by === "demo/planner" ? "調整担当" : p.selection_by || "記録なし") : ""}${p.reviewer ? "　確定 " + esc(p.reviewer) : ""}</small><small class="req">依頼　${esc(p.request)}</small>${p.initial_request && p.event === "retime" ? `<small>最初の依頼　${esc(p.initial_request)}</small>` : ""}
 ${p.contract ? `<div class="journey"><span>${p.chain ? (p.chain.comparison?.calls ? "AI 比較" : p.chain.unverified ? "AI 解釈" : "目的を解析") : p.batch ? "組み合わせ" : p.trace?.limits ? "AI 解釈" : "限定文法"}</span><span>条件照合</span><strong>${{ question: "回答待ち", blocked: "競合あり", review: "承認待ち", ready: "試行済み", done: "反映済み" }[p.state]}</strong></div>` : ""}`;
}
function difference(p) {
  const changes = p.scope
    .map((k) => {
      const wanted = p.intent?.[k],
        actual = p.changes[k];
      if (!wanted) return "";
      const parts = [];
      const delta = actual.start - wanted.start;
      if (delta)
        parts.push(
          `希望より ${Math.abs(delta)}分${delta < 0 ? "早い" : "遅い"}開始`,
        );
      if (actual.room !== wanted.room)
        parts.push(
          data.rooms[wanted.room].name + " → " + data.rooms[actual.room].name,
        );
      if (!parts.length) return "";
      return `<div>${p.scope.length > 1 ? data.talks[k].title + " · " : ""}${parts.join(" / ")}</div>`;
    })
    .join("");
  const rule = {
    room: "会場維持を優先",
    time: "希望時刻を優先",
    earliest: "最初の空き",
  }[
    p.manual ? "manual" : p.selection || p.batch?.priority || p.trace?.priority
  ];
  return changes
    ? `<div class="deviation"><strong>${icon("clock")}希望との差${rule ? "　" + rule : ""}</strong>${changes}</div>`
    : "";
}
function patch(before, after) {
  if (!before) return "";
  const a = before.trimEnd().split("\n"),
    b = after.trimEnd().split("\n");
  const lines = [];
  for (let i = 0; i < Math.max(a.length, b.length); i++) {
    if (a[i] === b[i]) continue;
    if (a[i] !== undefined) lines.push(`<del>− ${esc(a[i])}</del>`);
    if (b[i] !== undefined) lines.push(`<ins>+ ${esc(b[i])}</ins>`);
  }
  return lines.length ? `<div class="patch">${lines.join("")}</div>` : "";
}
function revision(p) {
  const previous = p.previous || p.trace?.requested;
  const lines = patch(previous, moveText(p));
  return lines
    ? `<details class="revision"><summary>${p.parent ? "版 " + p.parent : "最初の提案"} との差分</summary>${lines}</details>`
    : "";
}
function review(p) {
  const request =
    p.initial_request && p.initial_request !== p.request
      ? `<small>最初の依頼　${esc(p.initial_request)}</small>`
      : "";
  return (
    version(p) +
    request +
    permissionCard(p) +
    decisionNote(p) +
    diff(p) +
    difference(p) +
    `<small>提案元　${esc(origin(p))}　${esc((p.reasons || []).join("・") || "追加承認なし")}</small>` +
    (p.original && p.original.trim() !== moveText(p)
      ? `<details><summary>提案元の YAML</summary><pre>${esc(p.original)}</pre></details>`
      : "") +
    revision(p) +
    `<details><summary>確定対象の YAML</summary><pre>${esc(p.yaml)}</pre></details>`
  );
}
function connection(follow) {
  return `<div class="permissions">
 <div class="allow-title">${icon("lock")}今回の委任範囲<select id="limit" aria-label="現在案からの移動幅">${[0, 15, 30, 45, 60].map((v) => `<option value="${v}" ${v === 30 ? "selected" : ""}>${v ? "±" + v + "分" : "時刻固定"}</option>`).join("")}</select></div>
 <div class="permissions-row"><label><input type="checkbox" id="rooms" ${follow ? "" : "checked"}>別室への移動</label>
 <label><input type="checkbox" id="flex" ${follow ? "" : "checked"}>時刻の再探索</label></div>
 ${follow && active()?.contract ? '<label class="model"><input type="checkbox" id="renew">以前の条件を解除して再委任</label><small>通常は以前の条件も引き継ぎます。</small>' : ""}
 ${data.online ? `<label class="model"><input type="checkbox" id="online">文法外のみ ${esc(shortName(data.provider))} で解釈</label><small hidden id="permissions">${data.provider.startsWith("OpenAI") ? "依頼、対象名、元と現在の配置、会場名を外部に送ります。" : "この端末で推論します。"}</small>` : ""}
 </div>`;
}
function permissionCard(p) {
  if (!p.contract) return "";
  const { constraints: c, delegation: d, intent: i } = p.contract;
  if (p.chain)
    return `<div class="scope-card"><strong>${icon("lock")} 同室固定 · 希望 ${esc(i.requested_start)}</strong><small>選択枠 +${d.primary_limit}分以内 · 次の枠 ${d.next_limit ? "+" + d.next_limit + "分以内" : "未許可"}</small>${i.third_limit ? " · 3枠目 " + (d.third_limit ? "+" + d.third_limit + "分" : "未許可") : ""}${d.earlier ? "<small>希望より最大 " + d.earlier + "分前まで許可</small>" : ""}${p.chain.permitted ? "<small>追加許可を反映済み</small>" : ""}</div>`;
  if (p.batch)
    return `<div class="scope-card"><strong>${icon("lock")} 希望から ±${d.tolerance}分 · ${d.shift > 0 ? "後ろ" : "前"}へ</strong>${p.scope
      .map((k) => {
        const a = [
          c.fixed_rooms.includes(k) ? "会場固定" : "",
          c.exact_times.includes(k) || c.per_target?.[k] === 0
            ? "時刻固定"
            : c.per_target?.[k]
              ? "±" + Math.min(c.per_target[k], d.tolerance) + "分"
              : "",
        ].filter(Boolean);
        return a.length
          ? `<small>${data.talks[k].title} · ${a.join(" / ")}</small>`
          : "";
      })
      .join("")}</div>`;
  const base =
    i.reference === "original"
      ? "元の時間割基準"
      : i.reference === "unverified"
        ? "要確認"
        : p.parent
          ? "依頼時の案"
          : "現在の配置";
  const room = c.keep_room
    ? i.requested_room + "室固定"
    : d.allow_room
      ? "別室可"
      : "同室のみ";
  const timing = c.exact_start
    ? "希望時刻固定"
    : d.flex
      ? "再探索可"
      : "再探索なし";
  return `<div class="scope-card"><div class="scope-line">${icon("lock")}<strong>${room}</strong><span>±${d.limit}分</span><span>${timing}</span></div><small>${base} · ${i.shift ? (i.shift > 0 ? "+" : "") + i.shift + "分 → " : ""}希望 ${data.rooms[i.requested_room].name} · ${i.requested_start}</small>${p.renewed ? "<small>再委任済み</small>" : d.minimum != null ? `<small>継承した範囲　${d.required_room || ""} ${time(d.minimum)}–${time(d.maximum)}</small>` : ""}</div>`;
}
function decisionNote(p) {
  if (p.chain && !p.manual) return trail(p);
  if (p.manual)
    return `<div class="answered"><strong>${p.selection ? "手修正を確認済み" : p.changed_from ? "前回の回答から変更" : "手動で再指定"}</strong>${
      p.changed_from
        ? p.scope
            .filter((k) => loc(p.changed_from[k]) !== loc(p.changes[k]))
            .map(
              (k) =>
                `<div>確認版 ${p.changed_version || ""} · ${data.talks[k].title} · ${loc(p.changed_from[k])} → ${loc(p.changes[k])}</div>`,
            )
            .join("")
        : ""
    }</div>`;
  if (!p.question_text || !p.selection) return "";
  const picked = p.candidates[p.selection];
  if (!picked) return "";
  return `<div class="answered"><strong>${icon("check")} 回答済み · ${loc(picked)}</strong><div>${esc(p.question_text)}</div></div>`;
}
function requestDecision(p) {
  return (
    version(p) +
    permissionCard(p) +
    `<div class="decision">${icon("help")}<strong>判断待ち</strong><p>${esc(p.question_text)}</p></div>
 ${comparison(p, Object.fromEntries(Object.entries(p.candidates).map(([id, c]) => [id, { [p.scope[0]]: c }])))}
 ${Object.entries(p.candidates)
   .map(
     ([id, s]) =>
       `<button class="answer" data-answer="${esc(id)}"><strong>${loc(s)}${icon("arrow")}</strong><span>${loc(p.base[p.scope[0]])} → ${loc(s)} · ${id === "accept" ? "この変更だけで再検証" : s.room === p.base[p.scope[0]].room ? "会場を維持" : "別室で試行"}</span></button>`,
   )
   .join("")}
 <small>回答後に再検証します。まだ確定しません。</small>
 <details class="revision"><summary>判断前の YAML</summary><pre>${esc(p.yaml)}</pre></details>
 ${back(p)}`
  );
}
function moveText(p) {
  return p.yaml.split("\nintent:")[0].trimEnd();
}
function fixedText(p) {
  return p.contract ? p.yaml.slice(moveText(p).length) : "";
}
function locked(p) {
  return p.contract
    ? `<details class="locked"><summary>${icon("lock")}依頼と委任条件 · 読み取り専用</summary><pre>${esc(fixedText(p).trim())}</pre></details>`
    : "";
}
function replaceYAML(text) {
  const input = $("#yaml");
  input.value = text.trimEnd();
  input.dispatchEvent(new Event("input", { bubbles: true }));
  input.focus();
}
async function readFile(input) {
  const file = input.files[0];
  if (!file) return;
  input.value = "";
  if (file.size > 65536) return notify("64 KB 以下の YAML を選んでください。");
  const editor = $("#yaml");
  try {
    const text = await file.text();
    if (editor !== $("#yaml") || busy) return;
    if (text.length > 16384)
      return notify("16384文字以下の YAML を選んでください。");
    const extra = fixedText(data.plan).trimEnd();
    if (extra && !text.trimEnd().endsWith(extra))
      return notify(
        "版または委任条件が異なります。現在の版を保存して編集してください。",
      );
    replaceYAML(extra ? text.trimEnd().slice(0, -extra.length) : text);
  } catch {
    notify("ファイルを読み込めませんでした。");
  }
}
document.addEventListener("change", (e) => {
  if (e.target.id === "online") {
    $("#permissions").hidden = !e.target.checked;
    if (e.target.checked && $("#thirdLimit")) {
      $("#thirdLimit").value = "0";
      $("#nextLimit").value = "0";
      $("#earlier").value = "0";
    }
    if (e.target.checked && $("#rooms"))
      $("#rooms").checked = $("#flex").checked = false;
  }
  if (e.target.id === "import") readFile(e.target);
});

function assistantInput(follow = false) {
  const id = follow ? "follow" : "query";
  const samples = follow
    ? ["15分早めて", "Studio Bへ移して、同じ会場で前後30分まで可"]
    : [
        "30分遅らせて、時刻優先で別室も可",
        "A室で14:00以降の最初の空き",
        "30分遅らせて。希望時刻が埋まっていたら相談してください。",
      ];
  return `<label for="${id}">${follow ? "この YAML から再調整" : "この枠だけを自動調整"}</label>
 <div class="input"><textarea id="${id}" rows="2" maxlength="1024" placeholder="例　15分早めて">${follow ? "" : samples[2]}</textarea>
 ${connection(follow)}<button class="primary" id="assist">${icon("spark")}${follow ? "案を更新" : "候補を探して試行"}</button></div>
 <div class="chips">${samples.map((x, i) => `<button data-prompt="${x}">${follow ? ["15分早める", "B室を優先"][i] : ["時刻を優先", "最初の空き", "迷ったら聞く"][i]}</button>`).join("")}</div>
`;
}
function trace(p) {
  const t = p.trace;
  if (!t) return "";
  const rule = {
    time: "同時刻の別室",
    room: "同室で前後30分",
    earliest: "最初の空き",
    ask: "指定どおり",
  }[t.priority];
  return `<details class="trace"><summary>${icon("spark")}${esc(shortName(t.source))} · ${p.event === "answer" ? "回答を反映" : p.event === "edit" ? "編集前の提案" : rule + (t.repaired ? "へ再調整" : "")}</summary>
 ${t.limits ? `<small>${esc(t.source)}</small>` : ""}<div class="route"><b>希望を検証</b><span>${t.issues.length ? "競合を検出" : "適合"}</span><b>${p.event === "answer" ? "回答から再開" : p.event === "edit" ? "手動で修正" : t.repaired ? "代替を採用" : p.state === "blocked" ? "停止" : "照合"}</b></div><small>${t.checked || 1}案を照合 · 初期案</small><pre>${esc(t.requested)}</pre>${t.issues.map((i) => esc(i.message)).join(" ")}${t.repaired ? " 条件内で空きを探し直しました。" : ""}</details>`;
}
function compose() {
  const t = data.talks[key],
    s = data.board[key],
    a = data.availability[t.speaker] || [780, 1080];
  return `${group ? "" : `<div class="focus ${s.room}"><small><i></i>${loc(s)} – ${time(s.start + t.duration)}</small><h3>${t.title}</h3><small>${t.speaker}　${t.announced ? icon("lock") + "告知済み" : "未告知"}</small></div>`}
 <div class="toggle modes"><button id="chainMode" aria-pressed="${chainMode}">目的から</button><button id="auto" aria-pressed="${automatic && !group}">単枠調整</button><button id="group" aria-pressed="${group}">複数枠</button><button id="manual" aria-pressed="${!automatic && !group && !chainMode}">直接指定</button></div>
 ${
   group
     ? batchForm()
     : chainMode
       ? goalForm()
       : automatic
         ? assistantInput()
         : `<label for="query">変更リクエスト</label><div class="input"><textarea id="query" rows="2" maxlength="1024">${request(key)}</textarea><button class="primary" id="try">調整を試す ${icon("arrow")}</button></div>
 <div class="chips">${["15分早めて", "30分遅らせて", s.room === "A" ? "Studio Bに移動して" : "Hall Aに移動して"].map((x) => `<button data-example="${x}">${x}</button>`).join("")}</div>
 `
 }
 ${group ? "" : `<div class="conditions"><h4>この枠の条件</h4><p>${icon("clock")}登壇可能時間<b>${a.map(time).join(" – ")}</b></p><p>${icon("people")}必要な席数<b>${t.audience} 席</b></p><p>${icon("video")}収録設備<b>${t.stream ? "必要" : "不要"}</b></p></div>`}`;
}
function diff(p) {
  return p.scope
    .map(
      (k) =>
        `<div class="diff"><strong>${data.talks[k].title}</strong><small>${loc(p.base[k])} ${icon("arrow")} <b>${loc((p.actual || p.effect)[k] || p.changes[k])}</b></small></div>`,
    )
    .join("");
}
function readback(p) {
  if (!Object.keys(p.effect).length) return "";
  return `<details id="rows"><summary>SQLite · slots　${p.scope.length} 行</summary><table><thead><tr><th>id</th><th>room</th><th>start</th><th>読取元</th></tr></thead><tbody>${p.scope
    .map((k) =>
      [
        [p.base, "変更前"],
        [p.effect, "試行"],
        [data.board, "現在"],
      ]
        .map(
          ([rows, source]) =>
            `<tr><td>${k}</td><td>${rows[k].room}</td><td>${rows[k].start}</td><td>${source}</td></tr>`,
        )
        .join(""),
    )
    .join(
      "",
    )}</tbody></table><small>start は 0:00 からの分数（JST）</small></details>`;
}
function adjust(p) {
  if (p.state !== "done" && !p.issue_id)
    return `<div class="notice red"><strong>旧版の案です</strong><p>委任条件を確認し直すため、取り下げてから再提案してください。</p></div><p>${esc(p.request)}</p><button class="primary" id="cancel">案を取り下げる</button>`;
  if (p.state === "blocked" && Object.keys(p.permissions || {}).length)
    return permitPanel(p);
  if (p.state === "question") return question(p);
  const done = p.state === "done",
    blocked = p.state === "blocked";
  return `${version(p)}${permissionCard(p)}${decisionNote(p)}${trace(p)}${progress(p)}${diff(p)}${difference(p)}
 <div class="notice ${blocked ? "red" : ""}"><strong>${icon(blocked ? "warn" : done ? "check" : "db")}${blocked ? "調整が必要です" : done ? "反映済み · DB 照合一致" : "試行成功 · DB 変更なし"}</strong>${p.issues.map((i) => `<div>${i.message}</div>`).join("")}</div>
 ${blocked ? retries(p) : ""}
 ${p.choices.length ? `<h4>空き枠から選ぶ</h4>` : ""}${p.choices.map((c, i) => `<button data-choice="${i}"><span>${c.label}</span>${loc(c)} ${icon("arrow")}</button>`).join("")}
 ${revision(p)}<div class="file"><label for="yaml">${icon("code")} moves.yaml</label>${!done && !p.chain && actor === "planner" ? '<input hidden type="file" id="import" accept=".yaml,.yml,text/plain"><button id="load">読込</button>' : ""}<button id="save" aria-label="表示中の YAML を保存">保存</button>${done || p.chain ? "" : `<button id="verify" disabled>再検証</button>`}</div><textarea spellcheck="false" rows="${Math.min(8, 1 + 3 * p.scope.length)}" id="yaml" ${done || actor === "lead" || p.chain ? "readonly" : ""}>${esc(moveText(p))}</textarea>${locked(p)}
 ${readback(p)}
 ${
   done
     ? '<button class="primary" id="next">次の調整へ</button>'
     : `<div id="status" aria-live="polite"></div>${blocked ? "" : p.review ? `<p>${icon("lock")}${(p.reasons || ["告知済み"]).map(esc).join("・")}のため承認が必要です</p>${actor === "planner" ? '<button class="primary" id="switch">運営責任者に切り替える</button>' : '<button class="primary" id="apply">承認して反映</button>'}` : '<button class="primary" id="apply">時間割に反映</button>'}
 ${actor === "planner" && !p.chain && p.scope.length === 1 ? `<details class="follow" ${p.trace && p.event === "assist" ? "open" : ""}><summary>自然言語で続きを依頼</summary>${assistantInput(true)}</details>` : ""}
 <button class="plain" id="cancel">${actor === "lead" ? "調整担当に戻る" : "案を取り下げる"}</button>`
 }`;
}
function render() {
  const p = active();
  if (p) key = p.scope[0];
  dirty = false;
  $("#refresh").hidden = true;
  $("#app").innerHTML =
    `<nav><div class="logo"><span></span><span></span></div><button id="home" title="時間割" aria-label="時間割">${icon("calendar")}</button><button id="history" title="操作履歴" aria-label="操作履歴">${icon("history")}</button><button id="help" aria-label="使い方" title="使い方">${icon("help")}</button></nav>
 <header><b>Kanmon</b><span>/</span>Kite Summit 2027 <small><i></i>ローカル DB</small><em>${actor === "lead" ? "責" : "調"}</em>${roles[actor]}</header>
 <main tabindex="-1"><div class="heading"><h1>タイムテーブル</h1>${p ? `<div class="toggle"><button id="before" aria-pressed="${!preview}">変更前</button><button id="after" aria-pressed="${preview}">${p.state === "done" ? "反映後" : "変更案"}</button></div>` : "<small>3 会場　/　10 セッション</small>"}</div>
 <div class="meta">${icon("calendar")}2027年9月18日（土）<small>${icon("lock")}告知済み</small></div>
 <button id="jump" class="primary">${icon("spark")}${data.talks[key].title} · 変更案へ</button><div class="grid">${calendar(p)}</div></main>
 <aside tabindex="-1" aria-label="調整パネル"><button id="backBoard">↑ 時間割へ · ${data.talks[key].title}</button><h2>${icon("spark")}調整アシスタント<button id="rules" title="業務ルール">ルール</button></h2>${p ? adjust(p) + '<button class="plain" id="another">別の例を試す</button>' : compose()}</aside>`;
  const input = $("#follow") || $("#query");
  if (input && drafts.has(draftKey())) {
    const saved = drafts.get(draftKey());
    input.value = saved.value;
    if ($("#preference")) $("#preference").value = saved.preference || "";
    if ($("#limit") && saved.limit) {
      $("#limit").value = saved.limit;
      $("#rooms").checked = saved.rooms;
      $("#flex").checked = saved.flex;
    }
  }
  if (group && !p)
    $("input[name=scope]").dispatchEvent(new Event("input", { bubbles: true }));
}
function notify(message) {
  const node = $("[role=alert]");
  clearTimeout(notify.timer);
  node.textContent = message;
  node.hidden = !message;
  if (message && dirty && $("#status")) {
    $("#status").textContent = message;
    node.hidden = true;
    $("#yaml").setAttribute("aria-invalid", "true");
    queueMicrotask(() => $("#yaml")?.focus());
  }
  if (message && !message.includes("操作ID"))
    notify.timer = setTimeout(() => (node.hidden = true), 5500);
}
async function send(action, extra = {}) {
  busy = true;
  const oid = crypto.randomUUID().replaceAll("-", "");
  const submit = $("#assist") || $("#planGoal");
  if (action) $("aside").inert = true;
  const caption = submit?.innerHTML;
  if (action === "assist" || action === "chain") {
    if ($("#online")) {
      $("#online").checked = false;
      $("#permissions").hidden = true;
    }
    submit.disabled = true;
    submit.textContent = "移動先を検証中…";
    $("aside").inert = true;
  }
  try {
    const res = await fetch(
      "/desk",
      action
        ? {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              "X-Operation-Id": oid,
            },
            body: JSON.stringify({
              action,
              actor,
              token: data.token,
              ...extra,
            }),
          }
        : {},
    );
    const result = await res.json();
    if (!res.ok) {
      if (submit && ["assist", "chain"].includes(action)) {
        const note = document.createElement("p");
        note.id = "retryHelp";
        note.className = "notice red";
        note.textContent = (result.error || "状態を確認してください").split(
          "操作ID",
        )[0];
        $("#retryHelp")?.remove();
        submit.before(note);
      }
      const reason = result.error || "再読み込みしてください";
      notify(
        result.operation_id && !reason.includes(oid)
          ? reason + " · 操作ID " + oid
          : reason,
      );
      return;
    }
    if (action) drafts.delete(draftKey());
    data = result;
    preview = true;
    actor = "planner";
    finished = false;
    render();
    $("aside").scrollTop = 0;
    if (action) $("aside").focus({ preventScroll: true });
    if (action && matchMedia("(max-width:940px)").matches)
      $("aside").scrollIntoView({ block: "start" });
  } catch {
    if (!action)
      return notify("読み込みに失敗しました。再読み込みしてください。");
    let outcome = "結果不明";
    try {
      const receipt = await (await fetch("/receipt/" + oid)).json();
      outcome = labels.get(receipt.outcome) || outcome;
    } catch {}
    notify(
      outcome + " · 操作ID " + oid + "　再送せず、履歴を確認してください。",
    );
  } finally {
    if (action === "assist" || action === "chain") {
      submit.disabled = dirty;
      submit.innerHTML = caption;
      $("aside").inert = false;
    }
    if ($("aside")) $("aside").inert = false;
    busy = false;
  }
}
function dialog(title, html) {
  modal.innerHTML = `<button id="close" aria-label="閉じる">${icon("close")}</button><h2>${title}</h2>${html}`;
  modal.showModal();
  modal.scrollTop = 0;
}
const labels = new Map(
  Object.entries({
    agent: "エージェント",
    batch: "複数枠",
    draft: "YAML",
    question: "回答待ち",
    restore: "前案を再検証",
    pending: "処理中または結果不明",
    permit: "追加許可",
    answer: "回答",
    rerank: "優先条件を変更",
    retime: "時刻を再指定",
    assist: "自動調整",
    suggest: "依頼",
    edit: "再検証",
    dismiss: "取り下げ",
    commit: "反映",
    blocked: "要調整",
    ready: "試行成功",
    review: "承認待ち",
    done: "反映済み",
    failed: "失敗",
    denied: "拒否",
    closed: "終了",
    ...roles,
  }),
);
function otherExample() {
  dialog(
    "別の例を試す",
    "<p>この案を残したまま、別のターミナルで新しい時間割を起動できます。</p><pre>kanmon demo --new</pre><small>ソース版</small><pre>uv run --offline --no-sync kanmon demo --new</pre>",
  );
}
function historyView() {
  dialog(
    "操作履歴",
    data.log
      .map(
        (l) =>
          `<details><summary>#${l.id}　${labels.get(l.actor) || "不明"} · ${labels.get(l.action) || "不明"}　${labels.get(l.outcome)}</summary><small>${l.stamp} UTC</small><small>操作ID　${esc(l.operation_id || "—")}</small>${esc(l.note)}${l.plan ? review(l.plan) : ""}</details>`,
      )
      .join("") || "操作はまだありません。",
  );
}
document.addEventListener("input", (e) => {
  if (e.target.name === "scope") {
    $(`[data-bound="${e.target.value}"]`).hidden = !e.target.checked;
    document.querySelectorAll("[data-slot]").forEach((el) => {
      const on = $(`input[name=scope][value="${el.dataset.slot}"]`).checked;
      el.classList.toggle("selected", on);
      el.setAttribute("aria-pressed", on);
    });
  }
  if (e.target.id === "yaml") {
    dirty = e.target.value !== moveText(data.plan);
    $("#verify").disabled = !dirty;
    e.target.removeAttribute("aria-invalid");
    notify("");
    $("#status").innerHTML = dirty
      ? `<div class="working">編集中 · 時間割は検証前の版<button id="revert">元に戻す</button></div>${patch(moveText(data.plan), e.target.value)}`
      : "";
    document
      .querySelectorAll("#apply,#switch,#assist,#save,[data-choice]")
      .forEach((x) => (x.disabled = dirty));
  }
});
document.addEventListener("click", (e) => {
  const el = e.target.closest("button");
  if (!el || busy) return;
  notify("");
  const p = active(),
    { slot, choice, example } = el.dataset;
  if (el.dataset.see) {
    const node = el.closest(".compare");
    node
      .querySelectorAll("[data-see]")
      .forEach((btn) => btn.setAttribute("aria-pressed", btn === el));
    node
      .querySelectorAll("[data-preview]")
      .forEach((row) => (row.hidden = row.dataset.preview !== el.dataset.see));
    return;
  }
  if (el.dataset.rerank) return send("rerank", { metric: el.dataset.rerank });
  if (el.dataset.retime) return send("retime", { start: el.dataset.retime });
  if (el.dataset.permit) return send("permit", { choice: el.dataset.permit });
  if (el.dataset.answer) return send("answer", { priority: el.dataset.answer });
  if (slot) {
    remember();
    if (group && !p) {
      const box = $(`input[name=scope][value="${slot}"]`);
      box.click();
      return;
    }
    if (p) {
      return otherExample();
    }
    key = slot;
    render();
    $("aside").scrollIntoView({ block: "nearest" });
    return;
  }
  if (el.dataset.ranking !== undefined) {
    $("#preference").value = el.dataset.ranking;
    return;
  }
  if (el.dataset.template) {
    $("#query").value = el.dataset.template;
    $("#nextLimit").value = "0";
    $("#thirdLimit").value = "0";
    $("#earlier").value = "0";
    $("#preference").value = "";
    $("#query").focus();
    return;
  }
  if (el.dataset.prompt) {
    const box = $("#follow") || $("#query");
    box.value = el.dataset.prompt;
    box.focus();
    return;
  }
  if (example) {
    $("#query").value = example;
    $("#query").focus();
    return;
  }
  if (choice !== undefined) {
    const c = p.choices[choice];
    return send("edit", {
      text: p.yaml
        .replace(/room: ./, "room: " + c.room)
        .replace(/'[^']+'/, "'" + time(c.start) + "'"),
    });
  }
  switch (el.id) {
    case "rules": {
      const r = data.policy;
      dialog(
        "業務ルール",
        `<h3>移動禁止</h3>${r.freeze.map((k) => esc(data.talks[k].title)).join("、") || "なし"}<h3>移動先にできない会場</h3>${r.forbid_destinations.map((r) => esc(data.rooms[r].name)).join("、") || "なし"}<h3>移動幅の上限</h3>${r.max_shift}分<h3>責任者の承認</h3>告知済み${r.review_room_change ? "・会場変更" : ""}${r.review_at_count <= 10 ? "・" + r.review_at_count + "枠以上" : ""}`,
      );
      break;
    }
    case "refresh":
      location.reload();
      break;
    case "home":
      $("main").scrollIntoView();
      break;
    case "help":
      dialog(
        "調整の流れ",
        "<h3>1　枠を選んで依頼</h3>「30分遅らせて」「15:00に変更して」「C室へ移して」。「目的から」で2枠・3枠の例を選び、後続の許可を設定します。「単枠調整」では選択と依頼を一致させてください。直接指定では「C室の全枠を15分遅らせて」で一括調整もできます。<h3>2　複数枠を調整</h3>「複数枠」で2〜4枠を選びます。優先条件で結果が変わるときは、質問に答えると試行を再開します。<h3>3　空きを比較</h3>赤は競合、斜線は元の位置。候補を選ぶか、YAML の room と start を編集して再検証します。<h3>4　試行結果を確認</h3>告知済みの枠は責任者の承認が必要です。役割はデモ用の模擬切替です。変更はこの端末内に保存されます。",
      );
      break;
    case "another":
      return otherExample();
    case "history":
      historyView();
      break;
    case "close":
      modal.close();
      break;
    case "before":
    case "after":
      preview = el.id === "after";
      $(".grid").innerHTML = calendar(p);
      $("#before").setAttribute("aria-pressed", !preview);
      $("#after").setAttribute("aria-pressed", preview);
      break;
    case "batch":
      return send("batch", {
        keys: Array.from(
          document.querySelectorAll("input[name=scope]:checked"),
          (e) => e.value,
        ),
        shift: Number($("#shift").value),
        priority: $("#priority").value,
        constraints: {
          tolerance: Number($("#tolerance").value),
          fixed_rooms: checkedLocks("fixed"),
          exact_times: checkedLocks("exact"),
        },
      });
    case "chainMode":
    case "group":
    case "manual":
    case "auto":
      remember();
      chainMode = el.id === "chainMode";
      group = el.id === "group";
      automatic = el.id === "auto";
      render();
      break;
    case "load":
      return $("#import").click();
    case "revert":
      return replaceYAML(moveText(data.plan));
    case "restore":
      return send("restore");
    case "backBoard":
      $("main").focus();
      $("main").scrollIntoView();
      return;
    case "jump":
      $("aside").focus();
      $("aside").scrollIntoView({ block: "start" });
      return;
    case "save": {
      const link = document.createElement("a");
      link.href = "data:text/plain;charset=utf-8," + encodeURIComponent(p.yaml);
      link.download = "moves.yaml";
      link.click();
      break;
    }
    case "planGoal":
      return send("chain", {
        key,
        text: $("#query").value,
        allowed: Number($("#nextLimit").value),
        third: Number($("#thirdLimit")?.value || 0),
        earlier: Number($("#earlier").value),
        preference: $("#preference").value,
        limit: 45,
        online: !!$("#online")?.checked,
      });
    case "assist":
      return send("assist", {
        auto: true,
        text: ($("#follow") || $("#query")).value,
        key,
        online: !!$("#online")?.checked,
        renew: !!$("#renew")?.checked,
        limits: {
          allow_room: $("#rooms").checked,
          limit: Number($("#limit").value),
          flex: $("#flex").checked,
        },
      });
    case "try":
      return send("suggest", { text: $("#query").value, key });
    case "verify":
      return send("edit", { text: $("#yaml").value.trimEnd() + fixedText(p) });
    case "switch":
      remember();
      actor = "lead";
      preview = true;
      render();
      break;
    case "next":
      group = false;
      chainMode = false;
      automatic = false;
      finished = true;
      render();
      break;
    case "cancel":
      if (actor === "lead") {
        actor = "planner";
        render();
      } else
        dialog(
          "この案を取り下げますか？",
          '時間割は変わりません。編集中の内容は失われます。<button id="dismiss" class="primary">取り下げる</button>',
        );
      break;
    case "apply":
      dialog(
        "反映内容の確認",
        review(p) +
          `<p>${roles[actor]}（デモ） · ローカル DB</p><button id="confirm" class="primary">${p.review ? "承認して確定" : "確定する"}</button>`,
      );
      break;
    case "confirm":
    case "dismiss":
      modal.close();
      return send(el.id === "confirm" ? "commit" : "dismiss");
  }
});
window.addEventListener("beforeunload", (e) => {
  if (dirty) {
    e.preventDefault();
    e.returnValue = true;
  }
});
send();

// Never replace unsaved edits when another client submits a proposal.
async function checkRevision() {
  try {
    if (!data || busy || document.hidden) return;
    const result = await fetch("/revision");
    if (result.ok && (await result.json()) > (data.log[0]?.id ?? 0))
      $("#refresh").hidden = false;
  } catch {
    // An offline desk is not evidence of a successful change.
  } finally {
    setTimeout(checkRevision, 4000);
  }
}
setTimeout(checkRevision, 4000);
