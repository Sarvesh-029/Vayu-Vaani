import { useEffect, useMemo, useRef, useState } from "react";
import { createTask, deleteTask, fetchTasks, updateTask } from "../api.js";
import { mergeCities } from "../cities.js";

const GROUPS = [
  { id: "overdue", label: "Overdue" },
  { id: "today", label: "Today" },
  { id: "upcoming", label: "Upcoming" },
  { id: "done", label: "Done" },
];

function getTodayInTimezone(timezone) {
  try {
    return new Intl.DateTimeFormat("en-CA", {
      timeZone: timezone || "Asia/Kolkata",
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).format(new Date());
  } catch {
    return new Date().toISOString().slice(0, 10);
  }
}

function formatTaskTime(timeStr) {
  if (!timeStr) {
    return "";
  }
  const [hStr, mStr] = timeStr.split(":");
  const hour = Number(hStr);
  const minute = Number(mStr);
  if (Number.isNaN(hour)) {
    return timeStr;
  }
  const suffix = hour < 12 ? "AM" : "PM";
  const h12 = hour % 12 || 12;
  return minute === 0 ? `${h12} ${suffix}` : `${h12}:${String(minute).padStart(2, "0")} ${suffix}`;
}

export default function PlannerView({ savedLocations }) {
  const cities = useMemo(() => mergeCities(savedLocations), [savedLocations]);
  const defaultCity = cities[0];

  const [tasks, setTasks] = useState([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [retryToken, setRetryToken] = useState(0);
  const requestIdRef = useRef(0);

  const [editingId, setEditingId] = useState(null);
  const [title, setTitle] = useState("");
  const [cityKey, setCityKey] = useState(() => defaultCity?.key || "");
  const [taskDate, setTaskDate] = useState(() => getTodayInTimezone(defaultCity?.timezone));
  const [taskTime, setTaskTime] = useState("");
  const [isOutdoor, setIsOutdoor] = useState(true);

  useEffect(() => {
    if (!cityKey && defaultCity) {
      setCityKey(defaultCity.key);
    }
  }, [cityKey, defaultCity]);

  useEffect(() => {
    const requestId = ++requestIdRef.current;
    const controller = new AbortController();
    setLoading(true);
    setError("");

    fetchTasks({ signal: controller.signal })
      .then((rows) => {
        if (requestIdRef.current !== requestId) {
          return;
        }
        setTasks(rows);
      })
      .catch((err) => {
        if (err?.name === "AbortError" || requestIdRef.current !== requestId) {
          return;
        }
        setError(err.message || "Could not load planner tasks.");
      })
      .finally(() => {
        if (requestIdRef.current === requestId) {
          setLoading(false);
        }
      });

    return () => {
      controller.abort();
    };
  }, [retryToken]);

  function resetForm() {
    setEditingId(null);
    setTitle("");
    const fallbackCity = cities[0];
    setCityKey(fallbackCity?.key || "");
    setTaskDate(getTodayInTimezone(fallbackCity?.timezone));
    setTaskTime("");
    setIsOutdoor(true);
  }

  function startEdit(task) {
    setEditingId(task.id);
    setTitle(task.title);
    setTaskDate(task.date);
    setTaskTime(task.time || "");
    setIsOutdoor(Boolean(task.is_outdoor));
    const matched = cities.find(
      (c) =>
        Math.abs(c.lat - task.lat) < 0.02 && Math.abs(c.lon - task.lon) < 0.02
    );
    setCityKey(matched?.key || cities[0]?.key || "");
  }

  async function handleSubmit(event) {
    event.preventDefault();
    const trimmed = title.trim();
    if (!trimmed || saving) {
      return;
    }
    const chosenCity = cities.find((c) => c.key === cityKey) || cities[0];
    if (!chosenCity) {
      return;
    }

    setSaving(true);
    setError("");
    const payload = {
      title: trimmed,
      date: taskDate,
      time: taskTime ? taskTime : null,
      location_name: chosenCity.name,
      lat: chosenCity.lat,
      lon: chosenCity.lon,
      timezone: chosenCity.timezone || "Asia/Kolkata",
      is_outdoor: isOutdoor,
    };

    try {
      if (editingId !== null) {
        const updated = await updateTask(editingId, {
          ...payload,
          clear_time: !taskTime,
        });
        setTasks((prev) => prev.map((t) => (t.id === editingId ? updated : t)));
      } else {
        const created = await createTask(payload);
        setTasks((prev) => [created, ...prev]);
      }
      resetForm();
    } catch (err) {
      setError(err.message || "Could not save task.");
    } finally {
      setSaving(false);
    }
  }

  async function handleToggleComplete(task) {
    setError("");
    try {
      const updated = await updateTask(task.id, { completed: !task.completed });
      setTasks((prev) => prev.map((t) => (t.id === task.id ? updated : t)));
    } catch (err) {
      setError(err.message || "Could not update task.");
    }
  }

  async function handleDelete(taskId) {
    setError("");
    try {
      await deleteTask(taskId);
      setTasks((prev) => prev.filter((t) => t.id !== taskId));
      if (editingId === taskId) {
        resetForm();
      }
    } catch (err) {
      setError(err.message || "Could not delete task.");
    }
  }

  const groupedTasks = useMemo(() => {
    const map = { overdue: [], today: [], upcoming: [], done: [] };
    for (const task of tasks) {
      const bucket = map[task.group] ? task.group : "upcoming";
      map[bucket].push(task);
    }
    return map;
  }, [tasks]);

  return (
    <div className="planner-view">
      <form className="planner-form" onSubmit={handleSubmit}>
        <div className="planner-form__row">
          <label htmlFor="planner-title" className="sr-only">
            Task title
          </label>
          <input
            id="planner-title"
            type="text"
            className="planner-input planner-input--title"
            placeholder="Add a task (e.g. Dry clothes, Evening run)…"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            disabled={saving}
            required
          />
        </div>

        <div className="planner-form__controls">
          <label className="planner-field">
            <span>Date</span>
            <input
              type="date"
              value={taskDate}
              onChange={(e) => setTaskDate(e.target.value)}
              disabled={saving}
              required
            />
          </label>

          <label className="planner-field">
            <span>Time (optional)</span>
            <input
              type="time"
              value={taskTime}
              onChange={(e) => setTaskTime(e.target.value)}
              disabled={saving}
            />
          </label>

          <label className="planner-field">
            <span>Location</span>
            <select
              value={cityKey}
              onChange={(e) => setCityKey(e.target.value)}
              disabled={saving}
            >
              {cities.map((c) => (
                <option key={c.key} value={c.key}>
                  {c.name}
                  {c.isSaved ? " (Saved)" : ""}
                </option>
              ))}
            </select>
          </label>

          <label className="planner-checkbox">
            <input
              type="checkbox"
              checked={isOutdoor}
              onChange={(e) => setIsOutdoor(e.target.checked)}
              disabled={saving}
            />
            <span>Outdoor</span>
          </label>

          <div className="planner-form__actions">
            {editingId !== null && (
              <button
                type="button"
                className="btn-secondary"
                onClick={resetForm}
                disabled={saving}
              >
                Cancel
              </button>
            )}
            <button
              type="submit"
              className="btn-primary"
              disabled={saving || !title.trim()}
            >
              {saving ? "Saving…" : editingId !== null ? "Update" : "Add Task"}
            </button>
          </div>
        </div>
      </form>

      {loading && (
        <div className="status-banner" role="status">
          Loading planner tasks…
        </div>
      )}

      {error && (
        <div className="error-banner dashboard-error" role="alert">
          <span>{error}</span>
          <button
            type="button"
            className="btn-secondary"
            onClick={() => setRetryToken((t) => t + 1)}
          >
            Retry
          </button>
        </div>
      )}

      <div className="planner-groups">
        {GROUPS.map((group) => {
          const items = groupedTasks[group.id] || [];
          return (
            <section
              key={group.id}
              className="planner-group"
              aria-labelledby={`group-${group.id}`}
            >
              <header className="planner-group__header">
                <h3 id={`group-${group.id}`} className="planner-group__title">
                  {group.label}
                </h3>
                <span className="planner-group__count">{items.length}</span>
              </header>

              {items.length === 0 ? (
                <p className="planner-group__empty">No {group.label.toLowerCase()} tasks.</p>
              ) : (
                <ul className="task-list">
                  {items.map((task) => (
                    <li
                      key={task.id}
                      className={`task-item ${task.completed ? "task-item--done" : ""}`}
                    >
                      <input
                        type="checkbox"
                        className="task-item__check"
                        checked={task.completed}
                        onChange={() => handleToggleComplete(task)}
                        aria-label={`Mark "${task.title}" as ${task.completed ? "open" : "done"}`}
                      />
                      <div className="task-item__body">
                        <div className="task-item__top">
                          <span className="task-item__title">{task.title}</span>
                          <span className="task-badge task-badge--type">
                            {task.is_outdoor ? "Outdoor" : "Indoor"}
                          </span>
                          {!task.completed && task.is_outdoor && task.weather && (
                            <span
                              className={`task-badge task-badge--${task.weather.status}`}
                            >
                              {task.weather.label}
                            </span>
                          )}
                        </div>
                        <div className="task-item__meta">
                          <span>
                            {task.date}
                            {task.time ? ` · ${formatTaskTime(task.time)}` : ""}
                          </span>
                          <span>{task.location_name}</span>
                          {!task.completed && task.is_outdoor && task.weather?.reason && (
                            <span className="task-item__reason">{task.weather.reason}</span>
                          )}
                        </div>
                      </div>
                      <div className="task-item__actions">
                        <button
                          type="button"
                          className="btn-ghost task-item__btn"
                          onClick={() => startEdit(task)}
                          aria-label={`Edit ${task.title}`}
                        >
                          Edit
                        </button>
                        <button
                          type="button"
                          className="location-item__delete"
                          onClick={() => handleDelete(task.id)}
                          aria-label={`Delete ${task.title}`}
                          title={`Delete ${task.title}`}
                        >
                          ✕
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          );
        })}
      </div>
    </div>
  );
}
