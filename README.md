# PVPC Next

PVPC Next is a custom Home Assistant integration that retrieves the Spanish PVPC electricity prices by hour and exposes them as sensors for automations, dashboards, and energy views.

Official PVPC prices: https://www.esios.ree.es/en/pvpc

---

## What's new vs the integrated version

- New PVPC sensors that expose key attributes as standalone entities (e.g., tariff, current/next period, hours to next period, min/max price, price levels, better prices ahead, and time to better price).
- Calculated sensors for price levels (current, next and next best price), based on each day's min/max PVPC range (`price_ratio` buckets).
- Average Price Today sensor for daily price tracking.
- Configurable Better Price Target (default: very cheap) to pick the next neutral/cheap/very cheap window; if none match, it falls back to the lowest available future price.
- National holidays handled via a forked `aiopvpc` library that uses `spanish-pvpc-holidays` (source-selectable via `python-holidays` or direct `csv` from seg-social.es; no hardcoded yearly tables).
- General bugfixes, hardening, and stability improvements — including resilience to malformed public-API responses (wrong `Content-Type` or ZIP-wrapped data) so public-mode sensors don't get stuck unavailable.

---

## Features

- Hourly PVPC prices for Spain.
- Mainland demand, wind and photovoltaic forecasts on demand. Four optional sensors show the current forecast hour, including residual load.
- Sensors for current price and detailed price attributes.
- Current Price Level, Next Best Level, and Next Price Level sensors.
- Next Best Price, Next Best In, Next Price, and Next Price In sensors.
- Average Price Today sensor for daily price tracking.
- Configurable Better Price Target for the Next Best sensors (default: very cheap, with a fallback to the lowest available future price if no target match).
- Configurable Price Mode for Current Price: `pvpc` (default) or `indexed` (indexed mode requires private API + token).
- Optional Reference Price sensor: shows `Current Indexed Price` in PVPC mode, or `Current PVPC` in Indexed mode.
- Tariff selection by geographic zone and contracted power (P1 and P3).
- Diagnostic sensors for API source and data IDs (PVPC, and optional private API data IDs).
- Works with automations and energy dashboards.
- Lightweight, async, and HA friendly.

---

## Sensors

