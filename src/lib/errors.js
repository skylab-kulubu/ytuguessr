/** Sunucunun hata kodlari (yanittaki `code`) ve oyuncuya gosterilen metinleri. */
const NO_SESSION = "Oturumun bulunamadı. Ana sayfadan yeni bir oyun başlat.";

const MESSAGES = {
  school_mail_required: "Okul maili gereklidir.",
  school_mail_invalid: "Sadece geçerli okul mailleri ile giriş yapılabilir.",
  validation_failed: "Girilen bilgi geçersiz.",
  token_missing: NO_SESSION,
  token_invalid: NO_SESSION,
  token_subject_missing: NO_SESSION,
  user_not_registered: NO_SESSION,
  session_invalid: NO_SESSION,
  game_in_progress: "Oyun tamamlanmadan tekrar başlatılamaz.",
  game_not_finished: "Oyun henüz tamamlanmadı.",
  event_not_found: "Etkinlik bulunamadı.",
  internal_error: "Sunucuda bir hata oluştu. Tekrar dene.",
};

export const errorCode = (error) => error?.response?.data?.code;

/**
 * Metni koda gore secer. Kod yoksa (sunucunun eski surumu) ya da taninmiyorsa sunucunun
 * `detail` metni, o da yoksa `fallback`. Dogrulama hatalarinda `detail` bir listedir, gosterilmez.
 */
export function errorMessage(error, fallback) {
  const code = errorCode(error);
  if (Object.hasOwn(MESSAGES, code ?? "")) return MESSAGES[code];
  const detail = error?.response?.data?.detail;
  return typeof detail === "string" && detail ? detail : fallback;
}

/** Bitmemis oyunun ozeti istendi. Kod gondermeyen sunucuda bu ucun tek 400'u budur. */
export function isGameNotFinished(error) {
  const code = errorCode(error);
  return code ? code === "game_not_finished" : error?.response?.status === 400;
}
