import type {
  ChatHistoryMessage,
  ChatResponse,
  CurrentWeather,
  DailyResponse,
  HourlyResponse,
  SearchResult,
} from "./types";

// Backend base URL. Override with VITE_WEATHER_API_URL in frontend/.env
export const API_BASE_URL =
  import.meta.env.VITE_WEATHER_API_URL || "http://127.0.0.1:8000";

async function getJSON<T>(url: string, signal?: AbortSignal): Promise<T> {
  const res = await fetch(url, { signal });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (data && typeof data.detail === "string") detail = data.detail;
    } catch {
      /* ignore non-JSON error bodies */
    }
    throw new Error(detail);
  }
  return (await res.json()) as T;
}

export function searchLocations(
  query: string,
  signal?: AbortSignal
): Promise<{ query: string; results: SearchResult[] }> {
  const url = `${API_BASE_URL}/api/weather/search?q=${encodeURIComponent(query)}`;
  return getJSON(url, signal);
}

export function fetchCurrentWeather(
  lat: number,
  lon: number,
  name: string,
  signal?: AbortSignal
): Promise<CurrentWeather> {
  const params = new URLSearchParams({ lat: String(lat), lon: String(lon) });
  if (name) params.set("name", name);
  return getJSON(`${API_BASE_URL}/api/weather/current?${params.toString()}`, signal);
}

export function fetchHourly(
  lat: number,
  lon: number,
  hours = 12,
  signal?: AbortSignal
): Promise<HourlyResponse> {
  const params = new URLSearchParams({
    lat: String(lat),
    lon: String(lon),
    hours: String(hours),
  });
  return getJSON(`${API_BASE_URL}/api/weather/hourly?${params.toString()}`, signal);
}

export function fetchDaily(
  lat: number,
  lon: number,
  signal?: AbortSignal
): Promise<DailyResponse> {
  const params = new URLSearchParams({ lat: String(lat), lon: String(lon) });
  return getJSON(`${API_BASE_URL}/api/weather/daily?${params.toString()}`, signal);
}

export interface ChatRequestPayload {
  message: string;
  location_name: string;
  latitude: number;
  longitude: number;
  history: ChatHistoryMessage[];
  /** Optional road-travel slots; the backend also extracts these from text. */
  vehicle?: "car" | "motorcycle" | "bus";
  departure_time?: string;
  travel_dates?: string[];
}

export async function sendChatMessage(
  payload: ChatRequestPayload,
  signal?: AbortSignal
): Promise<ChatResponse> {
  const res = await fetch(`${API_BASE_URL}/api/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });

  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const data = await res.json();
      if (data && typeof data.detail === "string") detail = data.detail;
    } catch {
      /* ignore */
    }
    throw new Error(detail);
  }

  return (await res.json()) as ChatResponse;
}
