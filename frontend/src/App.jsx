import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  deleteConversation,
  deleteLocation,
  fetchConversationDetail,
  fetchConversations,
  fetchLocations,
  renameConversation,
  reverseGeocode,
  saveLocation,
  sendChatMessage,
} from "./api.js";
import { mergeCities } from "./cities.js";
import DashboardView from "./components/DashboardView.jsx";
import MapView from "./components/MapView.jsx";
import PlannerView from "./components/PlannerView.jsx";
import Sidebar from "./components/Sidebar.jsx";
import WeatherCard from "./components/WeatherCard.jsx";

const VIEW_TABS = [
  { id: "chat", label: "Chat" },
  { id: "dashboard", label: "Dashboard" },
  { id: "map", label: "Map" },
  { id: "planner", label: "Planner" },
];

const ACTIVE_CONVO_STORAGE_KEY = "vayu_vaani_active_conversation_id";
const SIDEBAR_COLLAPSED_KEY = "vayu_vaani_sidebar_collapsed";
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

function getSpeechRecognitionCtor() {
  if (typeof window === "undefined") {
    return null;
  }
  return window.SpeechRecognition || window.webkitSpeechRecognition || null;
}

function mapApiMessages(apiMessages) {
  return (apiMessages || []).map((item) => ({
    id: item.id,
    role: item.role,
    content: item.content,
    weatherData: item.weather_data || null,
    toolsUsed: item.tools_used || [],
    sources: item.sources || [],
    timestamp: item.timestamp || "",
  }));
}

function friendlyErrorMessage(err) {
  const raw = err?.message || "";
  if (!raw || raw.includes("Failed to fetch")) {
    return "Unable to reach the weather server. Please check your connection and try again.";
  }
  return raw;
}

