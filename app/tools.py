"""SkyOwl airline tools for Strands BidiAgent."""

import os

import boto3
from strands import tool

_region = os.environ.get("AWS_REGION", "us-east-1")
_project = os.environ.get("PROJECT_NAME", "SkyOwlNova")
_ddb = boto3.resource("dynamodb", region_name=_region)
_reservations = _ddb.Table(f"{_project}Reservations")
_flights = _ddb.Table(f"{_project}Flights")


@tool
def lookup_reservation(confirmation_code: str, last_name: str) -> dict:
    """Look up a reservation by confirmation code and last name."""
    code = confirmation_code.upper().replace(" ", "")
    item = _reservations.get_item(Key={"confirmation_code": code}).get("Item")
    if not item:
        return {"error": f"No reservation found for {code}"}
    if item.get("last_name", "").lower() != last_name.lower():
        return {"error": "Last name does not match."}
    return item


@tool
def lookup_available_seats(flight_number: str, last_name: str) -> dict:
    """List available seats on a flight (last_name for verification context)."""
    flight = flight_number.upper().replace(" ", "")
    item = _flights.get_item(Key={"flight_number": flight}).get("Item")
    if not item:
        return {"error": f"Flight {flight} not found"}
    return {"flight_number": flight, "available_seats": item.get("available_seats", [])}


@tool
def change_seat(
    confirmation_code: str,
    seat: str,
    requested_seat: str,
    available_seats: list[str],
) -> dict:
    """Change seat after confirming requested_seat is in available_seats."""
    code = confirmation_code.upper().replace(" ", "")
    if requested_seat not in available_seats:
        return {"error": f"Seat {requested_seat} not available", "available_seats": available_seats}
    res = _reservations.get_item(Key={"confirmation_code": code}).get("Item")
    if not res:
        return {"error": f"No reservation for {code}"}
    flight_number = res["flight_number"]
    _reservations.update_item(
        Key={"confirmation_code": code},
        UpdateExpression="SET seat = :s",
        ExpressionAttributeValues={":s": requested_seat},
    )
    updated = [s for s in available_seats if s != requested_seat] + [seat]
    _flights.update_item(
        Key={"flight_number": flight_number},
        UpdateExpression="SET available_seats = :a",
        ExpressionAttributeValues={":a": updated},
    )
    return {"success": True, "old_seat": seat, "new_seat": requested_seat, "flight_number": flight_number}


@tool
def check_refund_eligibility(loyalty_status: str) -> dict:
    """Check refund eligibility by loyalty tier (platinum, gold, guest)."""
    tier = loyalty_status.lower()
    if tier == "platinum":
        return {"eligible": True, "message": "You are eligible for a refund as a Platinum member."}
    return {"eligible": False, "message": f"{tier.title()} members are not eligible for a refund on this fare."}


SKYOWL_TOOLS = [lookup_reservation, lookup_available_seats, change_seat, check_refund_eligibility]