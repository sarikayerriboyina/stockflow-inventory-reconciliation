(() => {
  const table = document.getElementById("prep-table");
  const printButton = document.getElementById("print-report");
  const checks = table ? [...table.querySelectorAll(".prep-check")] : [];
  const key = table ? "stockflow-prepared-" + table.dataset.checkKey : null;
  let prepared = [];
  try { if (key) prepared = JSON.parse(sessionStorage.getItem(key) || "[]"); } catch (_) {}
  if (!Array.isArray(prepared)) prepared = [];
  const update = () => {
    const selected = checks.filter(c => c.checked).map(c => c.value);
    for (const c of checks) c.closest("tr").classList.toggle("is-prepared", c.checked);
    document.getElementById("prepared-count").textContent = selected.length;
    try { if (key) sessionStorage.setItem(key, JSON.stringify(selected)); } catch (_) {}
  };
  for (const c of checks) {
    c.checked = prepared.includes(c.value);
    c.addEventListener("change", update);
  }
  update();
  // Include the safety follow-up tables in print, not the redundant raw email.
  let openBeforePrint = [];
  window.addEventListener("beforeprint", () => {
    openBeforePrint = [...document.querySelectorAll(".kitchen-report .followup:not(.email-preview)")].map(d => [d,d.open]);
    openBeforePrint.forEach(([d]) => { d.open = true; });
  });
  window.addEventListener("afterprint", () => openBeforePrint.forEach(([d,wasOpen]) => {d.open = wasOpen;}));
  printButton?.addEventListener("click", () => window.print());
})();
