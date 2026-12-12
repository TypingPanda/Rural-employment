"""Seed a few employers + jobs (run after `docker compose up -d`): python -m scripts.seed
Deck week 1: seed data. F2 will extend this with the labelled real/fake listings."""
from sqlalchemy import text
from app.database.connection import engine

EMPLOYERS = [("Sri Murugan Electricals", "9000000001", "iti_vouched", 80),
             ("Hosur Auto Works", "9000000002", "otp_verified", 65),
             ("QuickEarn Jobs", None, "unverified", 20)]
JOBS = [  # employer idx, title, description, district, salary, exp, skills
    (0, "Wiring technician", "House and shop wiring, panel work.", "Hosur", 16500, 2, ["wiring", "electrician"]),
    (0, "Panel assistant", "Assist on control panel assembly.", "Krishnagiri", 15000, 1, ["panel", "electrician"]),
    (1, "Maintenance helper", "General workshop maintenance.", "Hosur", 14000, 0, ["maintenance"]),
    (1, "Two-wheeler mechanic", "Service and repair of bikes.", "Hosur", 17000, 2, ["mechanic"]),
    (1, "Delivery driver", "Local parts delivery, own licence needed.", "Hosur", 15500, 1, ["driving", "delivery"]),
    (2, "Data entry at home", "Earn Rs 80000 per month. No experience. Pay 3000 registration fee before joining.",
     "Hosur", 80000, 0, []),
]

with engine.begin() as c:
    ids = [c.execute(text("INSERT INTO employers (name,phone,verification_status,trust_score) "
                          "VALUES (:n,:p,:v,:t) RETURNING employer_id"),
                     {"n": n, "p": p, "v": v, "t": t}).scalar_one() for n, p, v, t in EMPLOYERS]
    for e, title, desc, dist, sal, exp, sk in JOBS:
        c.execute(text("INSERT INTO jobs (employer_id,title,description,district,salary,experience_required,"
                       "skills_required,status) VALUES (:e,:t,:d,:di,:s,:x,:sk,:st)"),
                  {"e": ids[e], "t": title, "d": desc, "di": dist, "s": sal, "x": exp, "sk": sk,
                   "st": "held" if e == 2 else "live"})
print("Seeded.")
