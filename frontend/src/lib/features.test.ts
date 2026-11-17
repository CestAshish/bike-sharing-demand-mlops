import { describe, expect, it } from "vitest";
import {
  FEATURE_COLUMNS,
  csvTemplate,
  demandLevel,
  isWorkingDay,
  parseBatchRecords,
  seasonOfMonth,
  toModelFeatures,
  toReadable,
  type Conditions,
} from "./features";

const conditions: Conditions = {
  year: 2012,
  month: 6,
  weekday: 6,
  hour: 13,
  holiday: false,
  weather: 1,
  temperature: 26.24,
  feelsLike: 31.06,
  humidity: 53,
  wind: 11,
};

describe("feature conversion", () => {
  it("encodes human units the way the dataset does", () => {
    const features = toModelFeatures(conditions);
    expect(Object.keys(features)).toEqual([...FEATURE_COLUMNS]);
    expect(features).toMatchObject({
      season: 2,
      yr: 1,
      mnth: 6,
      hr: 13,
      holiday: 0,
      weekday: 6,
      workingday: 0,
      weathersit: 1,
      temp: 0.64,
      atemp: 0.6212,
      hum: 0.53,
    });
    expect(features.windspeed).toBeCloseTo(0.1642, 4);
  });

  it("derives season and working day so they cannot contradict the date", () => {
    expect([12, 1, 2].map(seasonOfMonth)).toEqual([4, 4, 4]);
    expect([3, 6, 9].map(seasonOfMonth)).toEqual([1, 2, 3]);
    expect(isWorkingDay(2, false)).toBe(true);
    expect(isWorkingDay(2, true)).toBe(false);
    expect(isWorkingDay(0, false)).toBe(false);
    expect(isWorkingDay(6, false)).toBe(false);
  });

  it("turns model features back into readable values", () => {
    const readable = toReadable(toModelFeatures(conditions));
    expect(readable.weekday).toBe("Saturday");
    expect(readable.month).toBe("June");
    expect(readable.temperature).toBeCloseTo(26.24, 1);
    expect(readable.humidity).toBeCloseTo(53, 5);
  });
});

describe("batch CSV parsing", () => {
  const header = ["instant", "dteday", ...FEATURE_COLUMNS, "cnt"];
  const record = {
    instant: "12681",
    dteday: "2012-06-17",
    season: "2",
    yr: "1",
    mnth: "6",
    hr: "13",
    holiday: "0",
    weekday: "0",
    workingday: "0",
    weathersit: "1",
    temp: "0.64",
    atemp: "0.6212",
    hum: "0.53",
    windspeed: "0.1642",
    cnt: "614",
  };

  it("accepts the demo file format and keeps cnt as the actual value", () => {
    const parsed = parseBatchRecords([record], header);
    expect(parsed.missingColumns).toEqual([]);
    expect(parsed.ignoredColumns).toEqual(["instant", "dteday", "cnt"]);
    expect(parsed.issues).toEqual([]);
    expect(parsed.rows[0].hr).toBe(13);
    expect(parsed.actuals).toEqual([614]);
  });

  it("reports missing columns", () => {
    const parsed = parseBatchRecords([{ season: "1" }], ["season"]);
    expect(parsed.missingColumns).toContain("temp");
    expect(parsed.rows).toEqual([]);
  });

  it("reports out-of-range, empty and non-integer values with 1-based rows", () => {
    const parsed = parseBatchRecords(
      [record, { ...record, hum: "1.4", hr: "", season: "2.5" }],
      header,
    );
    expect(parsed.issues.map((issue) => [issue.row, issue.column])).toEqual([
      [2, "season"],
      [2, "hr"],
      [2, "hum"],
    ]);
  });

  it("builds a template the parser accepts", () => {
    const [head, values] = csvTemplate().trim().split("\n");
    const columns = head.split(",");
    const row = Object.fromEntries(columns.map((name, i) => [name, values.split(",")[i]]));
    expect(parseBatchRecords([row], columns).issues).toEqual([]);
  });
});

describe("demand level", () => {
  it("bands rentals", () => {
    expect(demandLevel(40).tone).toBe("low");
    expect(demandLevel(200).tone).toBe("mid");
    expect(demandLevel(400).tone).toBe("high");
    expect(demandLevel(800).tone).toBe("peak");
  });
});
