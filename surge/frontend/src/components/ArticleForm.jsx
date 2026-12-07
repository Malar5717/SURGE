import { useState } from "react";
import { createArticle } from "../api.js";

const TITLE_MAX = 120;
const BODY_MAX = 3000;
const URL_MAX = 500;

function reasonFrom(body) {
  if (!body) return null;
  if (typeof body.detail === "string") return body.detail;
  if (body.detail?.message) return body.detail.message;
  if (Array.isArray(body.detail) && body.detail[0]?.msg) {
    return body.detail[0].msg;
  }
  return null;
}

export default function ArticleForm({ incident, onClose, onAdded, onLogin }) {
  const [title, setTitle] = useState("");
  const [text, setText] = useState("");
  const [link, setLink] = useState("");
  const [message, setMessage] = useState("");
  const [needLogin, setNeedLogin] = useState(false);
  const [flagged, setFlagged] = useState(false);
  const [busy, setBusy] = useState(false);

  const canSubmit =
    title.trim().length > 0 && (text.trim().length > 0 || link.trim().length > 0);

  const submit = async () => {
    if (busy || !canSubmit) return;
    setBusy(true);
    setMessage("");
    setNeedLogin(false);
    setFlagged(false);

    const payload = { type: "article", title: title.trim() };
    if (text.trim()) payload.note = text.trim();
    if (link.trim()) payload.url = link.trim();

    try {
      const event = await createArticle(incident.id, payload);
      onAdded(event);
    } catch (error) {
      const reason = reasonFrom(error.body);
      setNeedLogin(false);
      setFlagged(error.body?.detail?.code === "content_flagged");
      if (error.status === 401) {
        setMessage("Please log in again to publish an article.");
        setNeedLogin(true);
      } else if (error.status === 404) {
        setMessage("This incident no longer exists.");
      } else if (error.status === 422) {
        setMessage(reason ?? "Some details could not be accepted.");
      } else if (error.status === 429) {
        setMessage(reason ?? "You have posted too many articles this hour.");
      } else {
        setMessage("Could not publish the article. Check the connection and try again.");
      }
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="camera-backdrop">
      <div className="report">
        <header className="camera-header">
          <span>Add article</span>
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
          Plain text only. Line breaks are kept; formatting and images are not.
          Your handle will be shown with the article.
        </p>

        <label className="report-field">
          <span>Title</span>
          <input
            type="text"
            maxLength={TITLE_MAX}
            value={title}
            disabled={busy}
            onChange={(event) => setTitle(event.target.value)}
          />
          <span className="report-count">
            {title.length}/{TITLE_MAX}
          </span>
        </label>

        <label className="report-field">
          <span>Text (optional if you add a link)</span>
          <textarea
            rows={7}
            maxLength={BODY_MAX}
            value={text}
            disabled={busy}
            onChange={(event) => setText(event.target.value)}
          />
          <span className="report-count">
            {text.length}/{BODY_MAX}
          </span>
        </label>

        <label className="report-field">
          <span>Link (optional, starts with http:// or https://)</span>
          <input
            type="url"
            maxLength={URL_MAX}
            placeholder="https://example.com/story"
            value={link}
            disabled={busy}
            onChange={(event) => setLink(event.target.value)}
          />
          <span className="report-count">
            {link.length}/{URL_MAX}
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
                  Edit article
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
            disabled={busy || !canSubmit}
          >
            {busy ? "Publishing…" : "Publish article"}
          </button>
        </div>
      </div>
    </div>
  );
}
