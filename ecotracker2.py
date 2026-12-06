import os
import sys
import sqlite3
from pathlib import Path
from datetime import date, datetime

from django.conf import settings

BASE_DIR = Path(__file__).resolve().parent
DATABASE = BASE_DIR / "ecotrack_django.db"

# Minimal Django configuration so this project can run from one Python file.
if not settings.configured:
    settings.configure(
        DEBUG=True,
        SECRET_KEY="ecotrack-local-development-key",
        ALLOWED_HOSTS=["127.0.0.1", "localhost"],
        ROOT_URLCONF=__name__,
        MIDDLEWARE=[],
        INSTALLED_APPS=[],
        TEMPLATES=[{
            "BACKEND": "django.template.backends.django.DjangoTemplates",
            "APP_DIRS": False,
            "OPTIONS": {},
        }],
        USE_TZ=False,
    )

import django
django.setup()

from django.http import HttpResponse, HttpResponseRedirect
from django.urls import path
from django.views.decorators.csrf import csrf_exempt
from django.template import Engine, Context


FACTORS = {
    "car": 0.192, "bike": 0.103, "bus": 0.105,
    "train": 0.041, "air": 0.255,
    "electricity": 0.82, "lpg": 3.0, "other_energy": 0.25,
    "general_waste": 0.45, "plastic": 2.5, "paper": 0.9,
    "organic": 0.2, "recycled": 0.7,
}

LABELS = {
    "car": "Car travel (km)", "bike": "Bike travel (km)",
    "bus": "Bus travel (km)", "train": "Train travel (km)",
    "air": "Air travel (km)", "electricity": "Electricity (kWh)",
    "lpg": "LPG (kg)", "other_energy": "Other energy (kWh equivalent)",
    "general_waste": "General waste (kg)", "plastic": "Plastic waste (kg)",
    "paper": "Paper waste (kg)", "recycled": "Recycled waste (kg)",
    "organic": "Organic waste (kg)",
}
FIELDS = list(FACTORS.keys())


def connect_db():
    db = sqlite3.connect(DATABASE)
    db.row_factory = sqlite3.Row
    return db


def create_database():
    with connect_db() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                period TEXT NOT NULL,
                transport REAL NOT NULL,
                energy REAL NOT NULL,
                waste REAL NOT NULL,
                total REAL NOT NULL,
                details TEXT NOT NULL
            )
        """)
        db.commit()


def calculate(data):
    values = {}
    for field in FIELDS:
        try:
            value = float(data.get(field, 0) or 0)
        except (ValueError, TypeError):
            raise ValueError(LABELS[field] + " must be a number.")
        if value < 0 or value > 1_000_000:
            raise ValueError(LABELS[field] + " has an invalid value.")
        values[field] = value

    transport = sum(values[k] * FACTORS[k]
                    for k in ["car", "bike", "bus", "train", "air"])
    energy = sum(values[k] * FACTORS[k]
                 for k in ["electricity", "lpg", "other_energy"])
    waste_before_recycling = sum(
        values[k] * FACTORS[k]
        for k in ["general_waste", "plastic", "paper", "organic"]
    )
    recycling_impact = values["recycled"] * FACTORS["recycled"]
    waste = max(0, waste_before_recycling - recycling_impact)

    return {
        "transport": round(transport, 2),
        "energy": round(energy, 2),
        "waste": round(waste, 2),
        "recycling_impact": round(recycling_impact, 2),
        "total": round(transport + energy + waste, 2),
        "values": values,
    }


def save_record(result, period):
    with connect_db() as db:
        db.execute("""
            INSERT INTO records
            (created_at, period, transport, energy, waste, total, details)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            datetime.now().strftime("%Y-%m-%d %H:%M"),
            period, result["transport"], result["energy"],
            result["waste"], result["total"], ";".join(f"{key}={value}" for key, value in result["values"].items())
        ))
        db.commit()


def get_history():
    with connect_db() as db:
        rows = db.execute(
            "SELECT * FROM records ORDER BY id DESC LIMIT 100"
        ).fetchall()
    return [dict(row) for row in rows]


