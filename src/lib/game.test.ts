import { describe, expect, it } from "vitest";
import {
  DRIVE_RESULTS,
  DRIVE_START_YARD,
  MAX_DRIVE_YARDS,
  MAX_YARDS_PER_PLAY,
  PLAYS_PER_DRIVE,
  TOUCHDOWN_YARDS,
  driveResultForYards,
  fieldPosition,
  fieldSpot,
  tierForYards,
  yardsForRarity,
} from "./game";

describe("the drive", () => {
  it("starts on the own 20 and needs 80 yards, not five perfect answers", () => {
    expect(DRIVE_START_YARD).toBe(20);
    expect(TOUCHDOWN_YARDS).toBe(80);
    expect(MAX_DRIVE_YARDS).toBe(PLAYS_PER_DRIVE * MAX_YARDS_PER_PLAY);
    expect(TOUCHDOWN_YARDS).toBeLessThan(MAX_DRIVE_YARDS);
    expect(TOUCHDOWN_YARDS / PLAYS_PER_DRIVE).toBe(16);
  });

  it("names the spot of the ball from the yards gained", () => {
    expect(fieldPosition(0)).toBe("Own 20");
    expect(fieldPosition(15)).toBe("Own 35");
    expect(fieldPosition(29)).toBe("Own 49");
    expect(fieldPosition(30)).toBe("Midfield");
    expect(fieldPosition(31)).toBe("Opp 49");
    expect(fieldPosition(60)).toBe("Opp 20");
    expect(fieldPosition(79)).toBe("Opp 1");
    expect(fieldPosition(80)).toBe("End zone");
    expect(fieldPosition(100)).toBe("End zone");
    expect(fieldPosition(-5)).toBe("Own 20");
    expect(fieldSpot(0)).toBe(20);
    expect(fieldSpot(95)).toBe(100);
  });

  it("ends by where the ball is", () => {
    const key = (yards: number) => driveResultForYards(yards).key;
    const cases: [number, string][] = [
      [0, "three-and-out"],
      [9, "three-and-out"],
      [10, "punt"],
      [29, "punt"],
      [30, "midfield"],
      [44, "midfield"],
      [45, "field-goal"],
      [59, "field-goal"],
      [60, "red-zone"],
      [79, "red-zone"],
      [80, "touchdown"],
      [87, "touchdown"],
      [100, "touchdown"],
    ];
    for (const [yards, want] of cases) expect(key(yards), `${yards} yards`).toBe(want);
    // Thresholds rise and match the field: midfield is the 50, the red zone their 20, a touchdown the goal line.
    const mins = DRIVE_RESULTS.map((r) => r.minYards);
    expect(mins).toEqual([...mins].sort((a, b) => a - b));
    expect(mins).toEqual([0, 10, 30, 45, 60, 80]);
    expect(fieldSpot(mins[2])).toBe(50);
    expect(fieldSpot(mins[4])).toBe(80);
    expect(fieldSpot(mins[5])).toBe(100);
  });

  it("can be reached without a single 20-yard answer", () => {
    expect(driveResultForYards(16 * 5).key).toBe("touchdown");
    expect(driveResultForYards(20 + 20 + 20 + 19).key).toBe("red-zone"); // four plays, 79 yards
    expect(driveResultForYards(20 + 20 + 20 + 20 + 0).key).toBe("touchdown"); // four bombs and a knee
  });
});

describe("a play", () => {
  it("gains 1 to 20 yards by rarity", () => {
    expect(yardsForRarity(0)).toBe(1);
    expect(yardsForRarity(1)).toBe(MAX_YARDS_PER_PLAY);
    expect(yardsForRarity(0.5)).toBe(11);
    expect(tierForYards(0).key).toBe("incomplete");
    expect(tierForYards(20).key).toBe("bomb");
  });
});