- Price sensors: Current Price; private API adds Injection Price, optional mode-dependent Reference Price (`Current Indexed Price` or `Current PVPC`), MAG tax, and OMIE Price (MAG tax and OMIE Price are disabled by default).
- Attribute sensors: Tariff, Current Period, Current Power Period, Next Power Period, Next Power Period In, Next Period, Next Period In, Available Power, Min Price, Max Price, Avg. Price Today, Next Best Price, Next Price, Next Price In, Next Best In, Better Prices Ahead, Current Price Level, Next Price Level, Next Best Level.
- Diagnostic sensors: PVPC Data ID, API Source, Price Mode; private API adds Injection Price Data ID, MAG Tax Data ID, and OMIE Price Data ID (MAG/OMIE data IDs are disabled by default).
- [Mainland forecast sensors](#mainland-forecast-sensors) for private entries, disabled by default.

---

## Configuration & behavior

- Indexed mode changes Current Price. The separate level, average, min/max, next-price, best-price and count sensors continue to describe PVPC.
- Price levels are relative to each day's price range (very cheap to very expensive).
- Better Price Target thresholds use `price_ratio` buckets: neutral <= 0.60, cheap <= 0.40, very cheap <= 0.20 (ratios are relative to each day's min/max range).
- Better Price Target options: neutral, cheap, very cheap (default: very cheap). Next Best Price, Next Best In, and Next Best Level point to the next hour that meets the target or better, and fall back to the lowest available future price if none match.
- Price periods (P1/P2/P3) and power periods (P1/P3) follow different rules; see the Endesa overview [here](https://www.endesa.com/es/blog/blog-de-endesa/horarios-luz-valle-punta-llano) and EnergiaXXI notes [here](https://www.energiaxxi.com/es/facturas/cambios-factura-luz).
- Price periods for "2.0TD Península / Baleares / Canarias": weekdays P1 10:00-14:00 and 18:00-22:00; P2 08:00-10:00, 14:00-18:00, 22:00-00:00; P3 00:00-08:00; weekends and eligible national holidays are P3 all day.
- Price periods for "2.0TD Ceuta / Melilla": weekdays P1 11:00-15:00 and 19:00-23:00; P2 08:00-11:00, 15:00-19:00, 23:00-00:00; P3 00:00-08:00; weekends and eligible national holidays are P3 all day.
- Power periods (both regions): weekdays P1 08:00-00:00 and P3 00:00-08:00; weekends and national holidays are P3 all day (no P2 for power).
- Tariff selection controls the geographic zone (Península/Baleares/Canarias vs Ceuta/Melilla).
- Contracted power (P1 and P3) is used to compute the Available Power sensor (in W).
- Change Better Price Target via **Settings -> Devices & Integrations -> PVPC Next -> Configure**.
- Change Current Price mode via **Settings -> Devices & Integrations -> PVPC Next -> Configure** (`indexed` is available only with private API enabled and API token configured).
- In `indexed` mode the Current Price is computed as `PVPC − market adjustment` (ESIOS indicator `2108`); there is no separate adjustment sensor. The optional Reference Price sensor then shows the `Current PVPC` value (and, in `pvpc` mode, the `Current Indexed Price`).
- Toggle the optional **Show Reference Price** setting in **Configure** to expose the mode-dependent reference sensor.
- Choose disabled, hourly or every minute (default) for Next Price In, Next Best In, Next Period In and Next Power Period In. Countdowns use elapsed time across clock changes and round up to the selected precision. Enabling updates preserves manual registry disables.
- Holiday source can be set in **Configure**:
  - `csv` (default) uses the current national calendar and falls back to the offline calendar during outages and for next-year lookups.
  - `python-holidays` (uses the Holidays python library).
- Without a future candidate, Next Best sensors show Unknown. Missing current prices make dependent sensors Unavailable.
- The coordinator checks prices every 30 minutes and reuses complete local days. The first scheduled check from 20:20 Madrid time requests tomorrow's prices if available.
- Use **Configure → Replace API token** to rotate an existing token. Disabling private access stops private requests. Re-enabling may require the token again.
- The old "PVPC" sensor is now "Current Price" and keeps the remaining attributes that are not exposed as separate sensors.
- Private access is optional and disabled by default. Enable it in **Configure** with an ESIOS API token to use Injection Price, optional Reference Price, MAG tax, OMIE Price, the forecast action and optional forecast sensors.
- Recorder exclusions are configured in `configuration.yaml` (not from the integration), for example:

```yaml
recorder:
  exclude:
    entities:
      - sensor.esios_next_price_in
      - sensor.esios_next_best_in
      - sensor.esios_next_period_in
      - sensor.esios_next_power_period_in
```

---

## Notes

- The popular `danimart1991/pvpc-hourly-pricing-card` does not work with this integration, but there is a compatible fork available [here](https://github.com/privatecoder/pvpc-hourly-pricing-card).
- There is also an open issue requesting the original maintainer to merge these compatibility changes upstream.

---

## API endpoints

- Public (no token, PVPC only): `https://api.esios.ree.es/archives/70/download_json?locale=es&date=YYYY-MM-DD`
- Token-based: `https://api.esios.ree.es/indicators/{indicator_id}?start_date=YYYY-MM-DDT00:00&end_date=YYYY-MM-DDT23:59`
  - Indicators fetched with a token:
    - `1001` (PVPC)
    - `1739` (Injection)
    - `1900` (MAG tax)
    - `10211` (OMIE Price)
    - `2108` (Market Adjustment for an indexed Current Price or a visible indexed Reference Price)
  - Price requests use the `x-api-key` and `Authorization` headers. Forecast requests use `x-api-key`.

## Mainland forecast sensors

Starting with 2.5.0, each private tariff entry offers four sensors, all disabled
by default. To enable one, open **Settings → Devices & services → Entities**,
filter by the PVPC Next integration and include disabled entities. Select a
forecast sensor, open its settings and enable it. Home Assistant assigns the
entity ID. Enable just the values you need on one tariff.

Since 2.5.1 the default sensor names are in English across all languages.
Upgrading from 2.5.0 preserves existing entity IDs and custom names.

| Sensor | Current forecast hour (MW) |
| --- | --- |
| Mainland Demand Forecast | Total electricity demand |
| Mainland Wind Forecast | Wind generation |
| Mainland Solar Forecast | Photovoltaic generation |
| Mainland Residual Load Forecast | Demand minus wind and solar, which can be negative |

These are day-ahead forecasts for mainland Spain, including when the configured
tariff covers another region. They represent average power for the current
hour in **Europe/Madrid**. A zero is a valid forecast. Missing or incomplete
days and 23- or 25-hour clock-change days yield **Unavailable** for all four.
Residual load works even when the other three sensors are disabled.

Enabled sensors and the action share one in-memory cache across tariffs.
At startup and on the hour, sensors use today's cached values. If a regular
day is missing, they request the three indicators together in one update
cycle. Hourly cache misses are staggered by up to 30 seconds. A failed
update gets one additional check after about five minutes, subject to provider
backoff. A missing tomorrow alone never triggers a sensor request. An action
call can update or invalidate today's values before the next hour.

Disabling the last forecast sensor stops scheduled forecast work. Price polling
is independent. For a full time series use the action below. The sensors store
only the current hour and do not attach forecast arrays to their states.

The cache belongs to the selected private connection. Reloading or removing
that entry invalidates its forecasts even if another tariff uses the same
token. Enabled sensors can then request fresh data through the selected
connection.

## Mainland forecast action

Call `pvpc_next.get_residual_forecast` without parameters and capture the response.
It reuses a loaded entry with private access enabled, preferring the mainland
tariff and breaking ties by entry ID. It works with all forecast sensors disabled.

```yaml
- action: pvpc_next.get_residual_forecast
  response_variable: forecast
```

Schema 1 always includes `schema: 1`, `timezone: Europe/Madrid`, `unit: MW`
and a `days` mapping keyed by Madrid date (`YYYY-MM-DD`). Each available day
contains all three mainland series (region 8741).

| Key | ESIOS indicator | Meaning |
| --- | --- | --- |
| `demand_mw` | 1775 | Day-ahead demand |
| `wind_mw` | 1777 | Day-ahead wind output |
| `solar_mw` | 1779 | Day-ahead photovoltaic output |

Each list has 24 hourly mean values, from 00:00 through 23:00. An hourly
energy value in MWh is numerically equal to the mean MW over that hour.
Subtract wind and solar from demand at the same index to obtain residual load.

Today and tomorrow can appear independently. A missing day is unknown, never
zero. Days with clock changes, incomplete series or invalid readings are
omitted. Without an eligible entry the action returns empty `days`.
Optional `checks` maps indicator IDs as strings to diagnostic fields such as
`verdict`, `status`, `row_count`, `step_minutes`, `geo_ids` and `unit`.
Checks describe the latest attempt, which may have failed while valid data
from an earlier request remains cached.

Concurrent callers share the fetch. Complete days are cached in memory.
After midnight a valid next-day forecast becomes today's forecast. Missing
data can be retried on demand after five minutes. HTTP 401/403 clears
cached values and pauses that credential for an hour. HTTP 429 honors
`Retry-After` within five minutes to 30 days. Changing access invalidates
the data cache. The action returns neither credentials nor raw errors.

---

## Languages

- English
- Spanish
- Catalan
- German

---

## Installation (HACS)

> Not available in the default HACS store — add it as a **custom repository** (steps below). A `hacs.json` is included so HACS can install the tagged and pre-release versions.

1. Open **HACS -> Integrations** in Home Assistant.
2. Click the menu (...) -> **Custom repositories**.
3. Add this repository:
   - **URL:** `https://github.com/privatecoder/ha-pvpc-next`
   - **Category:** `Integration`
4. Search for **PVPC Next** and click **Install**.
5. Restart Home Assistant.
6. Add the integration via **Settings -> Devices & Integrations**.

---

## Development

Use a fresh Python 3.14 virtual environment from this repository. The following
combination runs the offline tests against Home Assistant Core 2026.10.4.

```bash
python -m pip install pytest-homeassistant-custom-component==0.13.375 habluetooth==7.1.2 'holidays>=0.89'
python -m pytest --disable-socket --allow-unix-socket tests
```

The Bluetooth pin matches that Core version's test fixtures. To compare the
bundled modules with adjacent `aiopvpc` and `spanish-pvpc-holidays` checkouts,
run `python script/check_vendor.py`. The check excludes CLI modules and
normalizes the embedded client's relative imports. Neither checkout is
required for installation through HACS.

## License

MIT License. See the [LICENSE](LICENSE) file.
