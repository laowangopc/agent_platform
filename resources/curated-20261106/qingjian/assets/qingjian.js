/* 清鉴工作台 1.0.0 — framework-independent DOM components; no external dependencies. */
(function (global) {
  "use strict";
  let sequence = 0;
  const paths = {
    brand: "M6 13l6-6 6 6M6 18l6-6 6 6",
    home: "M3 10l9-7 9 7v10h-6v-7H9v7H3z",
    records: "M4 7h16v14H4zM8 7V3h8v4M4 12h16",
    detail: "M6 3h9l4 4v14H6zM14 3v5h5M9 12h7M9 16h7",
    verify: "M4 4h16v16H4zM8 11l3 3 5-6",
    report: "M6 3h9l4 4v14H6zM14 3v5h5M9 13h7M9 17h5",
    capture: "M3 7h5l2-3h4l2 3h5v14H3zM9 13a3 3 0 1 0 6 0a3 3 0 1 0-6 0",
    more: "M5 11h.01M12 11h.01M19 11h.01M5 11v2M12 11v2M19 11v2",
    close: "M6 6l12 12M6 18L18 6",
    arrow: "M5 12h14M13 6l6 6-6 6",
    search: "M10 3a7 7 0 1 0 0 14a7 7 0 1 0 0-14M15 15l6 6",
    source: "M10 7H7a5 5 0 0 0 0 10h3M14 7h3a5 5 0 0 1 0 10h-3M8 12h8",
    check: "M5 12l4 4L19 6",
    clock: "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M12 7v5l3 2",
    money:
      "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M8 7l4 5 4-5M8 12h8M8 15h8M12 12v6",
    design: "M3 3h8v8H3zM15 3h6v6h-6zM15 13h6v8h-6zM3 15h8v6H3z",
  };
  function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    Object.entries(attrs || {}).forEach(([key, value]) => {
      if (value === undefined || value === null || value === false) return;
      if (key === "className") node.className = value;
      else if (key === "value") node.value = value;
      else if (key === "checked" || key === "disabled" || key === "required")
        node[key] = !!value;
      else if (key.startsWith("on") && typeof value === "function")
        node.addEventListener(key.slice(2).toLowerCase(), value);
      else if (key === "style")
        Object.entries(value).forEach(([prop, val]) =>
          node.style.setProperty(prop, val),
        );
      else node.setAttribute(key, String(value));
    });
    children.flat(Infinity).forEach((child) => {
      if (child !== null && child !== undefined && child !== false)
        node.append(
          child instanceof Node
            ? child
            : document.createTextNode(String(child)),
        );
    });
    return node;
  }
  function icon(name) {
    const node = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    node.setAttribute("viewBox", "0 0 24 24");
    node.setAttribute("class", "qj-icon");
    node.setAttribute("aria-hidden", "true");
    const path = document.createElementNS(node.namespaceURI, "path");
    path.setAttribute("d", paths[name] || paths.detail);
    node.append(path);
    return node;
  }
  function button(label, onClick, options) {
    const o = options || {};
    return el(
      "button",
      {
        type: "button",
        className:
          "qj-button" +
          (o.kind ? " qj-button--" + o.kind : "") +
          (o.small ? " qj-button--small" : ""),
        onClick,
        disabled: o.disabled,
        "aria-label": o.ariaLabel,
        "aria-pressed": o.pressed === undefined ? null : String(o.pressed),
        "data-action": o.action,
      },
      o.icon ? icon(o.icon) : null,
      label,
    );
  }
  function badge(label, tone, dot) {
    return el(
      "span",
      { className: "qj-badge", "data-tone": tone || "neutral" },
      dot ? el("i", { className: "qj-dot", "aria-hidden": "true" }) : null,
      label,
    );
  }
  function card(title, content, action) {
    return el(
      "section",
      { className: "qj-card", "aria-label": title },
      title
        ? el("div", { className: "qj-card__head" }, el("h2", {}, title), action)
        : null,
      content,
    );
  }
  function hint(text, tone) {
    return el(
      "p",
      { className: "qj-hint", "data-tone": tone || "neutral" },
      text,
    );
  }
  function field(label, control, note) {
    const id = "qj-field-" + ++sequence;
    control.id = id;
    const help = note
      ? el("span", { className: "qj-muted", id: id + "-help" }, note)
      : null;
    if (help) control.setAttribute("aria-describedby", help.id);
    return el(
      "div",
      { className: "qj-field" },
      el("label", { for: id }, label),
      control,
      help,
    );
  }
  function segmented(label, items, value, change) {
    return el(
      "div",
      { className: "qj-segmented", role: "group", "aria-label": label },
      items.map((item) =>
        button(item.label, () => change(item.value), {
          pressed: item.value === value,
        }),
      ),
    );
  }
  const statusMap = {
    review: ["待审阅", "brand"],
    blocked: ["受阻", "danger"],
    pending: ["待补充", "warning"],
    active: ["进行中", "info"],
    done: ["已完成", "success"],
  };
  const assistantStates = {
    idle: ["尚未整理", "neutral"],
    working: ["正在整理", "info"],
    review: ["待核对", "info"],
    needs_input: ["待补充", "warning"],
    stale: ["需更新", "warning"],
    done: ["本次辅助完成", "success"],
    failed: ["未完成", "danger"],
    unconfigured: ["未配置", "neutral"],
  };
  const routeNames = {
    workbench: "工作台",
    list: "业务台账",
    detail: "对象详情",
    verify: "材料核验",
    report: "文档编写与审阅",
    capture: "采集与确认",
    design: "设计规范",
  };

  function mount(root, options) {
    if (!(root instanceof Element))
      throw new TypeError("Qingjian.mount 需要一个 DOM 元素");
    const opts = options || {},
      config = opts.config || {},
      data = opts.data || {};
    if (
      !config.id ||
      !config.name ||
      !Array.isArray(data.records) ||
      !data.records.length
    )
      throw new TypeError("需要 config.id、config.name 和非空 data.records");
    const adapter = opts.adapter || {},
      demo = adapter.testOnly === true,
      testData = data.testOnly === true;
    let baseAssistantMode =
      opts.assistantMode || (demo ? "review" : "unconfigured");
    const labels = Object.assign({}, routeNames, config.labels || {});
    const navRoutes = [
      "workbench",
      "list",
      "detail",
      "verify",
      "report",
      "capture",
    ];
    const saved =
      typeof adapter.readDraft === "function" ? adapter.readDraft() || {} : {};
    const s = {
      page: navRoutes.concat("design").includes(opts.page)
        ? opts.page
        : "workbench",
      recordId: data.records[0].id,
      shell: opts.shell || "auto",
      density: opts.density || "comfortable",
      filter: "all",
      search: "",
      taskFilter: "all",
      material: 0,
      checks: saved.checks || {},
      reports: saved.reports || {},
      edits: saved.edits || {},
      reportMode: "review",
      diff: true,
      stage: null,
      assistantMode: baseAssistantMode,
      aiResult: null,
      aiBusy: false,
      busy: false,
      capturePhase: "idle",
      file: null,
      fileObject: null,
      recognition: null,
      dynamicSources: [],
      objectURL: null,
      receipt: null,
      error: null,
    };
    let destroyed = false,
      aiController = null,
      aiGeneration = 0,
      toastTimer = null;
    const media = window.matchMedia("(max-width:760px)");
    root.classList.add("qj");
    root.dataset.density = s.density;
    const shell = el("div", { className: "qj-shell" });
    const live = el("div", {
      className: "qj-live",
      role: "status",
      "aria-live": "polite",
    });
    const dialogs = el("div", {});
    root.replaceChildren(shell, live, dialogs);
    function record() {
      return data.records.find((r) => r.id === s.recordId) || data.records[0];
    }
    function source(id) {
      return s.dynamicSources
        .concat(data.sources || [])
        .find((item) => item.id === id);
    }
    function draftState() {
      return { checks: s.checks, reports: s.reports, edits: s.edits };
    }
    function notify(message) {
      if (destroyed) return;
      clearTimeout(toastTimer);
      live.replaceChildren(el("div", { className: "qj-toast" }, message));
      toastTimer = setTimeout(() => live.replaceChildren(), 4500);
    }
    function stopAI() {
      aiGeneration++;
      if (aiController) aiController.abort();
      aiController = null;
      s.aiBusy = false;
    }
    function closeDialogs() {
      dialogs
        .querySelectorAll("dialog[open]")
        .forEach((dialog) => dialog.close());
    }
    function navigate(page, recordId) {
      if (!navRoutes.concat("design").includes(page)) return;
      if (s.busy) {
        notify("正在保存当前操作，请稍候。");
        return;
      }
      stopAI();
      closeDialogs();
      s.page = page;
      s.error = null;
      s.receipt = null;
      s.aiResult = null;
      s.assistantMode = baseAssistantMode;
      if (recordId) {
        if (recordId !== s.recordId) {
          s.recognition = null;
          s.dynamicSources = [];
          s.capturePhase = "idle";
          s.file = null;
          s.fileObject = null;
          if (s.objectURL) URL.revokeObjectURL(s.objectURL);
          s.objectURL = null;
        }
        s.recordId = recordId;
        s.material = 0;
        s.stage = null;
        s.aiResult = null;
      }
      render();
      const h = shell.querySelector("h1");
      if (h) {
        h.tabIndex = -1;
        h.focus({ preventScroll: true });
      }
      if (typeof opts.onNavigate === "function") opts.onNavigate(page);
    }
    function openDialog(title, content, drawer) {
      closeDialogs();
      const before = document.activeElement;
      const id = "qj-dialog-" + ++sequence;
      const dialog = el("dialog", {
        className: "qj-dialog" + (drawer ? " qj-dialog--drawer" : ""),
        "aria-labelledby": id,
      });
      const close = button("", () => dialog.close(), {
        icon: "close",
        kind: "icon",
        ariaLabel: "关闭",
      });
      close.autofocus = true;
      dialog.append(
        el(
          "div",
          { className: "qj-dialog__head" },
          el("h2", { id }, title),
          close,
        ),
        el("div", { className: "qj-dialog__body" }, content),
      );
      dialog.addEventListener("close", () => {
        dialog.remove();
        if (before && before.isConnected) before.focus({ preventScroll: true });
      });
      dialog.addEventListener("keydown", (event) => {
        if (event.key !== "Tab") return;
        const candidates = Array.from(
          dialog.querySelectorAll(
            'button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled),a[href],[tabindex]:not([tabindex="-1"])',
          ),
        ).filter(
          (node) => node.getClientRects().length && !node.closest("[hidden]"),
        );
        const first = candidates[0] || close;
        const last = candidates[candidates.length - 1] || close;
        if (
          event.shiftKey &&
          (document.activeElement === first ||
            !dialog.contains(document.activeElement))
        ) {
          event.preventDefault();
          last.focus();
        } else if (
          !event.shiftKey &&
          (document.activeElement === last ||
            !dialog.contains(document.activeElement))
        ) {
          event.preventDefault();
          first.focus();
        }
      });
      dialog.addEventListener("click", (event) => {
        const rect = dialog.getBoundingClientRect();
        if (
          event.target === dialog &&
          (event.clientX < rect.left ||
            event.clientX > rect.right ||
            event.clientY < rect.top ||
            event.clientY > rect.bottom)
        )
          dialog.close();
      });
      dialogs.append(dialog);
      dialog.showModal();
      return dialog;
    }
    function evidence(id) {
      const item = source(id);
      if (!item) return el("span", { className: "qj-muted" }, "来源待提供");
      return button(
        "出处 · " + item.title,
        () =>
          openDialog(
            item.title,
            el(
              "div",
              { className: "qj-stack" },
              badge(
                testData ? "TEST_ONLY · 合成原文示例" : "业务系统提供的来源",
                "info",
              ),
              el("p", {}, item.body),
              el("p", { className: "qj-muted" }, item.meta || ""),
            ),
            true,
          ),
        { kind: "quiet", small: true, icon: "source" },
      );
    }
    function available(name) {
      return typeof adapter[name] === "function";
    }
    async function perform(name, payload, success) {
      if (s.busy || destroyed) return;
      if (!available(name)) {
        notify("此操作尚未接入，请配置对应业务适配器。");
        return;
      }
      s.busy = true;
      s.error = null;
      s.receipt = null;
      render();
      try {
        const receipt = await adapter[name](payload);
        if (destroyed) return;
        if (!receipt || receipt.ok !== true)
          throw new Error(
            (receipt && receipt.message) || "操作没有完成，已保留当前草稿。",
          );
        if (success) success(receipt);
        s.receipt = receipt;
        notify(receipt.message || "操作已完成");
      } catch (error) {
        if (!destroyed)
          s.error = error.message || "操作没有完成，已保留当前草稿。";
      } finally {
        if (!destroyed) {
          s.busy = false;
          render();
        }
      }
    }
    function persist() {
      return perform("saveDraft", draftState());
    }
    function status(key) {
      const row = statusMap[key] || [key, "neutral"];
      return badge(row[0], row[1]);
    }
    function pagehead(title, subtitle, actions) {
      return el(
        "div",
        { className: "qj-pagehead" },
        el(
          "div",
          {},
          el("h1", {}, title),
          subtitle ? el("p", {}, subtitle) : null,
        ),
        actions ? el("div", { className: "qj-row qj-wrap" }, actions) : null,
      );
    }
    function metric(item, action) {
      const attrs = { className: "qj-card qj-metric" };
      if (action) {
        attrs.type = "button";
        attrs.onClick = action;
      }
      return el(
        action ? "button" : "div",
        attrs,
        el("span", { className: "qj-secondary" }, item.label),
        el(
          "span",
          { className: "qj-metric__value", "data-tone": item.tone },
          item.value,
          el("span", { className: "qj-metric__unit" }, item.unit || ""),
        ),
        el("span", { className: "qj-muted" }, item.caption || ""),
      );
    }
    function facts(items) {
      return el(
        "div",
        { className: "qj-stack" },
        (items || []).map((item) =>
          el(
            "div",
            { className: "qj-fact" },
            item.title ? el("strong", {}, item.title) : null,
            el("p", {}, item.text),
            evidence(item.sourceId),
          ),
        ),
      );
    }
    async function runAssistant() {
      if (
        s.aiBusy ||
        s.assistantMode === "unconfigured" ||
        !available("assistant")
      )
        return;
      stopAI();
      const generation = aiGeneration;
      aiController = new AbortController();
      s.aiBusy = true;
      s.aiResult = null;
      render();
      try {
        const result = await adapter.assistant({
          record: record(),
          page: s.page,
          signal: aiController.signal,
        });
        if (destroyed || generation !== aiGeneration) return;
        if (
          !result ||
          !Array.isArray(result.facts) ||
          typeof result.summary !== "string"
        )
          throw new Error("返回内容缺少摘要或来源列表");
        s.aiResult = result;
        s.assistantMode = "review";
      } catch (error) {
        if (destroyed || generation !== aiGeneration) return;
        if (error.name !== "AbortError") {
          s.assistantMode = "failed";
          s.error = "本次整理未完成，原有资料和草稿仍然保留。";
        }
      } finally {
        if (!destroyed && generation === aiGeneration) {
          s.aiBusy = false;
          render();
        }
      }
    }
    function assistantPanel(context) {
      const r = record();
      const mode = s.aiBusy ? "working" : s.assistantMode;
      const st = assistantStates[mode] || assistantStates.unconfigured;
      const result =
        s.aiResult ||
        (demo
          ? {
              summary: r.summary,
              facts: context === "report" ? r.report.findings : r.facts,
            }
          : null);
      const descriptions = {
        idle: "尚未开始整理。你可以继续查看原始资料。",
        working: "正在整理本次示例。资料和草稿保持可用。",
        unconfigured: "AI 服务尚未配置。你可以继续手工查看资料、填写和审阅。",
        failed: "本次整理未完成。可以重试，原有资料和草稿仍然保留。",
        needs_input: "资料尚不完整，请补充标记的材料后再整理。",
        stale: "资料版本已经变化，请重新整理并核对。",
        done: "本次辅助已完成。正式办理仍按你的业务权限进行。",
      };
      const body = el(
        "div",
        { className: "qj-ai-panel__body" },
        el(
          "p",
          { className: "qj-ai-say" },
          descriptions[mode] ||
            (result ? result.summary : "等待已接入的业务服务返回整理结果。"),
        ),
      );
      if (result && ["review", "done", "needs_input", "stale"].includes(mode))
        body.append(facts(result.facts));
      if (["needs_input", "stale"].includes(mode))
        body.append(
          hint("以上结果仅供对照，完成补充或更新后需再次核对。", "warning"),
        );
      body.append(
        el(
          "div",
          { className: "qj-row qj-wrap" },
          button(demo ? "重新整理示例" : "重新整理", runAssistant, {
            kind: "dark",
            disabled:
              s.aiBusy || mode === "unconfigured" || !available("assistant"),
          }),
          s.aiBusy
            ? button("取消整理", () => {
                stopAI();
                s.assistantMode = "idle";
                render();
              })
            : button(
                "我已核对",
                () => {
                  s.assistantMode = "done";
                  render();
                  notify("已记录本次页面核对状态。");
                },
                { disabled: !["review"].includes(mode) },
              ),
        ),
      );
      body.append(
        el(
          "p",
          { className: "qj-muted" },
          "只整理事实与出处；判断、审批和正式办理仍由有权人员完成。",
        ),
      );
      return el(
        "section",
        {
          className: "qj-card qj-ai-panel" + (s.aiBusy ? " qj-ai-working" : ""),
          "aria-label": "AI辅助",
        },
        el(
          "div",
          { className: "qj-ai-panel__head qj-row" },
          el("img", {
            className: "qj-avatar",
            src: opts.avatar || config.avatar,
            alt: "小鉴业务助理",
            width: "52",
            height: "52",
          }),
          el(
            "div",
            { className: "qj-grow" },
            el(
              "div",
              { className: "qj-row qj-wrap" },
              el("strong", {}, config.assistantName || "小鉴"),
              el("span", { className: "qj-ai-tag" }, "AI辅助"),
            ),
            el(
              "div",
              { className: "qj-row qj-wrap" },
              badge(st[0], st[1], true),
              badge(
                mode === "unconfigured"
                  ? "服务未配置"
                  : demo
                    ? "预置结果"
                    : available("assistant")
                      ? "业务服务"
                      : "服务未配置",
                "neutral",
              ),
            ),
          ),
        ),
        body,
      );
    }
    function taskRow(task) {
      const r = data.records.find((item) => item.id === task.recordId);
      return el(
        "div",
        { className: "qj-task" },
        el(
          "span",
          { className: "qj-task__icon" },
          icon(task.route === "verify" ? "verify" : "report"),
        ),
        el(
          "div",
          { className: "qj-grow" },
          el("p", { className: "qj-task__title" }, task.title),
          el(
            "p",
            { className: "qj-task__meta" },
            (r ? r.name + " · " : "") + task.meta,
          ),
        ),
        status(task.status),
        button(
          task.action || "去处理",
          () => navigate(task.route, task.recordId),
          { small: true, kind: task.status === "review" ? "dark" : null },
        ),
      );
    }
    function workbench() {
      const tasks = (data.tasks || []).filter(
        (t) => s.taskFilter === "all" || t.status === s.taskFilter,
      );
      const filter = segmented(
        "待办筛选",
        [
          { value: "all", label: "全部 " + (data.tasks || []).length },
          { value: "review", label: "待审阅" },
          { value: "blocked", label: "受阻" },
        ],
        s.taskFilter,
        (value) => {
          s.taskFilter = value;
          render();
        },
      );
      return [
        pagehead(
          "你好，" + (config.operator || "经办人员"),
          data.snapshot || "业务工作台",
          [
            button("查看台账", () => navigate("list")),
            button(labels.capture, () => navigate("capture"), {
              kind: "primary",
              icon: "capture",
            }),
          ],
        ),
        el(
          "div",
          { className: "qj-metrics" },
          (data.metrics || []).map((item) =>
            metric(item, () => navigate("list")),
          ),
        ),
        el(
          "div",
          { className: "qj-work-grid" },
          card(
            "需要关注",
            el(
              "div",
              {},
              tasks.length
                ? tasks.map(taskRow)
                : el("p", { className: "qj-empty" }, "当前筛选下没有待办。"),
            ),
            filter,
          ),
          assistantPanel(),
        ),
        el(
          "div",
          { className: "qj-two-col" },
          card(
            "最近进展",
            el(
              "ol",
              { className: "qj-timeline" },
              record().timeline.map((t) =>
                el(
                  "li",
                  {},
                  el("span", { className: "qj-muted" }, t.date),
                  el("p", {}, t.text),
                ),
              ),
            ),
          ),
          card(
            "当前工作",
            el(
              "div",
              { className: "qj-stack" },
              hint("材料核验、草稿编写和报告审阅共用同一份业务上下文。"),
              button(
                "打开当前" + (config.recordNoun || "事项"),
                () => navigate("detail"),
                { kind: "dark" },
              ),
            ),
          ),
        ),
      ];
    }
    function listPage() {
      const search = el("input", {
        type: "search",
        className: "qj-input qj-search",
        value: s.search,
        placeholder: "搜索名称、编号或经办人",
        "aria-label": "搜索台账",
      });
      const results = el("div", {
        className: "qj-records",
        "aria-label": "台账结果",
      });
      const count = el("p", { className: "qj-muted", role: "status" });
      function refresh() {
        const query = s.search.trim().toLowerCase();
        const rows = data.records.filter(
          (r) =>
            (s.filter === "all" || r.status === s.filter) &&
            (!query ||
              [r.name, r.code, r.owner]
                .join(" ")
                .toLowerCase()
                .includes(query)),
        );
        count.textContent = "共 " + rows.length + " 条";
        results.replaceChildren(
          ...(rows.length
            ? rows.map((r) =>
                el(
                  "article",
                  { className: "qj-record" },
                  el(
                    "div",
                    {},
                    el("p", { className: "qj-record__name" }, r.name),
                    el(
                      "p",
                      { className: "qj-muted" },
                      r.code + " · 经办 " + r.owner,
                    ),
                  ),
                  el(
                    "div",
                    {},
                    el("span", { className: "qj-muted" }, r.metrics[0].label),
                    el(
                      "p",
                      { className: "qj-number" },
                      r.metrics[0].value + " " + r.metrics[0].unit,
                    ),
                  ),
                  el("div", {}, status(r.status)),
                  button("查看详情", () => navigate("detail", r.id), {
                    small: true,
                  }),
                ),
              )
            : [
                el(
                  "div",
                  { className: "qj-empty" },
                  el("p", {}, "没有找到匹配记录，请调整搜索或筛选。"),
                  button(
                    "清除筛选",
                    () => {
                      s.filter = "all";
                      s.search = "";
                      render();
                    },
                    { kind: "quiet" },
                  ),
                ),
              ]),
        );
      }
      search.addEventListener("input", () => {
        s.search = search.value;
        refresh();
      });
      refresh();
      return [
        pagehead(labels.list, "搜索、筛选和详情共用业务系统提供的数据。"),
        card(
          "业务记录",
          el(
            "div",
            { className: "qj-stack" },
            search,
            segmented(
              "状态筛选",
              [
                { value: "all", label: "全部" },
                { value: "review", label: "待审阅" },
                { value: "pending", label: "待补充" },
                { value: "active", label: "进行中" },
              ],
              s.filter,
              (value) => {
                s.filter = value;
                render();
              },
            ),
            count,
            results,
          ),
        ),
      ];
    }
    function detailPage() {
      const r = record(),
        stages = config.stages || [],
        selected = s.stage === null ? r.stageIndex : s.stage;
      const tabs = el(
        "ol",
        { className: "qj-stage-list", "aria-label": "办理阶段" },
        stages.map((name, index) =>
          el(
            "li",
            {},
            button(
              name,
              () => {
                s.stage = index;
                render();
              },
              { pressed: index === selected },
            ),
          ),
        ),
      );
      return [
        pagehead(r.name, r.code + " · 经办 " + r.owner, [
          button("返回台账", () => navigate("list")),
          button(labels.report, () => navigate("report"), { kind: "primary" }),
        ]),
        el(
          "div",
          { className: "qj-metrics" },
          r.metrics.map((item) => metric(item)),
        ),
        el(
          "div",
          { className: "qj-work-grid" },
          el(
            "div",
            { className: "qj-stack" },
            card(
              "办理进程",
              el(
                "div",
                { className: "qj-stack" },
                tabs,
                hint(
                  "当前查看：" +
                    (stages[selected] || "待配置阶段") +
                    "；当前业务阶段：" +
                    (stages[r.stageIndex] || "未提供"),
                ),
                el(
                  "ol",
                  { className: "qj-timeline" },
                  r.timeline.map((t) =>
                    el(
                      "li",
                      {},
                      el("span", { className: "qj-muted" }, t.date),
                      el("p", {}, t.text),
                    ),
                  ),
                ),
              ),
            ),
            card(
              "材料与出处",
              facts(r.facts),
              button("核验材料", () => navigate("verify"), { small: true }),
            ),
          ),
          assistantPanel(),
        ),
      ];
    }
    function checkKey(material, item) {
      return [record().id, material.id, item.id].join(":");
    }
    function fieldChecks(material) {
      return el(
        "div",
        {},
        material.fields.map((item) => {
          const key = checkKey(material, item),
            value = s.checks[key];
          return el(
            "div",
            { className: "qj-fieldcheck" },
            el(
              "div",
              { className: "qj-row qj-between qj-wrap" },
              el("strong", {}, item.label),
              badge(
                value
                  ? value === "accept"
                    ? "已确认"
                    : "不采用"
                  : item.difference
                    ? "有差异"
                    : "待核对",
                value ? "success" : item.difference ? "warning" : "neutral",
              ),
            ),
            el("p", {}, "材料值：" + item.extracted),
            el("p", { className: "qj-muted" }, "台账值：" + item.recordValue),
            evidence(item.sourceId),
            el(
              "div",
              { className: "qj-check-actions" },
              button(
                "确认",
                () => {
                  s.checks[key] = "accept";
                  render();
                },
                {
                  small: true,
                  pressed: value === "accept",
                  ariaLabel: "确认" + item.label,
                },
              ),
              button(
                "不采用",
                () => {
                  s.checks[key] = "reject";
                  render();
                },
                {
                  small: true,
                  pressed: value === "reject",
                  ariaLabel: "不采用" + item.label,
                },
              ),
            ),
          );
        }),
      );
    }
    function verificationPage() {
      const r = record(),
        material = r.materials[s.material] || r.materials[0];
      const completed = material.fields.filter(
        (item) => !!s.checks[checkKey(material, item)],
      ).length;
      return [
        pagehead(labels.verify, r.name + " · 保留原始材料，核对结果单独记录。"),
        el(
          "div",
          { className: "qj-material-grid" },
          card(
            "材料目录",
            el(
              "div",
              { className: "qj-stack qj-material-list" },
              r.materials.map((m, index) =>
                el(
                  "button",
                  {
                    type: "button",
                    className: "qj-material-item",
                    "aria-pressed": String(index === s.material),
                    onClick: () => {
                      s.material = index;
                      render();
                    },
                  },
                  el("strong", {}, m.name),
                  el("span", { className: "qj-muted" }, m.meta),
                ),
              ),
            ),
          ),
          el(
            "div",
            { className: "qj-stack" },
            card(
              "原件对照",
              el(
                "div",
                { className: "qj-paper-wrap" },
                el(
                  "article",
                  { className: "qj-paper" },
                  el("h2", {}, material.name),
                  el(
                    "p",
                    {},
                    demo
                      ? "合成原件示意 · TEST_ONLY"
                      : "业务系统提供的材料摘录",
                  ),
                  material.fields.map((item) =>
                    el("p", {}, item.label + "：" + item.extracted),
                  ),
                  evidence(material.fields[0].sourceId),
                ),
              ),
            ),
          ),
          card(
            "逐项核对",
            el(
              "div",
              { className: "qj-stack" },
              badge(
                "已核对 " + completed + " / " + material.fields.length,
                "info",
              ),
              fieldChecks(material),
              button(
                s.busy ? "正在保存…" : "保存核对结果",
                () =>
                  perform("saveVerification", {
                    recordId: r.id,
                    materialId: material.id,
                    checks: material.fields.map((item) => ({
                      fieldId: item.id,
                      decision: s.checks[checkKey(material, item)] || null,
                    })),
                    draft: draftState(),
                  }),
                {
                  kind: "primary",
                  disabled:
                    s.busy || !completed || !available("saveVerification"),
                },
              ),
              hint(
                available("saveVerification")
                  ? demo
                    ? "结果仅保存在本机演示草稿。"
                    : "保存范围由业务适配器返回。"
                  : "尚未接入材料保存服务。",
              ),
            ),
          ),
        ),
      ];
    }
    function stepper(names, index) {
      return el(
        "ol",
        { className: "qj-stepper", "aria-label": "处理步骤" },
        names.map((name, i) =>
          el(
            "li",
            {
              "aria-current": i === index ? "step" : null,
              "data-complete": String(i < index),
            },
            el(
              "span",
              { className: "qj-stepper__dot" },
              i < index ? "✓" : i + 1,
            ),
            name,
          ),
        ),
      );
    }
    function reportPaper(r) {
      return el(
        "article",
        { className: "qj-paper", "aria-label": "文档正文" },
        el("h2", {}, r.report.title),
        r.report.sections.map((section) =>
          el(
            "section",
            {},
            el("h3", {}, section.title),
            el(
              "p",
              {},
              s.diff && section.previous !== section.current
                ? [
                    el("del", {}, section.previous),
                    " ",
                    el("ins", {}, section.current),
                  ]
                : section.current,
            ),
            evidence(section.sourceId),
          ),
        ),
      );
    }
    function reviewForm(r) {
      const draft =
        s.reports[r.id] ||
        (s.reports[r.id] = { choice: "", comment: "", deadline: "" });
      const form = el("form", {
        className: "qj-stack",
        "aria-label": "审阅表单",
      });
      const choices = el(
        "fieldset",
        { className: "qj-choices" },
        el("legend", { className: "qj-muted" }, "处理方式"),
      );
      [
        ["approve", "同意，按流程报送"],
        ["return", "退回补正"],
      ].forEach(([value, label]) => {
        const control = el("input", {
          type: "radio",
          name: "qj-decision",
          value,
          checked: draft.choice === value,
          required: true,
          onChange: () => {
            draft.choice = value;
            deadlineRow.hidden = value !== "return";
            deadline.required = value === "return";
          },
        });
        choices.append(
          el(
            "label",
            { className: "qj-choice" },
            control,
            el("span", {}, label),
          ),
        );
      });
      const comment = el("textarea", {
        className: "qj-input",
        value: draft.comment,
        required: true,
        maxlength: "2000",
        placeholder: "说明你的审阅意见及依据。",
        onInput: (event) => {
          draft.comment = event.target.value;
        },
      });
      const deadline = el("input", {
        className: "qj-input",
        type: "date",
        value: draft.deadline,
        required: draft.choice === "return",
        onInput: (event) => {
          draft.deadline = event.target.value;
        },
      });
      const deadlineRow = field("补正期限", deadline);
      deadlineRow.hidden = draft.choice !== "return";
      const submit = el(
        "button",
        {
          type: "submit",
          className: "qj-button qj-button--primary",
          disabled: s.busy || !available("submitReview"),
        },
        s.busy ? "正在提交…" : demo ? "提交演示意见" : "提交意见",
      );
      form.append(
        choices,
        field("意见内容", comment),
        deadlineRow,
        el(
          "div",
          { className: "qj-row qj-wrap" },
          submit,
          button("保存草稿", persist, {
            disabled: s.busy || !available("saveDraft"),
          }),
        ),
        hint(
          demo
            ? "TEST_ONLY：意见保存在本机，不流转真实审批。"
            : available("submitReview")
              ? "提交范围与结果以业务服务回执为准。"
              : "审阅服务尚未接入，当前可以填写意见。",
        ),
      );
      form.addEventListener("submit", (event) => {
        event.preventDefault();
        if (
          !draft.choice ||
          !draft.comment.trim() ||
          (draft.choice === "return" && !draft.deadline)
        ) {
          notify("请选择处理方式并填写完整意见。");
          return;
        }
        perform("submitReview", {
          recordId: r.id,
          version: r.report.version,
          decision: { ...draft },
          draft: draftState(),
        });
      });
      return card("我的审阅意见", form);
    }
    function editForm(r) {
      const text =
        s.edits[r.id] === undefined
          ? r.report.sections
              .map((part) => part.title + "\n" + part.current)
              .join("\n\n")
          : s.edits[r.id];
      const input = el("textarea", {
        className: "qj-input",
        value: text,
        rows: "15",
        "aria-label": "文档草稿",
        onInput: (event) => {
          s.edits[r.id] = event.target.value;
        },
      });
      return card(
        "文档草稿",
        el(
          "div",
          { className: "qj-stack" },
          hint("正文由你编辑，来源材料保持原样。"),
          input,
          button("保存草稿", persist, {
            kind: "primary",
            disabled: s.busy || !available("saveDraft"),
          }),
        ),
      );
    }
    function reportPage() {
      const r = record();
      const previewDraft = () =>
        openDialog(
          "草稿预览",
          el(
            "article",
            { className: "qj-paper", style: { "white-space": "pre-wrap" } },
            s.edits[r.id] === undefined
              ? r.report.sections
                  .map((part) => part.title + "\n" + part.current)
                  .join("\n\n")
              : s.edits[r.id],
          ),
        );
      const left =
        s.reportMode === "edit"
          ? editForm(r)
          : el(
              "div",
              { className: "qj-stack" },
              segmented(
                "文档版本",
                [
                  { value: true, label: "对比上一版" },
                  { value: false, label: "仅看本版" },
                ],
                s.diff,
                (value) => {
                  s.diff = value;
                  render();
                },
              ),
              el("div", { className: "qj-paper-wrap" }, reportPaper(r)),
            );
      const right = el(
        "div",
        { className: "qj-stack" },
        assistantPanel("report"),
        s.reportMode === "review"
          ? reviewForm(r)
          : card(
              "草稿操作",
              el(
                "div",
                { className: "qj-stack" },
                hint(
                  "保存草稿后，可继续切换页面。本机演示草稿按业务分开保存。",
                ),
                button("预览当前草稿", previewDraft),
              ),
            ),
      );
      return [
        pagehead(labels.report, r.name + " · " + r.report.version),
        card(
          "办理步骤",
          stepper(
            s.reportMode === "review"
              ? ["查看变化", "核对原件", "填写意见", "提交"]
              : ["核对材料", "编写草稿", "预览保存"],
            s.receipt ? 3 : 2,
          ),
          segmented(
            "文档工作方式",
            [
              { value: "review", label: "审阅报告" },
              { value: "edit", label: "编写草稿" },
            ],
            s.reportMode,
            (value) => {
              s.reportMode = value;
              render();
            },
          ),
        ),
        el("div", { className: "qj-work-grid" }, left, right),
      ];
    }
    function capturePage() {
      const r = record(),
        material = s.recognition || r.materials[0],
        completed = material.fields.filter(
          (item) => s.checks[checkKey(material, item)],
        ).length;
      const local = el("input", {
        type: "file",
        className: "qj-input",
        accept: "image/*,.pdf",
        capture: "environment",
        "aria-label": "选择本地材料",
      });
      local.addEventListener("change", () => {
        const file = local.files[0];
        if (!file) return;
        if (s.objectURL) URL.revokeObjectURL(s.objectURL);
        s.file = { name: file.name, type: file.type, size: file.size };
        s.fileObject = file;
        s.recognition = null;
        s.objectURL = file.type.startsWith("image/")
          ? URL.createObjectURL(file)
          : null;
        s.capturePhase = "selected";
        render();
      });
      const zone = el(
        "div",
        { className: "qj-dropzone" },
        s.objectURL
          ? el("img", {
              className: "qj-file-preview",
              src: s.objectURL,
              alt: "本地选择的材料预览",
            })
          : icon("capture"),
        el(
          "strong",
          { className: "qj-file-name" },
          s.file ? s.file.name : "拍摄或选择本地材料",
        ),
        el("p", { className: "qj-muted" }, "文件仅在当前浏览器中预览。"),
        local,
      );
      const review = ["review", "complete"].includes(s.capturePhase);
      const recognition = button(
        s.busy ? "正在整理…" : demo ? "预览核对示例" : "识别材料",
        () =>
          perform(
            "recognize",
            {
              recordId: r.id,
              file: s.fileObject,
              exampleMaterial: demo ? r.materials[0] : undefined,
            },
            (receipt) => {
              if (
                !receipt.material ||
                typeof receipt.material.id !== "string" ||
                !Array.isArray(receipt.material.fields) ||
                !receipt.material.fields.length ||
                receipt.material.fields.some(
                  (item) =>
                    typeof item.id !== "string" ||
                    typeof item.label !== "string" ||
                    typeof item.extracted !== "string" ||
                    typeof item.recordValue !== "string",
                )
              )
                throw new Error("识别结果缺少有效材料或字段，未采用该结果。");
              s.recognition = receipt.material;
              s.dynamicSources = Array.isArray(receipt.sources)
                ? receipt.sources
                : [];
              s.capturePhase = "review";
            },
          ),
        {
          kind: "primary",
          disabled: s.busy || !available("recognize") || (!demo && !s.file),
        },
      );
      return [
        pagehead(labels.capture, r.name + " · 采集、核对和保存分别呈现。"),
        el(
          "div",
          { className: "qj-two-col" },
          card(
            "材料采集",
            el(
              "div",
              { className: "qj-stack" },
              zone,
              hint(
                demo
                  ? "当前使用预置核对示例，不对你选择的文件执行真实识别。"
                  : "识别和上传需要接入业务服务。",
              ),
              recognition,
            ),
          ),
          card(
            "核对与保存",
            el(
              "div",
              { className: "qj-stack" },
              review
                ? [
                    badge(
                      "已核对 " + completed + " / " + material.fields.length,
                      "info",
                    ),
                    fieldChecks(material),
                    button(
                      "保存采集结果",
                      () =>
                        perform(
                          "saveVerification",
                          {
                            recordId: r.id,
                            materialId: material.id,
                            checks: material.fields.map((item) => ({
                              fieldId: item.id,
                              decision: s.checks[checkKey(material, item)],
                            })),
                            draft: draftState(),
                          },
                          () => {
                            s.capturePhase = "complete";
                          },
                        ),
                      {
                        kind: "dark",
                        disabled:
                          s.busy ||
                          completed !== material.fields.length ||
                          !available("saveVerification"),
                      },
                    ),
                    s.capturePhase === "complete"
                      ? hint(
                          (s.receipt && s.receipt.message) ||
                            "已保存核对结果。",
                          "success",
                        )
                      : null,
                  ]
                : hint(
                    "选取材料后，核对结果会显示在这里。预置示例也可以直接打开。",
                  ),
            ),
          ),
        ),
      ];
    }
    function designPage() {
      const swatches = [
        ["品牌与主操作", "--qj-brand"],
        ["业务导航", "--qj-action"],
        ["AI 与来源", "--qj-ai"],
        ["页面背景", "--qj-bg"],
        ["完成", "--qj-success"],
        ["待补充", "--qj-warning"],
        ["失败", "--qj-danger"],
        ["内容表面", "--qj-surface"],
      ];
      const palette = card(
        "配色与语义",
        el(
          "div",
          { className: "qj-swatch-grid" },
          swatches.map(([label, token]) =>
            el(
              "div",
              {},
              el("div", {
                className: "qj-swatch",
                style: { "--swatch": "var(" + token + ")" },
              }),
              el("strong", {}, label),
              el("p", { className: "qj-muted" }, token),
            ),
          ),
        ),
      );
      const type = card(
        "文字与数字",
        el(
          "div",
          { className: "qj-stack" },
          el("h2", {}, "清晰呈现每一步工作"),
          el(
            "p",
            {},
            "界面使用原页的 Noto Sans SC 字体资源，字号随布局重排，内容保持可读。",
          ),
          el(
            "p",
            { className: "qj-metric__value" },
            "2,316.50",
            el("span", { className: "qj-metric__unit" }, "万元"),
          ),
          el(
            "article",
            { className: "qj-paper" },
            el("h2", {}, "文档使用衬线字体"),
            el("p", {}, "报告保留纸张阅读感，事实、变化和出处可以分别核对。"),
          ),
        ),
      );
      const demoDialog = () =>
        openDialog(
          "组件交互示例",
          el(
            "div",
            { className: "qj-stack" },
            hint("Tab 保持在对话框内，Esc 关闭后返回触发按钮。"),
            field(
              "示例输入",
              el("input", { className: "qj-input", type: "text" }),
            ),
          ),
        );
      const components = card(
        "组件与状态",
        el(
          "div",
          { className: "qj-stack" },
          el(
            "div",
            { className: "qj-row qj-wrap" },
            button("主要操作", () => notify("主要操作示例"), {
              kind: "primary",
            }),
            button("业务操作", () => notify("业务操作示例"), { kind: "dark" }),
            button("次要操作", () => notify("次要操作示例")),
            button("暂不可用", null, { disabled: true }),
          ),
          el(
            "div",
            { className: "qj-row qj-wrap" },
            Object.values(statusMap).map((row) => badge(row[0], row[1])),
          ),
          el(
            "div",
            { className: "qj-row qj-wrap" },
            Object.values(assistantStates).map((row) =>
              badge(row[0], row[1], true),
            ),
          ),
          button("打开对话框", demoDialog),
        ),
      );
      return [
        pagehead(
          "清鉴设计规范",
          "品牌语义、组件状态和页面骨架共用一套 Token。",
        ),
        palette,
        el("div", { className: "qj-two-col" }, type, components),
      ];
    }
    function navButton(route, short) {
      return el(
        "button",
        {
          type: "button",
          className: "qj-navbutton",
          "aria-current": s.page === route ? "page" : null,
          onClick: () => navigate(route),
        },
        icon(
          route === "workbench" ? "home" : route === "list" ? "records" : route,
        ),
        short || labels[route],
      );
    }
    function assistantDrawer() {
      const current = s.aiBusy ? "working" : s.assistantMode;
      const state = assistantStates[current] || assistantStates.unconfigured;
      openDialog(
        "小鉴的工作记录与设置",
        el(
          "div",
          { className: "qj-stack" },
          el(
            "div",
            { className: "qj-row" },
            el("img", {
              className: "qj-avatar",
              src: opts.avatar || config.avatar,
              alt: "小鉴业务助理",
              width: "52",
              height: "52",
            }),
            el(
              "div",
              {},
              el("strong", {}, config.assistantName || "小鉴"),
              el("p", {}, badge(state[0], state[1], true)),
            ),
          ),
          hint(
            demo
              ? "当前为预置演示，无真实模型调用。"
              : available("assistant")
                ? "AI能力由业务适配器提供。"
                : "AI服务尚未配置。",
          ),
          el("p", {}, "当前事项：" + record().name),
          el(
            "p",
            { className: "qj-muted" },
            "在业务页面中核对事实、出处及差异。审批和正式办理由有权人员完成。",
          ),
          button("查看当前事项", () => navigate("detail"), { kind: "dark" }),
          button("返回业务页面", closeDialogs),
        ),
        true,
      );
    }
    function render() {
      if (destroyed) return;
      root.dataset.shell =
        s.shell === "auto" ? (media.matches ? "mobile" : "pc") : s.shell;
      root.dataset.density = s.density;
      root.dataset.testOnly = String(demo || testData);
      const title = el(
        "div",
        { className: "qj-row" },
        el("div", { className: "qj-brandmark" }, icon("brand")),
        el(
          "div",
          {},
          el("p", { className: "qj-brandtitle" }, config.name),
          el(
            "p",
            { className: "qj-muted" },
            config.tagline || "业务工作台",
            demo || testData
              ? el("span", { className: "qj-mobile-boundary" }, " · TEST_ONLY")
              : null,
          ),
        ),
      );
      const header = el(
        "header",
        { className: "qj-header" },
        title,
        el(
          "nav",
          { className: "qj-topnav", "aria-label": "主导航" },
          navRoutes.map((route) => navButton(route)),
        ),
        el("span", { className: "qj-grow" }),
        badge(
          demo || testData ? "TEST_ONLY" : "业务工作区",
          demo || testData ? "warning" : "neutral",
        ),
        button("小鉴", assistantDrawer, { kind: "quiet", small: true }),
        el(
          "span",
          { className: "qj-user", "aria-hidden": "true" },
          (config.operator || "经办").slice(-1),
        ),
        el(
          "div",
          { className: "qj-user-detail" },
          el("strong", {}, config.operator || "经办人员"),
          el("p", { className: "qj-muted" }, config.department || "业务部门"),
        ),
      );
      const rail = el(
        "nav",
        { className: "qj-rail", "aria-label": "平板导航" },
        el("div", { className: "qj-brandmark" }, icon("brand")),
        navRoutes.map((route) => navButton(route)),
      );
      const views = {
        workbench,
        list: listPage,
        detail: detailPage,
        verify: verificationPage,
        report: reportPage,
        capture: capturePage,
        design: designPage,
      };
      const main = el(
        "main",
        { className: "qj-content" },
        s.error ? hint(s.error, "danger") : null,
        s.receipt
          ? hint(s.receipt.message || "业务操作已完成。", "success")
          : null,
        views[s.page](),
      );
      const more = el(
        "button",
        {
          type: "button",
          className: "qj-navbutton",
          onClick: () =>
            openDialog(
              "全部工作页面",
              el(
                "div",
                { className: "qj-stack" },
                navRoutes
                  .concat("design")
                  .map((route) => button(labels[route], () => navigate(route))),
                button("返回当前页面", closeDialogs),
              ),
              true,
            ),
        },
        icon("more"),
        "更多",
      );
      const bottom = el(
        "nav",
        { className: "qj-bottomnav", "aria-label": "手机导航" },
        navButton("workbench", "工作台"),
        navButton("list", "台账"),
        navButton("capture", "采集"),
        more,
      );
      shell.replaceChildren(rail, header, main, bottom);
    }
    function resized() {
      if (s.shell === "auto" && !destroyed)
        root.dataset.shell = media.matches ? "mobile" : "pc";
    }
    media.addEventListener("change", resized);
    render();
    return {
      navigate,
      setShell(value) {
        if (["auto", "pc", "tablet", "mobile"].includes(value)) {
          s.shell = value;
          render();
        }
      },
      setDensity(value) {
        s.density = value === "compact" ? "compact" : "comfortable";
        render();
      },
      setAssistantMode(value) {
        if (value in assistantStates) {
          stopAI();
          baseAssistantMode = value;
          s.assistantMode = value;
          s.aiResult = null;
          render();
        }
      },
      getDraft: () => JSON.parse(JSON.stringify(draftState())),
      getState: () => ({
        page: s.page,
        recordId: s.recordId,
        assistantState: s.aiBusy ? "working" : s.assistantMode,
        testOnly: demo || testData,
        busy: s.busy,
      }),
      destroy() {
        destroyed = true;
        stopAI();
        clearTimeout(toastTimer);
        media.removeEventListener("change", resized);
        closeDialogs();
        if (s.objectURL) URL.revokeObjectURL(s.objectURL);
        root.replaceChildren();
      },
    };
  }
  global.Qingjian = Object.freeze({
    version: "1.0.0",
    mount,
    el,
    icon,
    components: Object.freeze({ button, badge, card, field, segmented, hint }),
    assistantStates: Object.freeze(assistantStates),
  });
})(window);
