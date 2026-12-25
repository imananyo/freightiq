"""Static reference data: an India-like freight rail network.

Coordinates are approximate city locations. Capacities, corridors and
commodity flows are illustrative modelling assumptions, not operator data.
"""
from __future__ import annotations

# code, name, lat, lon, region, daily capacity (tons), role tags
STATIONS = [
    ("DLI", "Delhi", 28.64, 77.22, "North", 60000, "sink"),
    ("DER", "Dadri ICD", 28.55, 77.55, "North", 55000, "container"),
    ("RE", "Rewari", 28.19, 76.62, "North", 40000, "junction"),
    ("LDH", "Ludhiana", 30.90, 75.85, "North", 38000, "grain"),
    ("UMB", "Ambala", 30.38, 76.78, "North", 30000, "grain"),
    ("AGC", "Agra", 27.18, 78.01, "North", 25000, "junction"),
    ("CNB", "Kanpur", 26.45, 80.33, "North", 45000, "junction"),
    ("LKO", "Lucknow", 26.85, 80.95, "North", 30000, "sink"),
    ("PRYJ", "Prayagraj", 25.44, 81.83, "North", 35000, "junction"),
    ("GKP", "Gorakhpur", 26.76, 83.37, "North", 18000, "sink"),
    ("JP", "Jaipur", 26.92, 75.79, "North", 22000, "cement"),
    ("KOTA", "Kota", 25.18, 75.83, "North", 26000, "cement"),
    ("DDU", "Pt DD Upadhyaya Jn", 25.28, 83.12, "East", 70000, "junction"),
    ("PNBE", "Patna", 25.61, 85.14, "East", 26000, "sink"),
    ("DHN", "Dhanbad", 23.79, 86.43, "East", 65000, "coal"),
    ("ASN", "Asansol", 23.68, 86.98, "East", 50000, "steel"),
    ("HWH", "Howrah", 22.58, 88.34, "East", 48000, "sink"),
    ("HLZ", "Haldia Port", 22.03, 88.06, "East", 42000, "port"),
    ("NJP", "New Jalpaiguri", 26.68, 88.44, "NorthEast", 20000, "junction"),
    ("GHY", "Guwahati", 26.18, 91.75, "NorthEast", 18000, "sink"),
    ("ROU", "Rourkela", 22.26, 84.85, "East", 45000, "ore"),
    ("JSG", "Jharsuguda", 21.86, 84.01, "East", 40000, "coal"),
    ("TLHR", "Talcher", 20.95, 85.23, "East", 52000, "coal"),
    ("BBS", "Bhubaneswar", 20.27, 85.84, "East", 25000, "junction"),
    ("PRDP", "Paradip Port", 20.26, 86.67, "East", 60000, "port"),
    ("VSKP", "Visakhapatnam Port", 17.69, 83.22, "South", 62000, "port"),
    ("BSP", "Bilaspur", 22.08, 82.15, "Central", 48000, "ore"),
    ("KRBA", "Korba", 22.35, 82.68, "Central", 58000, "coal"),
    ("R", "Raipur", 21.25, 81.63, "Central", 40000, "steel"),
    ("NGP", "Nagpur", 21.15, 79.09, "Central", 50000, "junction"),
    ("ET", "Itarsi", 22.61, 77.76, "Central", 42000, "junction"),
    ("BPL", "Bhopal", 23.26, 77.41, "Central", 30000, "sink"),
    ("JHS", "Jhansi", 25.45, 78.57, "Central", 32000, "junction"),
    ("RTM", "Ratlam", 23.33, 75.04, "West", 28000, "junction"),
    ("BSL", "Bhusawal", 21.05, 75.79, "West", 34000, "junction"),
    ("ADI", "Ahmedabad", 23.03, 72.60, "West", 40000, "sink"),
    ("BRC", "Vadodara", 22.31, 73.18, "West", 36000, "junction"),
    ("ST", "Surat", 21.20, 72.84, "West", 28000, "sink"),
    ("GIMB", "Gandhidham (Kandla)", 23.08, 70.13, "West", 50000, "port"),
    ("MUN", "Mundra Port", 22.84, 69.72, "West", 58000, "port"),
    ("JNPT", "JNPT (Nhava Sheva)", 18.95, 72.95, "West", 65000, "port"),
    ("CSMT", "Mumbai", 18.94, 72.83, "West", 35000, "sink"),
    ("PUNE", "Pune", 18.53, 73.87, "West", 30000, "auto"),
    ("SUR", "Solapur", 17.66, 75.91, "South", 24000, "junction"),
    ("SC", "Hyderabad", 17.43, 78.50, "South", 38000, "sink"),
    ("BZA", "Vijayawada", 16.52, 80.62, "South", 46000, "junction"),
    ("GTL", "Guntakal", 15.17, 77.37, "South", 26000, "junction"),
    ("MAS", "Chennai", 13.08, 80.27, "South", 50000, "port"),
    ("SBC", "Bengaluru", 12.97, 77.59, "South", 36000, "auto"),
    ("SA", "Salem", 11.65, 78.16, "South", 24000, "junction"),
    ("ERS", "Kochi", 9.97, 76.28, "South", 26000, "port"),
    ("MAQ", "Mangaluru", 12.87, 74.88, "South", 24000, "port"),
    ("VSG", "Vasco da Gama", 15.40, 73.81, "South", 30000, "ore"),
]

