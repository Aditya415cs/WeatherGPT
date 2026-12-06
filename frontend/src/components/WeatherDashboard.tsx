import { useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import {
  fetchCurrentWeather,
  fetchDaily,
  fetchHourly,
  searchLocations,
} from "../api";
import type {
  CurrentWeather,
  DailyItem,
  HourlyItem,
  SearchResult,
  SelectedLocation,
} from "../types";
import {
  AlertIcon,
  DropletIcon,
  EyeIcon,
  MapPinIcon,
  RefreshIcon,
  SearchIcon,
  SunIcon,
  SunriseIcon,
  SunsetIcon,
  ThermometerIcon,
  WindIcon,
  WeatherIcon,
} from "./icons";

interface WeatherDashboardProps {
  location: SelectedLocation;
  onLocationChange: (location: SelectedLocation) => void;
}

type Status = "loading" | "ready" | "error";

function formatClock(iso: string | null | undefined): string | null {
  if (!iso) return null;
  const match = iso.match(/T(\d{2}):(\d{2})/);
  if (!match) return null;
  const hours = Number(match[1]);
  const minutes = match[2];
  const suffix = hours >= 12 ? "PM" : "AM";
  const h12 = hours % 12 === 0 ? 12 : hours % 12;
  return `${h12}:${minutes} ${suffix}`;
}

function formatHourLabel(iso: string): string {
  const clock = formatClock(iso);
  if (!clock) return iso;
  // "3:00 PM" -> "3 PM"
  return clock.replace(":00", "");
}

function formatDayLabel(date: string, index: number): string {
  if (index === 0) return "Today";
  const parsed = new Date(`${date}T12:00:00`);
  if (Number.isNaN(parsed.getTime())) return date;
  return parsed.toLocaleDateString(undefined, { weekday: "short" });
}

function formatMonthDay(date: string): string {
  const parsed = new Date(`${date}T12:00:00`);
  if (Number.isNaN(parsed.getTime())) return date;
  return parsed.toLocaleDateString(undefined, { month: "short", day: "numeric" });
}

function roundTemp(value: number | null): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "–";
  return `${Math.round(value)}°`;
}

function uvLabel(uv: number | null): string {
  if (uv === null || uv === undefined) return "No data";
  if (uv < 3) return "Low";
  if (uv < 6) return "Moderate";
  if (uv < 8) return "High";
  if (uv < 11) return "Very high";
  return "Extreme";
}

