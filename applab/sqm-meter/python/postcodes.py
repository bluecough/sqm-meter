"""Postcode -> place and coordinates for the backup location, through zippopotam.us (free, no key).

zippopotam.us covers the countries below. Some only know part of the postcode: the outward
code in Great Britain, Guernsey, Jersey and the Isle of Man (SW1A of SW1A 1AA), the first three
characters in Canada (M5V of M5V 3L9) and the four digits in the Netherlands (1012 of
1012 AB); normalize() trims a full code to that part. index.html has the same table.
"""
import json, re, urllib.error, urllib.request

# code: (name, example the service accepts, what to type when it isn't the whole postcode)
COUNTRIES = {
    "US": ("United States", "10001", None),
    "AD": ("Andorra", "AD100", None), "AR": ("Argentina", "1601", "the 4 digits"),
    "AS": ("American Samoa", "96799", None), "AT": ("Austria", "1010", None),
    "AU": ("Australia", "2000", None), "BD": ("Bangladesh", "1000", None),
    "BE": ("Belgium", "1000", None), "BG": ("Bulgaria", "1000", None),
    "BR": ("Brazil", "01000-000", None), "CA": ("Canada", "M5V", "the first 3 characters"),
    "CH": ("Switzerland", "8001", None), "CZ": ("Czech Republic", "100 00", None),
    "DE": ("Germany", "10115", None), "DK": ("Denmark", "1050", None),
    "DO": ("Dominican Republic", "10101", None), "ES": ("Spain", "28001", None),
    "FI": ("Finland", "00100", None), "FO": ("Faroe Islands", "100", None),
    "FR": ("France", "75001", None), "GB": ("United Kingdom", "SW1A", "the first half (outward code)"),
    "GF": ("French Guiana", "97300", None), "GG": ("Guernsey", "GY1", "the first half (outward code)"),
    "GL": ("Greenland", "3900", None), "GP": ("Guadeloupe", "97100", None),
    "GT": ("Guatemala", "01001", None), "GU": ("Guam", "96910", None),
    "HR": ("Croatia", "10000", None), "HU": ("Hungary", "1011", None),
    "IM": ("Isle of Man", "IM1", "the first half (outward code)"), "IN": ("India", "110001", None),
    "IS": ("Iceland", "101", None), "IT": ("Italy", "00118", None),
    "JE": ("Jersey", "JE2", "the first half (outward code)"), "JP": ("Japan", "100-0001", None),
    "LI": ("Liechtenstein", "9490", None), "LK": ("Sri Lanka", "00100", None),
    "LT": ("Lithuania", "01001", None), "LU": ("Luxembourg", "L-1009", None),
    "MC": ("Monaco", "98000", None), "MD": ("Moldova", "MD-2001", None),
    "MH": ("Marshall Islands", "96960", None), "MK": ("North Macedonia", "1000", None),
    "MP": ("Northern Mariana Islands", "96950", None), "MQ": ("Martinique", "97200", None),
    "MX": ("Mexico", "06000", None), "MY": ("Malaysia", "50000", None),
    "NL": ("Netherlands", "1012", "the 4 digits"), "NO": ("Norway", "0150", None),
    "NZ": ("New Zealand", "6011", None), "PH": ("Philippines", "1000", None),
    "PK": ("Pakistan", "44000", None), "PL": ("Poland", "00-001", None),
    "PM": ("Saint Pierre and Miquelon", "97500", None), "PR": ("Puerto Rico", "00901", None),
    "PT": ("Portugal", "1000-001", None), "RE": ("Réunion", "97400", None),
    "RU": ("Russia", "101000", None), "SE": ("Sweden", "111 20", None),
    "SI": ("Slovenia", "1000", None), "SJ": ("Svalbard and Jan Mayen", "9170", None),
    "SK": ("Slovakia", "811 01", None), "SM": ("San Marino", "47890", None),
    "TH": ("Thailand", "10100", None), "TR": ("Turkey", "06420", None),
    "VA": ("Vatican City", "00120", None), "VI": ("US Virgin Islands", "00802", None),
    "YT": ("Mayotte", "97600", None), "ZA": ("South Africa", "0002", None),
}
OUTWARD = {"GB", "GG", "IM", "JE"}


def label(country):
    """What a postcode is called there: 'ZIP code' in the US and its territories, else 'postcode'."""
    return "ZIP code" if (country or "US") in ("US", "AS", "GU", "MH", "MP", "PR", "VI") else "postcode"


def normalize(country, code):
    """The part of a postcode that zippopotam.us looks up, in its format."""
    c = (country or "US").upper()
    z = re.sub(r"\s+", " ", str(code or "").strip().upper())
    digits = re.sub(r"\D", "", z)
    if c in OUTWARD:
        z = z.split(" ")[0] if " " in z else (z[:-3] if len(z) > 4 else z)
    elif c == "CA":
        z = z.replace(" ", "")[:3]
    elif c == "NL":
        z = digits[:4]
    elif c in ("US", "PR", "VI", "GU", "AS", "MP", "MH"):
        z = digits[:5]
    elif c in ("CZ", "SK", "SE") and len(digits) == 5:
        z = f"{digits[:3]} {digits[3:]}"
    elif c == "PL" and len(digits) == 5:
        z = f"{digits[:2]}-{digits[2:]}"
    elif c == "PT" and len(digits) == 7:
        z = f"{digits[:4]}-{digits[4:]}"
    elif c == "JP" and len(digits) == 7:
        z = f"{digits[:3]}-{digits[3:]}"
    elif c == "BR" and len(digits) == 8:
        z = f"{digits[:5]}-{digits[5:]}"
    elif c in ("LU", "MD") and z.isdigit():
        z = f"{'L' if c == 'LU' else 'MD'}-{z}"
    elif c == "AD" and z.isdigit():
        z = f"AD{z}"
    return z


def lookup(country, code):
    """{"zip", "country", "place", "lat", "lon"} for a postcode; ValueError when it can't."""
    c = (country or "US").upper()
    if c not in COUNTRIES:
        raise ValueError("that country isn't covered by the postcode lookup: enter latitude and longitude instead")
    z = normalize(c, code)
    name = label(c)
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9 -]{1,9}", z):
        raise ValueError(f"enter a {name} for {COUNTRIES[c][0]}, e.g. {COUNTRIES[c][1]}")
    last = None
    for base in ("https://api.zippopotam.us", "http://api.zippopotam.us"):
        url = f"{base}/{c.lower()}/{urllib.request.quote(z)}"
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "sqm-meter"}),
                                        timeout=6) as r:
                d = json.load(r)
            return from_reply(c, z, d)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise ValueError(f"{name} {z} not found in {COUNTRIES[c][0]}")
            last = e
        except (urllib.error.URLError, OSError, KeyError, IndexError, ValueError) as e:
            last = e
    raise ValueError(f"couldn't look up the {name} ({last}); enter latitude and longitude instead")


def from_reply(country, z, d):
    """A zippopotam.us reply -> the stored location. A partial code (e.g. a GB outward code) covers
    several places: use their average position and name the first one."""
    ps = d["places"]
    lat = sum(float(p["latitude"]) for p in ps) / len(ps)
    lon = sum(float(p["longitude"]) for p in ps) / len(ps)
    p = ps[0]
    region = p.get("state abbreviation") or p.get("state") or ""
    place = p["place name"] + (f", {region}" if region and region != p["place name"] else "")
    return {"zip": z, "country": country, "place": place[:60], "lat": round(lat, 4), "lon": round(lon, 4)}
