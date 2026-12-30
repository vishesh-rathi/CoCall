import { z } from "zod";

import { meetingPath, request } from "@/lib/api/http";

const ChatAnswersSchema = z.object({ muted: z.boolean() });

/** Whether CoCall answers `@CoCall` in the meeting's chat (security review F5). */
export const getChatAnswers = (id: string) =>
  request(ChatAnswersSchema, "GET", `${meetingPath(id)}/chat`);

/** Owner or Delegate: muted, CoCall ignores `@CoCall` in chat until unmuted. */
export const muteChatAnswers = (id: string, muted: boolean) =>
  request(ChatAnswersSchema, "POST", `${meetingPath(id)}/chat/mute`, { muted });
