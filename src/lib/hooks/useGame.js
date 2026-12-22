import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import * as svc from "../api";

/* ---------------------------------------------------------------------
 * Oyunu başlat (anasayfa)
 * Oyunu başlatmak için backend'e istek gönderir.
 * --------------------------------------------------------------------- */
export const useStartGame = () => {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: svc.startGame,
    onSuccess: async () => {
      await qc.invalidateQueries({ queryKey: ["status"] });
      await qc.fetchQuery({ queryKey: ["status"], queryFn: svc.getStatus });
    },
  });
};

/* ---------------------------------------------------------------------
 * Aktif soru bilgisi
 * Backend'den aktif soru bilgisi alır.
 * Her 1 saniyede bir backend'e istek gönderir. (Oyunun var olduğunun kontrolü)
 * --------------------------------------------------------------------- */
export const useCurrentStatus = () =>
  useQuery({
    queryKey: ["status"],
    queryFn : svc.getStatus,
    refetchOnMount: "always",
    // Varsayılan kip çevrimdışıyken isteği sessizce bekletir; hata ekranda görünsün.
    networkMode: "always",
  });

/* ---------------------------------------------------------------------
 * Tahmin gönder
 * Kullanıcının tahminini backend'e gönderir.
 * Tahmin gönderildiğinde status cache’ini invalid eder.
 * Girdi olarak: { lat, lng } alır.
 * --------------------------------------------------------------------- */
export const useGuess = () => {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ lat, lng }) => svc.makeGuess(lat, lng),
    // Sozu donmuyor: donerse sonuc, durum yenilenene kadar (hata verirse saniyelerce) bekler.
    onSuccess : () => { qc.invalidateQueries({ queryKey: ["status"] }); },
  });
};

/* ---------------------------------------------------------------------
 * Sonraki soruya geç
 * Backend'den bir sonraki soruyu alır.
 * Sorular arasında geçiş yapıldığında status cache’ini invalid eder.
 * Sunucu 15 saniyede cevap vermez ya da 5xx dönerse 1, 2 ve 4 saniye arayla üç kez daha dener
 * (aynı soru döner); 4xx cevap denemekle değişmez, hemen hata olur.
 * Sekme gizliyken React Query yeni denemeyi sekme görünene kadar bekletir.
 * --------------------------------------------------------------------- */
const NEXT_RETRIES = 3;

export const useNextQuestion = () => {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: svc.nextQuestion,
    // Varsayılan kip çevrimdışıyken isteği sessizce bekletir; hata ekranda görünsün.
    networkMode: "always",
    retry: (failures, error) => failures < NEXT_RETRIES && !(error?.response?.status < 500),
    retryDelay: (attempt) => 1000 * 2 ** attempt,
    // Sozu donmuyor: donerse sonuc, durum yenilenene kadar (hata verirse saniyelerce) bekler.
    onSuccess : () => { qc.invalidateQueries({ queryKey: ["status"] }); },
  });
};