def get_chart_data():
    with connect_db() as db:
        monthly_rows = db.execute("""
            SELECT period, AVG(total) AS total
            FROM records GROUP BY period ORDER BY period
        """).fetchall()
        yearly_rows = db.execute("""
            SELECT substr(period, 1, 4) AS year, AVG(total) AS total
            FROM records GROUP BY year ORDER BY year
        """).fetchall()
        latest = db.execute(
            "SELECT * FROM records ORDER BY id DESC LIMIT 1"
        ).fetchone()

        previous_total = None
        if latest:
            previous_period = db.execute(
                "SELECT strftime('%Y-%m', date(? || '-01', '-1 month'))",
                (latest["period"],)
            ).fetchone()[0]
            previous_row = db.execute(
                "SELECT AVG(total) AS total FROM records WHERE period = ?",
                (previous_period,)
            ).fetchone()
            if previous_row:
                previous_total = previous_row["total"]

    return {
        "monthly": [{"label": r["period"], "value": round(r["total"], 2)}
                    for r in monthly_rows],
        "yearly": [{"label": r["year"], "value": round(r["total"], 2)}
                   for r in yearly_rows],
        "latest": dict(latest) if latest else None,
        "previous": previous_total,
    }


HTML = r"""
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>EcoTrack | Carbon Footprint Analyser</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#f3f7f4;color:#183529;font-family:Arial,sans-serif}
header{background:#103c2b;color:white;padding:22px 6%;display:flex;
justify-content:space-between;align-items:center;flex-wrap:wrap;gap:15px}
.brand{font-size:25px;font-weight:bold}
nav{display:flex;gap:15px;flex-wrap:wrap}
nav a{color:white;text-decoration:none;font-size:14px}
nav a:hover{color:#65d99b}
main{max-width:1200px;margin:35px auto;padding:0 20px}
h1{font-size:30px}h2{margin-top:35px}
.subtitle,.small{color:#75877c}
.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:16px}
.card{background:white;border-radius:15px;padding:22px;margin-bottom:18px;
box-shadow:0 4px 16px #00000008}
.metric{font-size:27px;font-weight:bold;color:#168653;margin-top:12px}
.formgrid{display:grid;grid-template-columns:repeat(3,1fr);gap:15px}
label{display:block;margin-bottom:7px;font-size:13px;color:#607368}
input{width:100%;padding:12px;border:1px solid #d9e6dd;border-radius:8px;font-size:14px}
input:focus{outline:2px solid #9bdab5;border-color:#168653}
button,.button{display:inline-block;padding:12px 18px;border:0;border-radius:8px;
cursor:pointer;font-weight:bold;margin:5px 5px 5px 0;text-decoration:none;font-size:14px}
.primary{background:#168653;color:white}.secondary{background:#e5f4e9;color:#176b45}
.danger{background:#ffe9e6;color:#a33c32}
.charts{display:grid;grid-template-columns:1fr 1fr;gap:18px}
.chart-card{min-height:260px}
.bar-row{display:grid;grid-template-columns:90px 1fr 65px;align-items:center;
gap:10px;margin:17px 0;font-size:13px}
.bar-track{background:#e9f0eb;height:17px;border-radius:20px;overflow:hidden}
.bar-fill{height:100%;min-width:2px;background:#168653;border-radius:20px}
.pie-wrap{display:flex;align-items:center;justify-content:center;flex-wrap:wrap;gap:28px;padding:20px 0}
.pie{width:190px;height:190px;border-radius:50%;flex-shrink:0;border:1px solid #edf2ee}
.legend{font-size:14px;line-height:2}
.dot{display:inline-block;width:11px;height:11px;border-radius:50%;margin-right:8px}
.tip{background:#eaf6ed;border-radius:10px;padding:15px;margin-bottom:12px;line-height:1.5}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{padding:12px;border-bottom:1px solid #e5eee8;text-align:left}
.notice{padding:13px;margin:12px 0;border-radius:8px;line-height:1.5;background:#eaf6ed;color:#176b45}
.error{background:#ffe9e6;color:#a33c32}
.empty{color:#819087;padding:18px 0}
footer{text-align:center;padding:30px;color:#809087}
@media(max-width:850px){.grid{grid-template-columns:repeat(2,1fr)}
.formgrid{grid-template-columns:repeat(2,1fr)}.charts{grid-template-columns:1fr}}
@media(max-width:550px){.grid,.formgrid{grid-template-columns:1fr}
header{flex-direction:column;align-items:flex-start}h1{font-size:25px}}
</style>
</head>
<body>
<header>
 <div class="brand">EcoTrack</div>
 <nav>
  <a href="#dashboard">Dashboard</a><a href="#calculator">Calculator</a>
  <a href="#analytics">Analytics</a><a href="#insights">Insights</a>
  <a href="#history">History</a>
 </nav>
</header>
<main>
<section id="dashboard">
<h1>Carbon Footprint Dashboard</h1>
<p class="subtitle">Track your emissions and build a sustainable lifestyle.</p>
<div class="grid">
 <div class="card"><div class="small">Total Emissions</div><div class="metric">{{ latest.total|default:0 }}</div><div class="small">kg CO2e</div></div>
 <div class="card"><div class="small">Transport Emissions</div><div class="metric">{{ latest.transport|default:0 }}</div><div class="small">kg CO2e</div></div>
 <div class="card"><div class="small">Energy Emissions</div><div class="metric">{{ latest.energy|default:0 }}</div><div class="small">kg CO2e</div></div>
 <div class="card"><div class="small">Waste Emissions</div><div class="metric">{{ latest.waste|default:0 }}</div><div class="small">kg CO2e</div></div>
</div>
</section>

<section id="calculator">
<h2>Monthly Carbon Calculator</h2>
<div class="card">
<form action="/calculate/" method="post">
<h3>Transport (Kilometres)</h3><div class="formgrid">
<div><label>Car travel (km)</label><input name="car" type="number" min="0" max="1000000" step="any" value="0" required></div>
<div><label>Bike travel (km)</label><input name="bike" type="number" min="0" max="1000000" step="any" value="0" required></div>
<div><label>Bus travel (km)</label><input name="bus" type="number" min="0" max="1000000" step="any" value="0" required></div>
<div><label>Train travel (km)</label><input name="train" type="number" min="0" max="1000000" step="any" value="0" required></div>
<div><label>Air travel (km)</label><input name="air" type="number" min="0" max="1000000" step="any" value="0" required></div>
</div><hr><h3>Energy</h3><div class="formgrid">
<div><label>Electricity (kWh)</label><input name="electricity" type="number" min="0" max="1000000" step="any" value="0" required></div>
<div><label>LPG (kg)</label><input name="lpg" type="number" min="0" max="1000000" step="any" value="0" required></div>
<div><label>Other energy (kWh equivalent)</label><input name="other_energy" type="number" min="0" max="1000000" step="any" value="0" required></div>
</div><hr><h3>Waste (kg)</h3><div class="formgrid">
<div><label>General waste</label><input name="general_waste" type="number" min="0" max="1000000" step="any" value="0" required></div>
<div><label>Plastic waste</label><input name="plastic" type="number" min="0" max="1000000" step="any" value="0" required></div>
<div><label>Paper waste</label><input name="paper" type="number" min="0" max="1000000" step="any" value="0" required></div>
<div><label>Recycled waste</label><input name="recycled" type="number" min="0" max="1000000" step="any" value="0" required></div>
<div><label>Organic waste</label><input name="organic" type="number" min="0" max="1000000" step="any" value="0" required></div>
<div><label>Month</label><input name="period" type="month" value="{{ current_month }}" required></div>
</div><br><button class="primary" type="submit">Calculate &amp; Save</button>
<a class="button secondary" href="/">Clear</a>
</form>
<form action="/demo/" method="post" style="display:inline-block"><button class="secondary">Demo Data</button></form>
<form action="/reset/" method="post" style="display:inline-block"><button class="danger">Reset History</button></form>
{% if message %}<div class="notice {% if error %}error{% endif %}">{{ message }}</div>{% endif %}
{% if result %}<div class="notice"><strong>Latest calculation:</strong>
Total: {{ result.total }} kg CO2e | Transport: {{ result.transport }} |
Energy: {{ result.energy }} | Waste: {{ result.waste }}</div>{% endif %}
</div></section>

<section id="analytics"><h2>Carbon Analytics</h2><div class="charts">
<div class="card chart-card"><h3>Monthly Footprint</h3>
{% if monthly %}{% for item in monthly %}<div class="bar-row">
<span>{{ item.label }}</span><div class="bar-track"><div class="bar-fill" style="width:{{ item.width }}%"></div></div>
<strong>{{ item.value }}</strong></div>{% endfor %}
<p class="small">Average emissions per saved month (kg CO2e).</p>
{% else %}<p class="empty">No monthly records yet. Save a calculation or add demo data.</p>{% endif %}
</div>
<div class="card chart-card"><h3>Emission Contribution</h3>
{% if latest %}<div class="pie-wrap"><div class="pie" style="background:{{ pie_style }}"></div>
<div class="legend"><div><span class="dot" style="background:#168653"></span>Transport: {{ latest.transport }}</div>
<div><span class="dot" style="background:#83c9a0"></span>Energy: {{ latest.energy }}</div>
<div><span class="dot" style="background:#e2b45b"></span>Waste: {{ latest.waste }}</div>
<strong>Total: {{ latest.total }} kg CO2e</strong></div></div>
{% else %}<p class="empty">Save a calculation to display the pie chart.</p>{% endif %}
</div>
<div class="card chart-card" style="grid-column:1/-1"><h3>Yearly Footprint</h3>
{% if yearly %}{% for item in yearly %}<div class="bar-row">
<span>{{ item.label }}</span><div class="bar-track"><div class="bar-fill" style="width:{{ item.width }}%"></div></div>
<strong>{{ item.value }}</strong></div>{% endfor %}
<p class="small">Average monthly emissions within each year (kg CO2e).</p>
{% else %}<p class="empty">No yearly records yet. Save a calculation or add demo data.</p>{% endif %}
</div></div></section>

<section id="insights"><h2>Insights &amp; Recommendations</h2><div class="card">
{% if latest %}
<div class="tip"><strong>Highest emission category:</strong> {{ highest_category }} ({{ highest_value }} kg CO2e)</div>
<div class="tip"><strong>Monthly progress:</strong> {{ progress }}</div>
<div class="tip"><strong>Transport:</strong> Combine journeys and consider public transport for suitable trips.</div>
<div class="tip"><strong>Energy:</strong> Switch off unused appliances and use energy-efficient lighting.</div>
<div class="tip"><strong>Waste:</strong> Separate recyclable materials and compost suitable organic waste.</div>
{% else %}<p class="empty">Save a calculation to see your insights.</p>{% endif %}
</div></section>

<section id="history"><h2>Previous Records</h2><div class="card" style="overflow-x:auto">
<table><thead><tr><th>Date</th><th>Month</th><th>Transport</th><th>Energy</th><th>Waste</th><th>Total</th></tr></thead>
<tbody>{% for record in history %}<tr><td>{{ record.created_at }}</td><td>{{ record.period }}</td>
<td>{{ record.transport }}</td><td>{{ record.energy }}</td><td>{{ record.waste }}</td><td><strong>{{ record.total }}</strong></td></tr>
{% empty %}<tr><td colspan="6">No records yet.</td></tr>{% endfor %}</tbody></table>
</div></section>
</main>
<footer>EcoTrack | Carbon Footprint Analyser<br>Educational carbon estimates, not official carbon accounting.</footer>
</body></html>
"""


