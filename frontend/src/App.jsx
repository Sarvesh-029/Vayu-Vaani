import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  deleteLocation,
  fetchChatHistory,
  fetchLocations,
  reverseGeocode,
  saveLocation,
  sendChatMessage,
} from "./api.js";
import { mergeCities } from "./cities.js";
import DashboardView from "./components/DashboardView.jsx";
import MapView from "./components/MapView.jsx";
import PlannerView from "./components/PlannerView.jsx";

const VIEW_TABS = [
  { id: "chat", label: "Chat" },
  { id: "dashboard", label: "Dashboard" },
  { id: "map", label: "Map" },
  { id: "planner", label: "Planner" },
];

const SESSION_STORAGE_KEY = "vayu_vaani_session_id";
const LANG_STORAGE_KEY = "vayu_vaani_voice_lang";
const LOCATION_PREF_KEY = "vayu_vaani_location_pref";
const SELECTED_CITY_STORAGE_KEY = "vayu_vaani_selected_city_key";

function formatCoordsLabel(lat, lon) {
  const latDir = lat >= 0 ? "N" : "S";
  const lonDir = lon >= 0 ? "E" : "W";
  return `${Math.abs(lat).toFixed(4)}° ${latDir}, ${Math.abs(lon).toFixed(4)}° ${lonDir}`;
}

const VOICE_LANGUAGES = [
  { code: "en-IN", label: "English (India)" },
  { code: "hi-IN", label: "हिन्दी (Hindi)" },
  { code: "mr-IN", label: "मराठी (Marathi)" },
];

const SAMPLE_PROMPTS = [
  "Will it rain in Pune tomorrow?",
  "Weekly forecast for Nashik",
  "आज मुंबई में हवा कैसी है?",
  "उद्या पुण्यात पाऊस पडेल का?",
];

