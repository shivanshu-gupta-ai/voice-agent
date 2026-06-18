import { AudioType, AudioMediaType, TextMediaType } from "./types";
import { SKYOWL_SYSTEM_PROMPT } from "./prompts";

export const DefaultInferenceConfiguration = {
  maxTokens: 1024,
  topP: 0.9,
  temperature: 0.6,
};

export const DefaultAudioInputConfiguration = {
  audioType: "SPEECH" as AudioType,
  encoding: "base64",
  mediaType: "audio/lpcm" as AudioMediaType,
  sampleRateHertz: 8000,
  sampleSizeBits: 16,
  channelCount: 1,
};

export const DefaultToolSchema = JSON.stringify({
  $schema: "http://json-schema.org/draft-07/schema#",
  type: "object",
  properties: {},
  required: [],
});

export const DefaultTextConfiguration = { mediaType: "text/plain" as TextMediaType };

export const DefaultSystemPrompt = SKYOWL_SYSTEM_PROMPT;

export const NOVA_MODEL_ID = process.env.NOVA_MODEL_ID ?? "amazon.nova-sonic-v1:0";

export const DefaultAudioOutputConfiguration = {
  ...DefaultAudioInputConfiguration,
  sampleRateHertz: 8000,
  voiceId: process.env.NOVA_VOICE_ID ?? "matthew",
};