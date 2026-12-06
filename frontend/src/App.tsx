import { useState } from "react"
import "./App.css"
import { WeatherDashboard } from "./components/WeatherDashboard"
import { WeatherChat } from "./components/WeatherChat"

function App() {
  const [showChat, setShowChat] = useState(false)

  return (
    <main className="min-h-screen bg-background">
      <div className="max-w-7xl mx-auto px-4 py-8">
        {/* Header/hero */}
        <header className="mb-8 animate-fade-in">
          <h1 className="text-4xl font-bold text-text-h mb-2">
            WeatherGPT
          </h1>
          <p className="text-xl text-muted-foreground">
            Smart weather insights and AI chat
          </p>
        </header>

        {/* Tabs navigation */}
        <div className="flex mb-6 justify-between rounded-xl border-border p-3">
          <button
            className={
              showChat
                ? "text-accent border-b-2 border-accent"
                : "text-text-h border-b-2 border-transparent hover:text-acent transition-colors"
            }
            onClick={() => setShowChat(false)}
          >
            Weather Dashboard
          </button>
          <button
            className={
              !showChat
                ? "text-text-h border-b-2 border-transparent"
                : "text-accent border-b-2 border-accent"
            }
            onClick={() => setShowChat(true)}
          >
            AI Chat
          </button>
        </div>

        {/* Main content area */}
        <div className="grid lg:grid-cols-12 gap-6">
          {/* Weather Dashboard (always visible, chat takes right on large screens) */}
          <div className="lg:col-span-9 animate-fade-in">
            <WeatherDashboard />
          </div>

          {/* AI Chat panel */}
          <div
            className={`lg:col-span-3 ${showChat ? "animate-fade-in" : "hidden"} flex flex-col`}
          >
            <WeatherChat />
          </div>
        </div>
      </div>
    </main>
  )
}

export default App