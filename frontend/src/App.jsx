import { useState } from "react";
import Chat from "./components/Chat";
import CronPanel from "./components/CronPanel";
import "./App.css";

export default function App() {
  const [showCrons, setShowCrons] = useState(false);

  return (
    <div className="app">
      <header className="app-header">
        <span className="app-title">Personal Agent</span>
        <button className="cron-toggle-btn" onClick={() => setShowCrons(true)}>
          Scheduled Jobs
        </button>
      </header>
      <Chat />
      {showCrons && <CronPanel onClose={() => setShowCrons(false)} />}
    </div>
  );
}
