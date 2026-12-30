import { describe, expect, it } from "vitest";

import {
  authErrorMessage,
  meetsPasswordRules,
  passwordStrength,
  safeRedirect,
  withRedirect,
} from "@/lib/auth";

describe("password rule", () => {
  it("demands 15 characters and nothing else, as the Clerk instance does", () => {
    expect(meetsPasswordRules("")).toBe(false);
    expect(meetsPasswordRules("a".repeat(14))).toBe(false);
    expect(meetsPasswordRules("a".repeat(15))).toBe(true);
    expect(meetsPasswordRules("tide pool monsoon")).toBe(true);
  });

  it("counts characters, not UTF-16 units", () => {
    // Each emoji is two UTF-16 units: 8 of them are 16 units but only 8 characters.
    expect(meetsPasswordRules("😀".repeat(8))).toBe(false);
    expect(meetsPasswordRules("😀".repeat(15))).toBe(true);
    expect(meetsPasswordRules("ॐ".repeat(15))).toBe(true);
  });
});

describe("passwordStrength", () => {
  it("is blank for no password", () => {
    expect(passwordStrength("")).toEqual({ score: 0, label: "" });
  });

  it("is weak under half the length and fair up to it", () => {
    expect(passwordStrength("abc")).toEqual({ score: 1, label: "Weak" });
    expect(passwordStrength("a".repeat(7))).toEqual({
      score: 1,
      label: "Weak",
    });
    expect(passwordStrength("abcdefgh")).toEqual({ score: 2, label: "Fair" });
    expect(passwordStrength("Ab1!".repeat(3) + "Ab")).toEqual({
      score: 2,
      label: "Fair",
    });
  });

  it("is good at the length, and strong with more length or variety", () => {
    expect(passwordStrength("tidepoolmonsoon")).toEqual({
      score: 3,
      label: "Good",
    });
    expect(passwordStrength("tidepoolmonsoonra")).toEqual({
      score: 3,
      label: "Good",
    });
    expect(passwordStrength("tidepoolmonsoonrain")).toEqual({
      score: 3,
      label: "Good",
    });
    expect(passwordStrength("tidepoolmonsoonrains")).toEqual({
      score: 4,
      label: "Strong",
    });
    expect(passwordStrength("Tide-Pool-Monsoon")).toEqual({
      score: 4,
      label: "Strong",
    });
    expect(passwordStrength("Tidepoolmonsoon1")).toEqual({
      score: 4,
      label: "Strong",
    });
    expect(passwordStrength("tidepoolmonsoon1!")).toEqual({
      score: 4,
      label: "Strong",
    });
  });

  it("counts two kinds of character as too little variety", () => {
    expect(passwordStrength("Tidepoolmonsoon")).toEqual({
      score: 3,
      label: "Good",
    });
    expect(passwordStrength("tidepoolmonsoon1")).toEqual({
      score: 3,
      label: "Good",
    });
    expect(passwordStrength("TIDEPOOLMONSOON1")).toEqual({
      score: 3,
      label: "Good",
    });
  });

  it("marks down a run of four or more of one character", () => {
    expect(passwordStrength("a".repeat(23))).toEqual({
      score: 3,
      label: "Good",
    });
    expect(passwordStrength("Tide-Pool-Monsooooon")).toEqual({
      score: 3,
      label: "Good",
    });
    expect(passwordStrength("Tide-Pool-Monsooon")).toEqual({
      score: 4,
      label: "Strong",
    });
  });
});

describe("safeRedirect", () => {
  it("keeps paths on this site", () => {
    expect(safeRedirect("/")).toBe("/");
    expect(safeRedirect("/meetings/1")).toBe("/meetings/1");
    expect(safeRedirect("/meetings/1?tab=ask#top")).toBe("/meetings/1?tab=ask#top");
  });

  it("refuses anywhere else", () => {
    for (const target of [
      "//evil.example",
      "//evil.example/meetings",
      "/\\evil.example",
      // Browsers drop tabs and newlines from URLs, which leaves "//evil.example".
      "/\t/evil.example",
      "/\n/evil.example",
      "/\r\n/evil.example",
      "https://evil.example",
      "http://evil.example/",
      "javascript:alert(1)",
      "evil.example",
      "meetings/1",
      "",
    ]) {
      expect(safeRedirect(target), target).toBe("/");
    }
  });

  it("goes home without a target", () => {
    expect(safeRedirect(null)).toBe("/");
    expect(safeRedirect(undefined)).toBe("/");
  });
});

describe("withRedirect", () => {
  it("links to the page alone when there's nowhere to go back to", () => {
    expect(withRedirect("/sign-up", new URLSearchParams())).toBe("/sign-up");
    expect(withRedirect("/sign-up", new URLSearchParams("redirect_url="))).toBe("/sign-up");
  });

  it("carries a path on this site along, encoded", () => {
    const params = new URLSearchParams({ redirect_url: "/meetings/1?tab=ask" });
    expect(withRedirect("/sign-in", params)).toBe(
      "/sign-in?redirect_url=%2Fmeetings%2F1%3Ftab%3Dask",
    );
  });

  it("carries home instead of another origin", () => {
    const params = new URLSearchParams({
      redirect_url: "https://evil.example",
    });
    expect(withRedirect("/sign-in", params)).toBe("/sign-in?redirect_url=%2F");
  });
});

describe("authErrorMessage", () => {
  it("words common Clerk errors our way", () => {
    expect(authErrorMessage({ code: "form_password_incorrect", message: "x" })).toBe(
      "That password isn't right. Try again or reset it.",
    );
    expect(authErrorMessage([{ code: "form_password_length_too_short" }])).toBe(
      "Use at least 15 characters.",
    );
  });

  it("has our own wording for each common error", () => {
    for (const code of [
      "form_identifier_not_found",
      "form_password_incorrect",
      "form_password_pwned",
      "form_password_length_too_short",
      "form_password_not_strong_enough",
      "form_param_nil",
      "form_identifier_exists",
      "form_code_incorrect",
      "verification_expired",
      "verification_failed",
      "too_many_requests",
      "strategy_for_user_invalid",
      "form_param_format_invalid",
      "session_exists",
      "identifier_already_signed_in",
    ]) {
      const message = authErrorMessage({
        code,
        message: "Clerk's",
        longMessage: "Clerk's",
      });
      expect(message, code).toMatch(/^[A-Z].+\.$/);
    }
  });

  it("falls back to Clerk's long message, then its message, then a generic one", () => {
    expect(authErrorMessage([{ code: "other", message: "m", longMessage: "Long" }])).toBe("Long");
    expect(authErrorMessage({ code: "other", message: "Short" })).toBe("Short");
    expect(authErrorMessage({ longMessage: "", message: "" })).toBe(
      "Something went wrong. Please try again.",
    );
  });

  it("reads only the first of several errors", () => {
    expect(authErrorMessage([{ message: "first" }, { message: "second" }])).toBe("first");
  });

  it("is nothing without an error, and the text of anything not shaped like one", () => {
    expect(authErrorMessage(null)).toBeNull();
    expect(authErrorMessage(undefined)).toBeNull();
    expect(authErrorMessage("")).toBeNull();
    expect(authErrorMessage("Plain text")).toBe("Plain text");
  });
});
