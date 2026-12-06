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
  DepartureWindow,
  RoadRouteAnalysis,
  RouteDateComparison,
  RoutePlace,
  RouteSegment,
  RouteWaypoint,
  SelectedLocation,
  StructuredAnalysis,
} from "../types";
import {
  AlertIcon,
  CarIcon,
  CheckIcon,
  InfoIcon,
  LeafIcon,
  MapPinIcon,
  PlaneIcon,
  RefreshIcon,
  RouteIcon,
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
      "Is it safe to drive from Bengaluru to Mysuru tomorrow?",
      "Compare tomorrow with the day after for my drive.",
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

// --- Road-travel presentation ----------------------------------------------

const ROUTE_RISK_COLORS: Record<string, string> = {
  high: "#fb7185",
  moderate: "#fbbf24",
  low: "#34d399",
  info: "#38bdf8",
};

function routeRiskColor(level: string): string {
  return ROUTE_RISK_COLORS[normaliseLevel(level)];
}

function formatRouteDateTime(value?: string | null): string {
  if (!value) return "—";
  const [datePart, timePart] = value.split("T");
  if (!datePart) return value;
  const parsed = new Date(`${datePart}T12:00:00`);
  const dateLabel = Number.isNaN(parsed.getTime())
    ? datePart
    : parsed.toLocaleDateString(undefined, {
        weekday: "short",
        month: "short",
        day: "numeric",
      });
  return timePart ? `${dateLabel} · ${timePart.slice(0, 5)}` : dateLabel;
}

function formatRouteDistance(value: number | null): string {
  if (value === null || !Number.isFinite(value)) return "—";
  return `${value < 10 ? value.toFixed(1).replace(/\.0$/, "") : Math.round(value)} km`;
}

function formatRouteDuration(minutes: number | null): string {
  if (minutes === null || !Number.isFinite(minutes)) return "—";
  const whole = Math.max(0, Math.round(minutes));
  const hours = Math.floor(whole / 60);
  const rest = whole % 60;
  if (!hours) return `${rest} min`;
  return rest ? `${hours} h ${rest} min` : `${hours} h`;
}

function routeStatusLabel(status: string): string {
  switch (status) {
    case "ok":
      return "Route ready";
    case "partial":
      return "Partial coverage";
    case "missing_places":
      return "Route details needed";
    case "ambiguous_origin":
    case "ambiguous_destination":
      return "Clarify place";
    case "routing_failed":
      return "Route unavailable";
    case "no_weather":
      return "Forecast unavailable";
    default:
      return "Route status";
  }
}

function placeName(place: RoutePlace | null, fallback: string): string {
  if (!place) return fallback;
  return place.display_name || place.name || fallback;
}

function RouteMap({ route }: { route: RoadRouteAnalysis }) {
  const geometry = route.route_geometry.filter(
    (point) =>
      Array.isArray(point) &&
      point.length >= 2 &&
      Number.isFinite(point[0]) &&
      Number.isFinite(point[1])
  );
  if (geometry.length < 2) return null;

  const width = 640;
  const height = 240;
  const padding = 30;
  const latitudes = geometry.map((point) => point[0]);
  const longitudes = geometry.map((point) => point[1]);
  const minLat = Math.min(...latitudes);
  const maxLat = Math.max(...latitudes);
  const minLon = Math.min(...longitudes);
  const maxLon = Math.max(...longitudes);
  const latSpan = maxLat - minLat;
  const lonSpan = maxLon - minLon;

  const project = (latitude: number, longitude: number): [number, number] => {
    const x =
      Math.abs(lonSpan) < 1e-9
        ? width / 2
        : padding + ((longitude - minLon) / lonSpan) * (width - padding * 2);
    const y =
      Math.abs(latSpan) < 1e-9
        ? height / 2
        : height -
          padding -
          ((latitude - minLat) / latSpan) * (height - padding * 2);
    return [x, y];
  };

  const pathPoints = geometry
    .map(([latitude, longitude]) => {
      const [x, y] = project(latitude, longitude);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");

  const originLabel = placeName(route.origin, "Origin");
  const destinationLabel = placeName(route.destination, "Destination");

  return (
    <div className="route-map">
      <svg
        className="route-map-svg"
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={`Sampled road route from ${originLabel} to ${destinationLabel}`}
      >
        <rect
          className="route-map-bg"
          x="0"
          y="0"
          width={width}
          height={height}
          rx="16"
        />
        <polyline className="route-map-path" points={pathPoints} />
        {route.waypoints.map((waypoint: RouteWaypoint) => {
          const [x, y] = project(waypoint.latitude, waypoint.longitude);
          const isOrigin = waypoint.role === "origin";
          const isDestination = waypoint.role === "destination";
          const color = isOrigin
            ? "#34d399"
            : isDestination
              ? "#60a5fa"
              : routeRiskColor(waypoint.risk_level);
          const condition =
            waypoint.weather_status === "available"
              ? waypoint.condition || "forecast available"
              : "forecast unavailable";
          return (
            <g className="route-map-marker" key={`${waypoint.index}-${waypoint.label}`}>
              <circle
                cx={x}
                cy={y}
                r={isOrigin || isDestination ? 6.2 : 4.6}
                fill={color}
                stroke="#f8fafc"
                strokeWidth={1.5}
              />
              <title>
                {`${waypoint.label}: ${condition}; ${waypoint.risk_level} screening risk`}
              </title>
            </g>
          );
        })}
      </svg>
      <div className="route-map-legend" aria-hidden="true">
        <span><i style={{ background: "#34d399" }} />Origin</span>
        <span><i style={{ background: "#60a5fa" }} />Destination</span>
        <span><i style={{ background: "#38bdf8" }} />Sampled point</span>
        <span className="route-map-legend-note">Point colour = screening level</span>
      </div>
    </div>
  );
}

function RoadTravelPanel({ route }: { route: RoadRouteAnalysis }) {
  const originName = placeName(route.origin, "Origin not set");
  const destinationName = placeName(route.destination, "Destination not set");
  const needsHelp = route.status !== "ok" && route.status !== "partial";
  const candidates = [...route.origin_candidates, ...route.destination_candidates];
  const showComparisons =
    route.date_comparisons.length > 1 ||
    route.date_comparisons.some((item) => !item.forecast_backed);
  const suggestedLabel = route.suggested_window?.label;
  const statusLevel = needsHelp ? "info" : route.status === "partial" ? "moderate" : "low";

  return (
    <div className="route-panel" aria-label="Road route and sampled weather">
      <div className="route-panel-head">
        <span className="route-panel-icon">
          <RouteIcon size={16} />
        </span>
        <span className="route-panel-title">Road route &amp; sampled weather</span>
        <span className={`risk-badge risk-badge--${statusLevel}`}>
          {routeStatusLabel(route.status)}
        </span>
      </div>

      <div className="route-endpoints">
        <span className="route-endpoint">
          <i className="route-endpoint-dot route-endpoint-dot--origin" />
          <span>{originName}</span>
        </span>
        <span className="route-arrow" aria-hidden="true">→</span>
        <span className="route-endpoint">
          <i className="route-endpoint-dot route-endpoint-dot--destination" />
          <span>{destinationName}</span>
        </span>
      </div>

      <div className="route-summary-grid">
        <div className="route-summary-item">
          <span>Vehicle</span>
          <strong>
            <CarIcon size={14} />
            {route.vehicle_label}
          </strong>
        </div>
        <div className="route-summary-item">
          <span>Route estimate</span>
          <strong>
            {formatRouteDistance(route.distance_km)} · ~
            {formatRouteDuration(route.duration_minutes)}
          </strong>
        </div>
        <div className="route-summary-item">
          <span>Departure</span>
          <strong>{formatRouteDateTime(route.departure_local)}</strong>
        </div>
        <div className="route-summary-item">
          <span>Lowest-risk window</span>
          <strong>
            {route.suggested_window
              ? `${route.suggested_window.label} · ${route.suggested_window.risk_level}`
              : "Not available"}
          </strong>
        </div>
      </div>

      <RouteMap route={route} />

      {needsHelp && (
        <div className="route-alert">
          <AlertIcon size={16} />
          <div>
            <strong>{routeStatusLabel(route.status)}.</strong>{" "}
            {route.limitations[0] || "Add the missing route details to continue."}
            {candidates.length > 0 && (
              <div className="route-candidates">
                <span>Candidates:</span>{" "}
                {candidates.map((candidate) => candidate.display_name).join(" · ")}
              </div>
            )}
          </div>
        </div>
      )}

      {route.departure_assumption && (
        <p className="route-note">
          <InfoIcon size={13} />
          <span>{route.departure_assumption}</span>
        </p>
      )}

      {route.coverage_note && (
        <p className="route-note">
          <InfoIcon size={13} />
          <span>{route.coverage_note}</span>
        </p>
      )}

      {showComparisons && (
        <div className="route-subsection">
          <h5 className="route-subtitle">Date comparison</h5>
          <div className="route-compare-list">
            {route.date_comparisons.map((item: RouteDateComparison) => {
              const level = normaliseLevel(item.risk_level);
              return (
                <div className="route-compare-row" key={`${item.date}-${item.status}`}>
                  <div className="route-compare-head">
                    <span className="route-compare-date">{item.label}</span>
                    <span
                      className={`risk-badge risk-badge--${
                        item.forecast_backed ? level : "info"
                      }`}
                    >
                      {item.forecast_backed
                        ? `${level} risk`
                        : item.status.replace(/_/g, " ")}
                    </span>
                  </div>
                  <p className="route-compare-summary">{item.summary}</p>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {route.departure_windows.length > 0 && (
        <div className="route-subsection">
          <h5 className="route-subtitle">Screened departure windows</h5>
          <div className="route-window-list">
            {route.departure_windows.map((window: DepartureWindow) => {
              const level = normaliseLevel(window.risk_level);
              const isSuggested = window.label === suggestedLabel;
              return (
                <div
                  className={`route-window${isSuggested ? " is-suggested" : ""}`}
                  key={window.label}
                >
                  <div className="route-window-head">
                    <span className="route-window-label">
                      {window.label}
                      {isSuggested && <em>lowest risk</em>}
                    </span>
                    <span className={`risk-badge risk-badge--${level}`}>{level}</span>
                  </div>
                  {window.risk_titles.length > 0 && (
                    <span className="route-window-detail">
                      {window.risk_titles.join(" · ")}
                    </span>
                  )}
                </div>
              );
            })}
          </div>
          <p className="route-window-footnote">
            Two-hour screening windows; displayed waypoint times use the first hour.
          </p>
        </div>
      )}

      {route.segments.length > 0 && (
        <div className="route-subsection">
          <h5 className="route-subtitle">Sampled route segments</h5>
          <div className="route-segment-list">
            {route.segments.map((segment: RouteSegment) => {
              const level = normaliseLevel(segment.risk_level);
              return (
                <div className="route-segment" key={segment.index}>
                  <div className="route-segment-head">
                    <span className="route-segment-title">
                      {segment.start_label} <span aria-hidden="true">→</span>{" "}
                      {segment.end_label}
                    </span>
                    <span className={`risk-badge risk-badge--${level}`}>{level}</span>
                  </div>
                  <div className="route-segment-meta">
                    {formatRouteDistance(segment.distance_km)} · ~
                    {formatRouteDuration(segment.travel_minutes)} ·{" "}
                    {formatRouteDateTime(segment.end_local)}
                  </div>
                  <div className="route-segment-detail">
                    {segment.weather_status === "available"
                      ? segment.condition || "Forecast available"
                      : "Forecast unavailable at this sampled point"}
                    {segment.risk_titles.length > 0 &&
                      ` · ${segment.risk_titles.join(" · ")}`}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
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

      {structured.route && <RoadTravelPanel route={structured.route} />}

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
