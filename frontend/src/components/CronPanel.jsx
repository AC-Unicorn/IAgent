import { useState, useEffect } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import "./CronPanel.css";

const API_BASE = "";

export default function CronPanel({ onClose }) {
  const [jobs, setJobs] = useState([]);
  const [prompt, setPrompt] = useState("");
  const [time, setTime] = useState("08:00");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    fetchJobs();
  }, []);

  async function fetchJobs() {
    const res = await fetch(`${API_BASE}/api/crons`);
    setJobs(await res.json());
  }

  async function createJob(e) {
    e.preventDefault();
    if (!prompt.trim()) return;
    setSaving(true);
    const [hour, minute] = time.split(":").map(Number);
    await fetch(`${API_BASE}/api/crons`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt: prompt.trim(), hour, minute }),
    });
    setPrompt("");
    setTime("08:00");
    await fetchJobs();
    setSaving(false);
  }

  async function deleteJob(id) {
    await fetch(`${API_BASE}/api/crons/${id}`, { method: "DELETE" });
    setJobs((prev) => prev.filter((j) => j.id !== id));
  }

  function formatTime(hour, minute) {
    return `${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")} daily`;
  }

  function formatDate(iso) {
    if (!iso) return "Never";
    return new Date(iso).toLocaleString();
  }

  return (
    <div className="cron-overlay" onClick={(e) => e.target === e.currentTarget && onClose()}>
      <div className="cron-panel">
        <div className="cron-header">
          <h2>Scheduled Jobs</h2>
          <button className="cron-close" onClick={onClose}>✕</button>
        </div>

        <form className="cron-form" onSubmit={createJob}>
          <textarea
            className="cron-prompt"
            placeholder="What should the agent do? e.g. What's the weather in NYC today?"
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            rows={2}
          />
          <div className="cron-form-row">
            <label className="cron-time-label">
              Run daily at
              <input
                type="time"
                className="cron-time-input"
                value={time}
                onChange={(e) => setTime(e.target.value)}
              />
            </label>
            <button className="cron-add-btn" type="submit" disabled={!prompt.trim() || saving}>
              {saving ? "Adding…" : "Add Job"}
            </button>
          </div>
        </form>

        <div className="cron-list">
          {jobs.length === 0 && (
            <div className="cron-empty">No scheduled jobs yet.</div>
          )}
          {jobs.map((job) => (
            <div key={job.id} className="cron-job">
              <div className="cron-job-header">
                <span className="cron-job-prompt">{job.prompt}</span>
                <button className="cron-delete-btn" onClick={() => deleteJob(job.id)}>Delete</button>
              </div>
              <div className="cron-job-meta">
                <span className="cron-badge">{formatTime(job.hour, job.minute)}</span>
                <span className="cron-last-run">Last run: {formatDate(job.last_run)}</span>
              </div>
              {job.last_result && (
                <div className="cron-result">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>{job.last_result}</ReactMarkdown>
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
