import assert from "node:assert/strict";
import { test } from "node:test";
import { errorMessage, isGameNotFinished } from "../src/lib/errors.js";

const failed = (status, data) => ({ message: `Request failed with status code ${status}`, response: { status, data } });

test("the code decides the text, not detail", () => {
  assert.equal(
    errorMessage(failed(401, { code: "token_missing", detail: "Token eksik." }), "yedek"),
    "Oturumun bulunamadı. Ana sayfadan yeni bir oyun başlat.",
  );
});

test("without a known code the server's detail is shown", () => {
  assert.equal(errorMessage(failed(400, { detail: "Okul maili gereklidir." }), "yedek"), "Okul maili gereklidir.");
  assert.equal(errorMessage(failed(400, { code: "yeni_kod", detail: "Yeni metin." }), "yedek"), "Yeni metin.");
  assert.equal(errorMessage(failed(400, { code: "toString", detail: "Yeni metin." }), "yedek"), "Yeni metin.");
});

test("a validation list is never shown", () => {
  const detail = [{ loc: ["body", "school_mail"], msg: "value is not a valid email address" }];
  assert.equal(errorMessage(failed(422, { detail }), "yedek"), "yedek");
  assert.equal(errorMessage(failed(422, { code: "validation_failed", detail }), "yedek"), "Girilen bilgi geçersiz.");
});

test("no usable answer: the fallback", () => {
  assert.equal(errorMessage(new Error("Network Error"), "yedek"), "yedek");
  assert.equal(errorMessage(failed(502, "<html>"), "yedek"), "yedek");
  assert.equal(errorMessage(undefined, "yedek"), "yedek");
});

test("an unfinished game, with and without the code", () => {
  assert.equal(isGameNotFinished(failed(400, { code: "game_not_finished" })), true);
  assert.equal(isGameNotFinished(failed(400, { detail: "Kullanıcı oyunu henüz tamamlamamış." })), true);
  assert.equal(isGameNotFinished(failed(400, { code: "request_malformed" })), false);
  assert.equal(isGameNotFinished(failed(401, { detail: "Token eksik." })), false);
  assert.equal(isGameNotFinished(null), false);
});
