#!/usr/bin/env node

import "source-map-support/register";
import * as path from "path";
import * as dotenv from "dotenv";
import * as cdk from "aws-cdk-lib";
import { DataStack } from "../lib/data-stack";
import { isProductionMode, stripSecretKeys } from "../lib/production-config";
import { SecretsStack } from "../lib/secrets-stack";
import { ServerCloudFrontStack } from "../lib/server-cloudfront-stack";

const envPath = path.resolve(__dirname, "../../../.env");
const envConfig = dotenv.config({ path: envPath }).parsed || {};

const projectName = envConfig.PROJECT_NAME || "SkyOwlNova";
const region = envConfig.AWS_REGION || "us-east-1";
const ecrRepoName = `${projectName.toLowerCase()}-repo`;
const production = isProductionMode(envConfig);

const app = new cdk.App();
const awsEnv: cdk.Environment = {
  account: process.env.CDK_DEFAULT_ACCOUNT,
  region,
};

const novaVoiceKeys = [
  "PROJECT_NAME",
  "LOG_LEVEL",
  "NOVA_MODEL_ID",
  "NOVA_VOICE_ID",
  "TWILIO_ACCOUNT_SID",
  "TWILIO_PHONE_NUMBER",
];

const novaVoiceEnvRaw: Record<string, string> = {};
for (const key of novaVoiceKeys) {
  if (envConfig[key]) novaVoiceEnvRaw[key] = envConfig[key];
}
novaVoiceEnvRaw.PROJECT_NAME = projectName;
const novaVoiceEnv = stripSecretKeys(novaVoiceEnvRaw);

const secretsStack = new SecretsStack(app, `${projectName}-Secrets`, {
  env: awsEnv,
  description: `${projectName} — Secrets Manager`,
  projectName,
  isProduction: production,
});

new DataStack(app, `${projectName}-Data`, {
  env: awsEnv,
  description: `${projectName} — DynamoDB tables`,
  projectName,
});

const serverStack = new ServerCloudFrontStack(app, `${projectName}-ServerCloudFront`, {
  env: awsEnv,
  description: `${projectName} — ECS + CloudFront Nova Sonic voice`,
  projectName,
  ecrRepoName,
  novaVoiceEnv,
  appSecret: secretsStack.secret,
  isProduction: production,
});

serverStack.addDependency(secretsStack);