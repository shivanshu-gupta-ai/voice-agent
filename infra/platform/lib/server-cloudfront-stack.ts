/**
 * ECS Fargate + ALB + CloudFront for Nova Sonic voice agent.
 * Single container — FastAPI + Strands BidiAgent + Twilio Media Streams.
 */

import { CfnOutput, Duration, Names, RemovalPolicy, Stack, type StackProps } from "aws-cdk-lib";
import * as cloudfront from "aws-cdk-lib/aws-cloudfront";
import * as origins from "aws-cdk-lib/aws-cloudfront-origins";
import * as ec2 from "aws-cdk-lib/aws-ec2";
import * as ecr from "aws-cdk-lib/aws-ecr";
import * as ecs from "aws-cdk-lib/aws-ecs";
import * as elbv2 from "aws-cdk-lib/aws-elasticloadbalancingv2";
import * as iam from "aws-cdk-lib/aws-iam";
import * as logs from "aws-cdk-lib/aws-logs";
import * as s3 from "aws-cdk-lib/aws-s3";
import * as secretsmanager from "aws-cdk-lib/aws-secretsmanager";
import * as wafv2 from "aws-cdk-lib/aws-wafv2";
import { Construct } from "constructs";
import {
  addTargetGroupAlarms,
  buildContainerSecrets,
  buildWafRules,
  configureServiceAutoscaling,
  getDesiredCount,
  getLogRetention,
  getRemovalPolicy,
  getTaskResources,
  grantSecretRead,
} from "./production-config";

export interface ServerCloudFrontStackProps extends StackProps {
  projectName: string;
  ecrRepoName: string;
  novaVoiceEnv: Record<string, string>;
  appSecret: secretsmanager.ISecret;
  isProduction: boolean;
}

