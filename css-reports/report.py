"""Python script to fetch a customisation report from the Guild website."""

import csv
import io
import re
import ssl
from collections.abc import Mapping
from datetime import datetime
from typing import TYPE_CHECKING, Final

import aiohttp
import bs4
import certifi
from bs4 import BeautifulSoup

if TYPE_CHECKING:
    from http.cookies import Morsel

BASE_HEADERS: Final[Mapping[str, str]] = {
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Expires": "0",
}

SALES_FROM_DATE_KEY: Final[str] = "ctl00$ctl00$Main$AdminPageContent$drDateRange$txtFromDate"
SALES_FROM_TIME_KEY: Final[str] = "ctl00$ctl00$Main$AdminPageContent$drDateRange$txtFromTime"
SALES_TO_DATE_KEY: Final[str] = "ctl00$ctl00$Main$AdminPageContent$drDateRange$txtToDate"
SALES_TO_TIME_KEY: Final[str] = "ctl00$ctl00$Main$AdminPageContent$drDateRange$txtToTime"


ssl_context: ssl.SSLContext = ssl.create_default_context(cafile=certifi.where())


async def check_or_refresh_cookie(org_id: str, auth_cookie: str) -> str:
    """Queries the org page and the cookie will either be returned if valid or a new cookie returned."""
    async with (
        aiohttp.ClientSession(headers=BASE_HEADERS, cookies={".AspNet.SharedCookie": auth_cookie}) as session,
        session.get(f"https://www.guildofstudents.com/organisation/admin/{org_id}") as response,
    ):
        await response.text()

        returned_asp_cookie: Morsel[str] | None = response.cookies.get(".AspNet.SharedCookie")

        return returned_asp_cookie.value if returned_asp_cookie else auth_cookie


async def get_msl_context(url: str, auth_cookie: str) -> tuple[dict[str, str], dict[str, str]]:
    """Get the required context headers, data and cookies to make a request to MSL."""

    BASE_COOKIES: Mapping[str, str] = {
        ".AspNet.SharedCookie": auth_cookie,
    }

    data_fields: dict[str, str] = {}
    cookies: dict[str, str] = {}
    async with (
        aiohttp.ClientSession(headers=BASE_HEADERS, cookies=BASE_COOKIES) as http_session,
        http_session.get(url=url, ssl=ssl_context) as field_data,
    ):
        data_response = BeautifulSoup(
            markup=await field_data.text(),
            features="html.parser",
        )

        for field in data_response.find_all(name="input"):
            if isinstance(field, bs4.Tag):
                if field.get("type") in ["submit", "image", "button"]:
                    continue

                if field.get("name") and field.get("value") is not None:
                    data_fields[str(field.get("name"))] = str(field.get("value"))

        for cookie in field_data.cookies:
            cookie_morsel: Morsel[str] | None = field_data.cookies.get(cookie)
            if cookie_morsel is not None:
                cookies[cookie] = cookie_morsel.value
        cookies[".AspNet.SharedCookie"] = auth_cookie

    if "Login" in data_response.title.string:  # type: ignore[union-attr, operator]
        print("Redirected to login page!")
        print(url)
        raise ValueError("Redirected to login page!")

    print(f"Successfully retrieved the requested context with url: {url}")

    return data_fields, cookies


async def fetch_report_url_and_cookies(
    auth_cookie: str,
    org_id: str,
    from_date: datetime,
    to_date: datetime,
    report_type: str,
) -> tuple[str | None, dict[str, str]]:
    """Fetch the specified report from the guild website."""
    SALES_REPORTS_URL: Final[str] = f"https://www.guildofstudents.com/organisation/salesreports/{org_id}/"
    data_fields, cookies = await get_msl_context(url=SALES_REPORTS_URL, auth_cookie=auth_cookie)

    form_data: dict[str, str] = {
        SALES_FROM_DATE_KEY: from_date.strftime("%d/%m/%Y"),
        SALES_FROM_TIME_KEY: from_date.strftime("%H:%M"),
        SALES_TO_DATE_KEY: to_date.strftime("%d/%m/%Y"),
        SALES_TO_TIME_KEY: to_date.strftime("%H:%M"),
        "__EVENTTARGET": f"ctl00$ctl00$Main$AdminPageContent$lb{report_type}",
        "__EVENTARGUMENT": "",
    }

    # data_fields.pop("ctl00$ctl00$search$btnSubmit")
    # data_fields.pop("ctl00$ctl00$ctl17$btnSubmit")

    data_fields.update(form_data)

    async with (
        aiohttp.ClientSession(headers=BASE_HEADERS, cookies=cookies) as session_v2,
        session_v2.post(url=SALES_REPORTS_URL, data=data_fields, ssl=ssl_context) as http_response,
    ):
        if http_response.status != 200:
            print("Returned a non 200 status code!!")
            print(http_response)
            return None, {}

        response_html: str = await http_response.text()

    soup = BeautifulSoup(response_html, "html.parser")
    report_viewer_div: bs4.Tag | None = soup.find("div", {"id": "report_viewer_wrapper"})
    if not report_viewer_div or report_viewer_div.text.strip() == "":
        print("Failed to load the reports.")
        print(soup)
        print(report_viewer_div)
        raise ValueError("Failed to load the reports.")

    if "no transactions" in response_html:
        print("No transactions were found!")
        raise ValueError("No transactions were found!")

    match = re.search(r'ExportUrlBase":"(.*?)"', response_html)
    if not match:
        print("Failed to find the report export url from the http response.")
        print(response_html)
        raise ValueError("Failed to find the report export url from the http response.")

    urlbase: str = match.group(1).replace(r"\u0026", "&").replace("\\/", "/")
    if not urlbase:
        print("Failed to construct report url!")
        print(match)
        raise ValueError("Failed to construct report url!")

    return f"https://guildofstudents.com/{urlbase}CSV", cookies


async def get_product_customisations(
    product_names: list[str],
    auth_cookie: str,
    org_id: str,
    from_date_input: datetime,
    to_date_input: datetime,
    report_type: str,
) -> io.BytesIO:
    """Get the customisation report for the given products."""
    report_url, cookies = await fetch_report_url_and_cookies(
        auth_cookie=auth_cookie,
        org_id=org_id,
        from_date=from_date_input,
        to_date=to_date_input,
        report_type=report_type,
    )

    if report_url is None:
        print("Failed to retrieve customisations report URL.")
        raise ValueError("Failed to retrieve customisations report URL.")

    async with (
        aiohttp.ClientSession(headers=BASE_HEADERS, cookies=cookies) as file_session,
        file_session.get(url=report_url, ssl=ssl_context) as file_response,
    ):
        if file_response.status != 200:
            print("Customisation report file session returned a non 200 status code.")
            print(file_response)
            raise ValueError("Customisation report file session returned a non 200 status code.")

        print("Successfully retrieved customisation report: " + ", ".join(product_names))

        report = io.StringIO((await file_response.read()).decode("utf-8"), newline="")
        output = io.StringIO(newline="")

        # write the first 4 lines of the file (header and metadata)
        for _ in range(4):
            output.write(report.readline())

        # write the rest of the file, but only the rows for the products
        rows = [row for row in csv.reader(report) if row and any(name in row[0] for name in product_names)]

        missing = [name for name in product_names if not any(name in row[0] for row in rows)]
        if missing:
            raise ValueError("No rows found for: " + ", ".join(missing))

        csv.writer(output).writerows(rows)

        return io.BytesIO(output.getvalue().encode("utf-8"))
