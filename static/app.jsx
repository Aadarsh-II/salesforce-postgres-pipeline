const { useState, useEffect, useCallback, useMemo, useRef } = React;

// ----------------------------------------------------------------------
// Toast Notification Component
// ----------------------------------------------------------------------
function ToastContainer({ toasts, onDismiss }) {
  return (
    <div className="fixed top-4 right-4 z-50 flex flex-col gap-2 pointer-events-none">
      {toasts.map((toast) => {
        const colors = {
          success: "bg-emerald-950/90 border-emerald-500 text-emerald-200",
          error: "bg-red-950/90 border-red-500 text-red-200",
          info: "bg-blue-950/90 border-blue-500 text-blue-200",
          warning: "bg-amber-950/90 border-amber-500 text-amber-200"
        };
        return (
          <div
            key={toast.id}
            onClick={() => onDismiss(toast.id)}
            className={`pointer-events-auto flex items-center gap-2 px-4 py-3 rounded-lg border text-xs shadow-xl backdrop-blur-md transition-all duration-300 cursor-pointer ${
              colors[toast.type] || colors.info
            }`}
          >
            <span>{toast.message}</span>
          </div>
        );
      })}
    </div>
  );
}

// ----------------------------------------------------------------------
// Top Header Bar
// ----------------------------------------------------------------------
function Header({ overview, autoRefresh, onToggleAutoRefresh, onQuickRun }) {
  const isMock = overview?.salesforce?.use_mock ?? true;
  const isBulk = overview?.salesforce?.use_bulk_api ?? false;
  const isSqlite = overview?.database?.is_sqlite ?? true;
  const dbDialect = !overview ? "Unavailable" : isSqlite ? "SQLite" : "PostgreSQL";

  return (
    <header className="h-14 bg-dbx-sidebar border-b border-dbx-border flex items-center justify-between px-4 z-30 sticky top-0">
      <div className="flex items-center gap-3">
        <div className="w-8 h-8 rounded-lg bg-gradient-to-tr from-dbx-flame to-orange-400 flex items-center justify-center shadow-lg shadow-red-500/20">
          <i data-lucide="zap" className="w-4 h-4 text-white"></i>
        </div>
        <div>
          <div className="flex items-center gap-2">
            <span className="font-bold text-sm tracking-wide text-white">PIPELINE STUDIO</span>
            <span className="text-[10px] px-2 py-0.5 rounded bg-dbx-flame/20 text-dbx-flame font-mono font-semibold border border-dbx-flame/30">
              React 18
            </span>
          </div>
          <div className="text-[11px] text-slate-400">Salesforce REST / Bulk 2.0 &rarr; PostgreSQL Lakehouse</div>
        </div>
      </div>

      <div className="flex items-center gap-4">
        {/* Salesforce Status Badge */}
        <div className="flex items-center gap-2 px-2.5 py-1 rounded-full bg-dbx-panel border border-dbx-border text-xs">
          <span className={`w-2 h-2 rounded-full ${isMock ? "bg-blue-400" : "bg-emerald-400"}`}></span>
          <span className="text-slate-300 font-mono">
            SF: {isMock ? "MOCK API" : "LIVE ORG"} {isBulk ? "(BULK 2.0)" : "(REST)"}
          </span>
        </div>

        {/* Database Status Badge */}
        <div className="flex items-center gap-2 px-2.5 py-1 rounded-full bg-dbx-panel border border-dbx-border text-xs">
          <span className="w-2 h-2 rounded-full bg-emerald-400"></span>
          <span className="text-slate-300 font-mono">DB: {dbDialect}</span>
        </div>

        {/* Auto Refresh Toggle */}
        <button
          onClick={onToggleAutoRefresh}
          className={`flex items-center gap-1.5 px-3 py-1.5 rounded text-xs border transition ${
            autoRefresh
              ? "bg-dbx-panel border-emerald-500/50 text-emerald-400"
              : "bg-dbx-panel hover:bg-dbx-hover border-dbx-border text-slate-300"
          }`}
        >
          <i data-lucide="refresh-cw" className={`w-3.5 h-3.5 ${autoRefresh ? "animate-spin" : "text-slate-400"}`}></i>
          <span>{autoRefresh ? "Auto-Refresh (ON)" : "Auto-Refresh (10s)"}</span>
        </button>

        {overview?.role === "admin" && <button
          onClick={onQuickRun}
          className="flex items-center gap-2 px-4 py-1.5 rounded-lg bg-dbx-flame hover:bg-red-600 text-white font-medium text-xs shadow-md shadow-red-500/20 transition active:scale-95"
        >
          <i data-lucide="play" className="w-3.5 h-3.5 fill-current"></i>
          <span>Run Pipeline</span>
        </button>}
      </div>
    </header>
  );
}

// ----------------------------------------------------------------------
// Sidebar Navigation Component
// ----------------------------------------------------------------------
function Sidebar({ activeTab, onTabChange, overview }) {
  const isSqlite = overview?.database?.is_sqlite ?? true;
  const dbDialect = !overview ? "Unavailable" : isSqlite ? "SQLite" : "PostgreSQL";

  const navItems = [
    { id: "overview", label: "Overview & Health", icon: "layout-dashboard", color: "text-dbx-cyan" },
    { id: "connections", label: "Connection Manager", icon: "cable", color: "text-emerald-400" },
    { id: "jobs", label: "Integration Job Runner", icon: "activity", color: "text-dbx-flame" },
    { id: "sql", label: "SQL Query Studio", icon: "database", color: "text-dbx-purple" },
    { id: "audit", label: "Change Audit Trail", icon: "history", color: "text-amber-400" }
  ];

  return (
    <aside className="w-60 bg-dbx-sidebar border-r border-dbx-border flex flex-col justify-between p-3 select-none">
      <nav className="flex flex-col gap-1">
        <div className="px-3 py-2 text-[10px] font-bold uppercase tracking-wider text-slate-400">Workspace</div>

        {navItems.filter(item => {
          if (["connections", "jobs"].includes(item.id)) return overview?.role === "admin";
          if (["sql", "audit"].includes(item.id)) return overview?.sql_enabled;
          return true;
        }).map((item) => {
          const isActive = activeTab === item.id;
          return (
            <button
              key={item.id}
              onClick={() => onTabChange(item.id)}
              className={`flex items-center gap-3 px-3 py-2.5 rounded-lg text-xs font-medium transition ${
                isActive
                  ? "text-white bg-dbx-panel border border-dbx-border/80"
                  : "text-slate-400 hover:text-white hover:bg-dbx-panel/60"
              }`}
            >
              <i data-lucide={item.icon} className={`w-4 h-4 ${item.color}`}></i>
              <span>{item.label}</span>
            </button>
          );
        })}

        {overview?.role === "admin" && overview.salesforce.use_mock && <>
        <div className="pt-4 px-3 py-2 text-[10px] font-bold uppercase tracking-wider text-slate-400">Test Playground</div>
        <button
          onClick={() => onTabChange("mock")}
          className={`flex items-center gap-3 px-3 py-2.5 rounded-lg text-xs font-medium transition ${
            activeTab === "mock"
              ? "text-white bg-dbx-panel border border-dbx-border/80"
              : "text-slate-400 hover:text-white hover:bg-dbx-panel/60"
          }`}
        >
          <i data-lucide="flask-conical" className="w-4 h-4 text-pink-400"></i>
          <span>Mock Data Playground</span>
        </button>
        </>}
      </nav>

      <div className="p-3 bg-dbx-panel/40 rounded-lg border border-dbx-border text-xs flex flex-col gap-1 text-slate-400">
        <div className="flex items-center justify-between">
          <span className="text-[11px]">Sync Engine</span>
          <span className="text-[10px] font-mono text-emerald-400">{overview ? "ONLINE" : "UNAVAILABLE"}</span>
        </div>
        <div className="text-[10px] text-slate-400 truncate">{overview ? dbDialect + " Connected" : "Check connection"}</div>
      </div>
    </aside>
  );
}

// ----------------------------------------------------------------------
// Tab 1: Overview Component
// ----------------------------------------------------------------------
const comparisonObjects = {
  opportunities: "Opportunities",
  accounts: "Accounts",
  contacts: "Contacts"
};

const comparisonFindings = {
  missing: ["Missing in database", "Check the ID in Salesforce and sync this object."],
  not_visible: ["Not visible in Salesforce", "Check the integration user’s access, merges and deletions before acting."],
  source_newer: ["Salesforce newer", "Sync this object and compare again."],
  database_newer: ["Database newer", "Confirm both connections point to the same organization."],
  different: ["Values differ", "Inspect the field mapping and timestamps before resyncing."]
};

