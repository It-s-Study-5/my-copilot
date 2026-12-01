// Code Impact 엔진이 올바른 JSON을 내지 못했을 때 사용자에게 보여줄 문구를 고른다.
// 엔진은 단계가 바뀔 때마다 stderr에 `code-impact phase=<static|model|tool> t=<초>`를 남긴다.

export const IMPACT_FAILURE = {
  notRunnable:
    "분석 엔진을 실행하지 못했습니다. 다시 설치하거나 개발진에게 문의해 주세요.",
  projectTooLarge:
    "프로젝트 규모가 커서 시간 안에 분석하지 못했습니다. 개발진들이 열심히 개발 중입니다.\n조금만 기다려주세요",
  modelDelayed:
    "AI 모델의 응답이 지연되어 시간 안에 분석하지 못했습니다. 네트워크 연결을 확인한 뒤 다시 시도해 주세요.",
  internal: "분석 엔진 내부 오류가 발생했습니다. 다시 시도해주세요",
} as const;

type ExecFailure = { code?: string | number | null; killed?: boolean } | null;

/** AI 응답을 기다린 시간(초). 각 단계는 다음 기록까지, 마지막 단계는 종료 시점(elapsed)까지 이어진 것으로 본다. */
function modelSeconds(stderr: string, elapsed: number): number {
  // Windows의 Python은 stderr 줄 끝을 \r\n으로 쓴다.
  const phases = [
    ...stderr.matchAll(/^code-impact phase=(\w+) t=([\d.]+)\r?$/gm),
  ].map(([, name, at]) => ({ name, at: Number(at) }));
  return phases.reduce(
    (total, phase, index) =>
      phase.name === "model"
        ? total + Math.max(0, (phases[index + 1]?.at ?? elapsed) - phase.at)
        : total,
    0,
  );
}

/** error/stderr는 execFile 콜백 값, elapsedMs는 실행부터 종료까지 걸린 시간. */
export function impactFailure(
  error: ExecFailure,
  stderr: string,
  elapsedMs: number,
): string {
  if (error?.code === "ENOENT" || error?.code === "EACCES") {
    return IMPACT_FAILURE.notRunnable;
  }
  // 출력 한도 초과도 프로세스를 끊어 killed가 되므로 시간 초과에서 뺀다.
  if (error?.killed && error.code !== "ERR_CHILD_PROCESS_STDIO_MAXBUFFER") {
    const elapsed = elapsedMs / 1000;
    const model = modelSeconds(stderr, elapsed);
    // 마지막 단계만 보면 정적 분석에 대부분을 쓰고 AI 호출 중에 끊긴 경우를 AI 지연으로 오판한다.
    return model > elapsed - model
      ? IMPACT_FAILURE.modelDelayed
      : IMPACT_FAILURE.projectTooLarge;
  }
  return IMPACT_FAILURE.internal;
}
