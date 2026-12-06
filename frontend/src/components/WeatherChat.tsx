import { useEffect, useRef, useState } from "react";
import type {
  Dispatch,
  FormEvent,
  KeyboardEvent,
  ReactNode,
  SetStateAction,
} from "react";
import { sendChatMessage } from "../api";
import type {
  ChatHistoryMessage,
  ChatSession,
  ChatUIMessage,
  SelectedLocation,
  StructuredAnalysis,
} from "../types";
import {
  AlertIcon,
  CheckIcon,
  InfoIcon,
  LeafIcon,
  MapPinIcon,
  PlaneIcon,
  RefreshIcon,
  SendIcon,
  ShieldIcon,
  SparklesIcon,
  TrophyIcon,
} from "./icons";

interface WeatherChatProps {
  location: SelectedLocation;
  session: ChatSession;
  onSessionChange: Dispatch<SetStateAction<ChatSession>>;
}

type CategoryId = "general" | "agriculture" | "travel" | "activities" | "risks";

interface Category {
  id: CategoryId;
  label: string;
  Icon: typeof SparklesIcon;
  questions: string[];
}

const CATEGORIES: Category[] = [
  {
    id: "general",
    label: "General",
    Icon: SparklesIcon,
    questions: [
      "What's the weather like right now?",
      "Will it rain tomorrow?",
      "What's the weekend forecast?",
      "How should I dress today?",
    ],
  },
  {
    id: "agriculture",
    label: "Agriculture",
    Icon: LeafIcon,
    questions: [
      "Can I grow rice in my area?",
      "Is this week suitable for sowing?",
      "Will rainfall be sufficient for my crop?",
      "Is it too cold for tomatoes this week?",
    ],
  },
  {
    id: "travel",
    label: "Travel",
    Icon: PlaneIcon,
    questions: [
      "Is it safe to travel for the next 3 days?",
      "Which day is best for travel?",
      "Should I postpone my trip?",
      "What should I pack for a weekend trip?",
    ],
  },
  {
    id: "activities",
    label: "Activities",
    Icon: TrophyIcon,
    questions: [
      "Is it a good day for a picnic?",
      "Can I go hiking this weekend?",
      "Is it okay to do construction tomorrow?",
      "Should I plan gardening today?",
    ],
  },
  {
    id: "risks",
    label: "Weather risks",
    Icon: ShieldIcon,
    questions: [
      "What are the weather risks this week?",
      "Any heat or wind hazards coming?",
      "Are there official weather alerts?",
      "Is frost likely this week?",
    ],
  },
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

function normaliseLevel(level: string): "high" | "moderate" | "low" | "info" {
  if (level === "high" || level === "moderate" || level === "low") return level;
  return "info";
}

function normaliseIntent(intent?: string): string {
  if (
    intent === "agriculture" ||
    intent === "travel" ||
    intent === "activity" ||
    intent === "weather_risk"
  ) {
    return intent;
  }
  return "general_weather";
}

interface StructuredPanelProps {
  structured: StructuredAnalysis;
  intent?: string;
  intentLabel?: string;
  degraded?: boolean;
  onFollowup: () => void;
}

function StructuredPanel({
  structured,
  intent,
  intentLabel,
  degraded,
  onFollowup,
}: StructuredPanelProps) {
  const hasLimits =
    Boolean(structured.data_scope) ||
    Boolean(structured.official_alerts) ||
    Boolean(structured.thresholds_note);

  return (
    <section className="structured-panel" aria-label="Structured weather assessment">
      <div className="structured-head">
        <span className={`intent-badge intent-badge--${normaliseIntent(intent)}`}>
          {intentLabel || "Weather assessment"}
        </span>
        {degraded && (
          <span
            className="degraded-badge"
            title="AI narration was unavailable; this is the grounded data-based assessment."
          >
            <AlertIcon size={13} />
            Data-only
          </span>
        )}
      </div>

      <div className="structured-block">
        <h4 className="structured-title">Assessment</h4>
        <p className="structured-assessment">
          {renderMessageText(structured.assessment)}
        </p>
      </div>

      {structured.evidence.length > 0 && (
        <div className="structured-block">
          <h4 className="structured-title">Forecast evidence</h4>
          <div className="structured-evidence">
            {structured.evidence.map((item, index) => (
              <div className="evidence-item" key={`${item.label}-${index}`}>
                <span className="evidence-label">{item.label}</span>
                <span className="evidence-value">{item.value}</span>
                {item.detail && (
                  <span className="evidence-detail">{item.detail}</span>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {structured.risks.length > 0 && (
        <div className="structured-block">
          <h4 className="structured-title">Risks &amp; limitations</h4>
          <ul className="structured-risks">
            {structured.risks.map((risk, index) => {
              const level = normaliseLevel(risk.level);
              return (
                <li className={`risk-item risk-item--${level}`} key={`${risk.title}-${index}`}>
                  <span className={`risk-badge risk-badge--${level}`}>{level}</span>
                  <div className="risk-body">
                    <span className="risk-title">{risk.title}</span>
                    {risk.detail && (
                      <span className="risk-detail">{risk.detail}</span>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      )}

      {structured.precautions.length > 0 && (
        <div className="structured-block">
          <h4 className="structured-title">Practical precautions</h4>
          <ul className="structured-precautions">
            {structured.precautions.map((precaution, index) => (
              <li className="precaution-item" key={index}>
                <CheckIcon size={15} />
                <span>{precaution}</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      {structured.followups.length > 0 && (
        <div className="structured-block">
          <h4 className="structured-title">To refine this assessment</h4>
          <div className="structured-followups">
            {structured.followups.map((question, index) => (
              <button
                key={index}
                type="button"
                className="followup-chip"
                onClick={onFollowup}
                title="Click to answer in the chat"
              >
                {question}
              </button>
            ))}
          </div>
        </div>
      )}

      {hasLimits && (
        <div className="structured-limits">
          {structured.data_scope && (
            <p className="limit-line">
              <InfoIcon size={13} />
              <span>{structured.data_scope}</span>
            </p>
          )}
          {structured.official_alerts && (
            <p className="limit-line">
              <InfoIcon size={13} />
              <span>{structured.official_alerts}</span>
            </p>
          )}
          {structured.thresholds_note && (
            <p className="limit-line">
              <InfoIcon size={13} />
              <span>{structured.thresholds_note}</span>
            </p>
          )}
        </div>
      )}
    </section>
  );
}

export function WeatherChat({
  location,
  session,
  onSessionChange,
}: WeatherChatProps) {
  const [input, setInput] = useState("");
  const [category, setCategory] = useState<CategoryId>("general");
  const messagesRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  const { messages, isLoading, error, lastFailed } = session;
  const activeCategory =
    CATEGORIES.find((item) => item.id === category) ?? CATEGORIES[0];

  useEffect(() => {
    const container = messagesRef.current;
    if (container) {
      container.scrollTop = container.scrollHeight;
    }
  }, [messages, isLoading, error]);

  const focusInput = () => {
    inputRef.current?.focus();
    inputRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  };

  const runRequest = async (text: string, history: ChatHistoryMessage[]) => {
    onSessionChange((prev) => ({ ...prev, isLoading: true, error: null }));
    try {
      const data = await sendChatMessage({
        message: text,
        location_name: location.displayName,
        latitude: location.latitude,
        longitude: location.longitude,
        history,
      });
      const assistantMessage: ChatUIMessage = {
        id: nextId(),
        role: "assistant",
        text: data.response,
        intent: data.intent,
        intentLabel: data.intent_label,
        structured: data.structured ?? null,
        degraded: data.degraded,
      };
      onSessionChange((prev) => ({
        ...prev,
        messages: [...prev.messages, assistantMessage],
        isLoading: false,
        error: null,
        lastFailed: null,
      }));
    } catch (err) {
      const message =
        err instanceof Error
          ? err.message
          : "The assistant couldn't respond. Please try again.";
      onSessionChange((prev) => ({
        ...prev,
        isLoading: false,
        error: message,
        lastFailed: text,
      }));
    }
  };

  const sendMessage = (raw: string) => {
    const text = raw.trim();
    if (!text || isLoading) return;

    const history: ChatHistoryMessage[] = messages.map((message) => ({
      role: message.role,
      content: message.text,
    }));

    onSessionChange((prev) => ({
      ...prev,
      messages: [...prev.messages, { id: nextId(), role: "user", text }],
      error: null,
    }));
    setInput("");
    void runRequest(text, history);
  };

  const retry = () => {
    if (!lastFailed || isLoading) return;
    const last = messages[messages.length - 1];
    const base =
      last && last.role === "user" && last.text === lastFailed
        ? messages.slice(0, -1)
        : messages;
    const history: ChatHistoryMessage[] = base.map((message) => ({
      role: message.role,
      content: message.text,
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
    onSessionChange({
      messages: [],
      isLoading: false,
      error: null,
      lastFailed: null,
    });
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
            <h2 className="chat-title">Weather decision assistant</h2>
            <p className="chat-subtitle">
              Crops, travel, outdoor plans and risk — grounded in live weather
            </p>
          </div>
          <div className="chat-location" title="Selected location">
            <MapPinIcon size={15} />
            <span>{location.name}</span>
          </div>
          {(messages.length > 0 || error) && (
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
                Hi! I&apos;m your weather decision assistant
              </h3>
              <p className="chat-empty-text">
                I can help with crops, travel, outdoor activities and weather risks
                for <strong>{location.displayName}</strong> using the live forecast.
                Pick a category or ask your own question:
              </p>

              <div
                className="chat-categories"
                role="group"
                aria-label="Question categories"
              >
                {CATEGORIES.map(({ id, label, Icon }) => (
                  <button
                    key={id}
                    type="button"
                    className={`chat-category${id === category ? " is-active" : ""}`}
                    aria-pressed={id === category}
                    onClick={() => setCategory(id)}
                  >
                    <Icon size={15} />
                    <span>{label}</span>
                  </button>
                ))}
              </div>

              <div className="chat-suggestions">
                {activeCategory.questions.map((question) => (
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

              {message.role === "user" ? (
                <div className="chat-bubble chat-bubble--user">
                  {renderMessageText(message.text)}
                </div>
              ) : (
                <div className="chat-assistant-content">
                  <div className="chat-bubble chat-bubble--assistant">
                    {renderMessageText(message.text)}
                  </div>
                  {message.structured && (
                    <StructuredPanel
                      structured={message.structured}
                      intent={message.intent}
                      intentLabel={message.intentLabel}
                      degraded={message.degraded}
                      onFollowup={focusInput}
                    />
                  )}
                </div>
              )}
            </div>
          ))}

          {isLoading && (
            <div className="chat-row chat-row--assistant">
              <span className="chat-bubble-avatar">
                <SparklesIcon size={16} />
              </span>
              <div className="chat-assistant-content">
                <div className="chat-bubble chat-bubble--assistant chat-typing">
                  <span />
                  <span />
                  <span />
                </div>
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
            ref={inputRef}
            className="chat-input"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={`Ask about weather, crops, travel or plans in ${location.name}…`}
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
