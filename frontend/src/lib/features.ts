// Model features, the human units the UI shows, and the conversions between
// them. The API expects the UCI bike-sharing encoding (normalised weather).

export const FEATURE_COLUMNS = [
  "season",
  "yr",
  "mnth",
  "hr",
  "holiday",
  "weekday",
  "workingday",
  "weathersit",
  "temp",
  "atemp",
  "hum",
  "windspeed",
] as const;

export type FeatureName = (typeof FEATURE_COLUMNS)[number];
export type ModelFeatures = Record<FeatureName, number>;

export const MONTHS = [
  "January", "February", "March", "April", "May", "June",
  "July", "August", "September", "October", "November", "December",
];
export const MONTHS_SHORT = MONTHS.map((month) => month.slice(0, 3));

// Model weekday codes: 0 = Sunday ... 6 = Saturday.
export const WEEKDAYS = [
  "Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday",
];

export const SEASONS: Record<number, string> = {
  1: "Spring",
  2: "Summer",
  3: "Fall",
  4: "Winter",
};

export const WEATHER: Record<number, { label: string; icon: string }> = {
  1: { label: "Clear", icon: "☀️" },
  2: { label: "Mist / cloudy", icon: "🌥️" },
  3: { label: "Light rain / snow", icon: "🌦️" },
  4: { label: "Heavy rain / snow", icon: "⛈️" },
};

export const YEARS = [2011, 2012];

// Scale factors of the dataset: temp is °C / 41, atemp °C / 50,
// hum % / 100, windspeed km/h / 67.
export const SCALE = { temp: 41, atemp: 50, hum: 100, windspeed: 67 };

export const LIMITS = {
  temperature: { min: 0, max: 50, step: 0.5 },
  feelsLike: { min: 0, max: 50, step: 0.5 },
  humidity: { min: 0, max: 100, step: 1 },
  wind: { min: 0, max: 67, step: 0.5 },
};

export interface Conditions {
  year: number;
  month: number; // 1-12
  weekday: number; // 0-6, 0 = Sunday
  hour: number; // 0-23
  holiday: boolean;
  weather: number; // 1-4
  temperature: number; // °C
  feelsLike: number; // °C
  humidity: number; // %
  wind: number; // km/h
}

export function seasonOfMonth(month: number): number {
  if ([3, 4, 5].includes(month)) return 1;
  if ([6, 7, 8].includes(month)) return 2;
  if ([9, 10, 11].includes(month)) return 3;
  return 4;
}

export function isWorkingDay(weekday: number, holiday: boolean): boolean {
  return weekday >= 1 && weekday <= 5 && !holiday;
}

const round4 = (value: number) => Math.round(value * 10000) / 10000;

export function toModelFeatures(c: Conditions): ModelFeatures {
  return {
    season: seasonOfMonth(c.month),
    yr: c.year - 2011,
    mnth: c.month,
    hr: c.hour,
    holiday: c.holiday ? 1 : 0,
    weekday: c.weekday,
    workingday: isWorkingDay(c.weekday, c.holiday) ? 1 : 0,
    weathersit: c.weather,
    temp: round4(c.temperature / SCALE.temp),
    atemp: round4(c.feelsLike / SCALE.atemp),
    hum: round4(c.humidity / SCALE.hum),
    windspeed: round4(c.wind / SCALE.windspeed),
  };
}

export interface ReadableFeatures {
  season: string;
  year: number;
  month: string;
  hour: number;
  weekday: string;
  holiday: boolean;
  workingDay: boolean;
  weather: string;
  weatherIcon: string;
  temperature: number;
  feelsLike: number;
  humidity: number;
  wind: number;
}

export function toReadable(f: Partial<ModelFeatures>): ReadableFeatures {
  const weather = WEATHER[f.weathersit ?? 1] ?? { label: "?", icon: "" };
  return {
    season: SEASONS[f.season ?? 0] ?? "?",
    year: 2011 + (f.yr ?? 0),
    month: MONTHS[(f.mnth ?? 1) - 1] ?? "?",
    hour: f.hr ?? 0,
    weekday: WEEKDAYS[f.weekday ?? 0] ?? "?",
    holiday: f.holiday === 1,
    workingDay: f.workingday === 1,
    weather: weather.label,
    weatherIcon: weather.icon,
    temperature: (f.temp ?? 0) * SCALE.temp,
    feelsLike: (f.atemp ?? 0) * SCALE.atemp,
    humidity: (f.hum ?? 0) * SCALE.hum,
    wind: (f.windspeed ?? 0) * SCALE.windspeed,
  };
}

