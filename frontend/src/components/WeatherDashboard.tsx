import { useState, useEffect } from "react";
import type { WeatherCondition } from "../mockWeatherData";

// API base URL - configured via VITE_WEATHER_API_URL env var
// Defaults to localhost for development
const API_BASE_URL = import.meta.env.VITE_WEATHER_API_URL || "http://127.0.0.1:8000";

const conditionLabels: Record<WeatherCondition, string> = {
  "clear sky": "Clear",
  "partly cloudy": "Partly Cloudy",
  "overcast": "Overcast",
  "rain": "Rain",
  "light rain": "Light Rain",
  "snow": "Snow",
  "mist": "Mist",
  "fog": "Fog",
};

const conditionColors: Record<string, string> = {
  "Clear": "from-blue-500 to-cyan-400",
  "Partly Cloudy": "from-slate-400 to-slate-300",
  "Overcast": "from-slate-500 to-slate-400",
  "Rain": "from-blue-400 to-cyan-300",
  "Light Rain": "from-blue-300 to-cyan-200",
  "Snow": "from-blue-200 to-indigo-300",
  "Mist": "from-slate-300 to-slate-200",
  "Fog": "from-slate-400 to-slate-300",
};

export interface SearchResult {
  name: string;
  city: string;
  state: string;
  country: string;
  latitude: number;
  longitude: number;
  display_name: string;
}

export interface CurrentWeatherData {
  location: string;
  temperature: number | null;
  condition: string;
  feels_like: number | null;
  humidity: number | null;
  wind_speed: number | null;
  visibility: number | null;
  uv_index: number | null;
  precipitation: number | null;
  sunrise: string | null;
  sunset: string | null;
}

export interface HourlyForecastItem {
  time: string;
  temperature: number | null;
  condition: string;
  humidity: number | null;
  precipitation_chance: number | null;
}

export interface DailyForecastItem {
  date: string;
  day_of_week: string;
  condition: string;
  min_temp: number | null;
  max_temp: number | null;
  precipitation_chance: number | null;
}

