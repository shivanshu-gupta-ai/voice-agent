import { CfnOutput, RemovalPolicy, Stack, type StackProps } from "aws-cdk-lib";
import * as dynamodb from "aws-cdk-lib/aws-dynamodb";
import { Construct } from "constructs";

export interface DataStackProps extends StackProps {
  projectName: string;
}

export class DataStack extends Stack {
  constructor(scope: Construct, id: string, props: DataStackProps) {
    super(scope, id, props);

    const { projectName } = props;

    const reservationsTable = new dynamodb.Table(this, "ReservationsTable", {
      tableName: `${projectName}Reservations`,
      partitionKey: { name: "confirmation_code", type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      encryption: dynamodb.TableEncryption.AWS_MANAGED,
      pointInTimeRecoverySpecification: { pointInTimeRecoveryEnabled: true },
      removalPolicy: RemovalPolicy.DESTROY,
    });

    const flightsTable = new dynamodb.Table(this, "FlightsTable", {
      tableName: `${projectName}Flights`,
      partitionKey: { name: "flight_number", type: dynamodb.AttributeType.STRING },
      billingMode: dynamodb.BillingMode.PAY_PER_REQUEST,
      encryption: dynamodb.TableEncryption.AWS_MANAGED,
      pointInTimeRecoverySpecification: { pointInTimeRecoveryEnabled: true },
      removalPolicy: RemovalPolicy.DESTROY,
    });

    new CfnOutput(this, "ReservationsTableName", { value: reservationsTable.tableName });
    new CfnOutput(this, "FlightsTableName", { value: flightsTable.tableName });
  }
}