function SalesforceComparison({ isMock, connectionId, objectKey, setObjectKey, pending, setPending }) {
  const [result, setResult] = useState(null);
  const [error, setError] = useState("");

  const selectObject = key => {
    if (key === objectKey) return;
    setObjectKey(key);
    setResult(null);
    setError("");
  };

  const compare = async () => {
    setPending(true);
    setResult(null);
    setError("");
    try {
      const response = await fetch("/api/reconcile/" + objectKey, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Studio-Connection": connectionId },
        body: "{}"
      });
      const report = await response.json();
      if (!response.ok) throw new Error(report.detail || "Refresh Overview and retry.");
      if (report.connection_id !== connectionId || report.object !== objectKey) {
        throw new Error("The source changed. Refresh Overview and retry.");
      }
      setResult(report);
    } catch (err) {
      setError(err.message);
    } finally {
      setPending(false);
    }
  };

  const issues = Object.keys(comparisonFindings).filter(kind => result?.counts[kind] > 0);
  const empty = result && !result.source_rows && !result.database_rows;
  return (
    <section aria-label="Salesforce comparison" className="bg-dbx-panel border border-dbx-border rounded-xl overflow-hidden">
      <div className="p-5 flex items-center gap-4 flex-wrap justify-between">
        <div>
          <div className="flex gap-2 items-center flex-wrap">
            <h2 className="text-sm font-semibold text-white">Salesforce comparison</h2>
            <span className="text-[11px] font-medium rounded bg-dbx-card px-2 py-1 text-cyan-300">
              {isMock ? "Mock Salesforce" : "Live Salesforce"} · REST
            </span>
          </div>
          <p className="text-xs text-slate-400 mt-1">Compare visible IDs and mapped fields with the database. Read only · up to 10,000 rows per side.</p>
        </div>
        <div className="flex items-center flex-wrap gap-3">
          <div className="flex gap-1 p-1 rounded-lg bg-dbx-base" role="group" aria-label="Object to compare">
            {Object.entries(comparisonObjects).map(([key, label]) => (
              <button key={key} type="button" aria-pressed={key === objectKey}
                disabled={pending} onClick={() => selectObject(key)}
                className={"rounded-md py-1.5 px-2.5 text-xs font-medium " + (key === objectKey
                  ? "bg-dbx-card text-cyan-300" : "text-slate-400 hover:text-white")}>
                {label}
              </button>
            ))}
          </div>
          <button type="button" disabled={pending} onClick={compare}
            className="rounded-lg bg-cyan-400 hover:bg-cyan-300 text-slate-950 px-4 py-2 text-xs font-semibold disabled:opacity-60">
            {pending ? "Comparing…" : result ? "Compare again" : "Compare " + objectKey}
          </button>
        </div>
      </div>
      <div aria-live="polite">
        {error && <div role="alert" className="px-5 pb-4 text-xs text-amber-300">Could not check. {error}</div>}
        {result && <div className="border-t border-dbx-border px-5 py-4 bg-dbx-base/40">
          <div className="flex items-center justify-between gap-2 flex-wrap text-xs">
            <strong className={issues.length ? "text-amber-300" : empty ? "text-slate-300" : "text-emerald-300"}>
              {comparisonObjects[objectKey]} · {issues.length ? "Differences found" : empty ? "No rows to compare" : "Matched at check time"}
            </strong>
            <span className="text-slate-300 tabular-nums">
              Salesforce {result.source_rows} · Database {result.database_rows} · Matched {result.counts.matched}
            </span>
          </div>
          <p className="mt-1 text-[11px] text-slate-400 break-all">
            {result.database} · {new Date(result.started_at).toLocaleString()} – {new Date(result.checked_at).toLocaleTimeString()} · One-time comparison
          </p>
          {issues.map(kind => (
            <details key={kind} className="mt-3 border-t border-dbx-border pt-3 text-xs">
              <summary className="cursor-pointer text-slate-200">
                <strong className="text-amber-300 mr-2">{result.counts[kind]}</strong>
                {comparisonFindings[kind][0]} · {comparisonFindings[kind][1]}
              </summary>
              <div className="mt-2 text-[11px] text-slate-400">Sample IDs and differing fields · up to 3</div>
              {result.samples[kind].map(item => (
                <div key={item.id} className="font-mono text-slate-300 break-words mt-1">
                  {item.id} <span className="text-cyan-300">{item.fields.join(", ")}</span>
                </div>
              ))}
            </details>
          ))}
        </div>}
      </div>
    </section>
  );
}

function OverviewTab({ overview, onRefresh, onOpenSql }) {
  // A sync or connection change remounts the panel to clear stale reports and errors.
  // Keep the selection and in-flight request state across those refreshes.
  const [comparisonObject, setComparisonObject] = useState("opportunities");
  const [comparisonPending, setComparisonPending] = useState(false);
  const counts = overview?.counts || {};
  const lastSync = overview?.last_sync;
  const isMock = overview?.salesforce?.use_mock ?? true;
  const isBulk = overview?.salesforce?.use_bulk_api ?? false;
  const isSqlite = overview?.database?.is_sqlite ?? true;
  const dbDialect = !overview ? "Unavailable" : isSqlite ? "SQLite" : "PostgreSQL";

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-white tracking-tight">Lakehouse Workspace Overview</h1>
          <p className="text-xs text-slate-400 mt-0.5">Real-time status of Salesforce CRM sync pipeline & target database warehouse</p>
        </div>
        <button
          onClick={onRefresh}
          className="px-3 py-1.5 text-xs bg-dbx-panel hover:bg-dbx-hover border border-dbx-border rounded-lg text-slate-300 flex items-center gap-1.5 transition"
        >
          <i data-lucide="rotate-cw" className="w-3.5 h-3.5"></i>
          <span>Refresh Metrics</span>
        </button>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-4">
        {/* Accounts Card */}
        <div className="bg-dbx-panel border border-dbx-border rounded-xl p-4 flex flex-col justify-between hover:border-slate-500 transition">
          <div className="flex items-center justify-between text-slate-400">
            <span className="text-xs font-medium uppercase tracking-wider">Accounts</span>
            <i data-lucide="building" className="w-4 h-4 text-blue-400"></i>
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            <span className="text-2xl font-bold font-mono text-white">{(counts.sf_accounts || 0).toLocaleString()}</span>
            <span className="text-[11px] text-slate-400">records</span>
          </div>
          <div className="mt-2 text-[11px] text-slate-400 flex items-center gap-1">
            <span>Table:</span> <code className="text-blue-300 font-mono">sf_accounts</code>
          </div>
        </div>

        {/* Contacts Card */}
        <div className="bg-dbx-panel border border-dbx-border rounded-xl p-4 flex flex-col justify-between hover:border-slate-500 transition">
          <div className="flex items-center justify-between text-slate-400">
            <span className="text-xs font-medium uppercase tracking-wider">Contacts</span>
            <i data-lucide="users" className="w-4 h-4 text-emerald-400"></i>
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            <span className="text-2xl font-bold font-mono text-white">{(counts.sf_contacts || 0).toLocaleString()}</span>
            <span className="text-[11px] text-slate-400">records</span>
          </div>
          <div className="mt-2 text-[11px] text-slate-400 flex items-center gap-1">
            <span>Table:</span> <code className="text-emerald-300 font-mono">sf_contacts</code>
          </div>
        </div>

        {/* Opportunities Card */}
        <div className="bg-dbx-panel border border-dbx-border rounded-xl p-4 flex flex-col justify-between hover:border-slate-500 transition">
          <div className="flex items-center justify-between text-slate-400">
            <span className="text-xs font-medium uppercase tracking-wider">Opportunities</span>
            <i data-lucide="briefcase" className="w-4 h-4 text-dbx-purple"></i>
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            <span className="text-2xl font-bold font-mono text-white">{(counts.sf_opportunities || 0).toLocaleString()}</span>
            <span className="text-[11px] text-slate-400">records</span>
          </div>
          <div className="mt-2 text-[11px] text-slate-400 flex items-center gap-1">
            <span>Table:</span> <code className="text-purple-300 font-mono">sf_opportunities</code>
          </div>
        </div>

        {/* Field Diffs Card */}
        <div className="bg-dbx-panel border border-dbx-border rounded-xl p-4 flex flex-col justify-between hover:border-slate-500 transition">
          <div className="flex items-center justify-between text-slate-400">
            <span className="text-xs font-medium uppercase tracking-wider">Field Diffs</span>
            <i data-lucide="git-commit" className="w-4 h-4 text-amber-400"></i>
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            <span className="text-2xl font-bold font-mono text-amber-400">{(counts.sf_field_history || 0).toLocaleString()}</span>
            <span className="text-[11px] text-slate-400">audit logs</span>
          </div>
          <div className="mt-2 text-[11px] text-slate-400 flex items-center gap-1">
            <span>Table:</span> <code className="text-amber-300 font-mono">sf_field_history</code>
          </div>
        </div>

        {/* Last Run Status Card */}
        <div className="bg-dbx-panel border border-dbx-border rounded-xl p-4 flex flex-col justify-between hover:border-slate-500 transition">
          <div className="flex items-center justify-between text-slate-400">
            <span className="text-xs font-medium uppercase tracking-wider">Last Run Status</span>
            <i data-lucide="clock" className="w-4 h-4 text-dbx-flame"></i>
          </div>
          <div className="mt-3 flex items-baseline gap-2">
            <span className={`text-lg font-bold font-mono ${lastSync?.status === "SUCCESS" ? "text-emerald-400" : "text-red-400"}`}>
              {lastSync?.status || "PENDING"}
            </span>
          </div>
          <div className="mt-2 text-[11px] text-slate-400">
            Duration: {lastSync?.duration_seconds ? `${lastSync.duration_seconds}s` : "--"}
          </div>
        </div>
      </div>

      {overview?.role === "admin" && (
        <SalesforceComparison
          key={JSON.stringify([overview.connection_id, lastSync?.id, lastSync?.status])}
          connectionId={overview.connection_id}
          isMock={isMock}
          objectKey={comparisonObject}
          setObjectKey={setComparisonObject}
          pending={comparisonPending}
          setPending={setComparisonPending}
        />
      )}

      {/* Architecture Visualizer */}
      <div className="bg-dbx-panel border border-dbx-border rounded-xl p-5">
        <div className="flex items-center justify-between mb-4">
          <h2 className="text-sm font-semibold text-white flex items-center gap-2">
            <i data-lucide="workflow" className="w-4 h-4 text-dbx-cyan"></i>
            ETL Data Pipeline Architecture & Status
          </h2>
          <span className="text-xs px-2.5 py-0.5 rounded bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 font-mono">
            Idempotent Upsert + Audit Trail
          </span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-4 gap-4 items-center">
          <div className="p-4 bg-dbx-card border border-dbx-border rounded-lg flex flex-col gap-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-bold text-white flex items-center gap-1.5">
                <i data-lucide="cloud" className="w-3.5 h-3.5 text-blue-400"></i>
                Salesforce CRM
              </span>
              <span className="text-[10px] px-1.5 py-0.5 rounded bg-blue-500/20 text-blue-300 font-mono">
                {isMock ? "MOCK" : "LIVE"} • {isBulk ? "BULK 2.0" : "REST"}
              </span>
            </div>
            <div className="text-[11px] text-slate-400">REST / Bulk API (Accounts, Contacts, Deals)</div>
            <div className="text-[10px] font-mono text-slate-400 truncate">{isMock ? overview?.salesforce?.instance_url : "Assigned at login"}</div>
          </div>

          <div className="hidden md:flex flex-col items-center text-slate-400">
            <i data-lucide="arrow-right" className="w-5 h-5 text-dbx-cyan"></i>
            <span className="text-[10px] font-mono mt-1">{isBulk ? "CSV Stream" : "SOQL Query"}</span>
          </div>

          <div className="p-4 bg-dbx-card border border-dbx-border rounded-lg flex flex-col gap-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-bold text-white flex items-center gap-1.5">
                <i data-lucide="cpu" className="w-3.5 h-3.5 text-dbx-flame"></i>
                ETL Engine
              </span>
              <span className="text-[10px] px-1.5 py-0.5 rounded bg-orange-500/20 text-orange-300 font-mono">v2.0</span>
            </div>
            <div className="text-[11px] text-slate-400">Transform & Diff Engine</div>
            <div className="text-[10px] text-slate-400">Detects field-level delta changes</div>
          </div>

          <div className="p-4 bg-dbx-card border border-dbx-border rounded-lg flex flex-col gap-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-bold text-white flex items-center gap-1.5">
                <i data-lucide="database" className="w-3.5 h-3.5 text-emerald-400"></i>
                Database
              </span>
              <span className="text-[10px] px-1.5 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-mono">
                {dbDialect.toUpperCase()}
              </span>
            </div>
            <div className="text-[11px] text-slate-400">Structured Tables + Audit Log</div>
            <div className="text-[10px] font-mono text-slate-400 truncate">{overview?.database?.database}</div>
          </div>
        </div>
      </div>

      {overview?.sql_enabled && (
      <div className="bg-dbx-panel border border-dbx-border rounded-xl p-5 flex items-center justify-between">
        <div className="flex items-center gap-4">
          <div className="w-10 h-10 rounded-lg bg-dbx-purple/10 border border-dbx-purple/30 flex items-center justify-center">
            <i data-lucide="terminal" className="w-5 h-5 text-dbx-purple"></i>
          </div>
          <div>
            <div className="font-semibold text-sm text-white">Interactive SQL Studio</div>
            <div className="text-xs text-slate-400">Query CRM tables, inspect field audit trails, and export datasets directly.</div>
          </div>
        </div>
        <button
          onClick={onOpenSql}
          className="px-4 py-2 bg-dbx-purple hover:bg-purple-600 text-white rounded-lg text-xs font-medium flex items-center gap-2 transition"
        >
          <i data-lucide="play" className="w-3.5 h-3.5 fill-current"></i>
          <span>Open SQL Studio</span>
        </button>
      </div>)}
    </div>
  );
}

