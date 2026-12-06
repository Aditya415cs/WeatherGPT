// Shared types for WeatherGPT.
// These match the ACTUAL FastAPI backend response schema in backend/main.py.

/** A geocoding search result from GET /api/weather/search */
export interface SearchResult {
  name: string;
  city: string;
  state: string;
  country: string;
  latitude: number;
  longitude: number;
  display_name: string;
}

/** The location currently selected in the app (lives in App.tsx state). */
export interface SelectedLocation {
  name: string;
  country: string;
  state: string;
  latitude: number;
  longitude: number;
  /** Pre-formatted label such as "London, England, United Kingdom" */
  displayName: string;
}

/** Response from GET /api/weather/current */
export interface CurrentWeather {
  latitude: number;
  longitude: number;
  location: string;
  temperature: number | null;
  feels_like: number | null;
  condition: string;
  weathercode: number | null;
  is_day: number | null;
  humidity: number | null;
  wind_speed: number | null;
  visibility: number | null;
  uv_index: number | null;
  precipitation: number | null;
  sunrise: string | null;
  sunset: string | null;
  time: string | null;
}

/** One item in GET /api/weather/hourly -> forecast[] */
export interface HourlyItem {
  time: string;
  temperature: number | null;
  condition: string;
  weathercode: number | null;
  humidity: number | null;
  precipitation_chance: number | null;
}

/** Response from GET /api/weather/hourly */
export interface HourlyResponse {
  latitude: number;
  longitude: number;
  forecast: HourlyItem[];
}

/** One item in GET /api/weather/daily -> forecast[] */
export interface DailyItem {
  date: string;
  condition: string;
  weathercode: number | null;
  min_temp: number | null;
  max_temp: number | null;
  precipitation_chance: number | null;
}

/** Response from GET /api/weather/daily */
export interface DailyResponse {
  latitude: number;
  longitude: number;
  forecast: DailyItem[];
}

/** Chat history message sent to POST /api/chat */
export interface ChatHistoryMessage {
  role: "user" | "assistant";
  content: string;
}

export type ChatIntent =
  | "general_weather"
  | "agriculture"
  | "travel"
  | "activity"
  | "weather_risk";

/** One row of grounded forecast evidence returned by the backend. */
export interface EvidenceItem {
  label: string;
  value: string;
  detail: string;
}

/** One risk/limitation flagged by the backend's transparent screening rules. */
export interface RiskItem {
  level: "high" | "moderate" | "low" | "info" | string;
  title: string;
  detail: string;
}

/** A geocoded route endpoint or candidate. */
export interface RoutePlace {
  name: string;
  display_name: string;
  /** Null for an unresolved/missing endpoint; no coordinates are invented. */
  latitude: number | null;
  longitude: number | null;
  country: string;
  admin1: string;
}

/** One representative weather check along the road route. */
export interface RouteWaypoint {
  index: number;
  label: string;
  role: "origin" | "sample" | "destination" | string;
  latitude: number;
  longitude: number;
  distance_from_origin_km: number;
  arrival_local: string | null;
  weather_status:
    | "available"
    | "unavailable"
    | "outside_horizon"
    | "no_data"
    | "after_route_window"
    | string;
  condition: string | null;
  temperature: number | null;
  precipitation_probability: number | null;
  precipitation_mm: number | null;
  wind_speed: number | null;
  wind_gust: number | null;
  weathercode: number | null;
  risk_level: "high" | "moderate" | "low" | "info" | string;
  risk_titles: string[];
}

/** A leg between two sampled waypoints. */
export interface RouteSegment {
  index: number;
  start_label: string;
  end_label: string;
  distance_km: number;
  travel_minutes: number | null;
  start_local: string | null;
  end_local: string | null;
  weather_status: string;
  condition: string | null;
  risk_level: "high" | "moderate" | "low" | "info" | string;
  risk_titles: string[];
  evidence: EvidenceItem[];
}

/** A screened two-hour departure option. */
export interface DepartureWindow {
  label: string;
  departure_local: string;
  arrival_local: string | null;
  risk_level: "high" | "moderate" | "low" | "info" | string;
  risk_titles: string[];
  available: boolean;
  note: string;
}

/** A forecast-backed or unavailable comparison date. */
export interface RouteDateComparison {
  date: string;
  label: string;
  status: "forecast_backed" | "outside_horizon" | "no_data" | string;
  forecast_backed: boolean;
  risk_level: "high" | "moderate" | "low" | "info" | string;
  departure_local: string | null;
  arrival_local: string | null;
  summary: string;
  evidence: EvidenceItem[];
}

/** Additive road-travel section returned by POST /api/chat. */
export interface RoadRouteAnalysis {
  status: string;
  provider: string;
  origin: RoutePlace | null;
  destination: RoutePlace | null;
  origin_candidates: RoutePlace[];
  destination_candidates: RoutePlace[];
  vehicle: "car" | "motorcycle" | "bus" | "unspecified" | string;
  vehicle_label: string;
  vehicle_note: string;
  distance_km: number | null;
  duration_minutes: number | null;
  duration_is_estimate: boolean;
  route_geometry: number[][];
  waypoints: RouteWaypoint[];
  segments: RouteSegment[];
  departure_local: string | null;
  departure_assumption: string;
  arrival_local: string | null;
  suggested_window: DepartureWindow | null;
  departure_windows: DepartureWindow[];
  date_comparisons: RouteDateComparison[];
  sampled_waypoint_count: number;
  coverage_note: string;
  horizon_note: string;
  limitations: string[];
  forecast_horizon_days: number;
}

/** Structured decision-support sections from POST /api/chat. */
export interface StructuredAnalysis {
  assessment: string;
  evidence: EvidenceItem[];
  risks: RiskItem[];
  precautions: string[];
  missing_info: string[];
  followups: string[];
  data_scope: string;
  official_alerts: string;
  thresholds_note: string;
  route?: RoadRouteAnalysis | null;
}

/** Response from POST /api/chat. The original response/context fields remain. */
export interface ChatResponse {
  response: string;
  context: Record<string, unknown>;
  intent: ChatIntent | string;
  intent_label: string;
  confidence: number;
  structured: StructuredAnalysis | null;
  degraded: boolean;
  location?: {
    name?: string;
    latitude?: number;
    longitude?: number;
  };
  notes?: string[];
}

/** A rendered chat message (kept in App state so it survives tab switches). */
export interface ChatUIMessage {
  id: number;
  role: "user" | "assistant";
  text: string;
  intent?: ChatIntent | string;
  intentLabel?: string;
  structured?: StructuredAnalysis | null;
  degraded?: boolean;
}

/** Full chat session state, lifted to App so it survives unmounting. */
export interface ChatSession {
  messages: ChatUIMessage[];
  isLoading: boolean;
  error: string | null;
  lastFailed: string | null;
}
