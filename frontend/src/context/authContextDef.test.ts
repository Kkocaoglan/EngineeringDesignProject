import { describe, expect, it } from "vitest";
import { ApiError } from "../api/client";
import { shouldClearSessionOnError } from "./authContextDef";

describe("shouldClearSessionOnError (#175)", () => {
  it("yalnızca 401 ve 403 hatalarında oturumu düşürür", () => {
    expect(shouldClearSessionOnError(new ApiError(401, "NOT_AUTHENTICATED", "Oturum yok"))).toBe(true);
    expect(shouldClearSessionOnError(new ApiError(403, "BAD_ORIGIN", "Yasak"))).toBe(true);
  });

  it("ağ hatası (status 0), 500/503 veya beklenmeyen hatalarda oturumu korur", () => {
    expect(shouldClearSessionOnError(new ApiError(0, "NETWORK_ERROR", "Ağ hatası"))).toBe(false);
    expect(shouldClearSessionOnError(new ApiError(500, "INTERNAL_ERROR", "Sunucu hatası"))).toBe(false);
    expect(shouldClearSessionOnError(new ApiError(503, "SERVICE_UNAVAILABLE", "Geçici hata"))).toBe(false);
    expect(shouldClearSessionOnError(new Error("timeout"))).toBe(false);
  });
});
