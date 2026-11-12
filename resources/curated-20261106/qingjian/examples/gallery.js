(function () {
  "use strict";
  const controls = {
    business: document.getElementById("business"),
    shell: document.getElementById("layout"),
    density: document.getElementById("density"),
    ai: document.getElementById("ai-state"),
  };
  let app = null,
    adapter = null;
  function locationState() {
    const parts = location.hash.slice(1).split("/");
    return {
      business: ["npl", "contract"].includes(parts[0]) ? parts[0] : "npl",
      page: parts[1] || "workbench",
    };
  }
  function updateHash(business, page) {
    const hash = "#" + business + "/" + page;
    if (location.hash !== hash) {
      try {
        history.replaceState(null, "", hash);
      } catch (_) {
        location.hash = hash;
      }
    }
  }
  function open(business, page) {
    if (app) {
      adapter.saveDraft(app.getDraft());
      app.destroy();
    }
    const example = QingjianExamples.create(business);
    adapter = QingjianExamples.createDemoAdapter(business);
    controls.business.value = business;
    app = Qingjian.mount(document.getElementById("preview"), {
      ...example,
      adapter,
      page,
      shell: controls.shell.value,
      density: controls.density.value,
      assistantMode: controls.ai.value,
      avatar: "assets/assistant.svg",
      onNavigate: (next) => updateHash(business, next),
    });
    updateHash(business, app.getState().page);
  }
  controls.business.addEventListener("change", () =>
    open(controls.business.value, app.getState().page),
  );
  controls.shell.addEventListener("change", () =>
    app.setShell(controls.shell.value),
  );
  controls.density.addEventListener("change", () =>
    app.setDensity(controls.density.value),
  );
  controls.ai.addEventListener("change", () =>
    app.setAssistantMode(controls.ai.value),
  );
  document
    .getElementById("show-design")
    .addEventListener("click", () => app.navigate("design"));
  window.addEventListener("hashchange", () => {
    const next = locationState();
    if (next.business !== controls.business.value)
      open(next.business, next.page);
    else if (next.page !== app.getState().page) app.navigate(next.page);
  });
  window.addEventListener("pagehide", () => {
    if (app) adapter.saveDraft(app.getDraft());
  });
  const first = locationState();
  open(first.business, first.page);
})();
