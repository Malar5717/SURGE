import { useEffect, useState } from "react";
import { fetchPublicConfig } from "../api.js";
import Footer from "./Footer.jsx";

export default function Rules() {
  const [contact, setContact] = useState("");

  useEffect(() => {
    fetchPublicConfig()
      .then((data) => setContact(data.grievance_contact ?? ""))
      .catch(() => {});
    if (window.location.hash.endsWith("/privacy")) {
      document.getElementById("privacy")?.scrollIntoView();
    }
  }, []);

  return (
    <div className="rules-page">
      <header className="rules-header">
        <a className="auth-btn auth-btn-plain" href="#">
          ← Back to map
        </a>
        <h1>Rules and privacy</h1>
      </header>

      <section className="rules-section">
        <h2>Community rules</h2>
        <ul>
          <li>Post only real problems you have seen yourself, with a photo you took.</li>
          <li>Be truthful and useful. Do not post fake or irrelevant reports.</li>
          <li>No abuse, threats, hate, sexual content or graphic violence.</li>
          <li>No personal information about anyone, including phone numbers, ID numbers or email addresses.</li>
          <li>No spam, advertisements or content that breaks the law.</li>
          <li>Reports and notes are public. Do not post anything you would not say in public.</li>
        </ul>
        <p>
          Content that breaks these rules can be removed by the owner, and an
          account can be suspended. If your account is suspended you can appeal
          using the grievance contact below.
        </p>
      </section>

      <section className="rules-section" id="privacy">
        <h2>Privacy</h2>
        <p>
          Your handle is public. We do not know your name. We keep limited
          technical logs (IP address and time of signup and login) and may share
          them if legally ordered. Text and photos you post may be checked by an
          automated moderation service.
        </p>
        <p>
          Photos are stored with Cloudflare, and the database is hosted with
          Neon. Faces in new photos are blurred automatically on a best-effort
          basis; small, side-on, masked or far-away faces can be missed. Photos
          taken in public can still show people.
        </p>
        <p>
          On an iPhone, tap Share, then <strong>Add to Home Screen</strong> to
          install the app.
        </p>
      </section>

      <section className="rules-section">
        <h2>Grievance contact</h2>
        <p>
          {contact
            ? `To appeal a suspension or raise a concern, contact ${contact}.`
            : "To appeal a suspension or raise a concern, contact the app owner."}
        </p>
      </section>

      <Footer />
    </div>
  );
}