function createSessionId() {
  if (typeof crypto !== "undefined" && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  return `sess-${Date.now()}`;
}

function getOrCreateSessionId() {
  const existing = localStorage.getItem(SESSION_STORAGE_KEY);
  if (existing) {
    return existing;
  }
  const fresh = createSessionId();
  localStorage.setItem(SESSION_STORAGE_KEY, fresh);
  return fresh;
}

function getSpeechRecognitionCtor() {
  if (typeof window === "undefined") {
    return null;
  }
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}

export default function App() {
  const [sessionId, setSessionId] = useState(getOrCreateSessionId);
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const [locations, setLocations] = useState([]);
  const [newLocationName, setNewLocationName] = useState("");
  const [locationLoading, setLocationLoading] = useState(false);
  const [locationError, setLocationError] = useState("");
  const [sidebarOpen, setSidebarOpen] = useState(false);

  const [voiceLang, setVoiceLang] = useState(
    () => localStorage.getItem(LANG_STORAGE_KEY) || "en-IN"
  );
  const [listening, setListening] = useState(false);
  const [speakingId, setSpeakingId] = useState(null);
  const [activeTab, setActiveTab] = useState("chat");
  const [selectedCityKey, setSelectedCityKey] = useState(
    () => localStorage.getItem(SELECTED_CITY_STORAGE_KEY) || ""
  );
  const [myLocation, setMyLocation] = useState(null);
  const [geoLoading, setGeoLoading] = useState(false);
  const [geoError, setGeoError] = useState("");

  const messagesEndRef = useRef(null);
  const recognitionRef = useRef(null);

  const sttSupported = Boolean(getSpeechRecognitionCtor());
  const ttsSupported = typeof window !== "undefined" && "speechSynthesis" in window;

  const cities = useMemo(() => mergeCities(locations), [locations]);

  const activeDefaultLocation = useMemo(() => {
    if (selectedCityKey === "my-location" && myLocation) {
      return {
        name: myLocation.name,
        lat: myLocation.lat,
        lon: myLocation.lon,
        timezone: "auto",
      };
    }
    if (selectedCityKey) {
      const city = cities.find((c) => c.key === selectedCityKey);
      if (city) {
        return {
          name: city.name,
          lat: city.lat,
          lon: city.lon,
          timezone: city.timezone || "Asia/Kolkata",
        };
      }
    }
    if (myLocation) {
      return {
        name: myLocation.name,
        lat: myLocation.lat,
        lon: myLocation.lon,
        timezone: "auto",
      };
    }
    return null;
  }, [selectedCityKey, myLocation, cities]);

  const handleSelectCityKey = useCallback((key) => {
    setSelectedCityKey(key);
    if (key) {
      localStorage.setItem(SELECTED_CITY_STORAGE_KEY, key);
      if (key !== "my-location") {
        localStorage.setItem(LOCATION_PREF_KEY, "city");
        setGeoError("");
      }
    } else {
      localStorage.removeItem(SELECTED_CITY_STORAGE_KEY);
    }
  }, []);

  const requestMyLocation = useCallback(() => {
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      setGeoError("Geolocation is not supported in this browser. Please pick a city.");
      localStorage.removeItem(LOCATION_PREF_KEY);
      setSelectedCityKey((prev) => (prev === "my-location" ? "" : prev));
      return;
    }

    setGeoLoading(true);
    setGeoError("");

    navigator.geolocation.getCurrentPosition(
      async (position) => {
        const { latitude, longitude, accuracy } = position.coords;
        const coordsLabel = formatCoordsLabel(latitude, longitude);
        let resolved = {
          lat: latitude,
          lon: longitude,
          accuracy: typeof accuracy === "number" ? accuracy : null,
          name: coordsLabel,
          state: "",
          country: "",
          displayName: coordsLabel,
          reverseFailed: false,
        };

        try {
          const geo = await reverseGeocode(latitude, longitude);
          if (geo?.name) {
            resolved = {
              ...resolved,
              name: geo.name,
              state: geo.state || "",
              country: geo.country || "",
              displayName: geo.display_name || geo.name,
              reverseFailed: false,
            };
          } else {
            resolved.reverseFailed = true;
          }
        } catch {
          resolved.reverseFailed = true;
        }

        setMyLocation(resolved);
        localStorage.setItem(LOCATION_PREF_KEY, "my-location");
        localStorage.setItem(SELECTED_CITY_STORAGE_KEY, "my-location");
        setSelectedCityKey("my-location");
        setGeoLoading(false);
      },
      (err) => {
        localStorage.removeItem(LOCATION_PREF_KEY);
        setSelectedCityKey((prev) => (prev === "my-location" ? "" : prev));
        localStorage.removeItem(SELECTED_CITY_STORAGE_KEY);

        if (err.code === 1) {
          setGeoError(
            "Location permission was denied. Please allow location access or pick a city."
          );
        } else if (err.code === 2) {
          setGeoError("Your location is currently unavailable. Please pick a city.");
        } else if (err.code === 3) {
          setGeoError("Location request timed out. Please try again or pick a city.");
        } else {
          setGeoError("Could not determine your location. Please pick a city.");
        }
        setGeoLoading(false);
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 }
    );
  }, []);

  useEffect(() => {
    if (localStorage.getItem(LOCATION_PREF_KEY) === "my-location") {
      requestMyLocation();
    }
  }, [requestMyLocation]);

  useEffect(() => {
    localStorage.setItem(LANG_STORAGE_KEY, voiceLang);
  }, [voiceLang]);

  useEffect(() => {
    fetchLocations()
      .then(setLocations)
      .catch((err) => setLocationError(err.message));
  }, []);

  useEffect(() => {
    fetchChatHistory(sessionId)
      .then((history) => {
        setMessages(
          history.map((item) => ({
            id: item.id,
            role: item.role,
            content: item.content,
            toolsUsed: item.tools_used || [],
            sources: item.sources || [],
            timestamp: item.timestamp || "",
          }))
        );
      })
      .catch(() => {
        // Keep empty chat if history cannot be loaded on initial boot.
      });
  }, [sessionId]);

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  useEffect(() => {
    return () => {
      recognitionRef.current?.stop();
      if (ttsSupported) {
        window.speechSynthesis.cancel();
      }
    };
  }, [ttsSupported]);

  async function submitQuestion(text) {
    const trimmed = text.trim();
    if (!trimmed || loading) {
      return;
    }

    setError("");
    setInput("");
    const userMsg = { id: `user-${Date.now()}`, role: "user", content: trimmed };
    setMessages((prev) => [...prev, userMsg]);
    setLoading(true);

    try {
      const data = await sendChatMessage(sessionId, trimmed, activeDefaultLocation);
      const assistantMsg = {
        id: `assistant-${Date.now()}`,
        role: "assistant",
        content: data.reply,
        toolsUsed: data.tools_used || [],
        sources: data.sources || [],
        timestamp: data.timestamp || "",
      };
      setMessages((prev) => [...prev, assistantMsg]);
    } catch (err) {
      setError(err.message || "Something went wrong while fetching weather data.");
    } finally {
      setLoading(false);
    }
  }

  function handleFormSubmit(event) {
    event.preventDefault();
    submitQuestion(input);
  }

  function handleNewChat() {
    const fresh = createSessionId();
    localStorage.setItem(SESSION_STORAGE_KEY, fresh);
    setSessionId(fresh);
    setMessages([]);
    setError("");
  }

  async function handleSaveLocation(event) {
    event.preventDefault();
    const trimmed = newLocationName.trim();
    if (!trimmed || locationLoading) {
      return;
    }
    setLocationError("");
    setLocationLoading(true);
    try {
      const created = await saveLocation(trimmed);
      setLocations((prev) => [created, ...prev]);
      setNewLocationName("");
    } catch (err) {
      setLocationError(err.message);
    } finally {
      setLocationLoading(false);
    }
  }

  async function handleDeleteLocation(id) {
    setLocationError("");
    try {
      await deleteLocation(id);
      setLocations((prev) => prev.filter((loc) => loc.id !== id));
    } catch (err) {
      setLocationError(err.message);
    }
  }

  function handleSelectLocation(loc) {
    setSidebarOpen(false);
    const key = `saved-${loc.id}`;
    handleSelectCityKey(key);
    if (activeTab === "chat") {
      submitQuestion(`What is the weather forecast and air quality in ${loc.name}?`);
    }
  }

  function handleToggleMic() {
    const SpeechRecognitionCtor = getSpeechRecognitionCtor();
    if (!SpeechRecognitionCtor) {
      setError("Voice input is not supported in this browser.");
      return;
    }

    if (listening) {
      recognitionRef.current?.stop();
      setListening(false);
      return;
    }

    setError("");
    const recognition = new SpeechRecognitionCtor();
    recognition.lang = voiceLang;
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;

    recognition.onresult = (event) => {
      const transcript = event.results?.[0]?.[0]?.transcript || "";
      if (transcript) {
        setInput((prev) => (prev ? `${prev} ${transcript}` : transcript));
      }
    };

    recognition.onerror = (event) => {
      if (event.error !== "aborted") {
        setError(`Microphone error: ${event.error}`);
      }
      setListening(false);
    };

    recognition.onend = () => {
      setListening(false);
    };

    recognitionRef.current = recognition;
    setListening(true);
    recognition.start();
  }

  function handleReadAloud(msg) {
    if (!ttsSupported) {
      setError("Text-to-speech is not supported in this browser.");
      return;
    }

    if (speakingId === msg.id) {
      window.speechSynthesis.cancel();
      setSpeakingId(null);
      return;
    }

    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(msg.content);
    const hasDevanagari = /[\u0900-\u097F]/.test(msg.content);
    utterance.lang = hasDevanagari && voiceLang === "en-IN" ? "hi-IN" : voiceLang;
    utterance.onend = () => setSpeakingId(null);
    utterance.onerror = () => setSpeakingId(null);

    setSpeakingId(msg.id);
    window.speechSynthesis.speak(utterance);
  }

  return (
    <div className="app-shell">
      <aside
        className={`sidebar ${sidebarOpen ? "sidebar--open" : ""}`}
        aria-label="Saved locations"
      >
        <div className="sidebar__header">
          <div>
            <h1 className="brand-title">Vayu-Vaani</h1>
            <p className="brand-subtitle">Grounded Weather Assistant</p>
          </div>
          <button
            type="button"
            className="btn-ghost mobile-only"
            onClick={() => setSidebarOpen(false)}
            aria-label="Close saved locations"
          >
            ✕
          </button>
        </div>

        <button type="button" className="btn-secondary new-chat-btn" onClick={handleNewChat}>
          + New Chat
        </button>

        <section className="saved-section">
          <h2 className="section-heading">Saved Locations</h2>
          <form className="location-form" onSubmit={handleSaveLocation}>
            <label htmlFor="new-location-input" className="sr-only">
              Add a city to saved locations
            </label>
            <input
              id="new-location-input"
              type="text"
              placeholder="Add city (e.g. Pune)"
              value={newLocationName}
              onChange={(e) => setNewLocationName(e.target.value)}
              disabled={locationLoading}
            />
            <button type="submit" className="btn-primary" disabled={locationLoading}>
              {locationLoading ? "..." : "Save"}
            </button>
          </form>

          {locationError && (
            <p className="inline-error" role="alert">
              {locationError}
            </p>
          )}

          {locations.length === 0 ? (
            <p className="empty-hint">No saved locations yet. Save a city for 1-click forecasts.</p>
          ) : (
            <ul className="location-list">
              {locations.map((loc) => (
                <li key={loc.id} className="location-item">
                  <button
                    type="button"
                    className="location-item__select"
                    onClick={() => handleSelectLocation(loc)}
                  >
                    <span className="location-item__name">{loc.name}</span>
                    <span className="location-item__meta">
                      {[loc.state, loc.country].filter(Boolean).join(", ")}
                    </span>
                  </button>
                  <button
                    type="button"
                    className="location-item__delete"
                    onClick={() => handleDeleteLocation(loc.id)}
                    aria-label={`Remove ${loc.name}`}
                    title={`Remove ${loc.name}`}
                  >
                    ✕
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      </aside>

      <main className="chat-main">
        <header className="chat-header">
          <button
            type="button"
            className="btn-ghost mobile-only"
            onClick={() => setSidebarOpen(true)}
            aria-label="Open saved locations"
          >
            ☰ Locations
          </button>

          <div className="view-tabs" role="tablist" aria-label="Views">
            {VIEW_TABS.map((tab) => (
              <button
                key={tab.id}
                type="button"
                role="tab"
                id={`tab-${tab.id}`}
                className="view-tab"
                aria-selected={activeTab === tab.id}
                onClick={() => setActiveTab(tab.id)}
              >
                {tab.label}
              </button>
            ))}
          </div>

          <div className="header-actions">
            <button
              type="button"
              className={`btn-location ${selectedCityKey === "my-location" && myLocation ? "btn-location--active" : ""}`}
              onClick={requestMyLocation}
              disabled={geoLoading}
              aria-label="Use my location"
            >
              {geoLoading
                ? "Locating…"
                : myLocation && selectedCityKey === "my-location"
                  ? `📍 ${myLocation.name}`
                  : "📍 Use my location"}
            </button>

            {activeTab === "chat" && (
              <div className="lang-picker">
                <label htmlFor="voice-lang-select" className="lang-picker__label">
                  Language / Voice:
                </label>
                <select
                  id="voice-lang-select"
                  className="lang-picker__select"
                  value={voiceLang}
                  onChange={(e) => setVoiceLang(e.target.value)}
                >
                  {VOICE_LANGUAGES.map((lang) => (
                    <option key={lang.code} value={lang.code}>
                      {lang.label}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>
        </header>

        {geoError && (
          <div className="error-banner geo-error-banner" role="alert">
            <span>{geoError}</span>
            <div className="geo-error-banner__actions">
              <label htmlFor="geo-fallback-city" className="sr-only">
                Pick a city
              </label>
              <select
                id="geo-fallback-city"
                className="city-selector__select"
                value={selectedCityKey}
                onChange={(e) => {
                  if (e.target.value) {
                    handleSelectCityKey(e.target.value);
                  }
                }}
              >
                <option value="">Pick a city…</option>
                {cities.map((city) => (
                  <option key={city.key} value={city.key}>
                    {city.name}
                    {city.state ? `, ${city.state}` : ""}
                  </option>
                ))}
              </select>
              <button
                type="button"
                className="btn-ghost"
                onClick={() => setGeoError("")}
                aria-label="Dismiss location error"
              >
                ✕
              </button>
            </div>
          </div>
        )}

        <div
          role="tabpanel"
          aria-labelledby="tab-chat"
          className="tab-panel"
          hidden={activeTab !== "chat"}
        >
          <section className="messages-container" aria-live="polite">
            {messages.length === 0 && (
              <div className="welcome-card">
                <h2>Ask about weather, rain, air quality, or past temperatures</h2>
                <p>
                  Every number is fetched live from Open-Meteo. Try a question in English, Hindi, or
                  Marathi:
                </p>
                <div className="prompt-chips">
                  {SAMPLE_PROMPTS.map((prompt) => (
                    <button
                      key={prompt}
                      type="button"
                      className="prompt-chip"
                      onClick={() => submitQuestion(prompt)}
                    >
                      {prompt}
                    </button>
                  ))}
                </div>
              </div>
            )}

            {messages.map((msg) => (
              <article
                key={msg.id}
                className={`message ${msg.role === "user" ? "message--user" : "message--assistant"}`}
              >
                <div className="message__bubble">
                  <p className="message__text">{msg.content}</p>

                  {msg.role === "assistant" && (
                    <footer className="message__meta">
                      <div className="message__meta-row">
                        {msg.toolsUsed?.length > 0 && (
                          <div className="tool-chips" aria-label="Tools used">
                            {msg.toolsUsed.map((tool, idx) => (
                              <span key={`${tool}-${idx}`} className="tool-chip">
                                {tool}
                              </span>
                            ))}
                          </div>
                        )}
                        {ttsSupported && (
                          <button
                            type="button"
                            className="btn-speak"
                            onClick={() => handleReadAloud(msg)}
                            aria-label={
                              speakingId === msg.id ? "Stop reading aloud" : "Read response aloud"
                            }
                          >
                            {speakingId === msg.id ? "⏹ Stop" : "🔊 Read aloud"}
                          </button>
                        )}
                      </div>
                      {(msg.sources?.length > 0 || msg.timestamp) && (
                        <p className="source-line">
                          {msg.sources?.length > 0 ? msg.sources.join(", ") : "Open-Meteo"}
                          {msg.timestamp ? ` · ${msg.timestamp}` : ""}
                        </p>
                      )}
                    </footer>
                  )}
                </div>
              </article>
            ))}

            {loading && (
              <div className="message message--assistant" role="status">
                <div className="message__bubble message__bubble--loading">
                  Fetching weather data…
                </div>
              </div>
            )}

            {error && (
              <div className="error-banner" role="alert">
                {error}
              </div>
            )}

            <div ref={messagesEndRef} />
          </section>

          <form className="chat-composer" onSubmit={handleFormSubmit}>
            <label htmlFor="chat-input" className="sr-only">
              Ask a weather question
            </label>
            <input
              id="chat-input"
              type="text"
              className="chat-composer__input"
              placeholder="Ask about rain, forecast, AQI, or past weather…"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              disabled={loading}
            />
            <button
              type="button"
              className={`btn-mic ${listening ? "btn-mic--active" : ""}`}
              onClick={handleToggleMic}
              disabled={loading || !sttSupported}
              aria-label={listening ? "Stop voice input" : "Start voice input"}
              title={
                sttSupported
                  ? listening
                    ? "Stop listening"
                    : `Speak (${voiceLang})`
                  : "Speech recognition unavailable in this browser"
              }
            >
              {listening ? "🎙 Listening…" : "🎙"}
            </button>
            <button
              type="submit"
              className="btn-primary chat-composer__send"
              disabled={loading || !input.trim()}
            >
              Send
            </button>
          </form>
        </div>

        <div
          role="tabpanel"
          aria-labelledby="tab-dashboard"
          className="tab-panel"
          hidden={activeTab !== "dashboard"}
        >
          <DashboardView
            savedLocations={locations}
            selectedCityKey={selectedCityKey}
            onSelectCityKey={handleSelectCityKey}
            myLocation={myLocation}
            onUseMyLocation={requestMyLocation}
            geoLoading={geoLoading}
            geoError={geoError}
          />
        </div>

        <div
          role="tabpanel"
          aria-labelledby="tab-map"
          className="tab-panel"
          hidden={activeTab !== "map"}
        >
          <MapView
            savedLocations={locations}
            isActive={activeTab === "map"}
            focusCityKey={selectedCityKey}
            myLocation={myLocation}
          />
        </div>

        <div
          role="tabpanel"
          aria-labelledby="tab-planner"
          className="tab-panel"
          hidden={activeTab !== "planner"}
        >
          <PlannerView savedLocations={locations} />
        </div>
      </main>
    </div>
  );
}
