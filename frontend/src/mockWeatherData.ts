/**
 * Mock weather data - replaces real Open-Meteo API responses.
 * Update these values or fetch from the backend when ready.
 */

export type WeatherCondition = 
  | "clear sky" 
  | "partly cloudy" 
  | "overcast" 
  | "rain" 
  | "light rain" 
  | "snow" 
  | "mist" 
  | "fog";

export interface HourlyForecast {
  time: string;
  temperature: number;
  weathercode: WeatherCondition;
}

export interface DailyForecast {
  date: string;
  dayOfWeek: string;
  condition: WeatherCondition;
  minTemp: number;
  maxTemp: number;
  chanceOfRain: number;
}

export interface CurrentWeather {
  location: string;
  temperature: number;
  condition: WeatherCondition;
  feelsLike: number;
  humidity: number;
  windSpeed: number;
  visibility: number;
  uvIndex: number;
  sunrise: string;
  sunset: string;
}

export const currentWeather: CurrentWeather = {
  location: "San Francisco, CA",
  temperature: 62,
  condition: "partly cloudy",
  feelsLike: 59,
  humidity: 68,
  windSpeed: 8.5,
  visibility: 10,
  uvIndex: 4,
  sunrise: "6:45 AM",
  sunset: "7:12 PM",
};

export const hourlyForecast: HourlyForecast[] = [
  { time: "12 PM", temperature: 62, weathercode: "partly cloudy" },
  { time: "1 PM", temperature: 64, weathercode: "partly cloudy" },
  { time: "2 PM", temperature: 66, weathercode: "partly cloudy" },
  { time: "3 PM", temperature: 67, weathercode: "partly cloudy" },
  { time: "4 PM", temperature: 66, weathercode: "clear sky" },
  { time: "5 PM", temperature: 64, weathercode: "clear sky" },
  { time: "6 PM", temperature: 62, weathercode: "clear sky" },
  { time: "7 PM", temperature: 60, weathercode: "partly cloudy" },
  { time: "8 PM", temperature: 58, weathercode: "partly cloudy" },
  { time: "9 PM", temperature: 56, weathercode: "overcast" },
];

export const dailyForecast: DailyForecast[] = [
  { date: "2025-01-15", dayOfWeek: "Wed", condition: "partly cloudy", minTemp: 48, maxTemp: 65, chanceOfRain: 10 },
  { date: "2025-01-16", dayOfWeek: "Thu", condition: "clear sky", minTemp: 47, maxTemp: 67, chanceOfRain: 5 },
  { date: "2025-01-17", dayOfWeek: "Fri", condition: "light rain", minTemp: 45, maxTemp: 58, chanceOfRain: 60 },
  { date: "2025-01-18", dayOfWeek: "Sat", condition: "overcast", minTemp: 46, maxTemp: 60, chanceOfRain: 20 },
  { date: "2025-01-19", dayOfWeek: "Sun", condition: "clear sky", minTemp: 49, maxTemp: 70, chanceOfRain: 5 },
  { date: "2025-01-20", dayOfWeek: "Mon", condition: "partly cloudy", minTemp: 48, maxTemp: 66, chanceOfRain: 15 },
  { date: "2025-01-21", dayOfWeek: "Tue", condition: "fog", minTemp: 47, maxTemp: 62, chanceOfRain: 25 },
];