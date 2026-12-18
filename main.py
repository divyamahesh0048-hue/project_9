"""Email a daily digest of Indian and international news RSS headlines."""

from email.message import EmailMessage
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo
import json
import os
import smtplib
import ssl
from getpass import getpass
import urllib.request
from urllib.parse import urlencode
import xml.etree.ElementTree as ET


FEEDS = {
    "International News": "https://feeds.bbci.co.uk/news/world/rss.xml",
    "Indian News": "https://www.thehindu.com/news/national/feeder/default.rss",
}
HEADLINES_PER_SECTION = 4


def get_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": "DailyBrief/1.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.loads(response.read().decode("utf-8"))


def get_weather(city):
    geo_url = "https://geocoding-api.open-meteo.com/v1/search?" + urlencode(
        {"name": city, "count": 1, "language": "en", "format": "json"}
    )
    locations = get_json(geo_url).get("results", [])
    if not locations:
        raise ValueError(f"Could not find city: {city}")
    location = locations[0]
    weather_url = "https://api.open-meteo.com/v1/forecast?" + urlencode(
        {
            "latitude": location["latitude"],
            "longitude": location["longitude"],
            "current": "temperature_2m,relative_humidity_2m,wind_speed_10m,precipitation",
            "daily": "temperature_2m_min,temperature_2m_max,precipitation_probability_max",
            "timezone": "Asia/Kolkata",
            "forecast_days": 1,
        }
    )
    data = get_json(weather_url)
    current = data["current"]
    daily = data["daily"]
    rain_chance = daily["precipitation_probability_max"][0]
    suggestion = (
        "Carry an umbrella; rain is possible today."
        if rain_chance is not None and rain_chance >= 40
        else "Keep water handy and wear light clothing."
    )
    return {
        "city": location["name"],
        "temperature": current["temperature_2m"],
        "humidity": current["relative_humidity_2m"],
        "wind": current["wind_speed_10m"],
        "low": daily["temperature_2m_min"][0],
        "high": daily["temperature_2m_max"][0],
        "rain_chance": rain_chance,
        "suggestion": suggestion,
    }


def get_items(feed_url):
    request = urllib.request.Request(
        feed_url, headers={"User-Agent": "DailyBrief/1.0"}
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        root = ET.fromstring(response.read())

    items = []
    for entry in root.findall(".//item")[:HEADLINES_PER_SECTION]:
        title = entry.findtext("title", default="").strip()
        link = entry.findtext("link", default="").strip()
        description = entry.findtext("description", default="").strip()
        if title and link:
            items.append((title, link, description))
    return items


def build_email(sections, weather, city, now):
    parts = [
        "<html><body style='margin:0;background:#f3f4f6;font-family:Arial,sans-serif;color:#1f2937'>",
        "<div style='max-width:680px;margin:24px auto;padding:28px;background:#fff;border-radius:12px'>",
        "<h1 style='font-size:24px;margin:0 0 6px'>📰 Your Daily Brief</h1>",
        f"<p style='color:#6b7280;font-size:13px;margin:0 0 24px'>{escape(now.strftime('%d %b %Y, %I:%M %p IST'))} · {escape(city)}</p>",
        "<h2 style='font-size:20px'>☀️ Weather</h2>",
    ]
    if weather:
        rain_line = (
            f"Chance of rain today: {weather['rain_chance']}%."
            if weather["rain_chance"] is not None
            else "Rain forecast is unavailable."
        )
        parts.append(
            "<div style='background:#eff6ff;padding:16px;border-radius:10px;line-height:1.6;font-size:14px'>"
            f"Current temperature in {escape(weather['city'])} is {weather['temperature']}°C "
            f"with humidity at {weather['humidity']}%. Wind is blowing at about {weather['wind']} km/h. "
            f"Today's low will be {weather['low']}°C and the high {weather['high']}°C. {rain_line}"
            f"<p style='margin-bottom:0'><strong>Suggestion:</strong> {escape(weather['suggestion'])}</p></div>"
        )
    else:
        parts.append("<p>Weather information is temporarily unavailable.</p>")

    for section, items in sections:
        icon = "🌍" if section == "International News" else "🇮🇳"
        parts.append(f"<h2 style='font-size:20px;margin-top:28px'>{icon} {escape(section)}</h2>")
        if not items:
            parts.append("<p>Headlines are temporarily unavailable.</p>")
            continue
        for title, link, description in items:
            parts.append(
                "<div style='border:1px solid #e5e7eb;border-radius:10px;padding:14px;margin:10px 0;line-height:1.55'>"
                f"<a style='color:#2563a6;text-decoration:none' href='{escape(link, quote=True)}'><strong>{escape(title)}</strong></a>"
                + (f"<p style='font-size:14px'>{escape(description)}</p>" if description else "")
                + "<p style='font-size:13px;color:#4b5563'><strong>Why it matters:</strong> "
                "Open the linked report for context and updates on this developing story.</p></div>"
            )
    parts.append(
        "<p style='font-size:11px;color:#9ca3af;margin-top:24px'>"
        "Weather: Open-Meteo. International headlines: BBC. Indian headlines: The Hindu.</p>"
        "</div></body></html>"
    )
    return "".join(parts)


def main():
    sender = os.environ.get("GMAIL_ADDRESS") or input("Gmail address: ").strip()
    recipient = os.environ.get("EMAIL_RECIPIENT") or input("Email recipient: ").strip()
    # getpass hides the App Password while it is typed into the terminal.
    raw_password = os.environ.get("GMAIL_APP_PASSWORD") or getpass(
        "Gmail App Password (hidden): "
    )
    # Google displays App Passwords in groups; remove any copied spaces.
    password = "".join(raw_password.split())
    if len(password) != 16:
        raise ValueError(
            "GMAIL_APP_PASSWORD must be Google's 16-character App Password. "
            "Do not use your passkey or normal Gmail password."
        )
    city = os.environ.get("CITY", "Coimbatore")
    now = datetime.now(ZoneInfo("Asia/Kolkata"))

    try:
        weather = get_weather(city)
    except Exception as error:
        print(f"Could not load weather for {city}: {error}")
        weather = None

    sections = []
    for name, url in FEEDS.items():
        try:
            sections.append((name, get_items(url)))
        except Exception as error:
            print(f"Could not load {name}: {error}")
            sections.append((name, []))

    message = EmailMessage()
    message["Subject"] = "Your Daily Brief: India and World News"
    message["From"] = sender
    message["To"] = recipient
    message.set_content("Your email app does not support HTML. Please view this message as HTML.")
    message.add_alternative(build_email(sections, weather, city, now), subtype="html")

    # Use implicit TLS on port 465. Some networks close port 587 before
    # STARTTLS completes, which causes SMTPServerDisconnected.
    context = ssl.create_default_context()
    try:
        with smtplib.SMTP_SSL(
            "smtp.gmail.com", 465, timeout=30, context=context
        ) as server:
            server.ehlo()
            server.login(sender, password)
            server.send_message(message)
    except smtplib.SMTPServerDisconnected as error:
        raise RuntimeError(
            "Gmail closed the connection during sign-in. Confirm that "
            "GMAIL_APP_PASSWORD is a current 16-character Google App Password "
            "(not your Google passkey or normal account password), and that "
            "GMAIL_ADDRESS is the same account that created it. If those are "
            "correct, try another network because the current network may be "
            "blocking Gmail SMTP on port 465."
        ) from error
    print("Daily news brief emailed successfully.")


if __name__ == "__main__":
    main()
