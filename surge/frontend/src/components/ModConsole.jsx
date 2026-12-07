import { useEffect, useState } from "react";
import {
  banUser,
  dismissReport,
  fetchModLog,
  fetchModReports,
  hideContent,
  unbanUser,
} from "../api.js";
import { REASONS } from "../reasons.js";
import Footer from "./Footer.jsx";

function detailText(body) {
  if (!body) return null;
  if (typeof body.detail === "string") return body.detail;
  if (body.detail?.message) return body.detail.message;
  if (Array.isArray(body.detail) && body.detail[0]?.msg) {
    return body.detail[0].msg;
  }
  return null;
}

function ReportItem({ item, onDone }) {
  const [reason, setReason] = useState(item.reason);
  const [note, setNote] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  const act = async (run) => {
    setBusy(true);
    setMessage("");
    try {
      await run();
      onDone();
    } catch (error) {
      setMessage(
        detailText(error.body) ?? "The action could not be completed.",
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <li className="mod-item">
      <div className="mod-item-head">
        <strong>
          {item.target.kind} #{item.target_id}
        </strong>
        <span className="mod-badge">{item.open_reports} open</span>
      </div>
      <div className="mod-preview">
        {item.target.thumb_url && (
          <img
            className="mod-thumb"
            src={`/api${item.target.thumb_url}`}
            alt=""
          />
        )}
        <div>
          <p className="mod-category">{item.target.category}</p>
          <p className="mod-text">{item.target.text || "No text"}</p>
        </div>
      </div>
      <p className="mod-meta">
        Report: <strong>{item.reason}</strong>
        {item.detail ? ` — ${item.detail}` : ""}
      </p>
      <p className="mod-meta">
        By {item.reporter_handles?.join(", ") || "unknown"} ·{" "}
        {new Date(item.created_at).toLocaleString()}
      </p>

      <div className="mod-actions">
        <select
          value={reason}
          disabled={busy}
          onChange={(event) => setReason(event.target.value)}
          aria-label="Hide reason"
        >
          {REASONS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
        <input
          type="text"
          placeholder="note (optional)"
          value={note}
          disabled={busy}
          onChange={(event) => setNote(event.target.value)}
        />
        <button
          type="button"
          className="auth-btn"
          disabled={busy}
          onClick={() =>
            act(() =>
              hideContent(item.target_type, item.target_id, reason, note.trim()),
            )
          }
        >
          Hide
        </button>
        <button
          type="button"
          className="auth-btn auth-btn-plain"
          disabled={busy}
          onClick={() => act(() => dismissReport(item.id, note.trim()))}
        >
          Dismiss
        </button>
      </div>
      {message && <p className="mod-error">{message}</p>}
    </li>
  );
}

export default function ModConsole({ user, authChecked = true }) {
  const [tab, setTab] = useState("reports");
  const [reports, setReports] = useState([]);
  const [reportStatus, setReportStatus] = useState("loading");
  const [log, setLog] = useState([]);
  const [logStatus, setLogStatus] = useState("loading");
  const [handle, setHandle] = useState("");
  const [reason, setReason] = useState("abuse");
  const [note, setNote] = useState("");
  const [userMessage, setUserMessage] = useState("");
  const [busy, setBusy] = useState(false);

  const loadReports = async () => {
    setReportStatus("loading");
    try {
      setReports(await fetchModReports());
      setReportStatus("ready");
    } catch {
      setReportStatus("error");
    }
  };

  const loadLog = async () => {
    setLogStatus("loading");
    try {
      setLog(await fetchModLog());
      setLogStatus("ready");
    } catch {
      setLogStatus("error");
    }
  };

  useEffect(() => {
    if (!user?.is_owner) return;
    if (tab === "reports") loadReports();
    if (tab === "log") loadLog();
  }, [tab, user]);

  if (!authChecked) {
    return <div className="mod-page">Checking…</div>;
  }

  if (!user?.is_owner) {
    return (
      <div className="mod-page">
        <p>This page is not available.</p>
        <a href="#">Back to map</a>
      </div>
    );
  }

  const actOnUser = async (ban) => {
    if (!handle.trim()) return;
    setBusy(true);
    setUserMessage("");
    try {
      const data = ban
        ? await banUser(handle.trim(), reason, note.trim())
        : await unbanUser(handle.trim(), reason, note.trim());
      setUserMessage(
        `${data.handle} is now ${data.is_banned ? "banned" : "unbanned"}.`,
      );
    } catch (error) {
      setUserMessage(
        detailText(error.body) ?? "The action could not be completed.",
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mod-page">
      <header className="rules-header">
        <a className="auth-btn auth-btn-plain" href="#">
          ← Back to map
        </a>
        <h1>Moderation</h1>
      </header>

      <div className="mod-tabs">
        {["reports", "users", "log"].map((name) => (
          <button
            key={name}
            type="button"
            className={`auth-btn ${tab === name ? "" : "auth-btn-plain"}`}
            onClick={() => setTab(name)}
            style={{ textTransform: "capitalize" }}
          >
            {name}
          </button>
        ))}
      </div>

      {tab === "reports" && (
        <section className="mod-section">
          <div className="mod-section-head">
            <h2>Open reports</h2>
            <button
              type="button"
              className="auth-btn auth-btn-plain"
              onClick={loadReports}
            >
              Refresh
            </button>
          </div>
          {reportStatus === "loading" && <p>Loading…</p>}
          {reportStatus === "error" && (
            <p className="mod-error">Could not load the reports queue.</p>
          )}
          {reportStatus === "ready" && reports.length === 0 && (
            <p>The queue is empty.</p>
          )}
          <ul className="mod-list">
            {reports.map((item) => (
              <ReportItem key={item.id} item={item} onDone={loadReports} />
            ))}
          </ul>
        </section>
      )}

      {tab === "users" && (
        <section className="mod-section">
          <h2>Ban or unban a handle</h2>
          <div className="mod-user-form">
            <input
              type="text"
              placeholder="handle"
              value={handle}
              onChange={(event) => setHandle(event.target.value)}
            />
            <select
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              aria-label="Ban reason"
            >
              {REASONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
            <input
              type="text"
              placeholder="note (optional)"
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
            <div className="mod-actions">
              <button
                type="button"
                className="auth-btn"
                disabled={busy || !handle.trim()}
                onClick={() => actOnUser(true)}
              >
                Ban
              </button>
              <button
                type="button"
                className="auth-btn auth-btn-plain"
                disabled={busy || !handle.trim()}
                onClick={() => actOnUser(false)}
              >
                Unban
              </button>
            </div>
          </div>
          {userMessage && <p className="mod-meta">{userMessage}</p>}
        </section>
      )}

      {tab === "log" && (
        <section className="mod-section">
          <div className="mod-section-head">
            <h2>Log</h2>
            <button
              type="button"
              className="auth-btn auth-btn-plain"
              onClick={loadLog}
            >
              Refresh
            </button>
          </div>
          {logStatus === "loading" && <p>Loading…</p>}
          {logStatus === "error" && (
            <p className="mod-error">Could not load the log.</p>
          )}
          {logStatus === "ready" && log.length === 0 && <p>No entries yet.</p>}
          <ul className="mod-list">
            {log.map((row) => (
              <li key={row.id} className="mod-item">
                <div className="mod-item-head">
                  <strong>{row.action}</strong>
                  <span className="mod-meta">
                    {new Date(row.created_at).toLocaleString()}
                  </span>
                </div>
                <p className="mod-meta">
                  {row.actor_handle ? `by @${row.actor_handle}` : "automatic"}
                  {row.user_handle ? ` · user @${row.user_handle}` : ""}
                  {row.target_type
                    ? ` · ${row.target_type} #${row.target_id}`
                    : ""}
                </p>
                {row.reason && <p className="mod-meta">Reason: {row.reason}</p>}
                {row.note && <p className="mod-meta">{row.note}</p>}
              </li>
            ))}
          </ul>
        </section>
      )}

      <Footer />
    </div>
  );
}
