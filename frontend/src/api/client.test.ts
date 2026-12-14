import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, ERROR_MESSAGES, apiFetch } from "./client";

afterEach(() => {
  vi.restoreAllMocks();
});

describe("ERROR_MESSAGES (API hata kodu eşleme)", () => {
  it("temel backend hata kodlarının tamamı için boş olmayan Türkçe mesaj içerir", () => {
    const requiredCodes = [
      "INVALID_CREDENTIALS",
      "EMAIL_TAKEN",
      "NOT_AUTHENTICATED",
      "INSUFFICIENT_FUNDS",
      "INSUFFICIENT_POSITION",
      "FILTER_VIOLATION",
      "DEPTH_EXCEEDED",
      "QUOTE_STALE",
      "PRICE_MOVED",
      "IDEMPOTENCY_KEY_REUSED",
      "BAD_CURSOR",
    ];
    for (const code of requiredCodes) {
      expect(ERROR_MESSAGES[code], `${code} mesajı eksik`).toBeTruthy();
    }
  });
});

describe("apiFetch (API istemcisi ve hata yakalama)", () => {
  it("başarılı JSON cevabını döner, /api önekini ve credentials: include ayarını ekler", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ status: "ok" }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      })
    );

    const data = await apiFetch<{ status: string }>("/health");
    expect(data).toEqual({ status: "ok" });
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/health",
      expect.objectContaining({ credentials: "include" })
    );
  });

  it("204 No Content cevabında null döner", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(null, { status: 204 }));
    const data = await apiFetch<null>("/auth/logout", { method: "POST" });
    expect(data).toBeNull();
  });

  it("backend { error: { code, message } } döndüğünde aynı kod ve mesajla ApiError fırlatır", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          error: { code: "INSUFFICIENT_FUNDS", message: "Yetersiz nakit bakiyesi." },
        }),
        { status: 422, headers: { "Content-Type": "application/json" } }
      )
    );

    await expect(apiFetch("/orders", { method: "POST" })).rejects.toMatchObject({
      name: "ApiError",
      status: 422,
      code: "INSUFFICIENT_FUNDS",
      message: "Yetersiz nakit bakiyesi.",
    });
  });

  it("mesaj alanı yoksa kod üzerinden Türkçe ERROR_MESSAGES eşlemesini kullanır", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({}), { status: 401 })
    );

    try {
      await apiFetch("/me");
      expect.unreachable("ApiError fırlatılmalıydı");
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError);
      const apiErr = err as ApiError;
      expect(apiErr.status).toBe(401);
      expect(apiErr.code).toBe("NOT_AUTHENTICATED");
      expect(apiErr.message).toBe(ERROR_MESSAGES.NOT_AUTHENTICATED);
    }
  });

  it("FastAPI doğrulama dizisi ve boş 5xx cevabında anlamlı hata mesajı üretir", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(JSON.stringify({ detail: [{ msg: "geçersiz e-posta" }] }), { status: 422 })
    );
    await expect(apiFetch("/auth/register", { method: "POST" })).rejects.toMatchObject({
      status: 422,
      message: "geçersiz e-posta",
    });

    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(new Response("", { status: 502 }));
    await expect(apiFetch("/markets")).rejects.toMatchObject({
      status: 502,
      message: expect.stringContaining("Backend sunucusuna ulaşılamıyor"),
    });
  });

  it("ağ hatasında NETWORK_ERROR kodlu ApiError fırlatır", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("Failed to fetch"));
    await expect(apiFetch("/health")).rejects.toMatchObject({
      status: 0,
      code: "NETWORK_ERROR",
    });
  });
});