export class ServerCloudFrontStack extends Stack {
  constructor(scope: Construct, id: string, props: ServerCloudFrontStackProps) {
    super(scope, id, props);

    const { projectName, ecrRepoName, novaVoiceEnv, appSecret, isProduction } = props;
    const taskResources = getTaskResources(isProduction);
    const containerSecrets = buildContainerSecrets(appSecret);
    const containerPort = 8080;

    const vpc = ec2.Vpc.fromLookup(this, "Vpc", { isDefault: true });
    const ecrRepo = ecr.Repository.fromRepositoryName(this, "EcrRepo", ecrRepoName);

    const logGroup = new logs.LogGroup(this, "NovaVoiceLogGroup", {
      logGroupName: `/ecs/${projectName}-nova-voice`,
      retention: getLogRetention(isProduction),
      removalPolicy: getRemovalPolicy(isProduction),
    });

    const cluster = new ecs.Cluster(this, "Cluster", {
      vpc,
      clusterName: `${projectName}-cf-cluster`,
    });

    const suffix = Names.uniqueId(this).slice(-8).toLowerCase();
    const accessLogsBucket = new s3.Bucket(this, "AccessLogsBucket", {
      bucketName: `${projectName.toLowerCase()}-access-logs-${this.account}-${suffix}`,
      encryption: s3.BucketEncryption.S3_MANAGED,
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      objectOwnership: s3.ObjectOwnership.OBJECT_WRITER,
      enforceSSL: true,
      removalPolicy: getRemovalPolicy(isProduction),
      autoDeleteObjects: !isProduction,
    });

    const alb = new elbv2.ApplicationLoadBalancer(this, "Alb", {
      vpc,
      internetFacing: true,
      idleTimeout: Duration.seconds(3600),
    });
    alb.logAccessLogs(accessLogsBucket, "alb");

    const listener = alb.addListener("HttpListener", {
      port: 80,
      protocol: elbv2.ApplicationProtocol.HTTP,
      open: true,
    });

    const webAcl = new wafv2.CfnWebACL(this, "WebAcl", {
      scope: "CLOUDFRONT",
      defaultAction: { allow: {} },
      visibilityConfig: {
        sampledRequestsEnabled: true,
        cloudWatchMetricsEnabled: true,
        metricName: `${projectName}-waf`,
      },
      rules: buildWafRules(projectName, isProduction),
    });

    const distribution = new cloudfront.Distribution(this, "Distribution", {
      comment: `${projectName} Nova Sonic Voice`,
      enableLogging: true,
      logBucket: accessLogsBucket,
      logFilePrefix: "cloudfront/",
      webAclId: webAcl.attrArn,
      defaultBehavior: {
        origin: new origins.HttpOrigin(alb.loadBalancerDnsName, {
          protocolPolicy: cloudfront.OriginProtocolPolicy.HTTP_ONLY,
        }),
        viewerProtocolPolicy: cloudfront.ViewerProtocolPolicy.REDIRECT_TO_HTTPS,
        allowedMethods: cloudfront.AllowedMethods.ALLOW_ALL,
        cachePolicy: cloudfront.CachePolicy.CACHING_DISABLED,
        originRequestPolicy: cloudfront.OriginRequestPolicy.ALL_VIEWER,
      },
    });

    const cfDomain = distribution.distributionDomainName;

    const taskRole = new iam.Role(this, "NovaVoiceTaskRole", {
      assumedBy: new iam.ServicePrincipal("ecs-tasks.amazonaws.com"),
    });

    taskRole.addToPrincipalPolicy(
      new iam.PolicyStatement({
        effect: iam.Effect.ALLOW,
        actions: [
          "bedrock:InvokeModel",
          "bedrock:InvokeModelWithResponseStream",
          "bedrock:InvokeModelWithBidirectionalStream",
        ],
        resources: [
          `arn:aws:bedrock:${this.region}::foundation-model/amazon.nova*`,
          `arn:aws:bedrock:${this.region}:${this.account}:inference-profile/*`,
        ],
      })
    );

    taskRole.addToPrincipalPolicy(
      new iam.PolicyStatement({
        effect: iam.Effect.ALLOW,
        actions: ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:Query"],
        resources: [
          `arn:aws:dynamodb:${this.region}:${this.account}:table/${projectName}Reservations`,
          `arn:aws:dynamodb:${this.region}:${this.account}:table/${projectName}Flights`,
        ],
        conditions: { Bool: { "aws:SecureTransport": "true" } },
      })
    );

    const taskDef = new ecs.FargateTaskDefinition(this, "NovaVoiceTaskDef", {
      cpu: taskResources.cpu,
      memoryLimitMiB: taskResources.memoryLimitMiB,
      taskRole,
    });

    grantSecretRead(appSecret, taskDef);

    taskDef.addContainer("nova-voice", {
      image: ecs.ContainerImage.fromEcrRepository(ecrRepo, "nova-voice"),
      containerName: "nova-voice",
      portMappings: [{ containerPort }],
      environment: {
        ...novaVoiceEnv,
        AWS_REGION: this.region,
        PORT: String(containerPort),
        PUBLIC_HOST: cfDomain,
        TWILIO_VOICE_PUBLIC_DOMAIN: cfDomain,
        DEPLOYMENT_MODE: isProduction ? "production" : "demo",
      },
      secrets: containerSecrets,
      logging: ecs.LogDrivers.awsLogs({
        logGroup,
        streamPrefix: `${projectName}-nova-voice`,
      }),
    });

    const targetGroup = new elbv2.ApplicationTargetGroup(this, "NovaVoiceTg", {
      vpc,
      port: containerPort,
      protocol: elbv2.ApplicationProtocol.HTTP,
      targetType: elbv2.TargetType.IP,
      healthCheck: {
        path: "/health",
        healthyHttpCodes: "200",
        interval: Duration.seconds(30),
        timeout: Duration.seconds(10),
      },
    });

    listener.addTargetGroups("NovaVoiceDefault", { targetGroups: [targetGroup] });

    const service = new ecs.FargateService(this, "NovaVoiceService", {
      cluster,
      taskDefinition: taskDef,
      serviceName: `${projectName}-nova-voice`,
      desiredCount: getDesiredCount(isProduction),
      assignPublicIp: true,
      healthCheckGracePeriod: Duration.seconds(180),
      minHealthyPercent: 100,
      circuitBreaker: { rollback: true },
    });

    service.attachToApplicationTargetGroup(targetGroup);
    configureServiceAutoscaling(this, service, isProduction, "NovaVoice");
    addTargetGroupAlarms(this, targetGroup, projectName, "nova-voice", isProduction);

    new CfnOutput(this, "CloudFrontDomain", {
      value: cfDomain,
      description: "CloudFront domain for Twilio webhooks",
    });

    new CfnOutput(this, "IncomingCallUrl", {
      value: `https://${cfDomain}/incoming-call`,
      description: "Twilio Voice webhook URL",
    });

    new CfnOutput(this, "MediaStreamUrl", {
      value: `wss://${cfDomain}/media-stream`,
      description: "Twilio Media Streams WebSocket",
    });

    new CfnOutput(this, "ClusterName", { value: cluster.clusterName });
    new CfnOutput(this, "NovaVoiceServiceName", { value: service.serviceName });
    new CfnOutput(this, "AlbDnsName", { value: alb.loadBalancerDnsName });
  }
}