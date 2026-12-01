import assert from "node:assert/strict"
import { test } from "node:test"
import { IMPACT_FAILURE, impactFailure } from "../src/impact-error"

const killed = { killed: true, code: null }
const phases = (...lines: [string, number][]) => lines.map(([name, at]) => `code-impact phase=${name} t=${at}\n`).join("")

test("Python이나 엔진을 실행할 수 없으면 설치 안내를 보여준다", () => {
  assert.equal(impactFailure({ code: "ENOENT" }, "", 50), IMPACT_FAILURE.notRunnable)
  assert.equal(impactFailure({ code: "EACCES" }, "", 50), IMPACT_FAILURE.notRunnable)
})

test("정적 분석 도중 시간 초과면 프로젝트 규모 문구를 보여준다", () => {
  assert.equal(impactFailure(killed, phases(["static", 0.3]), 180_000), IMPACT_FAILURE.projectTooLarge)
  // 단계 기록이 남기 전에 끊긴 경우도 정적 분석으로 본다.
  assert.equal(impactFailure(killed, "", 180_000), IMPACT_FAILURE.projectTooLarge)
})

test("정적 분석에 170초를 쓰고 AI 호출 중에 끊기면 프로젝트 규모로 판별한다", () => {
  assert.equal(impactFailure(killed, phases(["static", 0.3], ["model", 170]), 180_000), IMPACT_FAILURE.projectTooLarge)
})

test("대부분의 시간을 AI 응답 대기에 쓰고 끊기면 AI 지연 문구를 보여준다", () => {
  const stderr = phases(["static", 0.3], ["model", 2], ["tool", 62], ["model", 63])
  assert.equal(impactFailure(killed, stderr, 180_000), IMPACT_FAILURE.modelDelayed)
  // Windows의 Python은 줄 끝을 \r\n으로 쓴다.
  assert.equal(impactFailure(killed, stderr.replaceAll("\n", "\r\n"), 180_000), IMPACT_FAILURE.modelDelayed)
})

test("Traceback이나 출력 한도 초과는 내부 오류로 보여준다", () => {
  const traceback = `${phases(["static", 0.3])}Traceback (most recent call last):\n  ...\nAttributeError: 'NoneType' object has no attribute 'type'\n`
  assert.equal(impactFailure({ code: 1, killed: false }, traceback, 1_200), IMPACT_FAILURE.internal)
  assert.equal(impactFailure({ code: "ERR_CHILD_PROCESS_STDIO_MAXBUFFER", killed: true }, "", 5_000), IMPACT_FAILURE.internal)
})

test("프로젝트 규모 문구는 두 줄로 표시된다", () => {
  assert.equal(
    IMPACT_FAILURE.projectTooLarge,
    "프로젝트 규모가 커서 시간 안에 분석하지 못했습니다. 개발진들이 열심히 개발 중입니다.\n조금만 기다려주세요",
  )
})
