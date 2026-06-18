#!/usr/bin/env python3
"""Seed DynamoDB tables for SkyOwl Nova Sonic voice demo."""

import logging
import os
import sys
from pathlib import Path

import boto3
from dotenv import load_dotenv

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger(__name__)

load_dotenv(Path(__file__).resolve().parents[1] / ".env")

REGION = os.environ.get("AWS_REGION", "us-east-1")
PROJECT = os.environ.get("PROJECT_NAME", "SkyOwlNova")
RESERVATIONS_TABLE = f"{PROJECT}Reservations"
FLIGHTS_TABLE = f"{PROJECT}Flights"

RESERVATIONS = [
    {
        "confirmation_code": "ABC123",
        "first_name": "Jane",
        "last_name": "Smith",
        "flight_number": "OWL-101",
        "departure": "SFO",
        "arrival": "JFK",
        "date": "2026-05-15",
        "seat": "14A",
        "ticket_status": "confirmed",
        "loyalty_status": "platinum",
    },
    {
        "confirmation_code": "DEF456",
        "first_name": "Alice",
        "last_name": "Williams",
        "flight_number": "OWL-101",
        "departure": "SFO",
        "arrival": "JFK",
        "date": "2026-05-15",
        "seat": "7C",
        "ticket_status": "confirmed",
        "loyalty_status": "gold",
    },
    {
        "confirmation_code": "PQR789",
        "first_name": "Bob",
        "last_name": "Johnson",
        "flight_number": "OWL-101",
        "departure": "SFO",
        "arrival": "JFK",
        "date": "2026-05-15",
        "seat": "22B",
        "ticket_status": "confirmed",
        "loyalty_status": "guest",
    },
]

FLIGHTS = [
    {
        "flight_number": "OWL-101",
        "departure": "SFO",
        "arrival": "JFK",
        "departure_time": "08:00",
        "arrival_time": "16:30",
        "gate": "B42",
        "flight_status": "delayed",
        "available_seats": ["14B", "14C", "22A"],
    },
]


def ensure_tables():
    client = boto3.client("dynamodb", region_name=REGION)
    for name, key in [
        (RESERVATIONS_TABLE, "confirmation_code"),
        (FLIGHTS_TABLE, "flight_number"),
    ]:
        try:
            client.describe_table(TableName=name)
            logger.info("Table exists: %s", name)
        except client.exceptions.ResourceNotFoundException:
            logger.info("Creating table: %s", name)
            client.create_table(
                TableName=name,
                KeySchema=[{"AttributeName": key, "KeyType": "HASH"}],
                AttributeDefinitions=[{"AttributeName": key, "AttributeType": "S"}],
                BillingMode="PAY_PER_REQUEST",
            )
            waiter = client.get_waiter("table_exists")
            waiter.wait(TableName=name)


def seed():
    ensure_tables()
    dynamodb = boto3.resource("dynamodb", region_name=REGION)
    for r in RESERVATIONS:
        dynamodb.Table(RESERVATIONS_TABLE).put_item(Item=r)
        logger.info("Seeded %s (%s %s)", r["confirmation_code"], r["first_name"], r["last_name"])
    for f in FLIGHTS:
        dynamodb.Table(FLIGHTS_TABLE).put_item(Item=f)
        logger.info("Seeded flight %s", f["flight_number"])


if __name__ == "__main__":
    try:
        seed()
    except Exception as exc:
        logger.error("Seed failed: %s", exc)
        sys.exit(1)