export function WeatherDashboard({
  location,
  onLocationChange,
}: WeatherDashboardProps) {
  const [current, setCurrent] = useState<CurrentWeather | null>(null);
  const [hourly, setHourly] = useState<HourlyItem[]>([]);
  const [daily, setDaily] = useState<DailyItem[]>([]);
  const [status, setStatus] = useState<Status>("loading");
  const [error, setError] = useState<string | null>(null);
  const [reloadToken, setReloadToken] = useState(0);

  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SearchResult[]>([]);
  const [isSearching, setIsSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const searchBoxRef = useRef<HTMLDivElement>(null);

  // Fetch all weather data whenever the selected location changes.
  useEffect(() => {
    const controller = new AbortController();
    setStatus("loading");
    setError(null);

    (async () => {
      try {
        const [currentData, hourlyData, dailyData] = await Promise.all([
          fetchCurrentWeather(
            location.latitude,
            location.longitude,
            location.displayName,
            controller.signal
          ),
          fetchHourly(
            location.latitude,
            location.longitude,
            12,
            controller.signal
          ),
          fetchDaily(location.latitude, location.longitude, controller.signal),
        ]);
        setCurrent(currentData);
        setHourly(hourlyData.forecast ?? []);
        setDaily(dailyData.forecast ?? []);
        setStatus("ready");
      } catch (err) {
        if (controller.signal.aborted) return;
        setError(
          err instanceof Error
            ? err.message
            : "Unable to load weather data for this location."
        );
        setStatus("error");
      }
    })();

    return () => controller.abort();
  }, [location.latitude, location.longitude, location.displayName, reloadToken]);

  // Close the search dropdown when clicking outside of it.
  useEffect(() => {
    const onClick = (event: MouseEvent) => {
      if (
        searchBoxRef.current &&
        !searchBoxRef.current.contains(event.target as Node)
      ) {
        setResults([]);
      }
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, []);

  const handleSearch = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const value = query.trim();
    if (value.length < 2) {
      setSearchError("Please enter at least 2 characters.");
      setResults([]);
      return;
    }

    setIsSearching(true);
    setSearchError(null);
    try {
      const data = await searchLocations(value);
      if (!data.results?.length) {
        setResults([]);
        setSearchError(`No locations found for “${value}”.`);
      } else {
        setResults(data.results);
      }
    } catch (err) {
      setResults([]);
      setSearchError(
        err instanceof Error ? err.message : "Location search failed."
      );
    } finally {
      setIsSearching(false);
    }
  };

  const handleSelectResult = (result: SearchResult) => {
    const parts = [result.name, result.state || result.city, result.country].filter(
      Boolean
    );
    const displayName = result.display_name || parts.join(", ");

    onLocationChange({
      name: result.name,
      country: result.country,
      state: result.state || result.city || "",
      latitude: result.latitude,
      longitude: result.longitude,
      displayName,
    });
    setQuery(displayName);
    setResults([]);
    setSearchError(null);
  };

  const weekRange = useMemo(() => {
    const mins = daily
      .map((d) => d.min_temp)
      .filter((v): v is number => v !== null && v !== undefined);
    const maxs = daily
      .map((d) => d.max_temp)
      .filter((v): v is number => v !== null && v !== undefined);
    if (!mins.length || !maxs.length) return null;
    return { min: Math.min(...mins), max: Math.max(...maxs) };
  }, [daily]);

  const sunrise = formatClock(current?.sunrise);
  const sunset = formatClock(current?.sunset);

  return (
    <div className="dashboard">
      {/* ---------------------------------------------------------------- */}
      {/* Search                                                           */}
      {/* ---------------------------------------------------------------- */}
      <div className="search-area" ref={searchBoxRef}>
        <form className="search-form" onSubmit={handleSearch}>
          <span className="search-form-icon">
            <SearchIcon size={20} />
          </span>
          <input
            className="search-input"
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search any city — e.g. London, Tokyo, New York"
            aria-label="Search for a city"
            autoComplete="off"
          />
          <button
            type="submit"
            className="search-button"
            disabled={isSearching}
          >
            {isSearching ? "Searching…" : "Search"}
          </button>
        </form>

        {searchError && (
          <p className="search-message search-message--error">{searchError}</p>
        )}

        {results.length > 0 && (
          <ul className="search-results" role="listbox">
            {results.map((result) => (
              <li key={`${result.latitude},${result.longitude}`}>
                <button
                  type="button"
                  className="search-result"
                  onClick={() => handleSelectResult(result)}
                >
                  <MapPinIcon size={18} className="search-result-pin" />
                  <span className="search-result-name">
                    {result.display_name || result.name}
                  </span>
                  <span className="search-result-coords">
                    {result.latitude.toFixed(2)}, {result.longitude.toFixed(2)}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>

      {/* ---------------------------------------------------------------- */}
      {/* Loading                                                          */}
      {/* ---------------------------------------------------------------- */}
      {status === "loading" && (
        <div className="dashboard-loading" aria-busy="true">
          <div className="skeleton skeleton--hero" />
          <div className="skeleton-grid">
            {Array.from({ length: 4 }).map((_, i) => (
              <div key={i} className="skeleton skeleton--metric" />
            ))}
          </div>
          <div className="skeleton skeleton--panel" />
        </div>
      )}

      {/* ---------------------------------------------------------------- */}
      {/* Error                                                            */}
      {/* ---------------------------------------------------------------- */}
      {status === "error" && (
        <div className="state-card state-card--error">
          <AlertIcon size={26} className="state-card-icon" />
          <div>
            <h2 className="state-card-title">Couldn’t load the weather</h2>
            <p className="state-card-text">{error}</p>
            <p className="state-card-hint">
              Make sure the backend is running at{" "}
              <code>http://127.0.0.1:8000</code> and try again.
            </p>
          </div>
          <button
            type="button"
            className="retry-button"
            onClick={() => setReloadToken((n) => n + 1)}
          >
            <RefreshIcon size={18} />
            Retry
          </button>
        </div>
      )}

      {/* ---------------------------------------------------------------- */}
      {/* Content                                                          */}
      {/* ---------------------------------------------------------------- */}
      {status === "ready" && current && (
        <>
          <section className="hero-card">
            <div className="hero-main">
              <div className="hero-location">
                <MapPinIcon size={18} />
                <span>{location.displayName}</span>
              </div>

              <div className="hero-temperature-row">
                <WeatherIcon
                  code={current.weathercode}
                  isDay={current.is_day}
                  size={104}
                  className="hero-weather-icon"
                />
                <div className="hero-temperature">
                  <span className="hero-temp-value">
                    {current.temperature === null
                      ? "–"
                      : Math.round(current.temperature)}
                  </span>
                  <span className="hero-temp-unit">°C</span>
                </div>
              </div>

              <p className="hero-condition">{current.condition}</p>
              <p className="hero-feels">
                Feels like {roundTemp(current.feels_like)}
                {current.time ? ` · Updated ${formatClock(current.time) ?? ""}` : ""}
              </p>
            </div>

            <div className="hero-side">
              <div className="sun-card">
                <div className="sun-row">
                  <SunriseIcon size={22} className="sun-icon sun-icon--rise" />
                  <div>
                    <span className="sun-label">Sunrise</span>
                    <span className="sun-value">{sunrise ?? "No data"}</span>
                  </div>
                </div>
                <div className="sun-divider" />
                <div className="sun-row">
                  <SunsetIcon size={22} className="sun-icon sun-icon--set" />
                  <div>
                    <span className="sun-label">Sunset</span>
                    <span className="sun-value">{sunset ?? "No data"}</span>
                  </div>
                </div>
              </div>

              <div className="hero-extra">
                <ThermometerIcon size={18} />
                <span>
                  Precip.{" "}
                  {current.precipitation === null ||
                  current.precipitation === undefined
                    ? "no data"
                    : `${current.precipitation} mm`}
                </span>
              </div>
            </div>
          </section>

          {/* Metrics */}
          <section className="metrics-grid" aria-label="Current conditions">
            <MetricCard
              icon={<DropletIcon size={20} />}
              label="Humidity"
              value={
                current.humidity === null || current.humidity === undefined
                  ? "–"
                  : `${Math.round(current.humidity)}%`
              }
              hint="Relative humidity"
            />
            <MetricCard
              icon={<WindIcon size={20} />}
              label="Wind"
              value={
                current.wind_speed === null || current.wind_speed === undefined
                  ? "–"
                  : `${Math.round(current.wind_speed)} km/h`
              }
              hint="10 m above ground"
            />
            <MetricCard
              icon={<EyeIcon size={20} />}
              label="Visibility"
              value={
                current.visibility === null || current.visibility === undefined
                  ? "–"
                  : `${(current.visibility / 1000).toFixed(1)} km`
              }
              hint="Horizontal visibility"
            />
            <MetricCard
              icon={<SunIcon size={20} />}
              label="UV Index"
              value={
                current.uv_index === null || current.uv_index === undefined
                  ? "–"
                  : current.uv_index.toFixed(1)
              }
              hint={uvLabel(current.uv_index)}
            />
          </section>

          {/* Hourly */}
          <section className="panel">
            <div className="panel-header">
              <h2 className="panel-title">Hourly forecast</h2>
              <span className="panel-subtitle">Next 12 hours</span>
            </div>

            {hourly.length === 0 ? (
              <p className="panel-empty">Hourly data unavailable.</p>
            ) : (
              <div className="hourly-scroll">
                {hourly.map((hour) => (
                  <div className="hourly-card" key={hour.time}>
                    <span className="hourly-time">
                      {formatHourLabel(hour.time)}
                    </span>
                    <WeatherIcon
                      code={hour.weathercode}
                      size={38}
                      className="hourly-icon"
                    />
                    <span className="hourly-temp">
                      {roundTemp(hour.temperature)}
                    </span>
                    <span className="hourly-precip">
                      <DropletIcon size={13} />
                      {hour.precipitation_chance === null ||
                      hour.precipitation_chance === undefined
                        ? "–"
                        : `${Math.round(hour.precipitation_chance)}%`}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </section>

          {/* Daily */}
          <section className="panel">
            <div className="panel-header">
              <h2 className="panel-title">7-day forecast</h2>
              <span className="panel-subtitle">{location.name}</span>
            </div>

            {daily.length === 0 ? (
              <p className="panel-empty">Daily data unavailable.</p>
            ) : (
              <div className="daily-list">
                {daily.map((day, index) => {
                  const min = day.min_temp;
                  const max = day.max_temp;
                  let left = 0;
                  let width = 100;
                  if (
                    weekRange &&
                    min !== null &&
                    min !== undefined &&
                    max !== null &&
                    max !== undefined &&
                    weekRange.max > weekRange.min
                  ) {
                    const spread = weekRange.max - weekRange.min;
                    left = ((min - weekRange.min) / spread) * 100;
                    width = ((max - min) / spread) * 100;
                  }

                  return (
                    <div className="daily-row" key={day.date}>
                      <div className="daily-day">
                        <span className="daily-day-name">
                          {formatDayLabel(day.date, index)}
                        </span>
                        <span className="daily-day-date">
                          {formatMonthDay(day.date)}
                        </span>
                      </div>

                      <div className="daily-condition">
                        <WeatherIcon
                          code={day.weathercode}
                          size={30}
                          className="daily-icon"
                        />
                        <span>{day.condition}</span>
                      </div>

                      <div className="daily-rain">
                        <DropletIcon size={14} />
                        {day.precipitation_chance === null ||
                        day.precipitation_chance === undefined
                          ? "–"
                          : `${Math.round(day.precipitation_chance)}%`}
                      </div>

                      <div className="daily-temps">
                        <span className="daily-min">
                          {roundTemp(day.min_temp)}
                        </span>
                        <span className="daily-range">
                          <span
                            className="daily-range-fill"
                            style={{
                              left: `${Math.max(0, Math.min(100, left))}%`,
                              width: `${Math.max(6, Math.min(100, width))}%`,
                            }}
                          />
                        </span>
                        <span className="daily-max">
                          {roundTemp(day.max_temp)}
                        </span>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}

function MetricCard({
  icon,
  label,
  value,
  hint,
}: {
  icon: ReactNode;
  label: string;
  value: string;
  hint: string;
}) {
  return (
    <div className="metric-card">
      <div className="metric-card-top">
        <span className="metric-card-icon">{icon}</span>
        <span className="metric-card-label">{label}</span>
      </div>
      <span className="metric-card-value">{value}</span>
      <span className="metric-card-hint">{hint}</span>
    </div>
  );
}
