import { useState } from "react";
import "./App.css";
import { WeatherDashboard } from "./components/WeatherDashboard";
import { WeatherChat } from "./components/WeatherChat";
import { ChatIcon, CloudLogo, DashboardIcon } from "./components/icons";
import type { ChatSession, SelectedLocation } from "./types";

type Section = "dashboard" | "chat";

// Default starting location. This is a real place; all weather data is fetched
// live from the backend - nothing here is mocked. The user can search any city.
const DEFAULT_LOCATION: SelectedLocation = {
  name: "San Francisco",
  country: "United States",
  state: "California",
  latitude: 37.7749,
  longitude: -122.4194,
  displayName: "San Francisco, California, United States",
};

const EMPTY_CHAT_SESSION: ChatSession = {
  messages: [],
  isLoading: false,
  error: null,
  lastFailed: null,
};

function App() {
  const [activeSection, setActiveSection] = useState<Section>("dashboard");
  const [location, setLocation] = useState<SelectedLocation>(DEFAULT_LOCATION);
  // Chat state lives here (not inside WeatherChat) so switching between the
  // Dashboard and Chat does not unmount it and lose the conversation.
  const [chatSession, setChatSession] = useState<ChatSession>(EMPTY_CHAT_SESSION);

  return (
    <div className="app-shell">
      <div className="app-glow" aria-hidden="true" />

      <header className="app-header">
        <div className="brand">
          <span className="brand-mark">
            <CloudLogo size={30} />
          </span>
          <div className="brand-text">
            <h1 className="brand-title">WeatherGPT</h1>
            <p className="brand-tagline">Smart forecasts, powered by AI</p>
          </div>
        </div>

        <nav className="app-nav" aria-label="Primary">
          <button
            type="button"
            className={`nav-btn${activeSection === "dashboard" ? " is-active" : ""}`}
            aria-current={activeSection === "dashboard" ? "page" : undefined}
            onClick={() => setActiveSection("dashboard")}
          >
            <DashboardIcon size={18} />
            <span>Weather Dashboard</span>
          </button>
          <button
            type="button"
            className={`nav-btn${activeSection === "chat" ? " is-active" : ""}`}
            aria-current={activeSection === "chat" ? "page" : undefined}
            onClick={() => setActiveSection("chat")}
          >
            <ChatIcon size={18} />
            <span>AI Chat</span>
          </button>
        </nav>
      </header>

      <main className="app-main">
        {activeSection === "dashboard" ? (
          <WeatherDashboard location={location} onLocationChange={setLocation} />
        ) : (
          <WeatherChat
            location={location}
            session={chatSession}
            onSessionChange={setChatSession}
          />
        )}
      </main>

      <footer className="app-footer">
        Weather data by{" "}
        <a href="https://open-meteo.com" target="_blank" rel="noreferrer">
          Open-Meteo
        </a>{" "}
        &middot; AI assistant by Groq
      </footer>
    </div>
  );
}

export default App;
