import asyncio
import io
from datetime import datetime
from typing import Final, LiteralString

from apscheduler.schedulers.background import BackgroundScheduler  # type: ignore[import-untyped]
from flask import Flask, Response, jsonify, request, send_file
from report import check_or_refresh_cookie, get_product_customisations

app = Flask("css-reports")


TRUE_VALUES: Final[set[LiteralString]] = {"true", "1", "t", "y", "yes", "on"}


# (organisation ID, cookie the user sends) -> latest refreshed cookie
persistent_cookies: dict[tuple[str, str], str] = {}


async def refresh_persistent_cookies() -> None:
    for (org_id, original_cookie), latest_cookie in list(persistent_cookies.items()):
        persistent_cookies[(org_id, original_cookie)] = await check_or_refresh_cookie(org_id, latest_cookie)


@app.route("/customisation_report", methods=["GET"])
async def fetch_customisation_report() -> tuple[Response, int] | Response:
    # Retrieve query parameters
    auth_cookie: str | None = request.args.get("auth_cookie")
    organisation_id: str | None = request.args.get("organisation_id")
    report_type: str | None = request.args.get("report_type")
    product_name: str | None = request.args.get("product_name")
    product_names: str | None = request.args.get("product_names")
    start_date: str | None = request.args.get("start_date")
    end_date: str | None = request.args.get("end_date")
    persist: str | None = request.args.get("persist")

    if not auth_cookie or not organisation_id:
        return jsonify({"error": "An auth token and organisation id are required."}), 400

    # product_name is used exactly as sent, product_names is a comma-separated list
    names: list[str] = (
        [product_name]
        if product_name
        else [name.strip() for name in (product_names or "").split(",") if name.strip()]
    )

    if not names:
        return jsonify({"error": "Either product_name or product_names is required."}), 400

    if product_name and product_names:
        return jsonify({"error": "Both product_name and product_names cannot be provided."}), 400

    if not report_type:
        report_type = "Customisations"

    if report_type not in ["Customisations", "Purchasers", "Sales"]:
        return jsonify({"error": "Invalid report type specified."}), 400

    start_date_dt: datetime
    end_date_dt: datetime

    try:
        start_date_dt = datetime.strptime(start_date or "2000-01-01", "%Y-%m-%d")
        end_date_dt = datetime.strptime(end_date or "2100-01-01", "%Y-%m-%d")
    except ValueError:
        return jsonify({"error": "Invalid date format. Use YYYY-MM-DD."}), 400

    prod_cookie: str

    if persist and persist.lower().strip() in TRUE_VALUES:
        prod_cookie = persistent_cookies.setdefault((organisation_id, auth_cookie), auth_cookie)
    else:
        prod_cookie = auth_cookie

    try:
        # Generate the CSV file
        csv_file: io.BytesIO = await get_product_customisations(
            product_names=names,
            auth_cookie=prod_cookie,
            org_id=organisation_id,
            from_date_input=start_date_dt,
            to_date_input=end_date_dt,
            report_type=report_type,
        )

        # Return the file as a response
        return send_file(csv_file, as_attachment=True, download_name="customisations.csv")
    except Exception as e:  # noqa: BLE001
        return jsonify({"error": str(e)}), 500


if __name__ == "__main__":
    # from waitress import serve

    scheduler = BackgroundScheduler()
    scheduler.add_job(func=lambda: asyncio.run(refresh_persistent_cookies()), trigger="interval", minutes=5)
    scheduler.start()
    app.run(host="0.0.0.0", port=8000, debug=True)