export function WeatherDashboard() {
  const [currentWeather, setCurrentWeather] = useState<CurrentWeatherData | null>(null);
  const [hourlyForecast, setHourlyForecast] = useState<HourlyForecastItem[]>([]);
  const [dailyForecast, setDailyForecast] = useState<DailyForecastItem[]>([]);
  const [searchResults, setSearchResults] = useState<SearchResult[]>([]);
  const [searchQuery, setSearchQuery] = useState("");
  const [isSearching, setIsSearching] = useState(false);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedLocation, setSelectedLocation] = useState<SearchResult | null>(null);

  // Fetch weather data for a location
  const loadWeather = async (lat: number, lon: number) => {
    setIsLoading(true);
    setError(null);

    try {
      // Fetch current weather, hourly, and daily in parallel
      const [
        currentResp,
        hourlyResp,
        dailyResp,
      ] = await Promise.all([
        fetch(`${API_BASE_URL}/api/weather/current?lat=${lat}&lon=${lon}`).then((r) => r.json()),
        fetch(`${API_BASE_URL}/api/weather/hourly?lat=${lat}&lon=${lon}&hours=12`).then((r) => r.json()),
        fetch(`${API_BASE_URL}/api/weather/daily?lat=${lat}&lon=${lon}`).then((r) => r.json()),
      ]);

      setCurrentWeather({
        location: currentResp.location || "Selected location",
        temperature: currentResp.temperature ?? null,
        condition: currentResp.condition || "Unknown",
        feels_like: currentResp.feels_like ?? null,
        humidity: currentResp.humidity ?? null,
        wind_speed: currentResp.wind_speed ?? null,
        visibility: currentResp.visibility ?? null,
        uv_index: currentResp.uv_index ?? null,
        precipitation: currentResp.precipitation ?? null,
        sunrise: currentResp.sunrise ?? null,
        sunset: currentResp.sunset ?? null,
      });

      setHourlyForecast(
        hourlyResp.forecast?.map((h: any) => ({
          time: h.time || "N/A",
          temperature: h.temperature ?? null,
          condition: h.condition || "Unknown",
          humidity: h.humidity ?? null,
          precipitation_chance: h.precipitation_chance ?? null,
        })) || []
      );

      setDailyForecast(
        dailyResp.forecast?.map((d: any) => ({
          date: d.date || "N/A",
          day_of_week: d.day_of_week || "N/A",
          condition: d.condition || "Unknown",
          min_temp: d.min_temp ?? null,
          max_temp: d.max_temp ?? null,
          precipitation_chance: d.precipitation_chance ?? null,
        })) || []
      );

      // auto-select the first search result when we have coordinates
      if (!selectedLocation && lat && lon) {
        setSelectedLocation({
          name: "",
          city: "",
          state: "",
          country: "",
          latitude: lat,
          longitude: lon,
          display_name: `Location at ${lat}, ${lon}`,
        });
      }

    } catch (err: any) {
      console.error("Weather fetch error:", err);
      setError(
        err instanceof HTTPException
          ? err.detail
          : "Failed to fetch weather data. Please try again."
      );
    } finally {
      setIsLoading(false);
    }
  };

  // Handle location search
  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!searchQuery.trim() || searchQuery.trim().length < 2) return;

    setIsSearching(true);
    setError(null);

    try {
      const response = await fetch(
        `${API_BASE_URL}/api/weather/search?q=${encodeURIComponent(searchQuery.trim())}`
      );
      const data = await response.json();

      if (!data.results?.length) {
        setSearchResults([]);
        setError("Location not found. Please try a different city name.");
        return;
      }

      setSearchResults(data.results);
    } catch (err) {
      console.error("Search error:", err);
      setError("Failed to search location. Please try again.");
      setSearchResults([]);
    } finally {
      setIsSearching(false);
    }
  };

  // Handle selecting a search result
  const selectLocation = (loc: SearchResult) => {
    setSelectedLocation(loc);
    setSearchQuery(loc.display_name || "");
    setSearchResults([]);
    loadWeather(loc.latitude, loc.longitude);
  };

  // Reset on mount - show default location
  useEffect(() => {
    // Default to a major city - could be user preference stored later
    loadWeather(37.7749, -122.4194); // San Francisco as default
  }, []);

  if (isLoading) {
    return (
      <section className="weather-dashboard py-8">
        <div className="max-w-7xl mx-auto px-4">
          <div className="flex flex-col items-center justify-center min-h-[500px]">
            <div className="spinner-border text-primary" role="status">
              <span className="visually-hidden">Loading...</span>
            </div>
            <p className="mt-3 text-muted-foreground">Loading weather data...</p>
          </div>
        </div>
      </section>
    );
  }

  if (error) {
    return (
      <section className="weather-dashboard py-8">
        <div className="max-w-7xl mx-auto px-4">
          <div className="bg-card border border-red-500 border-opacity-20 rounded-xl p-6 mb-8">
            <p className="text-red-600 mb-2">{error}</p>
            <button
              onClick={() => window.location.reload()}
              className="text-red-600 underline hover:text-red-800"
            >
              Retry
            </button>
          </div>
        </div>
      </section>
    );
  }

  return (
    <section className="weather-dashboard py-8">
      <div className="max-w-7xl mx-auto px-4">
        {/* Location and date header */}
        <header className="text-center mb-8">
          <h2 className="text-3xl font-bold text-text-h mb-2">
            {currentWeather?.location || "WeatherGPT"}
          </h2>
          <p className="text-lg text-muted-foreground">
            {new Date().toLocaleDateString("en-US", {
              weekday: "long",
              year: "numeric",
              month: "long",
              day: "numeric",
            })}
          </p>
        </header>

        {/* Search form */}
        {selectedLocation && (
          <div className="mb-6">
            <p className="text-sm text-muted-foreground mb-2">
              Selected: {selectedLocation.display_name}
            </p>
            <button
              onClick={() => {
                setSelectedLocation(null);
                setCurrentWeather(null);
                setHourlyForecast([]);
                setDailyForecast([]);
              }}
              className="text-sm text-blue-600 underline"
            >
              Change location
            </button>
          </div>
        )}

        {/* Current weather card */}
        {currentWeather && (
          <div className="grid md:grid-cols-2 gap-6 mb-8">
            <div className="bg-card border border-border rounded-xl p-6">
              <p className="text-sm uppercase tracking-wider text-muted-foreground mb-2">
                Temperature
              </p>
              <p className="text-5xl font-bold text-text">
                {currentWeather.temperature ?? null}°
              </p>
              <p className="text-muted-foreground">
                {currentWeather.condition}
              </p>
            </div>

            <div className="bg-card border border-border rounded-xl p-6">
              <p className="text-sm uppercase tracking-wider text-muted-foreground mb-2">
                Feels like
              </p>
              <p className="text-3xl font-medium text-text">
                {currentWeather.feels_like ?? null}°
              </p>
              <p className="text-sm text-muted-foreground">({currentWeather.condition})</p>
            </div>
          </div>
        )}

        {/* Weather details row */}
        {currentWeather && (
          <div className="grid grid-cols-2 gap-4 mb-8">
            <div className="bg-card border border-border rounded-xl p-4">
              <p className="text-xs uppercase tracking-wider text-muted-foreground mb-1">Humidity</p>
              <p className="text-xl font-semibold text-text">
                {currentWeather.humidity ?? null}%
              </p>
            </div>
            <div className="bg-card border border-border rounded-xl p-4">
              <p className="text-xs uppercase tracking-wider text-muted-foreground mb-1">Wind</p>
              <p className="text-xl font-semibold text-text">
                {currentWeather.wind_speed ?? null} km/h
              </p>
            </div>
            <div className="bg-card border border-border rounded-xl p-4">
              <p className="text-xs uppercase tracking-wider text-muted-foreground mb-1">Visibility</p>
              <p className="text-xl font-semibold text-text">
                {currentWeather.visibility ?? null} km
              </p>
            </div>
            <div className="bg-card border border-border rounded-xl p-4">
              <p className="text-xs uppercase tracking-wider text-muted-foreground mb-1">UV Index</p>
              <p className="text-xl font-semibold text-text">
                {currentWeather.uv_index ?? null}
              </p>
            </div>
          </div>
        )}

        {/* Sunrise / Sunset */}
        {currentWeather && (
          <div className="grid grid-cols-2 gap-4 mb-8">
            <div>
              <p className="text-xs uppercase tracking-wider text-muted-foreground">Sunrise</p>
              <p className="text-sm font-medium">{currentWeather.sunrise ?? "N/A"}</p>
            </div>
            <div>
              <p className="text-xs uppercase tracking-wider text-muted-foreground">Sunset</p>
              <p className="text-sm font-medium">{currentWeather.sunset ?? "N/A"}</p>
            </div>
          </div>
        )}

        {/* Hourly forecast */}
        {hourlyForecast.length > 0 && (
          <section className="mb-8">
            <h3 className="text-xl font-bold text-text-h mb-4">Hourly Forecast</h3>
            <div className="grid grid-cols-2 gap-2">
              {hourlyForecast.map((hour) => (
                <div
                  key={hour.time}
                  className={`bg-card border border-border rounded-lg p-3 ${hour.temperature ?? 0 >= (currentWeather?.temperature ?? 0) ? "text-text" : "text-muted-foreground"}`}
                >
                  <p className="text-sm">{hour.time}</p>
                  <p className="text-sm font-medium">{hour.temperature ?? null}°</p>
                  <p className={conditionLabels[hour.condition as WeatherCondition] || "Unknown"} mt-1>
                    {hour.condition}
                  </p>
                </div>
              ))}
            </div>
          </section>
        )}

        {/* 7-day forecast */}
        {dailyForecast.length > 0 && (
          <section>
            <h3 className="text-xl font-bold text-text-h mb-4">7-Day Forecast</h3>
            <div className="grid grid-cols-2 gap-3 md:grid-cols-7">
              {dailyForecast.map((day) => (
                <div
                  key={day.date}
                  className={`bg-card border border-border rounded-lg p-3 text-center ${day.precipitation_chance > 50 ? "text-red-600" : "text-text"}`}
                >
                  <p className="text-sm font-medium">{day.day_of_week}</p>
                  <p className="text-xs">{day.condition}</p>
                  <p className="text-sm font-bold">{day.min_temp ?? null}°/{day.max_temp ?? null}°</p>
                </div>
              ))}
            </div>
          </section>
        )}

        {/* Location search (UI only) */}
        <section className="mt-8 pt-8 border-t border-border">
          <h3 className="text-xl font-bold text-text-h mb-3">Search Location</h3>
          <p className="text-muted-foreground text-sm mb-4">
            Enter a city or location to get real weather data
          </p>
          <form onSubmit={handleSearch} className="flex gap-2">
            <input
              type="text"
              placeholder="City or ZIP code..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="flex-1 bg-border border rounded-l-xl padding px-4 py-2 focus:outline-none focus:border-accent"
              disabled={isSearching}
              minLength={2}
              required
            />
            <button
              type="submit"
              disabled={isSearching || !searchQuery.trim().length >= 2}
              className="bg-accent text-white text-sm font-medium rounded-r-xl px-4 py-2 hover:opacity-90 transition-opacity"
            >
              {isSearching ? "Searching..." : "Search"}
            </button>
          </form>
          {error && (
            <p className="text-red-600 text-sm mt-2">{error}</p>
          )}
        </section>
      </div>
    </section>
  );
}