# Corridors are chains of station codes; consecutive pairs become segments.
CORRIDORS = {
    "EDFC": ["LDH", "UMB", "DLI", "DER", "AGC", "CNB", "PRYJ", "DDU", "DHN"],
    "WDFC": ["DER", "RE", "JP", "RTM", "BRC", "ST", "JNPT"],
    "WDFC-Kutch": ["BRC", "ADI", "GIMB", "MUN"],
    "Howrah-Delhi": ["DHN", "ASN", "HWH"],
    "Haldia": ["HWH", "HLZ"],
    "Patna": ["DDU", "PNBE", "NJP", "GHY"],
    "Gorakhpur": ["LKO", "GKP", "PNBE"],
    "Lucknow": ["CNB", "LKO"],
    "Howrah-Mumbai": ["HWH", "ROU", "JSG", "BSP", "R", "NGP", "BSL", "CSMT"],
    "Korba": ["KRBA", "BSP"],
    "Talcher": ["JSG", "TLHR", "BBS", "PRDP"],
    "East Coast": ["HWH", "BBS", "VSKP", "BZA", "MAS"],
    "Grand Trunk": ["DLI", "AGC", "JHS", "BPL", "ET", "NGP", "SC", "BZA"],
    "Kota": ["JP", "KOTA", "RTM"],
    "Kota-Bina": ["KOTA", "JHS"],
    "Itarsi-Bhusawal": ["ET", "BSL"],
    "Mumbai-Pune": ["JNPT", "CSMT", "PUNE", "SUR", "GTL", "SBC"],
    "Hyderabad-Solapur": ["SUR", "SC"],
    "Guntakal": ["GTL", "BZA"],
    "South": ["MAS", "SBC", "SA", "ERS"],
    "Konkan": ["CSMT", "VSG", "MAQ", "ERS"],
    "Goa-Guntakal": ["VSG", "GTL"],
    "Prayagraj-Jhansi": ["PRYJ", "JHS"],
    "Asansol-Rourkela": ["ASN", "ROU"],
    "Bilaspur-Katni": ["BSP", "PRYJ"],
}

# Faster dedicated freight corridors move at higher average speed.
CORRIDOR_SPEED_KMPH = {"EDFC": 48, "WDFC": 50, "WDFC-Kutch": 46}
DEFAULT_SPEED_KMPH = 28

# commodity: (wagon type, mean tons per shipment, value INR/ton, source tags, sink tags, share)
COMMODITIES = {
    "Coal": ("BOXN", 3800, 3500, ["coal"], ["junction", "sink", "port", "steel"], 0.34),
    "Iron Ore": ("BOXN", 3600, 5200, ["ore"], ["port", "steel"], 0.12),
    "Cement": ("BCN", 2600, 6500, ["cement", "junction"], ["sink"], 0.09),
    "Foodgrains": ("BCN", 2500, 24000, ["grain"], ["sink", "junction"], 0.08),
    "Fertilizer": ("BCN", 2400, 18000, ["port"], ["grain", "junction", "sink"], 0.07),
    "Containers": ("BLC", 1800, 90000, ["port", "container"], ["container", "sink", "auto"], 0.16),
    "Steel": ("BOST", 2200, 52000, ["steel"], ["sink", "port", "auto"], 0.07),
    "Petroleum": ("BTPN", 2000, 60000, ["port"], ["sink", "junction"], 0.05),
    "Automobiles": ("BCACBM", 600, 600000, ["auto"], ["port", "sink"], 0.02),
}

# wagon type -> (wagons per rake, payload tons per wagon)
WAGON_TYPES = {
    "BOXN": (58, 66),
    "BCN": (42, 61),
    "BLC": (45, 40),
    "BOST": (42, 55),
    "BTPN": (50, 47),
    "BCACBM": (25, 25),
}

# Monsoon strength by region (multiplies June-September weather severity).
MONSOON = {"North": 0.7, "East": 0.95, "NorthEast": 1.0, "Central": 0.85,
           "West": 1.0, "South": 0.8}
