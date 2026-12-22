// @vitest-environment jsdom
import assert from "node:assert/strict";
import { onlineManager, QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, test, vi } from "vitest";
import * as api from "@/lib/api";
import GamePage from "@/app/game/page";

vi.mock("@/lib/api", () => ({ getStatus: vi.fn(), nextQuestion: vi.fn(), makeGuess: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));
vi.mock("@/app/game/components/PanoramaViewer", () => ({ default: ({ imageUrl }) => <p>{imageUrl}</p> }));
// The Leaflet maps: only the guess map's props matter here.
vi.mock("next/dynamic", () => ({
  default: () => function MapStub({ onPick, onConfirm, status }) {
    return onConfirm ? (
      <>
        <button onClick={() => onPick(41.02, 28.89)}>Haritada seç</button>
        <button onClick={onConfirm}>Tahmin et</button>
        <output>{status}</output>
      </>
    ) : null;
  },
}));

const router = { push: vi.fn() };
const question = (n) => ({ question_number: n, image_url: `/tur-${n}.jpg`, time_left: 60 });
const refused = (status, data = {}) => Object.assign(new Error("refused"), { response: { status, data } });
const offline = () => new Error("Network Error");

let visibility;
const setVisibility = (state) => act(async () => {
  visibility = state;
  document.dispatchEvent(new Event("visibilitychange"));
  window.dispatchEvent(new Event("visibilitychange"));
});
const pass = (ms) => act(() => vi.advanceTimersByTimeAsync(ms));
const click = (name) => act(async () => {
  fireEvent.click(screen.getByRole("button", { name }));
  await vi.advanceTimersByTimeAsync(10);
});
// Counted: printing a DOM element in a failed comparison can use up the memory.
const absent = (text) => assert.equal(screen.queryAllByText(text).length, 0, `"${text}" is on screen`);
const asked = () => api.nextQuestion.mock.calls.length;

/** The server takes every request and never answers. Returns how many it got. */
function silentServer() {
  let sent = 0;
  vi.stubGlobal("XMLHttpRequest", class {
    upload = {};
    open() {}
    setRequestHeader() {}
    abort() {}
    send() {
      sent += 1;
      if (this.timeout) setTimeout(() => this.ontimeout(), this.timeout);
    }
  });
  return () => sent;
}

/** realRetries: the status request is retried as on the site, not given up at once. */
async function open({ realRetries = false } = {}) {
  render(
    <QueryClientProvider client={new QueryClient(realRetries ? {} : { defaultOptions: { queries: { retry: false } } })}>
      <GamePage />
    </QueryClientProvider>,
  );
  await pass(50);
}

/** Round 1 is answered; the result screen offers the next round. */
async function answerRoundOne() {
  api.nextQuestion.mockResolvedValueOnce(question(1));
  await open();
  await click("Haritada seç");
  await click("Tahmin et");
  assert.equal(api.makeGuess.mock.calls.length, 1);
  await pass(1000);
}

beforeEach(() => {
  vi.useFakeTimers();
  visibility = "visible";
  Object.defineProperty(document, "visibilityState", { configurable: true, get: () => visibility });
  api.getStatus.mockResolvedValue({ has_active_game: true, current_score: 0, question_number: 1 });
  api.makeGuess.mockResolvedValue({
    question_number: 1, current_score: 500, earned_score: 500, distance_km: 0.1,
    actual_lat: 41.02, actual_lng: 28.89, time_sec: 5,
  });
});

afterEach(() => {
  onlineManager.setOnline(true);
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.resetAllMocks();
});

test("a question that arrives is asked for once", async () => {
  api.nextQuestion.mockResolvedValue(question(1));
  await open();
  await pass(5000);
  assert.equal(asked(), 1);
  assert.ok(screen.getByText("/tur-1.jpg"));
});

test("a failing first question: growing pauses, then the player decides", async () => {
  api.nextQuestion.mockRejectedValue(offline());
  await open();
  assert.equal(asked(), 1);
  for (const [seconds, total] of [[1, 2], [2, 3], [4, 4]]) {
    await pass(seconds * 1000 - 100);
    assert.equal(asked(), total - 1);
    await pass(100);
    assert.equal(asked(), total);
  }
  assert.ok(screen.getByText("Tur yüklenemedi"));
  assert.ok(screen.getByText("Sunucuya ulaşılamadı."));
  await pass(60_000);
  assert.equal(asked(), 4);

  api.nextQuestion.mockResolvedValue(question(1));
  await click("Tekrar dene");
  assert.equal(asked(), 5);
  assert.ok(screen.getByText("/tur-1.jpg"));
  absent("Tur yüklenemedi");
});

test("a hidden tab does not ask again until it is seen", async () => {
  api.nextQuestion.mockRejectedValueOnce(offline()).mockResolvedValue(question(1));
  await open();
  await setVisibility("hidden");
  await pass(60_000);
  assert.equal(asked(), 1);
  await setVisibility("visible");
  await pass(50);
  assert.equal(asked(), 2);
  assert.ok(screen.getByText("/tur-1.jpg"));
});

test("a question that never answers is given up after 15 seconds", async () => {
  const sent = silentServer();
  const { nextQuestion } = await vi.importActual("@/lib/api");
  api.nextQuestion.mockImplementation(nextQuestion);
  await open();
  await pass(14_000);
  assert.equal(sent(), 1);
  await pass(2500);
  assert.equal(sent(), 2);
  await pass(52_000);
  assert.equal(sent(), 4);
  assert.ok(screen.getByText("Tur yüklenemedi"));
  assert.ok(screen.getByText("Sunucuya ulaşılamadı."));
});

test("a refusal is not repeated; its code decides the text", async () => {
  api.nextQuestion.mockRejectedValue(refused(401, { code: "token_missing", detail: "Token eksik." }));
  await open();
  await pass(60_000);
  assert.equal(asked(), 1);
  assert.ok(screen.getByText("Oturumun bulunamadı. Ana sayfadan yeni bir oyun başlat."));
});

test("a failing next round shows the error instead of the old photo", async () => {
  await answerRoundOne();
  api.nextQuestion.mockRejectedValue(refused(500, { code: "internal_error" }));
  await click(/Sonraki tur/);
  absent("/tur-1.jpg");
  await pass(7000);
  assert.ok(screen.getByText("Tur yüklenemedi"));
  assert.ok(screen.getByText("Sunucuda bir hata oluştu. Tekrar dene."));
  fireEvent.keyDown(document.body, { key: "Enter" });
  assert.equal(api.makeGuess.mock.calls.length, 1);

  let arrive;
  api.nextQuestion.mockReturnValue(new Promise((resolve) => { arrive = resolve; }));
  await click("Tekrar dene");
  assert.ok(screen.getByText("Oyun hazırlanıyor"));
  absent("/tur-1.jpg");
  await act(async () => { arrive(question(2)); await vi.advanceTimersByTimeAsync(10); });
  assert.ok(screen.getByText("/tur-2.jpg"));
  await click("Haritada seç");
  await click("Tahmin et");
  assert.equal(api.makeGuess.mock.calls.length, 2);
});

test("no guess is sent while the next round is on its way", async () => {
  await answerRoundOne();
  let arrive;
  api.nextQuestion.mockReturnValue(new Promise((resolve) => { arrive = resolve; }));
  await click(/Sonraki tur/);
  assert.ok(screen.getByText("waiting"));
  await click("Tahmin et");
  fireEvent.keyDown(document.body, { key: "Enter" });
  assert.equal(api.makeGuess.mock.calls.length, 1);
  await act(async () => { arrive(question(2)); await vi.advanceTimersByTimeAsync(10); });
  assert.ok(screen.getByText("/tur-2.jpg"));
  assert.ok(screen.getByText("idle"));
});

test("a failed status check in mid-game keeps the game on screen", async () => {
  api.nextQuestion.mockResolvedValue(question(1));
  await open();
  const before = api.getStatus.mock.calls.length;
  api.getStatus.mockRejectedValue(refused(500, { code: "internal_error" }));
  await setVisibility("hidden");
  await setVisibility("visible"); // back to the tab: the status is asked for again
  await pass(50);
  assert.ok(api.getStatus.mock.calls.length > before);
  absent("Oyun yüklenemedi");
  assert.ok(screen.getByText("/tur-1.jpg"));

  await click("Haritada seç");
  await click("Tahmin et"); // asked for again after the guess
  assert.ok(screen.getByRole("button", { name: /Sonraki tur/ }));
});

test("no status at all: the error offers a retry that starts the game", async () => {
  api.getStatus.mockRejectedValueOnce(offline());
  api.nextQuestion.mockResolvedValue(question(1));
  await open();
  assert.ok(screen.getByText("Oyun yüklenemedi"));
  assert.ok(screen.getByText("Sunucudan durum alınamadı."));
  assert.equal(asked(), 0);
  await click("Tekrar dene");
  await pass(50);
  absent("Oyun yüklenemedi");
  assert.ok(screen.getByText("/tur-1.jpg"));
});

test("a hidden tab without a status yet waits, then starts the game", async () => {
  api.getStatus.mockRejectedValueOnce(offline());
  api.nextQuestion.mockResolvedValue(question(1));
  await open({ realRetries: true });
  await setVisibility("hidden");
  await pass(10_000);
  assert.equal(api.getStatus.mock.calls.length, 1);
  assert.ok(screen.getByText("Oyun hazırlanıyor"));
  await setVisibility("visible");
  await pass(50);
  assert.ok(screen.getByText("/tur-1.jpg"));
});

test("offline without a status yet: the error, then a retry", async () => {
  onlineManager.setOnline(false);
  api.getStatus.mockRejectedValue(offline());
  api.nextQuestion.mockResolvedValue(question(1));
  await open({ realRetries: true });
  assert.ok(screen.getByText("Oyun hazırlanıyor"));
  await pass(7000);
  assert.ok(screen.getByText("Sunucudan durum alınamadı."));

  onlineManager.setOnline(true);
  api.getStatus.mockResolvedValue({ has_active_game: true, current_score: 0, question_number: 1 });
  await click("Tekrar dene");
  await pass(50);
  assert.ok(screen.getByText("/tur-1.jpg"));
});

test("a status request that never answers is given up", async () => {
  const sent = silentServer();
  const { getStatus } = await vi.importActual("@/lib/api");
  api.getStatus.mockImplementation(getStatus);
  await open({ realRetries: true });
  await pass(68_000); // four times 15 seconds and the pauses between them
  assert.equal(sent(), 4);
  assert.ok(screen.getByText("Oyun yüklenemedi"));
});

test.each([
  ["fails", () => Promise.reject(refused(500, { code: "internal_error" }))],
  ["never answers", () => new Promise(() => {})],
])("the result and the next round do not wait for a status that %s", async (_name, answer) => {
  api.nextQuestion.mockResolvedValueOnce(question(1)).mockResolvedValue(question(2));
  await open({ realRetries: true });
  api.getStatus.mockImplementation(answer);
  await click("Haritada seç");
  await click("Tahmin et");
  assert.ok(screen.getByRole("button", { name: /Sonraki tur/ }));
  await pass(1000);
  await click(/Sonraki tur/);
  assert.ok(screen.getByText("/tur-2.jpg"));
  assert.ok(screen.getByText("idle"));
});
