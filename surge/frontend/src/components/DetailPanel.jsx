import { useEffect, useState } from "react";
import { fetchIncident } from "../api.js";
import { GROUP_COLORS } from "../categories.js";

const EVENT_LABELS = {
  note: "Note",
  reported: "Reported",
  still_there: "Still there",
  fixed: "Marked fixed",
};

function peopleText(count) {
  return `${count} ${count === 1 ? "person" : "people"}`;
}

function timeAgo(iso) {
  const minutes = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 60000));
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} minute${minutes === 1 ? "" : "s"} ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours} hour${hours === 1 ? "" : "s"} ago`;
  const days = Math.round(hours / 24);
  if (days < 7) return `${days} day${days === 1 ? "" : "s"} ago`;
  return new Date(iso).toLocaleDateString();
}

function evidenceSentence(evidence) {
  const { counts } = evidence;
  const parts = [
    `${counts.reported} ${counts.reported === 1 ? "report" : "reports"}`,
    `${counts.still_there} ${counts.still_there === 1 ? "says" : "say"} still there`,
    `${counts.fixed} ${counts.fixed === 1 ? "says" : "say"} fixed`,
  ];
  return `Evidence: ${parts.join(", ")}.`;
}

const ARTICLE_EXCERPT = 280;

function ArticleEvent({ event }) {
  const [expanded, setExpanded] = useState(false);
  const text = event.note ?? "";
  const long = text.length > ARTICLE_EXCERPT;
  const shown = expanded || !long ? text : `${text.slice(0, ARTICLE_EXCERPT)}…`;

  return (
    <div className="article-event">
      <div className="article-head">
        <span className="article-badge">Article</span>
        {event.created_by_handle && (
          <span className="article-author">@{event.created_by_handle}</span>
        )}
      </div>
      {event.title && <p className="article-title">{event.title}</p>}
      {text && (
        <>
          <p className="article-text">{shown}</p>
          {long && (
            <button
              type="button"
              className="article-more"
              onClick={() => setExpanded((value) => !value)}
            >
              {expanded ? "Show less" : "Read more"}
            </button>
          )}
        </>
      )}
      {event.url && (
        <a
          className="article-link"
          href={event.url}
          target="_blank"
          rel="noopener noreferrer nofollow"
        >
          {event.url_domain ?? "Open link"} ↗
        </a>
      )}
    </div>
  );
}

export default function DetailPanel({
  incidentId,
  onClose,
  onSelectLinked,
  knownIncidents,
  categories,
  user,
  onAddEvidence,
  onAddArticle,
  refreshKey = 0,
}) {
  const [incident, setIncident] = useState(null);
  const [status, setStatus] = useState("loading");

  useEffect(() => {
    let active = true;
    setStatus("loading");
    setIncident(null);
    fetchIncident(incidentId)
      .then((data) => {
        if (!active) return;
        setIncident(data);
        setStatus("ready");
      })
      .catch(() => {
        if (active) setStatus("error");
      });
    return () => {
      active = false;
    };
  }, [incidentId, refreshKey]);

  const category = incident ? categories.get(incident.category) : null;
  const others = incident ? incident.group_size - 1 : 0;

  return (
    <aside className="panel">
      <header className="panel-header">
        <span className="panel-category">
          {category && (
            <span
              className="panel-dot"
              style={{ background: GROUP_COLORS[category.group] ?? "grey" }}
            />
          )}
          {category ? category.label : "Incident"}
        </span>
        <button className="panel-close" onClick={onClose} aria-label="Close">
          ×
        </button>
      </header>

      {status === "loading" && <p className="panel-muted">Loading…</p>}
      {status === "error" && (
        <p className="panel-error">Could not load this incident.</p>
      )}

      {status === "ready" && incident && (
        <>
          {incident.photo_url ? (
            <img
              className="panel-photo"
              src={`/api${incident.photo_url}`}
              alt={category ? category.label : "Reported photo"}
            />
          ) : (
            <div className="panel-photo panel-photo-empty">No photo</div>
          )}

          {incident.description && (
            <p className="panel-description">{incident.description}</p>
          )}
          <p className="panel-muted">
            {incident.created_by_handle
              ? `Reported by @${incident.created_by_handle}`
              : "Reported"}{" "}
            {new Date(incident.created_at).toLocaleString()}
          </p>

          {incident.evidence && (
            <section className="evidence-summary">
              <p className="evidence-line">{evidenceSentence(incident.evidence)}</p>
              <p className="evidence-people">
                {peopleText(incident.evidence.distinct_contributors)}
                {incident.evidence.last_evidence_at &&
                  ` · Last evidence ${timeAgo(incident.evidence.last_evidence_at)}`}
              </p>
              {incident.group_size > 1 && (
                <p className="evidence-group">
                  {peopleText(incident.evidence.group_distinct_contributors)} across{" "}
                  {incident.group_size} linked reports
                </p>
              )}
            </section>
          )}

          {user && onAddEvidence && (
            <button
              type="button"
              className="auth-btn evidence-add"
              onClick={() => onAddEvidence(incident)}
            >
              Add evidence
            </button>
          )}

          {user && onAddArticle && (
            <button
              type="button"
              className="auth-btn article-add"
              onClick={() => onAddArticle(incident)}
            >
              Add article
            </button>
          )}

          <ol className="timeline">
            {incident.events.map((event) => (
              <li key={event.id}>
                {event.type === "article" ? (
                  <ArticleEvent event={event} />
                ) : (
                  <div className="timeline-head">
                    {event.thumb_url && (
                      <a
                        className="timeline-photo-link"
                        href={`/api${event.photo_url}`}
                        target="_blank"
                        rel="noreferrer"
                        title="Open larger photo"
                      >
                        <img
                          className="timeline-photo"
                          src={`/api${event.thumb_url}`}
                          alt={EVENT_LABELS[event.type] ?? "Timeline photo"}
                        />
                      </a>
                    )}
                    <div>
                      <span className="timeline-type">
                        {EVENT_LABELS[event.type] ?? event.type}
                      </span>
                      {event.note && (
                        <span className="timeline-note"> — {event.note}</span>
                      )}
                      {event.distance_m != null && (
                        <div className="timeline-distance">
                          from about {Math.round(event.distance_m)} m away
                        </div>
                      )}
                    </div>
                  </div>
                )}
                <div className="timeline-time">
                  {new Date(event.created_at).toLocaleString()}
                  {event.type !== "article" &&
                    event.created_by_handle &&
                    ` · by @${event.created_by_handle}`}
                </div>
              </li>
            ))}
          </ol>

          {others > 0 && (
            <section className="linked">
              <p className="linked-summary">
                Linked with {others} other {others === 1 ? "report" : "reports"}
              </p>
              <ul className="linked-list">
                {incident.linked_incident_ids.map((id) => {
                  const known = knownIncidents?.get(id);
                  const linkedCategory = known
                    ? categories.get(known.category)
                    : null;
                  return (
                    <li key={id}>
                      <button
                        className="linked-item"
                        onClick={() => onSelectLinked(id)}
                      >
                        {linkedCategory && (
                          <span
                            className="panel-dot"
                            style={{
                              background:
                                GROUP_COLORS[linkedCategory.group] ?? "grey",
                            }}
                          />
                        )}
                        {linkedCategory ? linkedCategory.label : "Report"} #{id}
                      </button>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}
        </>
      )}
    </aside>
  );
}