// ----------------------------------------------------------------------
// Tab 2: Connection Manager Component
// ----------------------------------------------------------------------
function ConnectionTab({ onShowToast, onRefreshOverview }) {
  const [saved, setSaved] = useState(null);
  const [sfConfig, setSfConfig] = useState({});
  const [dbConfig, setDbConfig] = useState({});
  const [configError, setConfigError] = useState("");
  const changes = (draft, original) =>
    Object.fromEntries(Object.entries(draft).filter(([key, value]) =>
      value !== original?.[key] && value !== ""
    ));
  const dbChanges = () => dbConfig.database_url
    ? { database_url: dbConfig.database_url }
    : changes(dbConfig, saved.database);

  const [testingSf, setTestingSf] = useState(false);
  const [testingDb, setTestingDb] = useState(false);
  const [sfTestResult, setSfTestResult] = useState(null);
  const [dbTestResult, setDbTestResult] = useState(null);

  const loadSettings = async () => {
    const res = await fetch("/api/connection/status");
    if (!res.ok) throw new Error("Administrator access and a working database are required.");
    const data = await res.json();
    setSaved(data);
    setSfConfig(data.salesforce);
    setDbConfig(data.database);
  };
  useEffect(() => {
    loadSettings().catch((e) => setConfigError(e.message));
  }, []);
  if (!saved) return <p>{configError || "Loading connection settings…"}</p>;

  const handleTestSf = async () => {
    setTestingSf(true);
    setSfTestResult(null);
    try {
      const res = await fetch("/api/connection/test-salesforce", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(sfConfig)
      });
      const data = await res.json();
      setSfTestResult(data);
      if (data.success) {
        onShowToast("Salesforce connected successfully!", "success");
      } else {
        onShowToast("Salesforce connection failed", "error");
      }
    } catch (err) {
      setSfTestResult({ success: false, message: err.message });
      onShowToast(err.message, "error");
    } finally {
      setTestingSf(false);
    }
  };

  const handleTestDb = async () => {
    setTestingDb(true);
    setDbTestResult(null);
    try {
      const res = await fetch("/api/connection/test-db", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(dbChanges())
      });
      const data = await res.json();
      setDbTestResult(data);
      if (data.success) {
        onShowToast("Database connected successfully!", "success");
      } else {
        onShowToast("Database connection failed", "error");
      }
    } catch (err) {
      setDbTestResult({ success: false, message: err.message });
      onShowToast(err.message, "error");
    } finally {
      setTestingDb(false);
    }
  };

  const handleSaveSettings = async () => {
    try {
      const res = await fetch("/api/connection/save", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ salesforce: changes(sfConfig, saved.salesforce), database: dbChanges() })
      });
      const result = await res.json();
      if (!res.ok || !result.success) throw new Error(result.detail || "Unable to save settings");
      await loadSettings();
      onShowToast(result.message, "success");
      onRefreshOverview();
    } catch (err) {
      onShowToast(err.message, "error");
    }
  };

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-white tracking-tight">Connection Manager</h1>
          <p className="text-xs text-slate-400 mt-0.5">Test, authenticate, and configure Salesforce source and Database target connections</p>
        </div>
        <button
          onClick={handleSaveSettings}
          className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-semibold text-xs flex items-center gap-2 shadow-md transition"
        >
          <i data-lucide="check" className="w-3.5 h-3.5"></i>
          <span>Apply to Studio session</span>
        </button>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Salesforce Card */}
        <div className="bg-dbx-panel border border-dbx-border rounded-xl p-5 flex flex-col gap-4">
          <div className="flex items-center justify-between pb-3 border-b border-dbx-border">
            <div className="flex items-center gap-2">
              <i data-lucide="cloud" className="w-4 h-4 text-blue-400"></i>
              <h2 className="text-sm font-bold text-white">Salesforce Source Connection</h2>
            </div>
            <div className="flex items-center gap-2">
              <label className="text-xs text-slate-400">Mock Mode:</label>
              <input
                type="checkbox"
                checked={sfConfig.use_mock}
                onChange={(e) => setSfConfig({ ...sfConfig, use_mock: e.target.checked })}
                className="rounded bg-dbx-card border-dbx-border text-dbx-flame focus:ring-0"
              />
            </div>
          </div>

          <div className="flex flex-col gap-3 text-xs">
            <div>
              <label className="block text-slate-400 mb-1">Mock server URL (live instance assigned at login)</label>
              <input
                type="text"
                value={sfConfig.instance_url}
                readOnly title="Configured on the server"
                className="w-full bg-dbx-card border border-dbx-border rounded-lg px-3 py-2 text-white font-mono text-xs focus:border-dbx-cyan outline-none"
              />
            </div>

            <div>
              <label className="block text-slate-400 mb-1">Salesforce Login URL</label>
              <input
                type="text"
                value={sfConfig.login_url}
                readOnly title="Configured on the server"
                className="w-full bg-dbx-card border border-dbx-border rounded-lg px-3 py-2 text-white font-mono text-xs focus:border-dbx-cyan outline-none"
              />
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-slate-400 mb-1">Auth Method</label>
                <select
                  value={sfConfig.auth_method}
                  onChange={(e) => setSfConfig({ ...sfConfig, auth_method: e.target.value })}
                  className="w-full bg-dbx-card border border-dbx-border rounded-lg px-3 py-2 text-white text-xs outline-none"
                >
                  <option value="password">Username-Password</option>
                  <option value="jwt">JWT Bearer Flow</option>
                </select>
              </div>
              <div>
                <label className="block text-slate-400 mb-1">API Version</label>
                <input
                  type="text"
                  value={sfConfig.api_version}
                  onChange={(e) => setSfConfig({ ...sfConfig, api_version: e.target.value })}
                  className="w-full bg-dbx-card border border-dbx-border rounded-lg px-3 py-2 text-white font-mono text-xs outline-none"
                />
              </div>
            </div>

            <div>
              <label className="block text-slate-400 mb-1">Extraction Engine</label>
              <select
                value={sfConfig.use_bulk_api ? "true" : "false"}
                onChange={(e) => setSfConfig({ ...sfConfig, use_bulk_api: e.target.value === "true" })}
                className="w-full bg-dbx-card border border-dbx-border rounded-lg px-3 py-2 text-white text-xs outline-none"
              >
                <option value="false">Standard REST Query API (Immediate JSON)</option>
                <option value="true">Bulk API 2.0 (High Volume / Async CSV Stream)</option>
              </select>
            </div>

            <div className={`flex flex-col gap-3 pt-2 ${sfConfig.use_mock ? "opacity-40 pointer-events-none" : ""}`}>
              <div>
                <label className="block text-slate-400 mb-1">Client ID (Connected App)</label>
                <input
                  type="text"
                  value={sfConfig.client_id || ""}
                  onChange={(e) => setSfConfig({ ...sfConfig, client_id: e.target.value })}
                  placeholder="3MVG9..."
                  className="w-full bg-dbx-card border border-dbx-border rounded-lg px-3 py-2 text-white font-mono text-xs outline-none"
                />
              </div>
              <div>
                <label className="block text-slate-400 mb-1">Username</label>
                <input
                  type="text"
                  value={sfConfig.username || ""}
                  onChange={(e) => setSfConfig({ ...sfConfig, username: e.target.value })}
                  placeholder="admin@myorg.com"
                  className="w-full bg-dbx-card border border-dbx-border rounded-lg px-3 py-2 text-white font-mono text-xs outline-none"
                />
              </div>
              {sfConfig.auth_method === "jwt" ? (
                <p>JWT signing uses the key configured on the server.</p>
              ) : <>
              <label>Client secret
                <input type="password" value={sfConfig.client_secret || ""}
                  onChange={(e) => setSfConfig({ ...sfConfig, client_secret: e.target.value })}
                  placeholder="Leave blank to keep saved secret" className="w-full bg-dbx-card border border-dbx-border rounded-lg px-3 py-2" />
              </label>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-400 mb-1">Password</label>
                  <input
                    type="password"
                    value={sfConfig.password || ""}
                    onChange={(e) => setSfConfig({ ...sfConfig, password: e.target.value })}
                    placeholder="••••••••"
                    className="w-full bg-dbx-card border border-dbx-border rounded-lg px-3 py-2 text-white font-mono text-xs outline-none"
                  />
                </div>
                <div>
                  <label className="block text-slate-400 mb-1">Security Token</label>
                  <input
                    type="password"
                    value={sfConfig.security_token || ""}
                    onChange={(e) => setSfConfig({ ...sfConfig, security_token: e.target.value })}
                    placeholder="••••••••"
                    className="w-full bg-dbx-card border border-dbx-border rounded-lg px-3 py-2 text-white font-mono text-xs outline-none"
                  />
                </div>
              </div>
              </>}
            </div>
          </div>

          <div className="flex items-center gap-3 pt-3 border-t border-dbx-border">
            <button
              onClick={handleTestSf}
              disabled={testingSf}
              className="px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-500 text-white font-medium text-xs flex items-center gap-2 transition disabled:opacity-50"
            >
              <i data-lucide="plug" className="w-3.5 h-3.5"></i>
              <span>{testingSf ? "Testing..." : "Test Salesforce Connection"}</span>
            </button>
          </div>

          {sfTestResult && (
            <div
              className={`p-3 rounded-lg border text-xs font-mono ${
                sfTestResult.success
                  ? "border-emerald-500/30 bg-emerald-950/40 text-emerald-300"
                  : "border-red-500/30 bg-red-950/40 text-red-300"
              }`}
            >
              <strong>{sfTestResult.success ? "SUCCESS:" : "FAILED:"}</strong> {sfTestResult.message} ({sfTestResult.latency_ms}ms)

            </div>
          )}
        </div>

        {/* Database Card */}
        <div className="bg-dbx-panel border border-dbx-border rounded-xl p-5 flex flex-col gap-4">
          <div className="flex items-center justify-between pb-3 border-b border-dbx-border">
            <div className="flex items-center gap-2">
              <i data-lucide="database" className="w-4 h-4 text-emerald-400"></i>
              <h2 className="text-sm font-bold text-white">Database Target Connection</h2>
            </div>
            <span className="text-[10px] px-2 py-0.5 rounded bg-emerald-500/20 text-emerald-300 font-mono">
              {(dbConfig.dialect || "POSTGRESQL").toUpperCase()}
            </span>
          </div>

          <div className="flex flex-col gap-3 text-xs">
            <div>
              <label className="block text-slate-400 mb-1">Replace PostgreSQL URL (optional)</label>
              <input
                type="password" placeholder="Leave blank to keep the current connection"
                value={dbConfig.database_url || ""}
                onChange={(e) => setDbConfig({ ...dbConfig, database_url: e.target.value })}
                className="w-full bg-dbx-card border border-dbx-border rounded-lg px-3 py-2 text-white font-mono text-xs focus:border-dbx-cyan outline-none"
              />
              <p className="text-[10px] text-slate-400 mt-1">Changes apply to this Studio process until restart. Scheduled runs use server settings. Enter a replacement URL or edit individual fields.</p>
            </div>

            <fieldset disabled={!!dbConfig.database_url || dbConfig.is_sqlite} className="flex flex-col gap-3 disabled:opacity-50">
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-slate-400 mb-1">Host</label>
                <input
                  type="text"
                  value={dbConfig.host}
                  onChange={(e) => setDbConfig({ ...dbConfig, host: e.target.value })}
                  className="w-full bg-dbx-card border border-dbx-border rounded-lg px-3 py-2 text-white font-mono text-xs outline-none"
                />
              </div>
              <div>
                <label className="block text-slate-400 mb-1">Port</label>
                <input
                  type="number"
                  value={dbConfig.port}
                  onChange={(e) => setDbConfig({ ...dbConfig, port: parseInt(e.target.value) || 5432 })}
                  className="w-full bg-dbx-card border border-dbx-border rounded-lg px-3 py-2 text-white font-mono text-xs outline-none"
                />
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-slate-400 mb-1">Database Name</label>
                <input
                  type="text"
                  value={dbConfig.database}
                  onChange={(e) => setDbConfig({ ...dbConfig, database: e.target.value })}
                  className="w-full bg-dbx-card border border-dbx-border rounded-lg px-3 py-2 text-white font-mono text-xs outline-none"
                />
              </div>
              <div>
                <label className="block text-slate-400 mb-1">User</label>
                <input
                  type="text"
                  value={dbConfig.user}
                  onChange={(e) => setDbConfig({ ...dbConfig, user: e.target.value })}
                  className="w-full bg-dbx-card border border-dbx-border rounded-lg px-3 py-2 text-white font-mono text-xs outline-none"
                />
              </div>
            </div>

            <div>
              <label className="block text-slate-400 mb-1">Password</label>
              <input
                type="password"
                value={dbConfig.password || ""}
                onChange={(e) => setDbConfig({ ...dbConfig, password: e.target.value })}
                placeholder="••••••••"
                className="w-full bg-dbx-card border border-dbx-border rounded-lg px-3 py-2 text-white font-mono text-xs outline-none"
              />
            </div>
            </fieldset>
          </div>

          <div className="flex items-center gap-3 pt-3 border-t border-dbx-border">
            <button
              onClick={handleTestDb}
              disabled={testingDb}
              className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-medium text-xs flex items-center gap-2 transition disabled:opacity-50"
            >
              <i data-lucide="plug" className="w-3.5 h-3.5"></i>
              <span>{testingDb ? "Testing..." : "Test Database Connection"}</span>
            </button>
          </div>

          {dbTestResult && (
            <div
              className={`p-3 rounded-lg border text-xs font-mono ${
                dbTestResult.success
                  ? "border-emerald-500/30 bg-emerald-950/40 text-emerald-300"
                  : "border-red-500/30 bg-red-950/40 text-red-300"
              }`}
            >
              <strong>{dbTestResult.success ? "SUCCESS:" : "FAILED:"}</strong> {dbTestResult.message} ({dbTestResult.latency_ms}ms)
              {dbTestResult.tables_found && (
                <div className="opacity-75 mt-1">Tables: {dbTestResult.tables_found.join(", ")}</div>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------
// Tab 3: Integration Job Runner Component
// ----------------------------------------------------------------------
function JobRunnerTab({ defaultMode, defaultBulk, onShowToast, onRefreshOverview, onRefreshSchema }) {
  const [syncObjects, setSyncObjects] = useState({
    accounts: true,
    contacts: true,
    opportunities: true
  });
  const [modeOverride, setModeOverride] = useState(null);
  const mode = modeOverride ?? defaultMode ?? "";
  const [useBulkApi, setUseBulkApi] = useState(null);
  const [runningJobId, setRunningJobId] = useState(null);
  const [jobLogs, setJobLogs] = useState([]);
  const [currentStep, setCurrentStep] = useState("init");
  const [jobHistory, setJobHistory] = useState([]);
  const consoleEndRef = useRef(null);

  const fetchHistory = useCallback(async () => {
    try {
      const res = await fetch("/api/jobs/history");
      const data = await res.json();
      setJobHistory(data.runs || []);
    } catch (err) {
      console.error("Error fetching job history:", err);
    }
  }, []);

  useEffect(() => {
    fetchHistory();
  }, [fetchHistory]);

  // Auto-scroll console smoothly
  useEffect(() => {
    if (consoleEndRef.current) {
      consoleEndRef.current.scrollIntoView({ behavior: "smooth" });
    }
  }, [jobLogs]);

  useEffect(() => {
    if (!runningJobId || runningJobId === "pending") return;
    let cancelled = false;
    let timer;
    const poll = async () => {
        try {
          const res = await fetch(`/api/jobs/status/${runningJobId}`);
          const data = await res.json();
          if (cancelled) return;
          if (!res.ok) throw new Error(data.detail || "Job unavailable");
          // Cap logs in state to avoid memory bloat
          if (data.logs) {
            setJobLogs(data.logs.slice(-500));
          }

          const stepMap = {
            "1. SCHEMA INIT": "init",
            "2. AUTHENTICATION": "auth",
            "3. EXTRACTION & LOAD": "extract",
            "4. AUDIT & LOGGING": "audit",
            "5. COMPLETED": "complete"
          };
          if (data.step && stepMap[data.step]) {
            setCurrentStep(stepMap[data.step]);
          }

          if (data.status === "SUCCESS" || data.status === "FAILED") {
            setRunningJobId(null);
            if (data.status === "SUCCESS") {
              onShowToast(`Sync completed successfully in ${data.duration_seconds}s!`, "success");
            } else {
              onShowToast(`Sync run failed: ${data.error_message}`, "error");
            }
            onRefreshOverview();
            fetchHistory();
            onRefreshSchema();
            return;
          }
          timer = setTimeout(poll, 500);
        } catch (err) {
          if (!cancelled) {
            setRunningJobId(null);
            onShowToast(err.message, "error");
          }
        }
    };
    poll();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [runningJobId, onShowToast, onRefreshOverview, fetchHistory, onRefreshSchema]);

  const triggerRun = async () => {
    setRunningJobId("pending");
    setJobLogs([{ time: new Date().toLocaleTimeString(), level: "INFO", message: "Submitting pipeline run..." }]);
    setCurrentStep("init");

    try {
      const res = await fetch("/api/jobs/run", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          sync_mode: modeOverride,
          sync_accounts: syncObjects.accounts,
          sync_contacts: syncObjects.contacts,
          sync_opportunities: syncObjects.opportunities,
          use_bulk_api: useBulkApi
        })
      });
      const data = await res.json();
      if (!res.ok || !data.job_id) throw new Error(data.detail || "Job could not start");
      setRunningJobId(data.job_id);
      onShowToast(`Job #${data.job_id} initiated!`, "info");
    } catch (err) {
      setRunningJobId(null);
      onShowToast(`Failed to trigger job: ${err.message}`, "error");
    }
  };

  const steps = [
    { id: "init", num: "1", label: "Schema Init" },
    { id: "auth", num: "2", label: "Auth" },
    { id: "extract", num: "3", label: "Extract & Load" },
    { id: "audit", num: "4", label: "Audit Logging" },
    { id: "complete", num: "5", label: "Completed" }
  ];

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-white tracking-tight">ETL Integration Job Runner</h1>
          <p className="text-xs text-slate-400 mt-0.5">Trigger on-demand data extraction, transformation, upserts, and change history audit</p>
        </div>
        <button
          onClick={triggerRun}
          disabled={Boolean(runningJobId)}
          className="px-5 py-2 rounded-lg bg-dbx-flame hover:bg-red-600 text-white font-semibold text-xs flex items-center gap-2 shadow-lg shadow-red-500/20 transition active:scale-95 disabled:opacity-50"
        >
          <i data-lucide="play" className="w-4 h-4 fill-current"></i>
          <span>{runningJobId ? "Job Running..." : "Initiate Sync Run"}</span>
        </button>
      </div>

      {/* Options Bar */}
      <div className="bg-dbx-panel border border-dbx-border rounded-xl p-4 flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-wrap items-center gap-4 text-xs text-slate-300">
          <label className="flex items-center gap-2">
            Sync mode
            <select className="bg-dbx-card border border-dbx-border rounded px-2 py-1.5"
              disabled={Boolean(runningJobId)} value={mode} onChange={e => setModeOverride(e.target.value)}>
              {!defaultMode && <option value="">Server default</option>}
              <option value="full">Full scan</option>
              <option value="incremental">Incremental</option>
            </select>
          </label>
          <span className="font-medium text-slate-400 uppercase tracking-wider text-[11px]">Sync Objects:</span>
          <label className="flex items-center gap-2 cursor-pointer hover:text-white">
            <input
              type="checkbox"
              checked={syncObjects.accounts}
              onChange={(e) => setSyncObjects({ ...syncObjects, accounts: e.target.checked })}
              className="rounded bg-dbx-card border-dbx-border text-dbx-flame"
            />
            <span>Accounts</span>
          </label>
          <label className="flex items-center gap-2 cursor-pointer hover:text-white">
            <input
              type="checkbox"
              checked={syncObjects.contacts}
              onChange={(e) => setSyncObjects({ ...syncObjects, contacts: e.target.checked })}
              className="rounded bg-dbx-card border-dbx-border text-dbx-flame"
            />
            <span>Contacts</span>
          </label>
          <label className="flex items-center gap-2 cursor-pointer hover:text-white">
            <input
              type="checkbox"
              checked={syncObjects.opportunities}
              onChange={(e) => setSyncObjects({ ...syncObjects, opportunities: e.target.checked })}
              className="rounded bg-dbx-card border-dbx-border text-dbx-flame"
            />
            <span>Opportunities</span>
          </label>

          <div className="h-4 w-px bg-dbx-border hidden sm:block"></div>
          {mode === "incremental" ? (
            <span className="text-xs text-slate-400">First run uses Bulk. Later runs check updates and deletions via REST.</span>
          ) : (
            <>
              <label className="flex items-center gap-1.5 cursor-pointer text-amber-300 hover:text-amber-200 text-xs font-semibold">
                <input
                  type="checkbox"
                  checked={useBulkApi ?? defaultBulk}
                  onChange={(e) => setUseBulkApi(e.target.checked)}
                  className="rounded bg-dbx-card border-dbx-border text-amber-500"
                />
                <i data-lucide="layers" className="w-3.5 h-3.5"></i>
                <span>Bulk API 2.0 Mode</span>
              </label>
              <span className="text-xs text-slate-400">
                {(useBulkApi ?? defaultBulk) ? "Bulk" : "REST"} · {useBulkApi === null ? "Studio default" : "Override"}
              </span>
              {useBulkApi !== null && <button type="button" onClick={() => setUseBulkApi(null)}
                className="text-xs text-dbx-cyan">Use default</button>}
            </>
          )}
        </div>
      </div>

      {/* Stepper Visualizer & Console */}
      <div className="bg-dbx-panel border border-dbx-border rounded-xl overflow-hidden">
        <div className="p-4 bg-dbx-card border-b border-dbx-border flex items-center justify-between">
          <div className="flex items-center gap-2">
            <i data-lucide="terminal-square" className="w-4 h-4 text-dbx-flame"></i>
            <span className="text-xs font-bold text-white">Execution Console & Live Log Stream</span>
            {runningJobId && (
              <span className="text-[10px] px-2 py-0.5 rounded bg-blue-500/20 text-blue-300 font-mono">
                {runningJobId}
              </span>
            )}
          </div>
          <button
            onClick={() => setJobLogs([])}
            className="px-2 py-1 text-[11px] text-slate-400 hover:text-white transition"
          >
            Clear Console
          </button>
        </div>

        {/* 5-Step Progress Bar */}
        <div className="px-6 py-3 bg-dbx-sidebar/60 border-b border-dbx-border flex items-center justify-between text-xs font-mono">
          {steps.map((s, idx) => {
            const isCurrent = currentStep === s.id;
            return (
              <React.Fragment key={s.id}>
                <div
                  className={`flex items-center gap-2 ${
                    isCurrent ? "text-dbx-flame font-bold animate-pulse" : "text-slate-500"
                  }`}
                >
                  <span
                    className={`w-5 h-5 rounded-full border flex items-center justify-center text-[10px] ${
                      isCurrent ? "border-dbx-flame bg-dbx-flame/10" : "border-slate-600"
                    }`}
                  >
                    {s.num}
                  </span>
                  <span>{s.label}</span>
                </div>
                {idx < steps.length - 1 && <div className="h-px w-8 bg-dbx-border"></div>}
              </React.Fragment>
            );
          })}
        </div>

        {/* Console Logs */}
        <div className="h-64 p-4 font-mono text-xs overflow-y-auto custom-scrollbar bg-[#0B0F19] text-slate-300 flex flex-col gap-1.5 select-text">
          {jobLogs.length === 0 ? (
            <div className="text-slate-400">Ready to run. Click 'Initiate Sync Run' above to start extraction.</div>
          ) : (
            jobLogs.map((log, idx) => {
              const badgeColors = {
                INFO: "text-blue-400",
                SUCCESS: "text-emerald-400 font-semibold",
                WARNING: "text-amber-400",
                ERROR: "text-red-400 font-bold"
              };
              return (
                <div key={idx} className="flex items-baseline gap-2 leading-relaxed">
                  <span className="text-slate-500 text-[11px] select-none">[{log.time}]</span>
                  <span className={`text-[10px] font-bold ${badgeColors[log.level] || "text-slate-300"}`}>
                    [{log.level}]
                  </span>
                  <span className="text-slate-200">{log.message}</span>
                </div>
              );
            })
          )}
          <div ref={consoleEndRef} />
        </div>
      </div>

      {/* Execution History Table */}
      <div className="bg-dbx-panel border border-dbx-border rounded-xl overflow-hidden">
        <div className="p-4 border-b border-dbx-border flex items-center justify-between">
          <div className="flex items-center gap-2">
            <i data-lucide="history" className="w-4 h-4 text-slate-400"></i>
            <h2 className="text-sm font-bold text-white">Execution Run History</h2>
          </div>
          <button onClick={fetchHistory} className="text-xs text-dbx-cyan hover:underline flex items-center gap-1">
            <i data-lucide="rotate-cw" className="w-3 h-3"></i>
            <span>Refresh History</span>
          </button>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs text-slate-300">
            <thead className="bg-dbx-card text-[11px] font-semibold text-slate-400 uppercase tracking-wider border-b border-dbx-border">
              <tr>
                <th className="py-2.5 px-4">Run ID</th>
                <th className="py-2.5 px-4">Status</th>
                <th className="py-2.5 px-4">Mode</th>
                <th className="py-2.5 px-4">Salesforce usage</th>
                <th className="py-2.5 px-4">Started At</th>
                <th className="py-2.5 px-4">Duration</th>
                <th className="py-2.5 px-4">Accounts</th>
                <th className="py-2.5 px-4">Contacts</th>
                <th className="py-2.5 px-4">Opportunities</th>
                <th className="py-2.5 px-4">Diffs Logged</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-dbx-border/60">
              {jobHistory.length === 0 ? (
                <tr>
                  <td colSpan="10" className="py-6 text-center text-slate-500">
                    No sync execution runs recorded yet.
                  </td>
                </tr>
              ) : (
                jobHistory.map((run) => {
                  const isSuccess = run.status === "SUCCESS";
                  const badgeClass = run.status === "RUNNING" ? "bg-blue-500/20 text-blue-300" : isSuccess
                    ? "bg-emerald-500/20 text-emerald-300 border-emerald-500/30"
                    : "bg-red-500/20 text-red-300 border-red-500/30";
                  const started = run.started_at ? run.started_at.split(".")[0].replace("T", " ") : "--";
                  return (
                    <tr key={run.id} className="hover:bg-dbx-hover/40 transition">
                      <td className="py-2.5 px-4 font-mono text-slate-400">#{run.id}</td>
                      <td className="py-2.5 px-4">
                        <span className={`px-2 py-0.5 rounded text-[10px] font-bold border ${badgeClass}`}>
                          {run.status}
                        </span>
                      </td>
                      <td className="py-2.5 px-4 capitalize">{run.sync_mode || "—"}</td>
                      <td className="py-2.5 px-4 whitespace-nowrap tabular-nums">
                        {run.api_requests == null ? "—" : <>
                          <div>{run.api_requests} requests · {run.downloaded} downloaded</div>
                          <div className="text-slate-400">{run.changed} changed · {run.skipped} skipped · {run.deletions} deletion {run.deletions === 1 ? "event" : "events"}</div>
                          {run.deletion_gap && <div className="text-amber-300">Deletion history gap · Review retained records</div>}
                        </>}
                      </td>
                      <td className="py-2.5 px-4 text-slate-300 font-mono">{started}</td>
                      <td className="py-2.5 px-4 font-mono text-slate-400">
                        {run.duration_seconds ? `${run.duration_seconds.toFixed(2)}s` : "--"}
                      </td>
                      <td className="py-2.5 px-4 font-mono text-blue-300">{run.accounts_synced || 0}</td>
                      <td className="py-2.5 px-4 font-mono text-emerald-300">{run.contacts_synced || 0}</td>
                      <td className="py-2.5 px-4 font-mono text-purple-300">{run.opportunities_synced || 0}</td>
                      <td className="py-2.5 px-4 font-mono text-amber-300 font-semibold">{run.history_changes_logged || 0}</td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------
// Tab 4: SQL Query Studio Component
// ----------------------------------------------------------------------
function SqlStudioTab({ schema, onRefreshSchema, onShowToast, onOpenJsonModal }) {
  const [query, setQuery] = useState("SELECT * FROM sf_accounts ORDER BY annual_revenue DESC LIMIT 25;");
  const [rowLimit, setRowLimit] = useState(100);
  const [isExecuting, setIsExecuting] = useState(false);
  const [queryResults, setQueryResults] = useState(null);
  const [expandedTables, setExpandedTables] = useState({});

  // Pagination & Sorting State
  const [searchTerm, setSearchTerm] = useState("");
  const [sortConfig, setSortConfig] = useState({ key: null, direction: "asc" });
  const [currentPage, setCurrentPage] = useState(1);
  const [pageSize, setPageSize] = useState(25);

  const editorRef = useRef(null);
  const cmInstanceRef = useRef(null);

  const executeRef = useRef(null);
  // Initialize CodeMirror instance
  useEffect(() => {
    if (editorRef.current && !cmInstanceRef.current) {
      cmInstanceRef.current = CodeMirror.fromTextArea(editorRef.current, {
        mode: "text/x-sql",
        theme: "material-darker",
        lineNumbers: true,
        indentWithTabs: true,
        smartIndent: true,
        extraKeys: {
          "Ctrl-Enter": () => executeRef.current(),
          "Cmd-Enter": () => executeRef.current()
        }
      });
      cmInstanceRef.current.on("change", (cm) => {
        setQuery(cm.getValue());
      });
    }

    return () => {
      if (cmInstanceRef.current) {
        cmInstanceRef.current.toTextArea();
        cmInstanceRef.current = null;
      }
    };
  }, []);

  const handleExecute = async (customSql) => {
    const sqlToRun = customSql || cmInstanceRef.current?.getValue() || query;
    if (!sqlToRun.trim()) {
      onShowToast("Please enter a SQL query", "warning");
      return;
    }

    setIsExecuting(true);
    try {
      const res = await fetch("/api/sql/execute", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query: sqlToRun, limit: rowLimit })
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Query failed");
      setQueryResults(data);
      setCurrentPage(1); // reset to page 1 on new query
      if (data.success) {
        onShowToast(`Returned ${data.row_count} rows in ${data.execution_time_ms}ms`, "success");
      } else {
        onShowToast("SQL Execution Error", "error");
      }
    } catch (err) {
      onShowToast(`Query failed: ${err.message}`, "error");
    } finally {
      setIsExecuting(false);
    }
  };

  executeRef.current = handleExecute;

  const applyTemplate = (sql) => {
    if (cmInstanceRef.current) {
      cmInstanceRef.current.setValue(sql);
      cmInstanceRef.current.focus();
    }
    setQuery(sql);
    handleExecute(sql);
  };

  const toggleTable = (tableName) => {
    setExpandedTables((prev) => ({ ...prev, [tableName]: !prev[tableName] }));
  };

  const insertColumn = (colName) => {
    if (cmInstanceRef.current) {
      const doc = cmInstanceRef.current.getDoc();
      const cursor = doc.getCursor();
      doc.replaceRange(colName, cursor);
      cmInstanceRef.current.focus();
    }
  };

  // Memoized Filtered & Sorted Rows
  const filteredAndSortedRows = useMemo(() => {
    if (!queryResults?.rows || !queryResults?.columns) return [];
    let rows = [...queryResults.rows];

    // 1. Text Filter across all cells
    if (searchTerm.trim()) {
      const lower = searchTerm.toLowerCase();
      rows = rows.filter((row) =>
        row.some((val) => (val !== null ? String(val).toLowerCase().includes(lower) : false))
      );
    }

    // 2. Sorting
    if (sortConfig.key !== null) {
      const colIdx = queryResults.columns.indexOf(sortConfig.key);
      if (colIdx !== -1) {
        rows.sort((a, b) => {
          const valA = a[colIdx];
          const valB = b[colIdx];
          if (valA === valB) return 0;
          if (valA === null) return 1;
          if (valB === null) return -1;
          if (typeof valA === "number" && typeof valB === "number") {
            return sortConfig.direction === "asc" ? valA - valB : valB - valA;
          }
          return sortConfig.direction === "asc"
            ? String(valA).localeCompare(String(valB))
            : String(valB).localeCompare(String(valA));
        });
      }
    }

    return rows;
  }, [queryResults, searchTerm, sortConfig]);

  // Paginated Slices
  const totalPages = Math.ceil(filteredAndSortedRows.length / pageSize) || 1;
  const paginatedRows = useMemo(() => {
    const start = (currentPage - 1) * pageSize;
    return filteredAndSortedRows.slice(start, start + pageSize);
  }, [filteredAndSortedRows, currentPage, pageSize]);

  const handleSort = (colName) => {
    setSortConfig((prev) => {
      if (prev.key === colName) {
        return { key: colName, direction: prev.direction === "asc" ? "desc" : "asc" };
      }
      return { key: colName, direction: "asc" };
    });
  };

  const handleExportCsv = () => {
    if (!queryResults?.columns || !queryResults?.rows?.length) {
      onShowToast("No results to export", "warning");
      return;
    }
    const cols = queryResults.columns;
    let csv = cols.map((c) => `"${c}"`).join(",") + "\n";
    filteredAndSortedRows.forEach((row) => {
      csv += row.map((val) => (val === null ? '""' : `"${String(val).replace(/"/g, '""')}"`)).join(",") + "\n";
    });

    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = `query_export_${Date.now()}.csv`;
    link.click();
    onShowToast("CSV exported successfully!", "success");
  };

  const templates = {
    accounts: `SELECT id, name, industry, type, annual_revenue, billing_city, billing_country \nFROM sf_accounts \nORDER BY annual_revenue DESC NULLS LAST \nLIMIT 25;`,
    audit: `SELECT id, object_type, record_id, field_name, old_value, new_value, changed_at, synced_at \nFROM sf_field_history \nORDER BY id DESC \nLIMIT 50;`,
    stages: `SELECT stage_name, count(*) as opportunity_count, sum(amount) as total_pipeline_value, round(CAST(avg(probability) AS NUMERIC), 1) as avg_probability \nFROM sf_opportunities \nGROUP BY stage_name \nORDER BY total_pipeline_value DESC;`,
    contacts_join: `SELECT c.first_name, c.last_name, c.title, c.email, a.name as account_name, a.industry \nFROM sf_contacts c \nLEFT JOIN sf_accounts a ON c.account_id = a.id \nLIMIT 50;`,
    history_runs: `SELECT id, status, started_at, duration_seconds, accounts_synced, contacts_synced, opportunities_synced, history_changes_logged \nFROM sf_sync_history \nORDER BY id DESC \nLIMIT 20;`,
    all_tables: `SELECT 'sf_accounts' as table_name, count(*) as total_rows FROM sf_accounts\nUNION ALL\nSELECT 'sf_contacts', count(*) FROM sf_contacts\nUNION ALL\nSELECT 'sf_opportunities', count(*) FROM sf_opportunities\nUNION ALL\nSELECT 'sf_field_history', count(*) FROM sf_field_history\nUNION ALL\nSELECT 'sf_sync_history', count(*) FROM sf_sync_history;`
  };

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-white tracking-tight">SQL Query Studio</h1>
          <p className="text-xs text-slate-400 mt-0.5">Query CRM lakehouse tables, inspect field audit trails, and inspect schema structure</p>
        </div>

        <select
          onChange={(e) => {
            if (e.target.value && templates[e.target.value]) {
              applyTemplate(templates[e.target.value]);
            }
          }}
          className="bg-dbx-panel border border-dbx-border rounded-lg px-3 py-1.5 text-xs text-slate-200 outline-none hover:border-slate-500 transition"
        >
          <option value="">-- Preset SQL Templates --</option>
          <option value="accounts">Top 25 Accounts by Annual Revenue</option>
          <option value="audit">Recent Field History Diffs (Audit Trail)</option>
          <option value="stages">Opportunities Grouped by Stage & Total Amount</option>
          <option value="contacts_join">Contacts Joined with Accounts</option>
          <option value="history_runs">Pipeline Run Execution History</option>
          <option value="all_tables">Table Record Count Summary</option>
        </select>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-4 gap-4 items-start">
        {/* Left Schema Explorer */}
        <div className="lg:col-span-1 bg-dbx-panel border border-dbx-border rounded-xl p-3 flex flex-col gap-3 max-h-[780px] overflow-hidden">
          <div className="flex items-center justify-between pb-2 border-b border-dbx-border">
            <span className="text-xs font-bold text-white flex items-center gap-1.5">
              <i data-lucide="layers" className="w-3.5 h-3.5 text-dbx-cyan"></i>
              Schema Explorer
            </span>
            <button onClick={onRefreshSchema} className="text-slate-400 hover:text-white" title="Refresh Schema">
              <i data-lucide="refresh-cw" className="w-3 h-3"></i>
            </button>
          </div>

          <div className="flex flex-col gap-1 overflow-y-auto custom-scrollbar pr-1 text-xs">
            {schema.map((tbl) => {
              const isExpanded = expandedTables[tbl.table_name];
              return (
                <div key={tbl.table_name} className="border border-dbx-border/80 rounded-lg overflow-hidden bg-dbx-card/40">
                  <div
                    onClick={() => toggleTable(tbl.table_name)}
                    className="p-2 flex items-center justify-between cursor-pointer hover:bg-dbx-hover transition"
                  >
                    <div className="flex items-center gap-2 font-mono font-medium text-slate-200 truncate">
                      <i data-lucide="table" className="w-3.5 h-3.5 text-dbx-cyan"></i>
                      <span className="truncate">{tbl.table_name}</span>
                    </div>
                    <span className="text-[10px] px-1.5 py-0.5 rounded bg-dbx-panel text-slate-400 font-mono">
                      {tbl.row_count}
                    </span>
                  </div>

                  {isExpanded && (
                    <div className="flex flex-col gap-1 p-2 bg-dbx-sidebar/80 border-t border-dbx-border text-[11px] font-mono text-slate-400">
                      {tbl.columns.map((c) => (
                        <div
                          key={c.name}
                          onClick={() => insertColumn(c.name)}
                          className="flex items-center justify-between hover:text-white cursor-pointer py-0.5 px-1 rounded hover:bg-dbx-hover/50"
                        >
                          <span className={`truncate ${c.primary_key ? "text-amber-400 font-semibold" : ""}`}>
                            {c.name}
                          </span>
                          <span className="text-[9px] text-slate-500 uppercase">{c.type}</span>
                        </div>
                      ))}
                      <div className="pt-1 border-t border-dbx-border flex justify-end">
                        <button
                          onClick={() => applyTemplate(`SELECT * FROM ${tbl.table_name} LIMIT 20;`)}
                          className="text-[10px] text-dbx-cyan hover:underline"
                        >
                          Select Top 20
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Right Editor & Results */}
        <div className="lg:col-span-3 flex flex-col gap-4">
          {/* SQL Editor Box */}
          <div className="bg-dbx-panel border border-dbx-border rounded-xl p-4 flex flex-col gap-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-3">
                <button
                  onClick={() => handleExecute()}
                  disabled={isExecuting}
                  className="px-4 py-1.5 rounded-lg bg-dbx-flame hover:bg-red-600 text-white font-semibold text-xs flex items-center gap-2 shadow-md shadow-red-500/20 transition active:scale-95 disabled:opacity-50"
                >
                  <i data-lucide="play" className="w-3.5 h-3.5 fill-current"></i>
                  <span>{isExecuting ? "Executing..." : "Run Query"}</span>
                  <span className="text-[10px] opacity-70 font-mono">(&#8984;+Enter)</span>
                </button>

                <button
                  onClick={() => {
                    if (cmInstanceRef.current) cmInstanceRef.current.setValue("");
                    setQuery("");
                  }}
                  className="px-3 py-1.5 rounded-lg bg-dbx-card hover:bg-dbx-hover border border-dbx-border text-slate-300 text-xs transition"
                >
                  Clear
                </button>
              </div>

              <div className="flex items-center gap-3 text-xs">
                <label className="text-slate-400">Row Limit:</label>
                <select
                  value={rowLimit}
                  onChange={(e) => setRowLimit(parseInt(e.target.value))}
                  className="bg-dbx-card border border-dbx-border rounded px-2 py-1 text-white text-xs outline-none"
                >
                  <option value="50">50</option>
                  <option value="100">100</option>
                  <option value="500">500</option>
                  <option value="1000">1000</option>
                </select>
              </div>
            </div>

            <div>
              <textarea ref={editorRef} defaultValue={query} />
            </div>

            {queryResults && (
              <div className="flex items-center justify-between text-xs pt-1 px-1">
                <span className="text-slate-400 font-mono">
                  {queryResults.success
                    ? `Returned ${queryResults.row_count} row(s) in ${queryResults.execution_time_ms}ms`
                    : `Query Error (${queryResults.execution_time_ms}ms)`}
                </span>
                {queryResults.success && (
                  <button
                    onClick={handleExportCsv}
                    className="text-xs text-dbx-cyan hover:underline flex items-center gap-1"
                  >
                    <i data-lucide="download" className="w-3.5 h-3.5"></i>
                    <span>Export CSV</span>
                  </button>
                )}
              </div>
            )}
          </div>

          {/* Results Grid Box */}
          <div className="bg-dbx-panel border border-dbx-border rounded-xl overflow-hidden flex flex-col">
            <div className="p-3 bg-dbx-card border-b border-dbx-border flex items-center justify-between">
              <span className="text-xs font-bold text-white flex items-center gap-2">
                <i data-lucide="table" className="w-3.5 h-3.5 text-emerald-400"></i>
                <span>Results Grid ({filteredAndSortedRows.length} rows)</span>
              </span>

              <div className="flex items-center gap-3">
                <input
                  type="text"
                  placeholder="Filter results..."
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                  className="bg-dbx-base border border-dbx-border rounded px-2.5 py-1 text-xs text-slate-200 outline-none w-48 focus:border-dbx-cyan"
                />
                <select
                  value={pageSize}
                  onChange={(e) => {
                    setPageSize(parseInt(e.target.value));
                    setCurrentPage(1);
                  }}
                  className="bg-dbx-base border border-dbx-border rounded px-2 py-1 text-xs text-slate-200 outline-none"
                >
                  <option value="10">10 / page</option>
                  <option value="25">25 / page</option>
                  <option value="50">50 / page</option>
                  <option value="100">100 / page</option>
                </select>
              </div>
            </div>

            {/* Interactive Sortable Paginated Table */}
            <div className="overflow-x-auto max-h-96 custom-scrollbar">
              <table className="w-full text-left text-xs font-mono text-slate-300">
                <thead className="bg-dbx-sidebar text-[11px] uppercase tracking-wider text-slate-400 border-b border-dbx-border sticky top-0 z-10 select-none">
                  <tr>
                    {queryResults?.columns ? (
                      queryResults.columns.map((col) => {
                        const isSorted = sortConfig.key === col;
                        return (
                          <th
                            key={col}
                            onClick={() => handleSort(col)}
                            className="py-2.5 px-4 font-semibold hover:text-white cursor-pointer hover:bg-dbx-hover transition"
                          >
                            <div className="flex items-center gap-1.5">
                              <span>{col}</span>
                              {isSorted && (
                                <span className="text-dbx-cyan">
                                  {sortConfig.direction === "asc" ? "▲" : "▼"}
                                </span>
                              )}
                            </div>
                          </th>
                        );
                      })
                    ) : (
                      <th className="py-2.5 px-4 text-slate-500">Run a query to view results...</th>
                    )}
                  </tr>
                </thead>
                <tbody className="divide-y divide-dbx-border/50">
                  {!queryResults ? (
                    <tr>
                      <td className="py-8 text-center text-slate-500 font-sans">
                        No query executed yet. Press 'Run Query' or Cmd+Enter.
                      </td>
                    </tr>
                  ) : !queryResults.success ? (
                    <tr>
                      <td className="p-4 text-red-300 font-mono text-xs whitespace-pre-wrap">
                        {queryResults.error}
                      </td>
                    </tr>
                  ) : paginatedRows.length === 0 ? (
                    <tr>
                      <td colSpan={queryResults.columns?.length || 1} className="py-8 text-center text-slate-500">
                        Query returned 0 rows or no match for current filter.
                      </td>
                    </tr>
                  ) : (
                    paginatedRows.map((row, rIdx) => (
                      <tr key={rIdx} className="hover:bg-dbx-hover/40 transition">
                        {row.map((cell, cIdx) => {
                          const colName = queryResults.columns[cIdx];
                          if (cell === null) {
                            return (
                              <td key={cIdx} className="py-2 px-4 text-slate-600 italic">
                                NULL
                              </td>
                            );
                          }
                          if (colName === "raw_data" && typeof cell === "string" && cell.startsWith("{")) {
                            return (
                              <td key={cIdx} className="py-2 px-4">
                                <button
                                  onClick={() => onOpenJsonModal(cell)}
                                  className="text-[10px] px-2 py-0.5 rounded bg-dbx-cyan/20 text-dbx-cyan hover:underline"
                                >
                                  View JSON
                                </button>
                              </td>
                            );
                          }
                          return (
                            <td key={cIdx} className="py-2 px-4 text-slate-300 max-w-xs truncate" title={String(cell)}>
                              {String(cell)}
                            </td>
                          );
                        })}
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>

            {/* Pagination Controls Footer */}
            {queryResults?.success && filteredAndSortedRows.length > 0 && (
              <div className="p-2.5 bg-dbx-sidebar border-t border-dbx-border flex items-center justify-between text-xs text-slate-400">
                <span>
                  Showing {(currentPage - 1) * pageSize + 1} to{" "}
                  {Math.min(currentPage * pageSize, filteredAndSortedRows.length)} of {filteredAndSortedRows.length} entries
                </span>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                    disabled={currentPage === 1}
                    className="px-2.5 py-1 rounded bg-dbx-card hover:bg-dbx-hover border border-dbx-border text-white disabled:opacity-40"
                  >
                    Previous
                  </button>
                  <span className="font-mono text-slate-300">
                    {currentPage} / {totalPages}
                  </span>
                  <button
                    onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
                    disabled={currentPage === totalPages}
                    className="px-2.5 py-1 rounded bg-dbx-card hover:bg-dbx-hover border border-dbx-border text-white disabled:opacity-40"
                  >
                    Next
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------
// Tab 5: Change Audit Trail Component
// ----------------------------------------------------------------------
function AuditTab({ onShowToast }) {
  const [auditRows, setAuditRows] = useState([]);
  const [loading, setLoading] = useState(false);

  const fetchAudit = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch("/api/sql/execute", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          query:
            "SELECT id, object_type, record_id, field_name, old_value, new_value, changed_at, synced_at FROM sf_field_history ORDER BY id DESC LIMIT 100;",
          limit: 100
        })
      });
      const data = await res.json();
      if (!res.ok || !data.success) throw new Error(data.detail || data.error || "Query failed");
      setAuditRows(data.rows || []);
    } catch (err) {
      onShowToast(`Failed to load audit logs: ${err.message}`, "error");
    } finally {
      setLoading(false);
    }
  }, [onShowToast]);

  useEffect(() => {
    fetchAudit();
  }, [fetchAudit]);

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-xl font-bold text-white tracking-tight">Field Change Audit Trail (sf_field_history)</h1>
          <p className="text-xs text-slate-400 mt-0.5">Automated diff detection tracking all field-level changes over time across Accounts, Contacts, and Opportunities</p>
        </div>
        <button
          onClick={fetchAudit}
          className="px-3 py-1.5 text-xs bg-dbx-panel hover:bg-dbx-hover border border-dbx-border rounded-lg text-slate-300 flex items-center gap-1.5 transition"
        >
          <i data-lucide="rotate-cw" className="w-3.5 h-3.5"></i>
          <span>Refresh Audit Logs</span>
        </button>
      </div>

      <div className="bg-dbx-panel border border-dbx-border rounded-xl overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs text-slate-300">
            <thead className="bg-dbx-card text-[11px] font-semibold text-slate-400 uppercase tracking-wider border-b border-dbx-border">
              <tr>
                <th className="py-2.5 px-4">Audit ID</th>
                <th className="py-2.5 px-4">Object</th>
                <th className="py-2.5 px-4">Record ID</th>
                <th className="py-2.5 px-4">Field Changed</th>
                <th className="py-2.5 px-4">Old Value</th>
                <th className="py-2.5 px-4">New Value</th>
                <th className="py-2.5 px-4">SF Changed At</th>
                <th className="py-2.5 px-4">Synced At</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-dbx-border/60 font-mono">
              {loading ? (
                <tr>
                  <td colSpan="8" className="py-8 text-center text-slate-500 font-sans">Loading audit history...</td>
                </tr>
              ) : auditRows.length === 0 ? (
                <tr>
                  <td colSpan="8" className="py-8 text-center text-slate-500 font-sans">
                    No field changes captured in audit trail yet. Run a sync or mutate mock data!
                  </td>
                </tr>
              ) : (
                auditRows.map((r) => {
                  const isCreation = r[3] === "__created__";
                  return (
                    <tr key={r[0]} className="hover:bg-dbx-hover/40 transition">
                      <td className="py-2.5 px-4 text-slate-500">#{r[0]}</td>
                      <td className="py-2.5 px-4 text-white font-semibold">{r[1]}</td>
                      <td className="py-2.5 px-4 text-slate-400 font-mono">{r[2]}</td>
                      <td className={`py-2.5 px-4 font-mono font-medium ${isCreation ? "text-blue-400" : "text-amber-300"}`}>
                        {r[3]}
                      </td>
                      <td className="py-2.5 px-4 text-red-300 line-through truncate max-w-xs">
                        {r[4] !== null ? r[4] : "--"}
                      </td>
                      <td className="py-2.5 px-4 text-emerald-300 font-semibold truncate max-w-xs">
                        {r[5] !== null ? r[5] : "--"}
                      </td>
                      <td className="py-2.5 px-4 text-slate-400 font-mono text-[11px]">
                        {r[6] ? r[6].split(".")[0].replace("T", " ") : "--"}
                      </td>
                      <td className="py-2.5 px-4 text-slate-500 font-mono text-[11px]">
                        {r[7] ? r[7].split(".")[0].replace("T", " ") : "--"}
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------
// Tab 6: Mock Playground Component
// ----------------------------------------------------------------------
function MockTab({ onShowToast, onRefreshOverview }) {
  const [mutating, setMutating] = useState(false);
  const [mutateResult, setMutateResult] = useState(null);
  const [reseeding, setReseeding] = useState(false);
  const [reseedResult, setReseedResult] = useState(null);

  const handleMutate = async () => {
    setMutating(true);
    try {
      const res = await fetch("/api/mock/mutate", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Mock service failed");
      setMutateResult(data);
      onShowToast("Mock record updated. Run pipeline to test change capture!", "success");
    } catch (err) {
      onShowToast(`Mutation failed: ${err.message}`, "error");
    } finally {
      setMutating(false);
    }
  };

  const handleReseed = async () => {
    setReseeding(true);
    try {
      const res = await fetch("/api/mock/seed", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Mock service failed");
      setReseedResult(data);
      onShowToast("Fresh mock dataset generated!", "success");
      onRefreshOverview();
    } catch (err) {
      onShowToast(`Reseed failed: ${err.message}`, "error");
    } finally {
      setReseeding(false);
    }
  };

  return (
    <div className="flex flex-col gap-6">
      <div>
        <h1 className="text-xl font-bold text-white tracking-tight">Mock Data Playground</h1>
        <p className="text-xs text-slate-400 mt-0.5">Simulate real-time CRM updates to test delta capture and field-level change history auditing</p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
        <div className="bg-dbx-panel border border-dbx-border rounded-xl p-5 flex flex-col justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 text-pink-400 mb-2">
              <i data-lucide="sparkles" className="w-5 h-5"></i>
              <h2 className="text-base font-bold text-white">Trigger Live Field Change</h2>
            </div>
            <p className="text-xs text-slate-400 leading-relaxed">
              Modifies the <code className="text-pink-300 font-mono">AnnualRevenue</code> of an Account in the mock dataset and updates its <code className="text-pink-300 font-mono">LastModifiedDate</code>.
              When you next run the ETL pipeline, the diff engine will detect the change and write an entry into <code className="text-pink-300 font-mono">sf_field_history</code>!
            </p>
          </div>

          <div className="pt-4 border-t border-dbx-border flex flex-col gap-3">
            <button
              onClick={handleMutate}
              disabled={mutating}
              className="px-4 py-2.5 rounded-lg bg-pink-600 hover:bg-pink-500 text-white font-semibold text-xs flex items-center justify-center gap-2 transition active:scale-95 disabled:opacity-50"
            >
              <i data-lucide="shuffle" className="w-4 h-4"></i>
              <span>{mutating ? "Mutating..." : "Mutate Mock Account Revenue"}</span>
            </button>
            {mutateResult && (
              <div className="p-3 rounded bg-dbx-card border border-pink-500/30 text-xs text-pink-200">
                <strong>Delta Injected!</strong> {mutateResult.message}
              </div>
            )}
          </div>
        </div>

        <div className="bg-dbx-panel border border-dbx-border rounded-xl p-5 flex flex-col justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 text-dbx-cyan mb-2">
              <i data-lucide="database-zap" className="w-5 h-5"></i>
              <h2 className="text-base font-bold text-white">Reseed Mock CRM Dataset</h2>
            </div>
            <p className="text-xs text-slate-400 leading-relaxed">
              Regenerate demo records, then sync to update matching IDs. Records missing from the new dataset stay in the database. Use a fresh demo database for an exact reset.
            </p>
          </div>

          <div className="pt-4 border-t border-dbx-border flex flex-col gap-3">
            <button
              onClick={handleReseed}
              disabled={reseeding}
              className="px-4 py-2.5 rounded-lg bg-dbx-card hover:bg-dbx-hover border border-dbx-border text-white font-semibold text-xs flex items-center justify-center gap-2 transition active:scale-95 disabled:opacity-50"
            >
              <i data-lucide="refresh-ccw" className="w-4 h-4 text-dbx-cyan"></i>
              <span>{reseeding ? "Generating..." : "Generate Fresh Mock Dataset"}</span>
            </button>
            {reseedResult && (
              <div className="p-3 rounded bg-dbx-card border border-cyan-500/30 text-xs text-cyan-200">
                <strong>Fresh Data Seeded:</strong> Generated {reseedResult.accounts_count} Accounts, {reseedResult.contacts_count} Contacts, {reseedResult.opportunities_count} Opportunities.
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------
// Raw JSON Viewer Modal Component
// ----------------------------------------------------------------------
function JsonModal({ jsonString, onClose }) {
  if (!jsonString) return null;
  let formatted = jsonString;
  try {
    formatted = JSON.stringify(JSON.parse(jsonString), null, 2);
  } catch (e) {}

  return (
    <div className="fixed inset-0 bg-black/70 backdrop-blur-sm z-50 flex items-center justify-center p-4">
      <div className="bg-dbx-panel border border-dbx-border rounded-xl max-w-2xl w-full p-5 flex flex-col gap-3 shadow-2xl">
        <div className="flex items-center justify-between pb-2 border-b border-dbx-border">
          <h3 className="text-sm font-bold text-white flex items-center gap-2">
            <i data-lucide="code" className="w-4 h-4 text-dbx-cyan"></i>
            <span>Salesforce Raw JSON Payload</span>
          </h3>
          <button onClick={onClose} className="text-slate-400 hover:text-white">
            <i data-lucide="x" className="w-4 h-4"></i>
          </button>
        </div>
        <pre className="bg-dbx-base p-4 rounded-lg font-mono text-xs text-slate-300 max-h-96 overflow-y-auto custom-scrollbar">
          {formatted}
        </pre>
        <div className="flex justify-end">
          <button onClick={onClose} className="px-4 py-1.5 bg-dbx-card hover:bg-dbx-hover border border-dbx-border rounded-lg text-xs text-white">
            Close
          </button>
        </div>
      </div>
    </div>
  );
}

// ----------------------------------------------------------------------
// Root App Component
// ----------------------------------------------------------------------
function App() {
  const [activeTab, setActiveTab] = useState("overview");
  const [overview, setOverview] = useState(null);
  const [schema, setSchema] = useState([]);
  const [autoRefresh, setAutoRefresh] = useState(false);
  const [toasts, setToasts] = useState([]);
  const [jsonModalContent, setJsonModalContent] = useState(null);

  const showToast = useCallback((message, type = "info") => {
    const id = Date.now() + Math.random();
    setToasts((prev) => [...prev, { id, message, type }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4000);
  }, []);

  const dismissToast = useCallback((id) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const fetchOverview = useCallback(async () => {
    try {
      const res = await fetch("/api/overview");
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Studio unavailable");
      setOverview(data);
    } catch (err) {
      setOverview(null);
      showToast(err.message, "error");
    }
  }, []);

  const fetchSchema = useCallback(async () => {
    try {
      const res = await fetch("/api/sql/schema");
      const data = await res.json();
      setSchema(data.tables || []);
    } catch (err) {
      console.error("Error fetching SQL schema:", err);
    }
  }, []);

  useEffect(() => {
    fetchOverview();
    fetchSchema();
  }, [fetchOverview, fetchSchema]);

  // Handle auto-refresh
  useEffect(() => {
    let interval = null;
    if (autoRefresh) {
      interval = setInterval(() => {
        fetchOverview();
      }, 10000);
    }
    return () => {
      if (interval) clearInterval(interval);
    };
  }, [autoRefresh, fetchOverview]);

  // Re-run Lucide icons when DOM updates
  useEffect(() => {
    if (window.lucide) {
      window.lucide.createIcons();
    }
  });

  return (
    <div className="bg-dbx-base text-slate-200 min-h-screen flex flex-col font-sans selection:bg-dbx-flame selection:text-white">
      <ToastContainer toasts={toasts} onDismiss={dismissToast} />
      <Header
        overview={overview}
        autoRefresh={autoRefresh}
        onToggleAutoRefresh={() => setAutoRefresh((prev) => !prev)}
        onQuickRun={() => setActiveTab("jobs")}
      />

      <div className="flex-1 flex overflow-hidden">
        <Sidebar activeTab={activeTab} onTabChange={setActiveTab} overview={overview} />
        <main className="flex-1 overflow-y-auto custom-scrollbar p-6 bg-dbx-base">
          {activeTab === "overview" && (
            <OverviewTab overview={overview} onRefresh={fetchOverview} onOpenSql={() => setActiveTab("sql")} />
          )}
          {activeTab === "connections" && (
            <ConnectionTab onShowToast={showToast} onRefreshOverview={fetchOverview} />
          )}
          {activeTab === "jobs" && (
            <JobRunnerTab defaultMode={overview?.sync_mode} defaultBulk={overview?.salesforce?.use_bulk_api ?? false}
              onShowToast={showToast}
              onRefreshOverview={fetchOverview}
              onRefreshSchema={fetchSchema}
            />
          )}
          {activeTab === "sql" && (
            <SqlStudioTab
              schema={schema}
              onRefreshSchema={fetchSchema}
              onShowToast={showToast}
              onOpenJsonModal={setJsonModalContent}
            />
          )}
          {activeTab === "audit" && <AuditTab onShowToast={showToast} />}
          {activeTab === "mock" && <MockTab onShowToast={showToast} onRefreshOverview={fetchOverview} />}
        </main>
      </div>

      <JsonModal jsonString={jsonModalContent} onClose={() => setJsonModalContent(null)} />
    </div>
  );
}

// Mount React 18 application
const root = ReactDOM.createRoot(document.getElementById("root"));
root.render(<App />);
