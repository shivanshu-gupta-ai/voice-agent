import { Duration, RemovalPolicy } from "aws-cdk-lib";
import * as cloudwatch from "aws-cdk-lib/aws-cloudwatch";
import * as ecs from "aws-cdk-lib/aws-ecs";
import * as elbv2 from "aws-cdk-lib/aws-elasticloadbalancingv2";
import * as logs from "aws-cdk-lib/aws-logs";
import * as secretsmanager from "aws-cdk-lib/aws-secretsmanager";
import * as wafv2 from "aws-cdk-lib/aws-wafv2";
import { Construct } from "constructs";

export const SECRET_KEYS = [
  "TWILIO_AUTH_TOKEN",
  "TWILIO_API_KEY",
  "TWILIO_API_SECRET",
] as const;

export function isProductionMode(envConfig: Record<string, string>): boolean {
  return (envConfig.DEPLOYMENT_MODE || "demo").toLowerCase() === "production";
}

export function getLogRetention(isProduction: boolean): logs.RetentionDays {
  return isProduction ? logs.RetentionDays.ONE_MONTH : logs.RetentionDays.ONE_WEEK;
}

export function getRemovalPolicy(isProduction: boolean): RemovalPolicy {
  return isProduction ? RemovalPolicy.RETAIN : RemovalPolicy.DESTROY;
}

export function getDesiredCount(isProduction: boolean): number {
  return isProduction ? 2 : 1;
}

export function getTaskResources(isProduction: boolean): {
  cpu: number;
  memoryLimitMiB: number;
} {
  return isProduction
    ? { cpu: 1024, memoryLimitMiB: 2048 }
    : { cpu: 512, memoryLimitMiB: 1024 };
}

export function stripSecretKeys(env: Record<string, string>): Record<string, string> {
  const environment = { ...env };
  for (const key of SECRET_KEYS) {
    delete environment[key];
  }
  return environment;
}

export function buildContainerSecrets(
  secret: secretsmanager.ISecret
): Record<string, ecs.Secret> {
  const secrets: Record<string, ecs.Secret> = {};
  for (const key of SECRET_KEYS) {
    secrets[key] = ecs.Secret.fromSecretsManager(secret, key);
  }
  return secrets;
}

export function grantSecretRead(
  secret: secretsmanager.ISecret,
  taskDefinition: ecs.FargateTaskDefinition
): void {
  secret.grantRead(taskDefinition.obtainExecutionRole());
}

export function buildWafRules(
  projectName: string,
  isProduction: boolean
): wafv2.CfnWebACL.RuleProperty[] {
  const rules: wafv2.CfnWebACL.RuleProperty[] = [
    {
      name: "RateLimitPerIP",
      priority: 1,
      action: { block: {} },
      statement: {
        rateBasedStatement: {
          limit: isProduction ? 500 : 200,
          aggregateKeyType: "IP",
        },
      },
      visibilityConfig: {
        sampledRequestsEnabled: true,
        cloudWatchMetricsEnabled: true,
        metricName: `${projectName}-rate-limit`,
      },
    },
  ];

  if (isProduction) {
    rules.push({
      name: "AWSManagedRulesCommon",
      priority: 2,
      overrideAction: { none: {} },
      statement: {
        managedRuleGroupStatement: {
          vendorName: "AWS",
          name: "AWSManagedRulesCommonRuleSet",
        },
      },
      visibilityConfig: {
        sampledRequestsEnabled: true,
        cloudWatchMetricsEnabled: true,
        metricName: `${projectName}-common-rules`,
      },
    });
  }

  return rules;
}

export function configureServiceAutoscaling(
  scope: Construct,
  service: ecs.FargateService,
  isProduction: boolean,
  idPrefix: string
): void {
  if (!isProduction) return;

  const scaling = service.autoScaleTaskCount({ minCapacity: 2, maxCapacity: 6 });
  scaling.scaleOnCpuUtilization(`${idPrefix}CpuScaling`, {
    targetUtilizationPercent: 70,
    scaleInCooldown: Duration.seconds(120),
    scaleOutCooldown: Duration.seconds(60),
  });
}

export function addTargetGroupAlarms(
  scope: Construct,
  targetGroup: elbv2.ApplicationTargetGroup,
  projectName: string,
  idPrefix: string,
  isProduction: boolean
): void {
  if (!isProduction) return;

  new cloudwatch.Alarm(scope, `${idPrefix}Target5xxAlarm`, {
    alarmName: `${projectName}-${idPrefix}-target-5xx`,
    metric: targetGroup.metricHttpCodeTarget(elbv2.HttpCodeTarget.TARGET_5XX_COUNT, {
      period: Duration.minutes(5),
    }),
    threshold: 10,
    evaluationPeriods: 2,
    comparisonOperator: cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
    treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
  });
}