// Same bounds as the API's pydantic model, so bad rows are caught before
// the request is sent.
const BOUNDS: Record<FeatureName, { min: number; max: number; integer: boolean }> = {
  season: { min: 1, max: 4, integer: true },
  yr: { min: 0, max: 1, integer: true },
  mnth: { min: 1, max: 12, integer: true },
  hr: { min: 0, max: 23, integer: true },
  holiday: { min: 0, max: 1, integer: true },
  weekday: { min: 0, max: 6, integer: true },
  workingday: { min: 0, max: 1, integer: true },
  weathersit: { min: 1, max: 4, integer: true },
  temp: { min: 0, max: 50 / 41, integer: false },
  atemp: { min: 0, max: 1, integer: false },
  hum: { min: 0, max: 1, integer: false },
  windspeed: { min: 0, max: 1, integer: false },
};

export interface RowIssue {
  row: number; // 1-based, as a spreadsheet user counts
  column: string;
  message: string;
}

export interface ParsedBatch {
  rows: ModelFeatures[];
  missingColumns: string[];
  ignoredColumns: string[];
  issues: RowIssue[];
  actuals: (number | null)[]; // "cnt" when the file has labels
}

export function parseBatchRecords(
  records: Record<string, string>[],
  header: string[],
): ParsedBatch {
  const columns = header.map((name) => name.trim());
  const missingColumns = FEATURE_COLUMNS.filter((name) => !columns.includes(name));
  const ignoredColumns = columns.filter(
    (name) => name && !(FEATURE_COLUMNS as readonly string[]).includes(name),
  );
  const issues: RowIssue[] = [];
  const rows: ModelFeatures[] = [];
  const actuals: (number | null)[] = [];

  if (missingColumns.length) {
    return { rows, missingColumns, ignoredColumns, issues, actuals };
  }

  records.forEach((record, index) => {
    const row = {} as ModelFeatures;
    for (const name of FEATURE_COLUMNS) {
      const raw = (record[name] ?? "").toString().trim();
      const bound = BOUNDS[name];
      const value = Number(raw);
      if (raw === "" || Number.isNaN(value)) {
        issues.push({ row: index + 1, column: name, message: "missing or not a number" });
        continue;
      }
      if (bound.integer && !Number.isInteger(value)) {
        issues.push({ row: index + 1, column: name, message: `must be a whole number, got ${raw}` });
      } else if (value < bound.min || value > bound.max) {
        issues.push({
          row: index + 1,
          column: name,
          message: `must be between ${bound.min} and ${round4(bound.max)}, got ${raw}`,
        });
      }
      row[name] = value;
    }
    rows.push(row);
    const actual = Number(record.cnt);
    actuals.push(record.cnt !== undefined && record.cnt !== "" && !Number.isNaN(actual) ? actual : null);
  });

  return { rows, missingColumns, ignoredColumns, issues, actuals };
}

export type DemandLevel = { label: string; tone: "low" | "mid" | "high" | "peak" };

// Rough bands of the hourly rental count in the dataset (mean is about 190,
// busiest hours close to 1000).
export function demandLevel(rentals: number): DemandLevel {
  if (rentals < 100) return { label: "Quiet", tone: "low" };
  if (rentals < 300) return { label: "Moderate", tone: "mid" };
  if (rentals < 550) return { label: "Busy", tone: "high" };
  return { label: "Peak", tone: "peak" };
}

export interface Preset {
  name: string;
  description: string;
  conditions: Omit<Conditions, "year">;
}

export const PRESETS: Preset[] = [
  {
    name: "Commute rush",
    description: "Tuesday 8:00 in June, sunny",
    conditions: {
      month: 6, weekday: 2, hour: 8, holiday: false, weather: 1,
      temperature: 22, feelsLike: 24, humidity: 55, wind: 12,
    },
  },
  {
    name: "Summer evening",
    description: "Friday 18:00 in July, warm",
    conditions: {
      month: 7, weekday: 5, hour: 18, holiday: false, weather: 1,
      temperature: 29, feelsLike: 31, humidity: 45, wind: 10,
    },
  },
  {
    name: "Weekend afternoon",
    description: "Saturday 14:00 in May",
    conditions: {
      month: 5, weekday: 6, hour: 14, holiday: false, weather: 2,
      temperature: 20, feelsLike: 21, humidity: 60, wind: 15,
    },
  },
  {
    name: "Rainy morning",
    description: "Wednesday 9:00 in November, rain",
    conditions: {
      month: 11, weekday: 3, hour: 9, holiday: false, weather: 3,
      temperature: 8, feelsLike: 6, humidity: 90, wind: 25,
    },
  },
  {
    name: "Winter night",
    description: "Sunday 2:00 in January",
    conditions: {
      month: 1, weekday: 0, hour: 2, holiday: false, weather: 2,
      temperature: 1, feelsLike: 0, humidity: 70, wind: 15,
    },
  },
];

export const DEFAULT_CONDITIONS: Conditions = { year: 2012, ...PRESETS[0].conditions };

export function csvTemplate(): string {
  const example = toModelFeatures(DEFAULT_CONDITIONS);
  return `${FEATURE_COLUMNS.join(",")}\n${FEATURE_COLUMNS.map((name) => example[name]).join(",")}\n`;
}
