import { DynamoDBClient } from "@aws-sdk/client-dynamodb";
import { DynamoDBDocumentClient, GetCommand, UpdateCommand } from "@aws-sdk/lib-dynamodb";

const region = process.env.AWS_REGION ?? "us-east-1";
const projectName = process.env.PROJECT_NAME ?? "SkyOwlNova";
const reservationsTable = `${projectName}Reservations`;
const flightsTable = `${projectName}Flights`;

const ddb = DynamoDBDocumentClient.from(new DynamoDBClient({ region }));

function toolSpec(name: string, description: string, schema: object) {
  return {
    toolSpec: {
      name,
      description,
      inputSchema: { json: JSON.stringify(schema) },
    },
  };
}

const lookupReservationSchema = {
  type: "object",
  properties: {
    confirmation_code: { type: "string", description: "Reservation confirmation code e.g. ABC123" },
    last_name: { type: "string", description: "Passenger last name for verification" },
  },
  required: ["confirmation_code", "last_name"],
};

const lookupSeatsSchema = {
  type: "object",
  properties: {
    flight_number: { type: "string", description: "Flight number e.g. OWL-101" },
    last_name: { type: "string", description: "Passenger last name" },
  },
  required: ["flight_number", "last_name"],
};

const changeSeatSchema = {
  type: "object",
  properties: {
    confirmation_code: { type: "string" },
    seat: { type: "string", description: "Current seat" },
    requested_seat: { type: "string", description: "Desired seat" },
    available_seats: {
      type: "array",
      items: { type: "string" },
      description: "List from lookup_available_seats",
    },
  },
  required: ["confirmation_code", "seat", "requested_seat", "available_seats"],
};

const refundSchema = {
  type: "object",
  properties: {
    loyalty_status: { type: "string", description: "platinum, gold, or guest" },
  },
  required: ["loyalty_status"],
};

export const availableTools = [
  toolSpec("lookup_reservation", "Look up a reservation by confirmation code and last name", lookupReservationSchema),
  toolSpec("lookup_available_seats", "List available seats on a flight", lookupSeatsSchema),
  toolSpec("change_seat", "Change passenger seat after listing available seats", changeSeatSchema),
  toolSpec("check_refund_eligibility", "Check refund eligibility by loyalty tier", refundSchema),
];

async function lookupReservation(args: { confirmation_code: string; last_name: string }) {
  const code = args.confirmation_code.toUpperCase().replace(/\s/g, "");
  const res = await ddb.send(new GetCommand({ TableName: reservationsTable, Key: { confirmation_code: code } }));
  const item = res.Item;
  if (!item) return { error: `No reservation found for ${code}` };
  if ((item.last_name as string).toLowerCase() !== args.last_name.toLowerCase()) {
    return { error: "Last name does not match." };
  }
  return item;
}

async function lookupAvailableSeats(args: { flight_number: string }) {
  const flightNumber = args.flight_number.toUpperCase().replace(/\s/g, "");
  const res = await ddb.send(new GetCommand({ TableName: flightsTable, Key: { flight_number: flightNumber } }));
  if (!res.Item) return { error: `Flight ${flightNumber} not found` };
  return { flight_number: flightNumber, available_seats: res.Item.available_seats ?? [] };
}

async function changeSeat(args: {
  confirmation_code: string;
  seat: string;
  requested_seat: string;
  available_seats: string[];
}) {
  const code = args.confirmation_code.toUpperCase().replace(/\s/g, "");
  if (!args.available_seats.includes(args.requested_seat)) {
    return { error: `Seat ${args.requested_seat} is not available`, available_seats: args.available_seats };
  }
  const res = await ddb.send(new GetCommand({ TableName: reservationsTable, Key: { confirmation_code: code } }));
  if (!res.Item) return { error: `No reservation for ${code}` };
  const flightNumber = res.Item.flight_number as string;

  await ddb.send(
    new UpdateCommand({
      TableName: reservationsTable,
      Key: { confirmation_code: code },
      UpdateExpression: "SET seat = :newSeat",
      ExpressionAttributeValues: { ":newSeat": args.requested_seat },
    })
  );

  const updatedSeats = args.available_seats.filter((s) => s !== args.requested_seat);
  updatedSeats.push(args.seat);
  await ddb.send(
    new UpdateCommand({
      TableName: flightsTable,
      Key: { flight_number: flightNumber },
      UpdateExpression: "SET available_seats = :seats",
      ExpressionAttributeValues: { ":seats": updatedSeats },
    })
  );

  return {
    success: true,
    confirmation_code: code,
    old_seat: args.seat,
    new_seat: args.requested_seat,
    flight_number: flightNumber,
  };
}

function checkRefundEligibility(args: { loyalty_status: string }) {
  const tier = (args.loyalty_status ?? "guest").toLowerCase();
  if (tier === "platinum") {
    return { eligible: true, message: "As a Platinum member you are eligible for a refund on this delayed flight." };
  }
  return { eligible: false, message: `As a ${tier} member you are not eligible for a refund on this fare.` };
}

const toolHandlers: Record<string, (args: Record<string, unknown>) => Promise<object> | object> = {
  lookup_reservation: lookupReservation as (args: Record<string, unknown>) => Promise<object>,
  lookup_available_seats: lookupAvailableSeats as (args: Record<string, unknown>) => Promise<object>,
  change_seat: changeSeat as (args: Record<string, unknown>) => Promise<object>,
  check_refund_eligibility: checkRefundEligibility as (args: Record<string, unknown>) => object,
};

export async function toolProcessor(toolName: string, toolArgs: string): Promise<object> {
  const args = JSON.parse(toolArgs) as Record<string, unknown>;
  const handler = toolHandlers[toolName.toLowerCase()];
  if (!handler) {
    return { message: `Tool ${toolName} not supported`, success: false };
  }
  return await handler(args);
}