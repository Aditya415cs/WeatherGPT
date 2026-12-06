import { useEffect, useRef, useState } from "react";
import type { FormEvent, KeyboardEvent, ReactNode } from "react";
import { sendChatMessage } from "../api";
import type { ChatHistoryMessage, SelectedLocation } from "../types";
import {
  AlertIcon,
  MapPinIcon,
  RefreshIcon,
  SendIcon,
  SparklesIcon,
} from "./icons";

interface WeatherChatProps {
  location: SelectedLocation;
}

interface Message {
  id: number;
  role: "user" | "assistant";
  text: string;
}

const SUGGESTIONS = [
  "What's the weather like right now?",
  "Will it rain tomorrow?",
  "How should I dress today?",
  "What's the weekend forecast?",
];

let messageId = 0;
const nextId = () => ++messageId;

// Render a small subset of Markdown safely: **bold** and `code`.
function renderMessageText(text: string): ReactNode {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, index) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={index}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return <code key={index}>{part.slice(1, -1)}</code>;
    }
    return <span key={index}>{part}</span>;
  });
}

export function WeatherChat({ location }: WeatherChatProps) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [lastFailed, setLastFailed] = useState<string | null>(null);
  const messagesRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const container = messagesRef.current;
    if (container) {
      container.scrollTop = container.scrollHeight;
    }
  }, [messages, isLoading, error]);

  // Reset conversation when the selected location changes so answers stay
  // tied to the right place.
  useEffect(() => {
    setMessages([]);
    setError(null);
    setLastFailed(null);
  }, [location.latitude, location.longitude]);

  const runRequest = async (text: string, history: ChatHistoryMessage[]) => {
    setIsLoading(true);
    setError(null);
    try {
      const data = await sendChatMessage({
        message: text,
        location_name: location.displayName,
        latitude: location.latitude,
        longitude: location.longitude,
        history,
      });
      setMessages((prev) => [
        ...prev,
        { id: nextId(), role: "assistant", text: data.response },
      ]);
      setLastFailed(null);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "The assistant couldn't respond. Please try again."
      );
      setLastFailed(text);
    } finally {
      setIsLoading(false);
    }
  };

  const sendMessage = (raw: string) => {
    const text = raw.trim();
    if (!text || isLoading) return;

    const history: ChatHistoryMessage[] = messages.map((m) => ({
      role: m.role,
      content: m.text,
    }));

    setMessages((prev) => [...prev, { id: nextId(), role: "user", text }]);
    setInput("");
    void runRequest(text, history);
  };

  const retry = () => {
    if (!lastFailed || isLoading) return;
    const history: ChatHistoryMessage[] = messages.map((m) => ({
      role: m.role,
      content: m.text,
    }));
    void runRequest(lastFailed, history);
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    sendMessage(input);
  };

  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      sendMessage(input);
    }
  };

  const clearChat = () => {
    setMessages([]);
    setError(null);
    setLastFailed(null);
    setInput("");
  };

  return (
    <div className="chat-page">
      <div className="chat-shell">
        <header className="chat-header">
          <div className="chat-avatar">
            <SparklesIcon size={22} />
          </div>
          <div className="chat-heading">
            <h2 className="chat-title">AI Weather Assistant</h2>
            <p className="chat-subtitle">
              Ask anything about the weather — grounded in live data
            </p>
          </div>
          <div className="chat-location" title="Selected location">
            <MapPinIcon size={15} />
            <span>{location.name}</span>
          </div>
          {messages.length > 0 && (
            <button
              type="button"
              className="chat-clear"
              onClick={clearChat}
              disabled={isLoading}
            >
              New chat
            </button>
          )}
        </header>

        <div className="chat-messages" ref={messagesRef}>
          {messages.length === 0 && !isLoading && (
            <div className="chat-empty">
              <div className="chat-empty-icon">
                <SparklesIcon size={30} />
              </div>
              <h3 className="chat-empty-title">
                Hi! I’m your weather assistant
              </h3>
              <p className="chat-empty-text">
                I can answer questions about current conditions and the forecast
                for <strong>{location.displayName}</strong>. Try one of these:
              </p>
              <div className="chat-suggestions">
                {SUGGESTIONS.map((question) => (
                  <button
                    key={question}
                    type="button"
                    className="chat-suggestion"
                    onClick={() => sendMessage(question)}
                  >
                    {question}
                  </button>
                ))}
              </div>
            </div>
          )}

          {messages.map((message) => (
            <div
              key={message.id}
              className={`chat-row chat-row--${message.role}`}
            >
              {message.role === "assistant" && (
                <span className="chat-bubble-avatar">
                  <SparklesIcon size={16} />
                </span>
              )}
              <div className={`chat-bubble chat-bubble--${message.role}`}>
                {renderMessageText(message.text)}
              </div>
            </div>
          ))}

          {isLoading && (
            <div className="chat-row chat-row--assistant">
              <span className="chat-bubble-avatar">
                <SparklesIcon size={16} />
              </span>
              <div className="chat-bubble chat-bubble--assistant chat-typing">
                <span />
                <span />
                <span />
              </div>
            </div>
          )}

          {error && (
            <div className="chat-error" role="alert">
              <AlertIcon size={20} />
              <div className="chat-error-body">
                <p>{error}</p>
                {lastFailed && (
                  <button
                    type="button"
                    className="chat-retry"
                    onClick={retry}
                    disabled={isLoading}
                  >
                    <RefreshIcon size={15} />
                    Try again
                  </button>
                )}
              </div>
            </div>
          )}
        </div>

        <form className="chat-input-form" onSubmit={handleSubmit}>
          <textarea
            className="chat-input"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={`Ask about the weather in ${location.name}…`}
            rows={1}
            disabled={isLoading}
          />
          <button
            type="submit"
            className="chat-send"
            disabled={!input.trim() || isLoading}
            aria-label="Send message"
          >
            <SendIcon size={18} />
            <span>Send</span>
          </button>
        </form>
        <p className="chat-input-hint">
          Press <kbd>Enter</kbd> to send · <kbd>Shift</kbd> + <kbd>Enter</kbd> for
          a new line
        </p>
      </div>
    </div>
  );
}
