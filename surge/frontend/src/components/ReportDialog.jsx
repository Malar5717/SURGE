import { useState } from "react";
import { createReport } from "../api.js";
import { REASONS } from "../reasons.js";

const DETAIL_MAX = 280;

function detailText(body) {
  if (!body) return null;
  if (typeof body.detail === "string") return body.detail;
  if (body.detail?.message) return body.detail.message;
  if (Array.isArray(body.detail) && body.detail[0]?.msg) {
    return body.detail[0].msg;
  }
  return null;
}

export default function ReportDialog({ targetType, targetId, onClose }) {
  const [reason, setReason] = useState("");
  const [detail, setDetail] = useState("");
  const [message, setMessage] = useState("");
  const [done, setDone] = useState(false);
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    if (busy || !reason) return;
    setBusy(true);
    setMessage("");
    try {
      await createReport(targetType, targetId, reason, detail.trim());
      setDone(true);
    } catch (error) {
      if (error.status === 401) {
        setMessage("Please log in again to send a report.");
      } else {
        setMessage(
          detailText(error.body) ??
            "Could not send the report. Check the connection and try again.",
        );
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="camera-backdrop">
      <div className="report report-small">
        <header className="camera-header">
          <span>Report this {targetType}</span>
          <button
            type="button"
            className="panel-close"
            onClick={onClose}
            aria-label="Close"
          >
            ×
          </button>
        </header>

        {done ? (
          <div className="report-message">
            <p>Thanks — your report was sent to the owner.</p>
            <div className="report-message-actions">
              <button type="button" className="auth-btn" onClick={onClose}>
                Close
              </button>
            </div>
          </div>
        ) : (
          <>
            <p className="camera-message">
              Tell the owner what is wrong. Reports are private.
            </p>
            <div className="reason-list">
              {REASONS.map((item) => (
                <label key={item.value} className="reason-item">
                  <input
                    type="radio"
                    name="report-reason"
                    value={item.value}
                    checked={reason === item.value}
                    disabled={busy}
                    onChange={() => setReason(item.value)}
                  />
                  {item.label}
                </label>
              ))}
            </div>

            <label className="report-field">
              <span>More detail (optional)</span>
              <textarea
                rows={3}
                maxLength={DETAIL_MAX}
                value={detail}
                disabled={busy}
                onChange={(event) => setDetail(event.target.value)}
              />
              <span className="report-count">
                {detail.length}/{DETAIL_MAX}
              </span>
            </label>

            {message && <p className="camera-error">{message}</p>}

            <div className="camera-actions">
              <button
                type="button"
                className="auth-btn"
                onClick={onClose}
                disabled={busy}
              >
                Cancel
              </button>
              <button
                type="button"
                className="auth-btn"
                onClick={submit}
                disabled={busy || !reason}
              >
                {busy ? "Sending…" : "Send report"}
              </button>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
