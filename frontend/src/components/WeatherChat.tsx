import { useState, useEffect, useCallback } from "react";

type Author = "user" | "assistant";

type Message = {
  id: number;
  author: Author;
  text: string;
};

interface ChatSuggestion {
  label: string;
  onClick: () => void;
}

const SUGGESTED_QUESTIONS: ChatSuggestion[] = [
  { label: "What's the weather like right now?", onClick: () => "current" },
  { label: "Will it rain tomorrow?", onClick: () => "rain_tomorrow" },
  { label: "How should I dress for today?", onClick: () => "dress_today" },
  { label: "What's the forecast for this weekend?", onClick: () => "weekend_forecast" },
  { label: "Any weather alerts I should know about?", onClick: () => "weather_alerts" },
];

interface ChatInputProps {
  value: string;
  onChange: (e: React.ChangeEvent<HTMLInputElement>) => void;
  onKeyDown: (e: React.KeyboardEvent<HTMLInputElement>) => void;
  disabled: boolean;
  placeholder: string;
}

interface ChatOutputProps {
  messages: Message[];
  onClear: () => void;
}

const API_BASE_URL = import.meta.env.VITE_WEATHER_API_URL || "http://127.0.0.1:8000";

export function WeatherChat() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [selectedLocation, setSelectedLocation] = useState<{
    name: string;
    latitude: number;
    longitude: number;
  } | null>(null);

  // Load selected location from dashboard via event listener or context
  // For now, we'll use the selected location state

  // Use effect to sync with dashboard location selection
  useEffect(() => {
    // Listen for location selection events from the dashboard
    const handleLocationSelect = (e: CustomEvent) => {
      const { name, latitude, longitude } = e.detail;
      setSelectedLocation({ name, latitude, longitude });
      // Clear chat when location changes?
      // Not automatically - maintain conversation history
    };

    window.addEventListener("locationSelected", handleLocationSelect);
    return () => window.removeEventListener("locationSelected", handleLocationSelect);
  }, []);

  // Send message to Groq backend
  const sendToGroq = useCallback(async (userMessage: string) => {
    if (!userMessage.trim()) return;

    setIsLoading(true);
    setError(null);

    try {
      const payload = {
        message: userMessage,
        location_name: selectedLocation?.name || "",
        latitude: selectedLocation?.latitude || 0,
        longitude: selectedLocation?.longitude || 0,
        history: messages.map((msg) => ({
          role: msg.author === "user" ? "user" : "assistant",
          content: msg.text,
        })),
      };

      const response = await fetch(`${API_BASE_URL}/api/chat`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify(payload),
        credentials: "include",
      });

      if (!response.ok) {
        const errorData = await response.json();
        throw new Error(errorData.detail || "Failed to get AI response");
      }

      const data = await response.json();

      // Add AI response to messages
      const assistantMessage: Message = {
        id: Date.now(),
        author: "assistant",
        text: data.response,
      };

      setMessages((prev) => [...prev, assistantMessage]);
    } catch (err: any) {
      console.error("Chat error:", err);
      setError(
        err.response?.status === 500
          ? "Groq API key not configured. Please check backend settings."
          : err.message || "Failed to get AI response. Please try again."
      );
    } finally {
      setIsLoading(false);
      setInput("");
    }
  }, [messages, selectedLocation]);

  // Handle sending a message
  const handleSend = useCallback(() => {
    if (!input.trim()) return;
    sendToGroq(input);
  }, [sendToGroq]);

  // Add a message to the conversation (called when receiving AI response)
  const addMessage = useCallback(
    (author: Author, text: string) => {
      setMessages((prev) => [...prev, { id: Date.now(), author, text }]);
    },
    []
  );

  // Handle suggested question click
  const handleSuggestionClick = useCallback(
    (topic: string) => {
      const topicMap: Record<string, string> = {
        current: "What's the weather like right now?",
        rain_tomorrow: "Will it rain tomorrow?",
        dress_today: "How should I dress for today?",
        weekend_forecast: "What's the forecast for this weekend?",
        weather_alerts: "Any weather alerts I should know about?",
      };
      const question = topicMap[topic];
      if (question && !input.trim()) {
        setInput(question);
        handleSend();
      }
    },
    [input, handleSend]
  );

  return (
    <section className="max-w-2xl mx-auto">
      <div className="bg-card border border-border rounded-2xl overflow-hidden h-full flex flex-col">
        {/* Chat header */}
        <header className="p-4 border-b border-border">
          <h3 className="text-lg font-bold text-text-h">
            AI Weather Assistant
          </h3>
          <p className="text-sm text-muted-foreground">
            {selectedLocation
              ? `Location: ${selectedLocation.name}`
              : "Ask about the weather"}
          </p>
        </header>

        {/* Messages area */}
        <div className="flex-1 p-4 overflow-y-auto">
          {messages.length === 0 && !isLoading && (
            <p className="text-center text-muted-foreground py-4">
              Start by asking a question below
            </p>
          )}

          {isLoading && (
            <div className="flex items-center justify-center py-8">
              <div className="spinner-border text-primary" role="status">
                <span className="visually-hidden">Thinking...</span>
              </div>
              <span className="text-muted-foreground ms-2">Thinking...</span>
            </div>
          )}

          {error && (
            <div className="p-3 mb-3 text-center text-red-600 rounded">
              <p>{error}</p>
            </div>
          )}

          {messages.map((msg) => (
            <div
              key={msg.id}
              className={
                msg.author === "user"
                  ? "justify-end"
                  : "justify-start"
              }
            >
              <div
                className={
                  msg.author === "user"
                    ? "bg-accent text-white rounded-xl px-4 py-2 max-w-[80%] mx-auto"
                    : "bg-background rounded-xl px-4 py-2 max-w-[80%] mx-auto ml-2"
                }
              >
                <p className="text-sm">{msg.text}</p>
              </div>
            </div>
          ))}
        </div>

        {/* Suggested questions */}
        <div className="p-4 border-t border-border">
          <p className="text-xs text-muted-foreground mb-1">Or ask quickly:</p>
          <div className="flex flex-wrap gap-2 justify-center">
            {SUGGESTED_QUESTIONS.map((suggestion) => (
              <button
                key={suggestion.label}
                className={
                  "bg-border text-text rounded-full px-4 py-1.5 text-sm hover:bg-accent transition-colors focus:outline-none focus:ring-2 focus:ring-accent focus:ring-offset-2"
                }
                onClick={() => handleSuggestionClick(suggestion.label)}
              >
                {suggestion.label}
              </button>
            ))}
          </div>
        </div>

        {/* Input area */}
        <div className="p-4 border-t border-border bg-background">
          <div className="flex gap-2">
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  if (e.shiftKey) {
                    // Shift+Enter: new line (just add \n to input)
                    setInput((prev) => prev + "\n");
                  } else {
                    // Enter: send
                    e.preventDefault();
                    handleSend();
                  }
                }
              }}
              placeholder="Ask about the weather..."
              className="flex-1 bg-border border rounded-l-lg padding py-2 px-3 focus:outline-none focus:border-acent"
              disabled={isLoading}
            />
            <button
              onClick={handleSend}
              className="bg-accent text-white text-sm font-medium rounded-r-lg px-4 py-2 hover:opacity-90 transition-opacity"
              disabled={!input.trim() || isLoading}
            >
              Send
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}