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

/** Response from POST /api/chat */
export interface ChatResponse {
  response: string;
  context: Record<string, unknown>;
}