export default function App() {
  const [conversations, setConversations] = useState([]);
  const [conversationsLoading, setConversationsLoading] = useState(true);
  const [conversationsError, setConversationsError] = useState("");
  const [activeConversationId, setActiveConversationId] = useState(
    () => localStorage.getItem(ACTIVE_CONVO_STORAGE_KEY) || null
  );
  const [historyLoading, setHistoryLoading] = useState(false);

  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const [locations, setLocations] = useState([]);
  const [newLocationName, setNewLocationName] = useState("");
  const [locationLoading, setLocationLoading] = useState(false);
  const [locationError, setLocationError] = useState("");

  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(
    () => localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "true"
  );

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
  const composerRef = useRef(null);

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

  const setPersistedActiveConversation = useCallback((id) => {
    setActiveConversationId(id);
    if (id) {
      localStorage.setItem(ACTIVE_CONVO_STORAGE_KEY, id);
    } else {
      localStorage.removeItem(ACTIVE_CONVO_STORAGE_KEY);
    }
  }, []);

  const refreshConversations = useCallback(async () => {
    try {
      const list = await fetchConversations();
      setConversations(list);
      setConversationsError("");
      return list;
    } catch (err) {
      setConversationsError(friendlyErrorMessage(err));
      return null;
    }
  }, []);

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
    localStorage.setItem(SIDEBAR_COLLAPSED_KEY, String(sidebarCollapsed));
  }, [sidebarCollapsed]);

  useEffect(() => {
    fetchLocations()
      .then(setLocations)
      .catch((err) => setLocationError(friendlyErrorMessage(err)));
  }, []);

  useEffect(() => {
    let active = true;
    setConversationsLoading(true);
    fetchConversations()
      .then((list) => {
        if (!active) {
          return;
        }
        setConversations(list);
        setConversationsError("");
      })
      .catch((err) => {
        if (active) {
          setConversationsError(friendlyErrorMessage(err));
        }
      })
      .finally(() => {
        if (active) {
          setConversationsLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!activeConversationId) {
      setMessages([]);
      return undefined;
    }
    let active = true;
    setHistoryLoading(true);
    setError("");
    fetchConversationDetail(activeConversationId)
      .then((detail) => {
        if (!active) {
          return;
        }
        setMessages(mapApiMessages(detail.messages));
      })
      .catch((err) => {
        if (!active) {
          return;
        }
        if (err.message?.toLowerCase().includes("not found")) {
          setPersistedActiveConversation(null);
          setMessages([]);
        } else {
          setError(friendlyErrorMessage(err));
        }
      })
      .finally(() => {
        if (active) {
          setHistoryLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, [activeConversationId, setPersistedActiveConversation]);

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

  useEffect(() => {
    const el = composerRef.current;
    if (!el) {
      return;
    }
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 128)}px`;
  }, [input]);

  async function submitQuestion(text) {
    const trimmed = text.trim();
    if (!trimmed || loading) {
      return;
    }

    setError("");
    setInput("");
    const tempUserId = `user-${Date.now()}`;
    const userMsg = { id: tempUserId, role: "user", content: trimmed };
    setMessages((prev) => [...prev, userMsg]);
    setLoading(true);

    try {
      const data = await sendChatMessage(activeConversationId, trimmed, activeDefaultLocation);
      const assistantMsg = {
        id: `assistant-${Date.now()}`,
        role: "assistant",
        content: data.reply,
        weatherData: data.weather_data || null,
        toolsUsed: data.tools_used || [],
        sources: data.sources || [],
        timestamp: data.timestamp || "",
      };
      setMessages((prev) => [...prev, assistantMsg]);

      if (data.conversation_id && data.conversation_id !== activeConversationId) {
        setPersistedActiveConversation(data.conversation_id);
      }
      await refreshConversations();
    } catch (err) {
      setMessages((prev) => prev.filter((m) => m.id !== tempUserId));
      setInput(trimmed);
      setError(friendlyErrorMessage(err));
    } finally {
      setLoading(false);
    }
  }

  function handleFormSubmit(event) {
    event.preventDefault();
    submitQuestion(input);
  }

  function handleComposerKeyDown(event) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      submitQuestion(input);
    }
  }

  function handleNewChat() {
    setPersistedActiveConversation(null);
    setMessages([]);
    setError("");
    setActiveTab("chat");
  }

  function handleSelectConversation(id) {
    setPersistedActiveConversation(id);
    setActiveTab("chat");
    setError("");
  }

  async function handleRenameConversation(id, newTitle) {
    try {
      const updated = await renameConversation(id, newTitle);
      setConversations((prev) => prev.map((c) => (c.id === id ? updated : c)));
    } catch (err) {
      setConversationsError(friendlyErrorMessage(err));
    }
  }

  async function handleDeleteConversation(id) {
    try {
      await deleteConversation(id);
      setConversations((prev) => prev.filter((c) => c.id !== id));
      if (id === activeConversationId) {
        setPersistedActiveConversation(null);
        setMessages([]);
      }
    } catch (err) {
      setConversationsError(friendlyErrorMessage(err));
    }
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
      setLocationError(friendlyErrorMessage(err));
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
      setLocationError(friendlyErrorMessage(err));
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
      <Sidebar
        conversations={conversations}
        conversationsLoading={conversationsLoading}
        conversationsError={conversationsError}
        activeConversationId={activeConversationId}
        onNewChat={handleNewChat}
        onSelectConversation={handleSelectConversation}
        onRenameConversation={handleRenameConversation}
        onDeleteConversation={handleDeleteConversation}
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed((prev) => !prev)}
        mobileOpen={sidebarOpen}
        onCloseMobile={() => setSidebarOpen(false)}
        locations={locations}
        newLocationName={newLocationName}
        onNewLocationNameChange={setNewLocationName}
        onSaveLocation={handleSaveLocation}
        locationLoading={locationLoading}
        locationError={locationError}
        onSelectLocation={handleSelectLocation}
        onDeleteLocation={handleDeleteLocation}
      />

      <main className="chat-main">
        <header className="chat-header">
          <div className="chat-header__left">
            <button
              type="button"
              className="btn-ghost mobile-only"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open chat sidebar"
            >
              ☰ Chats
            </button>

            {sidebarCollapsed && (
              <button
                type="button"
                className="icon-btn desktop-only"
                onClick={() => setSidebarCollapsed(false)}
                aria-label="Expand sidebar"
                title="Expand sidebar"
              >
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                  <rect x="3" y="3" width="18" height="18" rx="2" />
                  <line x1="9" y1="3" x2="9" y2="21" />
                  <polyline points="14 9 17 12 14 15" />
                </svg>
              </button>
            )}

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
                  Voice:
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
            {historyLoading ? (
              <div className="chat-skeletons" aria-label="Loading conversation">
                <div className="skeleton skeleton--bubble-user" />
                <div className="skeleton skeleton--bubble-assistant" />
                <div className="skeleton skeleton--bubble-assistant skeleton--short" />
              </div>
            ) : messages.length === 0 ? (
              <div className="welcome-card">
                <div className="welcome-card__badge">Live Open-Meteo Data</div>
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
            ) : (
              messages.map((msg) => (
                <article
                  key={msg.id}
                  className={`message ${msg.role === "user" ? "message--user" : "message--assistant"}`}
                >
                  <div className="message__bubble">
                    {msg.role === "assistant" && msg.weatherData && (
                      <WeatherCard weatherData={msg.weatherData} />
                    )}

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
              ))
            )}

            {loading && (
              <div className="message message--assistant" role="status" aria-label="Assistant is typing">
                <div className="message__bubble message__bubble--loading">
                  <span className="typing-indicator" aria-hidden="true">
                    <span />
                    <span />
                    <span />
                  </span>
                  <span>Checking live weather…</span>
                </div>
              </div>
            )}

            {error && (
              <div className="error-banner error-banner--dismissible" role="alert">
                <span>{error}</span>
                <button
                  type="button"
                  className="btn-ghost btn-ghost--sm"
                  onClick={() => setError("")}
                  aria-label="Dismiss error"
                >
                  ✕
                </button>
              </div>
            )}

            <div ref={messagesEndRef} />
          </section>

          <form className="chat-composer" onSubmit={handleFormSubmit}>
            <label htmlFor="chat-input" className="sr-only">
              Ask a weather question
            </label>
            <textarea
              ref={composerRef}
              id="chat-input"
              rows={1}
              className="chat-composer__input"
              placeholder="Ask about rain, forecast, AQI, or past weather… (Enter to send, Shift+Enter for new line)"
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={handleComposerKeyDown}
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
