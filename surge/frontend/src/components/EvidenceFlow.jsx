import { useEffect, useState } from "react";
import { addEvidence } from "../api.js";
import CameraCapture from "./CameraCapture.jsx";
import useGps, {
  GOOD_ACCURACY_M,
  MAX_ACCURACY_M,
} from "../hooks/useGps.js";

const MAX_NOTE = 280;

function haversineM(lat1, lng1, lat2, lng2) {
  const earthRadius = 6371000;
  const toRadians = (degrees) => (degrees * Math.PI) / 180;
  const dLat = toRadians(lat2 - lat1);
  const dLng = toRadians(lng2 - lng1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRadians(lat1)) *
      Math.cos(toRadians(lat2)) *
      Math.sin(dLng / 2) ** 2;
  return 2 * earthRadius * Math.asin(Math.sqrt(a));
}

function reasonFrom(body) {
  if (!body) return null;
  if (typeof body.detail === "string") return body.detail;
  if (body.detail?.message) return body.detail.message;
  if (Array.isArray(body.detail) && body.detail[0]?.msg) {
    return body.detail[0].msg;
  }
  return null;
}

export default function EvidenceFlow({
  incident,
  category,
  onClose,
  onAdded,
  onLogin,
}) {
  const [photo, setPhoto] = useState(null);
  const [preview, setPreview] = useState("");
  const [step, setStep] = useState("camera");
  const [kind, setKind] = useState("still_there");
  const [note, setNote] = useState("");
  const [message, setMessage] = useState("");
  const [needLogin, setNeedLogin] = useState(false);
  const [flagged, setFlagged] = useState(false);
  const [busy, setBusy] = useState(false);

  const { position, geoError, allowWeak, ready } = useGps(step === "details");

  useEffect(() => {
    if (!preview) return undefined;
    return () => URL.revokeObjectURL(preview);
  }, [preview]);

  const acceptPhoto = (next) => {
    setPhoto(next);
    setPreview(URL.createObjectURL(next.blob));
    setFlagged(false);
    setMessage("");
    setStep("details");
  };

  const retake = () => {
    setFlagged(false);
    setMessage("");
    setPhoto(null);
    setPreview("");
    setStep("camera");
  };

  const radius = category?.radius_m ?? 30;
  const allowed = position
    ? Math.min(radius + position.accuracy, radius * 2)
    : radius;
  const away =
    position !== null
      ? haversineM(position.lat, position.lng, incident.lat, incident.lng)
      : null;
  const nearEnough = away !== null && away <= allowed;

  const fail = (error) => {
    setNeedLogin(false);
    setFlagged(error.body?.detail?.code === "content_flagged");
    const reason = reasonFrom(error.body);
    if (error.status === 401) {
      setMessage("Please log in again to add evidence.");
      setNeedLogin(true);
    } else if (error.status === 409) {
      setMessage("That photo has already been used.");
    } else if (error.status === 422) {
      setMessage(reason ?? "Some details could not be accepted.");
    } else if (error.status === 429) {
      setMessage(reason ?? "You have reached the evidence limit. Try again later.");
    } else if (error.status === 413) {
      setMessage("That photo is too large.");
    } else {
      setMessage("Could not add evidence. Check the connection and try again.");
    }
  };

  const submit = async () => {
    if (busy || !photo || !position || !ready || !nearEnough) return;
    setBusy(true);
    setMessage("");
    setNeedLogin(false);
    setFlagged(false);

    const form = new FormData();
    form.append("photo", photo.blob, "photo.jpg");
    form.append("type", kind);
    form.append("lat", position.lat.toFixed(6));
    form.append("lng", position.lng.toFixed(6));
    form.append("accuracy_m", position.accuracy.toFixed(1));
    form.append("captured_at", photo.capturedAt.toISOString());
    if (note.trim()) form.append("note", note.trim());

    try {
      const event = await addEvidence(incident.id, form);
      onAdded(event);
    } catch (error) {
      fail(error);
    } finally {
      setBusy(false);
    }
  };

  if (step === "camera") {
    return <CameraCapture onAccept={acceptPhoto} onClose={onClose} />;
  }

  let locationText = "Finding your location…";
  let locationClass = "camera-message";
  if (geoError) {
    locationText = geoError;
    locationClass = "camera-error";
  } else if (position) {
    const metres = Math.round(position.accuracy);
    if (position.accuracy <= GOOD_ACCURACY_M) {
      locationText = `Location good: about ${metres} m.`;
    } else if (!allowWeak) {
      locationText = `Waiting for a better signal: about ${metres} m (aim for ${GOOD_ACCURACY_M} m).`;
    } else if (position.accuracy <= MAX_ACCURACY_M) {
      locationText = `Using a rough location: about ${metres} m. Move somewhere open for a better one.`;
    } else {
      locationText = `Location is too rough: about ${metres} m. Move somewhere open and wait.`;
      locationClass = "camera-error";
    }
  }

  let distanceText = "";
  let distanceClass = "camera-message";
  if (away !== null) {
    const metres = Math.round(away);
    const limit = Math.round(allowed);
    if (nearEnough) {
      distanceText = `You are ${metres} m away, within the ${limit} m limit.`;
    } else {
      distanceText = `You are ${metres} m away; you need to be within ${limit} m.`;
      distanceClass = "camera-error";
    }
  }

  return (
    <div className="camera-backdrop">
      <div className="report">
        <header className="camera-header">
          <span>Add evidence</span>
          <button
            type="button"
            className="panel-close"
            onClick={onClose}
            aria-label="Close"
          >
            ×
          </button>
        </header>

        {preview && (
          <img className="report-photo" src={preview} alt="Your photo" />
        )}

        <p className={locationClass}>{locationText}</p>
        {distanceText && <p className={distanceClass}>{distanceText}</p>}

        <div className="report-field">
          <span>What did you see?</span>
          <div className="evidence-choice">
            <button
              type="button"
              className={`evidence-type ${kind === "still_there" ? "evidence-type-on" : ""}`}
              onClick={() => setKind("still_there")}
              disabled={busy}
            >
              Still there
            </button>
            <button
              type="button"
              className={`evidence-type ${kind === "fixed" ? "evidence-type-on" : ""}`}
              onClick={() => setKind("fixed")}
              disabled={busy}
            >
              Fixed
            </button>
          </div>
        </div>

        <label className="report-field">
          <span>Note (optional)</span>
          <textarea
            rows={3}
            maxLength={MAX_NOTE}
            value={note}
            disabled={busy}
            onChange={(event) => setNote(event.target.value)}
          />
          <span className="report-count">
            {note.length}/{MAX_NOTE}
          </span>
        </label>

        {message && (
          <div className={`report-message ${flagged ? "report-warning" : ""}`}>
            <p className="camera-error">{message}</p>
            <div className="report-message-actions">
              {flagged && (
                <>
                  <button type="button" className="auth-btn" onClick={retake}>
                    Retake photo
                  </button>
                  <button
                    type="button"
                    className="auth-btn auth-btn-plain"
                    onClick={() => {
                      setFlagged(false);
                      setMessage("");
                    }}
                  >
                    Edit details
                  </button>
                </>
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
            disabled={busy || !ready || !nearEnough}
          >
            {busy ? "Adding…" : "Add evidence"}
          </button>
        </div>
      </div>
    </div>
  );
}
