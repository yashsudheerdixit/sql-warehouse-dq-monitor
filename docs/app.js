let cached = null;

const fmtInt = (n) => new Intl.NumberFormat("en-US").format(n);
const escapeHtml = (val) =>
  String(val ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");

function renderKpis(data) {
  document.getElementById("kpi-facts").textContent = fmtInt(data.table_counts.fact_sales);
  document.getElementById("kpi-scd2").textContent = fmtInt(data.table_counts.dim_customer_scd2);
  document.getElementById("kpi-quarantine").textContent = fmtInt(
    data.table_counts.quarantine_transactions
  );
  document.getElementById("kpi-dq-status").textContent = data.dq_summary.overall_status;
  document.getElementById("kpi-dq-counts").textContent =
    `${data.dq_summary.passed_checks} passed / ${data.dq_summary.failed_checks} failed`;

  const dt = new Date(data.exported_at);
  document.getElementById("exported-at").textContent =
    `Snapshot: ${dt.toISOString().slice(0, 19).replace("T", " ")} UTC`;
}

function renderRevenueChart(daily) {
  const labels = daily.map((r) => r.order_date);
  const revenues = daily.map((r) => r.revenue);
  const colors = daily.map((r, i) =>
    i === daily.length - 1 ? "rgba(251, 113, 133, 0.85)" : "rgba(56, 189, 248, 0.75)"
  );

  new Chart(document.getElementById("revenue-chart"), {
    type: "bar",
    data: {
      labels,
      datasets: [
        {
          label: "Daily Net Revenue ($)",
          data: revenues,
          backgroundColor: colors,
          borderRadius: 6,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { labels: { color: "#cbd5e1" } } },
      scales: {
        x: { ticks: { color: "#94a3b8" }, grid: { color: "rgba(148,163,184,0.1)" } },
        y: {
          ticks: { color: "#94a3b8", callback: (v) => `$${fmtInt(v)}` },
          grid: { color: "rgba(148,163,184,0.1)" },
        },
      },
    },
  });
}

function renderCategoryChart(rows) {
  const byCategory = {};
  for (const r of rows) {
    byCategory[r.category] = (byCategory[r.category] || 0) + Number(r.daily_revenue || 0);
  }
  const sorted = Object.entries(byCategory).sort((a, b) => b[1] - a[1]);

  new Chart(document.getElementById("category-chart"), {
    type: "doughnut",
    data: {
      labels: sorted.map(([cat]) => cat),
      datasets: [
        {
          data: sorted.map(([, val]) => Number(val.toFixed(2))),
          backgroundColor: ["#38bdf8", "#34d399", "#fbbf24", "#a78bfa", "#fb7185"],
          borderColor: "#111a2e",
          borderWidth: 2,
        },
      ],
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { position: "right", labels: { color: "#cbd5e1" } } },
    },
  });
}

function renderDqTable(filter) {
  const rows = (cached?.dq_results || []).filter(
    (r) => filter === "ALL" || r.status === filter
  );
  const tbody = document.getElementById("dq-table-body");
  tbody.innerHTML = rows
    .map((r) => {
      const badge =
        r.status === "FAIL"
          ? '<span class="pill pill-fail">FAIL</span>'
          : '<span class="pill pill-pass">PASS</span>';
      const samples =
        r.sample_failing_ids && r.sample_failing_ids.length
          ? r.sample_failing_ids.slice(0, 3).map((s) => `<code>${escapeHtml(s)}</code>`).join(" ")
          : "&mdash;";
      return `
        <tr>
          <td><code>${escapeHtml(r.batch_id)}</code></td>
          <td>${escapeHtml(r.name)}</td>
          <td>${escapeHtml(r.category)}</td>
          <td>${escapeHtml(r.severity)}</td>
          <td>${badge}</td>
          <td class="num">${fmtInt(r.failing_count)}</td>
          <td>${samples}</td>
        </tr>
      `;
    })
    .join("");
}

function renderScd2Table(rows) {
  const tbody = document.getElementById("scd2-table-body");
  tbody.innerHTML = (rows || [])
    .map((r) => {
      const badge = r.is_current
        ? '<span class="pill pill-pass">TRUE</span>'
        : '<span class="pill pill-muted">FALSE</span>';
      const effTo = r.effective_to ? r.effective_to.slice(0, 19).replace("T", " ") : "NULL (Active)";
      return `
        <tr>
          <td><code>${r.customer_id}</code></td>
          <td>${r.address}</td>
          <td>${r.city}</td>
          <td><strong>${r.tier}</strong></td>
          <td><code>${r.effective_from.slice(0, 19).replace("T", " ")}</code></td>
          <td><code>${effTo}</code></td>
          <td>${badge}</td>
          <td><code>${r.batch_id}</code></td>
        </tr>
      `;
    })
    .join("");
}

async function init() {
  const resp = await fetch("data/warehouse_metrics.json");
  cached = await resp.json();

  renderKpis(cached);
  renderRevenueChart(cached.daily_revenue);
  renderCategoryChart(cached.category_performance);
  renderDqTable("FAIL");
  renderScd2Table(cached.scd2_samples);

  document.getElementById("status-filter").addEventListener("change", (e) => {
    renderDqTable(e.target.value);
  });
}

document.addEventListener("DOMContentLoaded", init);

/* Interactive micro-interactions (velocity tilt + magnetic buttons) */
(function () {
  if (typeof window === "undefined") return;
  if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  document.addEventListener("pointermove", (e) => {
    const card = e.target.closest?.(".kpi-card, .card, .chart-card, .metric-card");
    if (card) {
      const r = card.getBoundingClientRect();
      const px = (e.clientX - r.left) / r.width - 0.5;
      const py = (e.clientY - r.top) / r.height - 0.5;
      card.style.transform = `perspective(800px) rotateX(${(-py * 4).toFixed(2)}deg) rotateY(${(px * 4).toFixed(2)}deg) translateY(-2px)`;
    }
    const btn = e.target.closest?.(".btn-github, .btn-primary");
    if (btn) {
      const r = btn.getBoundingClientRect();
      const dx = (e.clientX - r.left - r.width / 2) * 0.14;
      const dy = (e.clientY - r.top - r.height / 2) * 0.14;
      btn.style.transform = `translate3d(${dx.toFixed(1)}px, ${dy.toFixed(1)}px, 0)`;
    }
  });
  document.addEventListener("pointerout", (e) => {
    const card = e.target.closest?.(".kpi-card, .card, .chart-card, .metric-card");
    if (card && (!e.relatedTarget || !card.contains(e.relatedTarget))) {
      card.style.transform = "";
    }
    const btn = e.target.closest?.(".btn-github, .btn-primary");
    if (btn && (!e.relatedTarget || !btn.contains(e.relatedTarget))) {
      btn.style.transform = "";
    }
  });
})();
