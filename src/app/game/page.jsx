"use client";

import dynamic from "next/dynamic";
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useQueryClient } from "@tanstack/react-query";
import { useGuard } from "@/lib/hooks/useGuard";
import { useHandleQuestion } from "@/lib/hooks/useHandleQuestion";
import { ROUND_COUNT } from "@/lib/constants";
import { errorMessage } from "@/lib/errors";

import PanoramaViewer from "./components/PanoramaViewer";
import HUD from "./components/hud/HUD";
import ResultModal from "./components/result/ResultModal";
import { GameLoadingScreen } from "../components/LoadingScreen";

const GuessMap = dynamic(() => import("./components/GuessMap"), {
  ssr: false,
  loading: () => null,
});

export default function GamePage() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { statusQuery, safeGuess, safeNext, guessMut, nextMut } = useGuard();

  const status = statusQuery.data;

  const { question, deadline, remaining, guess, actual, setGuess, formattedDistance } =
    useHandleQuestion({ status, nextMut, guessMut, safeNext, safeGuess });

  const [showMap, setShowMap] = useState(false);
  /* Tur -> kazanilan puan. Sunucu gecmis turlari dondurmuyor; sayfa yenilenirse
     seritteki eski turlar puansiz (orta tonda) gorunur. */
  const [scores, setScores] = useState({});
  const [retrying, setRetrying] = useState(false);

  useEffect(() => {
    const data = guessMut.data;
    if (!data) return;
    setScores((s) => ({ ...s, [data.question_number]: data.earned_score }));
  }, [guessMut.data]);

  useEffect(() => {
    if (
      statusQuery.isFetched &&
      !statusQuery.isFetching &&
      status &&
      status.has_active_game === false &&
      !guessMut.isSuccess
    ) {
      router.push("/");
    }
  }, [statusQuery.isFetched, statusQuery.isFetching, status, router, guessMut.isSuccess]);

  const handlePick = useCallback((lat, lng) => setGuess([lat, lng]), [setGuess]);

  /* Yeni tur gelene kadar ekrandaki fotograf eski turun; ona bakarak yapilan tahmin
     sunucuda yeni tura yazilabilir. */
  const roundReady = !nextMut.isPending && !nextMut.isError;

  const handleConfirmGuess = useCallback(() => {
    if (!guess || !roundReady) return;
    safeGuess({ lat: guess[0], lng: guess[1] });
    setShowMap(false);
  }, [guess, roundReady, safeGuess]);

  const roundResult = guessMut.isSuccess ? guessMut.data : null;

  useEffect(() => {
    if (roundResult || !guess) return;
    const onKey = (e) => {
      if (e.repeat || (e.key !== " " && e.key !== "Enter")) return;
      // Odak bir butondaysa tarayici zaten tikliyor; ikinci kez gondermeyelim.
      if (e.target instanceof Element && e.target.closest("button, a, input, textarea")) return;
      e.preventDefault();
      handleConfirmGuess();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [roundResult, guess, handleConfirmGuess]);

  // isPending: sekme gizliyken sorgu duraklar; o zaman isLoading false olur ama durum hala yoktur.
  if (statusQuery.isPending) return <GameLoadingScreen />;
  // Elde durum varken arka plandaki bir hata oyunu kapatmaz; sonraki sorguda yenilenir.
  if (statusQuery.isLoadingError) {
    return (
      <GameLoadingScreen
        error={errorMessage(statusQuery.error, "Sunucudan durum alınamadı.")}
        onRetry={() => statusQuery.refetch()}
      />
    );
  }

  if (status && status.has_active_game === false && !guessMut.isSuccess) {
    return <GameLoadingScreen />;
  }

  if (nextMut.isError) {
    return (
      <GameLoadingScreen
        title="Tur yüklenemedi"
        error={errorMessage(nextMut.error, "Sunucuya ulaşılamadı.")}
        onRetry={() => {
          setRetrying(true);
          safeNext();
        }}
      />
    );
  }
  // Hata sonrasi yeni tur gelene kadar eski fotograf gorunmesin.
  if ((nextMut.isPending && nextMut.failureCount > 0) || (retrying && nextMut.data !== question)) {
    return <GameLoadingScreen />;
  }

  const round = roundResult?.question_number ?? question?.question_number ?? status?.question_number ?? 1;
  const known = roundResult ? { ...scores, [round]: roundResult.earned_score } : scores;
  const rounds = Array.from({ length: ROUND_COUNT }, (_, i) => {
    const n = i + 1;
    if (n in known) return { state: "done", score: known[n] };
    if (n < round) return { state: "done" };
    return { state: n === round ? "current" : "todo" };
  });

  const guessStatus = !roundReady ? "waiting" : guessMut.isPending ? "pending" : guessMut.isError ? "error" : "idle";

  return (
    <div className="page-enter relative h-[100dvh] w-full overflow-hidden bg-canvas text-ink">
      {question?.image_url && !status.game_over && (
        <PanoramaViewer
          key={question.image_url}
          imageUrl={question.image_url}
          showHint={question.question_number === 1}
        />
      )}

      {!status.game_over && !roundResult && (
        <HUD
          secondsLeft={remaining}
          deadline={deadline}
          round={round}
          rounds={rounds}
          score={status?.current_score}
        />
      )}

      {!roundResult && (
        <GuessMap
          marker={guess}
          onPick={handlePick}
          onToggleMap={() => setShowMap((v) => !v)}
          onConfirm={handleConfirmGuess}
          status={guessStatus}
          showMap={showMap}
          secondsLeft={remaining}
        />
      )}

      {roundResult && (
        <ResultModal
          score={roundResult.earned_score}
          totalScore={roundResult.current_score}
          distanceKm={roundResult.distance_km}
          formattedDistance={formattedDistance}
          guessCoords={guess}
          correctCoords={actual}
          questionNumber={roundResult.question_number}
          maxQuestions={ROUND_COUNT}
          rounds={rounds}
          onNext={() => {
            guessMut.reset();
            setRetrying(false);
            safeNext();
          }}
          onSummary={() => {
            queryClient.invalidateQueries({ queryKey: ["summary"] });
            router.push("/summary");
          }}
        />
      )}
    </div>
  );
}
