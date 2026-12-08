import { useEffect, useState } from "react";

export default function Footer() {
  const [prompt, setPrompt] = useState(null);
  const [installed, setInstalled] = useState(false);

  useEffect(() => {
    const onPrompt = (event) => {
      event.preventDefault();
      setPrompt(event);
    };
    const onInstalled = () => {
      setInstalled(true);
      setPrompt(null);
    };
    window.addEventListener("beforeinstallprompt", onPrompt);
    window.addEventListener("appinstalled", onInstalled);
    return () => {
      window.removeEventListener("beforeinstallprompt", onPrompt);
      window.removeEventListener("appinstalled", onInstalled);
    };
  }, []);

  const install = async () => {
    if (!prompt) return;
    prompt.prompt();
    await prompt.userChoice;
    setPrompt(null);
  };

  return (
    <footer className="site-footer">
      <a href="#/rules">Rules</a>
      <span>·</span>
      <a href="#/rules/privacy">Privacy</a>
      {prompt && !installed && (
        <>
          <span>·</span>
          <button type="button" onClick={install}>
            Install app
          </button>
        </>
      )}
    </footer>
  );
}