def build_page(message=None, error=False, result=None, status=200):
    charts = get_chart_data()
    latest = charts["latest"]
    monthly, yearly = charts["monthly"], charts["yearly"]

    monthly_max = max((x["value"] for x in monthly), default=0)
    yearly_max = max((x["value"] for x in yearly), default=0)
    for item in monthly:
        item["width"] = round(item["value"] / monthly_max * 100, 1) if monthly_max else 0
    for item in yearly:
        item["width"] = round(item["value"] / yearly_max * 100, 1) if yearly_max else 0

    pie_style = "conic-gradient(#168653 0% 0%, #83c9a0 0% 0%, #e2b45b 0% 0%)"
    highest_category, highest_value = "", 0
    progress = "No previous-month data available."

    if latest:
        parts = [
            ("Transport", latest["transport"]),
            ("Energy", latest["energy"]),
            ("Waste", latest["waste"]),
        ]
        total = latest["total"]
        if total > 0:
            first = latest["transport"] / total * 100
            second = first + latest["energy"] / total * 100
            pie_style = (
                "conic-gradient(#168653 0% " + str(round(first, 2)) +
                "%, #83c9a0 " + str(round(first, 2)) + "% " +
                str(round(second, 2)) + "%, #e2b45b " +
                str(round(second, 2)) + "% 100%)"
            )
        highest_category, highest_value = max(parts, key=lambda x: x[1])
        highest_value = round(highest_value, 2)
        if charts["previous"] is not None:
            difference = latest["total"] - charts["previous"]
            if difference > 0:
                progress = f"Emissions increased by {difference:.2f} kg compared with the previous month."
            elif difference < 0:
                progress = f"Emissions decreased by {abs(difference):.2f} kg compared with the previous month."
            else:
                progress = "Emissions are unchanged compared with the previous month."

    context = {
        "latest": latest,
        "history": get_history(),
        "monthly": monthly,
        "yearly": yearly,
        "pie_style": pie_style,
        "highest_category": highest_category,
        "highest_value": highest_value,
        "progress": progress,
        "current_month": date.today().strftime("%Y-%m"),
        "message": message,
        "error": error,
        "result": result,
    }
    template = Engine.get_default().from_string(HTML)
    return HttpResponse(template.render(Context(context)), status=status)


