// The backend API client, one module per resource; import everything from `@/lib/api`.

export {
  ApiError,
  freshSession,
  messageOf,
  OFFLINE,
  setSessionRefresher,
  SignedOutError,
  SOMETHING_WENT_WRONG,
} from "@/lib/api/http";
export * from "@/lib/api/meetings";
export * from "@/lib/api/transcript";
export {
  type Finding,
  listVerdicts,
  type MaterialCitation,
  type Verdict,
  type WebCitation,
} from "@/lib/api/verdicts";
export { muteVoice, type VoiceState } from "@/lib/api/voice";
export { getChatAnswers, muteChatAnswers } from "@/lib/api/chat";
export * from "@/lib/api/materials";
export * from "@/lib/api/asks";
export * from "@/lib/api/export";
export * from "@/lib/api/artifacts";
export * from "@/lib/api/deckThemes";
