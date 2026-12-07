import { useState } from "react";
import { createNote } from "../api.js";

const NOTE_MAX = 280;

function reasonFrom(body) {
  if (!body) return null;
  if (typeof body.detail === "string") return body.detail;
  if (body.detail?.message) return body.detail.message;
  if (Array.isArray(body.detail) && body.detail[0]?.msg) {
    return body.detail[0].msg;
  }
  return null;
}

export default function NoteForm({ incident, onClose, onAdded, onLogin }) {
  const [note, setNote] = useState("");
  const [message, setMessage] = useState("");
  const [needLogin, setNeedLogin] = useState(false);
  const [flagged, setFlagged] = useState(false);
  const [busy, setBusy] = useState(false);

  const submit = async () => {
    if (busy || !note.trim()) return;
    setBusy(true);
    setMessage("");
    setNeedLogin(false);
    setFlagged(false);

    try {
      const event = await createNote(incident.id, note.trim());
      onAdded(event);
    } catch (error) {
      const reason = reasonFrom(error.body);
      setNeedLogin(false);
      setFlagged(error.body?.detail?.code === "content_flagged");
      if (error.status === 401) {
        setMessage("Please log in again to add a note.");
        setNeedLogin(true);
      } else if (error.status === 404) {
        setMessage("This incident no longer exists.");
      } else if (error.status === 422) {
        setMessage(reason ?? "Some details could not be accepted.");
      } else if (error.status === 429) {
        setMessage(reason ?? "You have posted too many updates. Try again later.");
      } else {
        setMessage("Could not add the note. Check the connection and try again.");
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="camera-backdrop">
      <div className="report report-small">
        <header className="camera-header">
          <span>Add note</span>
          <button
            type="button"
            className="panel-close"
            onClick={onClose}
            aria-label="Close"
          >
            ×
          </button>
        </header>

        <p className="camera-message">
          A short update about this problem. Plain text only; your handle will be
          shown with it.
        </p>

        <label className="report-field">
          <span>Note</span>
          <textarea
            rows={4}
            maxLength={NOTE_MAX}
            value={note}
            disabled={busy}
            onChange={(event) => setNote(event.target.value)}
          />
          <span className="report-count">
            {note.length}/{NOTE_MAX}
          </span>
        </label>

        {message && (
          <div className={`report-message ${flagged ? "report-warning" : ""}`}>
            <p className="camera-error">{message}</p>
            <div className="report-message-actions">
              {flagged && (
                <button
                  type="button"
                  className="auth-btn"
                  onClick={() => {
                    setFlagged(false);
                    setMessage("");
                  }}
                >
                  Edit note
                </button>
              )}
              {needLogin && (
                <button type="button" className="auth-btn" onClick={onLogin}>
                  Log in
                </button>
              )}
            </div>
          </div>
        )}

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
            disabled={busy || !note.trim()}
          >
            {busy ? "Adding…" : "Add note"}
          </button>
        </div>
      </div>
    </div>
  );
}
