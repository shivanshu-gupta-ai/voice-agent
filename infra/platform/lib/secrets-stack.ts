import { CfnOutput, Stack, type StackProps } from "aws-cdk-lib";
import * as secretsmanager from "aws-cdk-lib/aws-secretsmanager";
import { Construct } from "constructs";
import { getRemovalPolicy } from "./production-config";

export interface SecretsStackProps extends StackProps {
  projectName: string;
  isProduction: boolean;
}

export class SecretsStack extends Stack {
  public readonly secret: secretsmanager.ISecret;

  constructor(scope: Construct, id: string, props: SecretsStackProps) {
    super(scope, id, props);

    const secretName = `${props.projectName}/app-secrets`;

    this.secret = new secretsmanager.Secret(this, "AppSecrets", {
      secretName,
      description: `${props.projectName} Nova Sonic Twilio secrets`,
      removalPolicy: getRemovalPolicy(props.isProduction),
    });

    new CfnOutput(this, "AppSecretsArn", {
      value: this.secret.secretArn,
      exportName: `${props.projectName}-AppSecretsArn`,
    });
  }
}