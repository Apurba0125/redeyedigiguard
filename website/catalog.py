"""
Fixed option lists used by the website forms.

These must stay in step with the same lists in static/website/js/app.js
(PROPERTY_TYPES, ASSET_TYPES, PAY_TYPES, DELIVERY_SLOTS, DELIVERY_GAP, PLANS).
"""
import math

# Icon names available in the website's icon set (used in admin dropdowns).
ICON_NAMES = [
    "alert", "bank", "bell", "building", "camera", "car", "card", "cart", "chart", "check",
    "clock", "cpu", "eye", "factory", "file", "gem", "hardhat", "health", "home", "key",
    "list", "lock", "mail", "map", "monitor", "moon", "msg", "parking", "pen", "phone",
    "play", "radar", "scan", "school", "search", "send", "shield", "smartphone", "star",
    "store", "temple", "user", "utensils", "wifi", "zap", "ban",
]
ICON_CHOICES = [(name, name) for name in ICON_NAMES]

PROPERTY_TYPES = [
    "Residential Apartment", "Independent House / Bungalow", "Educational Institute",
    "Construction Site", "Retail Shop", "Jewellery / Electronics / Mobile Shop",
    "Supermarket / General Retail", "Industrial / Factory", "Warehouse / Godown", "Office",
    "Parking Area", "Hospital / Clinic", "Religious Centre", "Bank / Financial Institution",
    "Car & Bike Showroom", "Restaurant", "Other",
]

ASSET_TYPES = {
    "A": ("Type A", "Wired IP system", ["IP Camera", "PoE Switch", "External Speaker", "Wire"]),
    # no longer sold; kept so older Subscription forms and their kit recipe are still recognised
    "B": ("Type B", "Wi-Fi system", ["Wi-Fi Camera", "Memory card", "Wire"]),
}
FORM_ASSET_TYPES = ["A"]  # what the Subscription form offers now (its kit and prices: ERP › Stock › Kit recipes)

# The Type A kit and its prices when the kit recipe has no prices yet (the ERP migration writes these).
# item, unit, price per unit (₹, before GST), per (camera / site / group), quantity, cameras per group
DEFAULT_KIT_A = [
    ("IP Camera", "pcs", 6400, "camera", 1, 1),
    ("PoE Switch", "pcs", 1050, "group", 1, 4),
    ("External Speaker", "pcs", 1500, "site", 1, 1),
    ("Wire", "unit", 250, "camera", 1, 1),
]
KIT_MAX_QTY = 500

PAY_TYPES = ["Cash", "UPI", "Bank Transfer"]
ONLINE_PAY_TYPES = {"UPI", "Bank Transfer"}

DELIVERY_SLOTS = [
    "9:00 AM – 12:00 PM",
    "12:00 PM – 3:00 PM",
    "3:00 PM – 6:00 PM",
    "6:00 PM – 8:00 PM",
]
DELIVERY_GAP_DAYS = 15

# Subscription plans: same maths as planTotal() in app.js.
PLANS = {
    "monthly": {"name": "Monthly Plan", "months": 1, "paid": None, "off": 0},
    "quarterly": {"name": "Quarterly Plan", "months": 3, "paid": None, "off": 5},
    "yearly": {"name": "Yearly Plan", "months": 12, "paid": 11, "off": 0},
}

NO_EXECUTIVE = "No executive (applied online)"

ENQUIRY_SOURCES = [
    "Google Search", "Facebook", "Instagram", "YouTube", "WhatsApp", "Friend / Family",
    "Existing Customer", "Newspaper / Flyer / Hoarding", "Other",
]

EXPERIENCE_CHOICES = [("Fresher", "Fresher"), ("Experienced", "Experienced")]

# Distributor application form — minimum qualification is Higher Secondary (Class 12).
# The website reads this list from the page data, so it is defined only here.
EDUCATION_LEVELS = [
    "Higher Secondary (Class 12)", "Diploma (after Class 12)", "Graduate", "Post-graduate",
    "Other higher qualification",
]
MIN_EDUCATION = "Higher Secondary (Class 12)"

# HR Section (employee records)
EMPLOYEE_QUALIFICATIONS = [
    "Below Class 10", "Class 10 (Madhyamik)", "Class 12 (Higher Secondary)", "ITI", "Diploma", "Graduate",
    "Post-graduate", "Other",
]
EMPLOYEE_QUALIFICATION_CHOICES = [(q, q) for q in EMPLOYEE_QUALIFICATIONS]
BLOOD_GROUP_CHOICES = [(g, g) for g in ["A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"]]
POLICE_VERIFICATION_DAYS = 30
POLICE_VERIFICATION_POSTS = ["cctv monitoring"]  # posts (job title contains) where verification is mandatory
EDUCATION_CHOICES = [(e, e) for e in EDUCATION_LEVELS]


def js_round(value):
    """Rounds like JavaScript's Math.round (halves go up)."""
    return int(math.floor(value + 0.5))


def plan_total(plan_key, cameras, rate):
    """Subscription amount in rupees before GST, rounded like JavaScript's Math.round."""
    plan = PLANS[plan_key]
    months = plan["paid"] or plan["months"]
    return js_round(rate * months * cameras * (1 - plan["off"] / 100))


def with_gst(amount, percent):
    """Amount + GST, in whole rupees (same rounding as the website form)."""
    return amount + js_round(amount * percent / 100)


def add_months(day, months):
    """The same day `months` later (31 Jan + 1 month -> 28/29 Feb)."""
    import calendar

    m = day.month - 1 + months
    year, month = day.year + m // 12, m % 12 + 1
    return day.replace(year=year, month=month, day=min(day.day, calendar.monthrange(year, month)[1]))


def plan_months(plan_name):
    """'Quarterly Plan' -> 3. Months one payment covers (1 if the plan is not recognised)."""
    for p in PLANS.values():
        if (plan_name or "").startswith(p["name"]):
            return p["months"]
    return 1