def home(request):
    return build_page()


@csrf_exempt
def calculate_view(request):
    if request.method != "POST":
        return HttpResponseRedirect("/")
    data = request.POST.dict()
    period = data.get("period", "")
    try:
        datetime.strptime(period, "%Y-%m")
        result = calculate(data)
        save_record(result, period)
        return build_page("Your calculation has been saved!", result=result)
    except ValueError as exc:
        return build_page(str(exc), error=True, status=400)


@csrf_exempt
def demo_view(request):
    if request.method != "POST":
        return HttpResponseRedirect("/")
    with connect_db() as db:
        count = db.execute("SELECT COUNT(*) FROM records").fetchone()[0]
    if count:
        return build_page("Demo data is only added to an empty database.")

    today = date.today()
    for offset in range(5, -1, -1):
        month_number = today.month - offset
        year = today.year
        while month_number <= 0:
            month_number += 12
            year -= 1
        demo_values = {
            "car": 180 + offset * 8, "bike": 35, "bus": 75,
            "train": 45, "air": 0, "electricity": 130 + offset * 3,
            "lpg": 4.5, "other_energy": 8, "general_waste": 9,
            "plastic": 2.5, "paper": 3, "recycled": 7 + offset,
            "organic": 5,
        }
        save_record(calculate(demo_values), f"{year:04d}-{month_number:02d}")
    return build_page("Six months of demo records added successfully.")


@csrf_exempt
def reset_view(request):
    if request.method != "POST":
        return HttpResponseRedirect("/")
    with connect_db() as db:
        db.execute("DELETE FROM records")
        db.commit()
    return build_page("All history has been deleted.")


urlpatterns = [
    path("", home, name="home"),
    path("calculate/", calculate_view, name="calculate"),
    path("demo/", demo_view, name="demo"),
    path("reset/", reset_view, name="reset"),
]


if __name__ == "__main__":
    create_database()
    print("\n====================================")
    print("       ECOTRACK DJANGO IS STARTING")
    print("====================================")
    print("Open: http://127.0.0.1:8000")
    print("Keep this Python program running.")
    print("Press Control + C to stop the website.")
    print("====================================\n")
    from django.core.management import execute_from_command_line
    if len(sys.argv) == 1:
        sys.argv.extend(["runserver", "127.0.0.1:8000", "--noreload"])
    execute_from_command_line(sys.argv)
