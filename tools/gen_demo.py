#!/usr/bin/env python3
# Copyright Tech 4 Fertility
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Writes www_data/script/db/demo.sql: one public demo account a language, 500 days each, no auto increment.

    python3 tools/gen_demo.py > www_data/script/db/demo.sql

The data is made up and seeded (the same file at every run). Days are dated from the day the SQL runs (CURDATE() - k), so that the
hourly reset puts the last day on yesterday. Each account tells one story with three kinds of cycle: the three latest cycles (what a
screen shows without scrolling) are of three different types, the one in progress symptomatic with the temperature (type 1, the account's
method), the one before it symptomatic (type 2), the one before that FertilityCare (type 3); the older cycles keep alternating the same three.

Ids: the first 10000 ids of day_timeline are the demo's (schema.sql starts the counter at 10000). A range of 1000 ids an account, 500 used: the French
account has the days 1-500, the English one 1001-1500; 2001-9999 wait for the demo accounts of other languages. day_description ids are in 1-49 the same way
(schema.sql starts that counter at 50).
"""
import random

DAYS = 500                       # days of each account, ending yesterday
TODAY_ELAPSED = 19               # days of the current cycle already written: past the peak, so that the temperature shift shows
PASSWORD_HASH = "$argon2id$v=19$m=47104,t=4,p=1$YVVFdlVUS1hTVXVZWC95SQ$ZXkJ7fb0EfJg5pMW0kjsf79C1Vp87yWId7qidOEgnV8"   # "demo"
TYPE_SIMPLE, TYPE_TEMPERATURE, TYPE_FC = 2, 1, 3     # nfp_method ids (NFP_METHOD_BY_ID in constants.php)

ACCOUNTS = [
    dict(no=2, language="FR", name="Démo", email="demo.fr@moncycle.app", first_day_id=1, first_description_id=1, seed=20261,
         dry="sec", damp="humide", wet="mouillé", slippery="glissant",
         nothing="rien", brown="brun", pasty="pâteux", sticky="collant", creamy="crémeux", white="blanc", stringy="filant",
         transparent="transparent", stretchy="élastique"),
    dict(no=3, language="EN", name="Demo", email="demo.en@moncycle.app", first_day_id=1001, first_description_id=14, seed=20262,
         dry="dry", damp="damp", wet="wet", slippery="slippery",
         nothing="nothing", brown="brown", pasty="pasty", sticky="sticky", creamy="creamy", white="white", stringy="stringy",
         transparent="transparent", stretchy="stretchy"),
]
SENSATIONS = ["dry", "damp", "wet", "slippery"]                       # description type 2
OBSERVATIONS = ["nothing", "brown", "pasty", "sticky", "creamy", "white", "stringy", "transparent", "stretchy"]   # type 1

# What a user writes on a day, by language. Keys: a place in the story the generator knows.
COMMENTS = {
    "FR": dict(
        start=["Règles arrivées un peu plus tôt que prévu", "Règles arrivées en fin de journée"],
        stress=["Gros stress aujourd'hui", "Grosse semaine au travail"],
        tired=["Nuit courte", "Réveil cette nuit"],
        travel=["En déplacement", "Week-end chez des amis"],
        night=["Réveil cette nuit, courbe moins fiable ce jour-là"],
        late=["Réveil tardif, température prise à 9 h"],
        wine=["Soirée tardive"],
    ),
    "EN": dict(
        start=["Period came a bit earlier than expected", "Period came late in the day"],
        stress=["Big stress today", "Busy week at work"],
        tired=["Short night", "Woke up during the night"],
        travel=["Away on business", "Weekend at friends'"],
        night=["Woke up during the night, reading less reliable that day"],
        late=["Slept in, temperature taken at 9 am"],
        wine=["Late evening"],
    ),
}
CYCLE_COMMENTS = {
    "FR": dict(first="Premier cycle noté dans l'application.",
               fc="Premier cycle FertilityCare, avec l'accompagnement d'une monitrice.",
               temp="Ajout de la température le matin à l'observation de la glaire.",
               back="Retour à la méthode symptomatique simple.",
               long="Voyage de deux semaines: décalage horaire et cycle plus long.",
               short="Cycle plus court que d'habitude, après une période de stress."),
    "EN": dict(first="First cycle recorded in the app.",
               fc="First FertilityCare cycle, with the support of an instructor.",
               temp="Added the morning temperature to the mucus observation.",
               back="Back to the simple symptomatic method.",
               long="Two weeks abroad: jet lag and a longer cycle.",
               short="Shorter than usual, after a stressful period."),
}


def sql(value):
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return repr(value) if isinstance(value, int) else "%.2f" % value
    return "'" + str(value).replace("\\", "\\\\").replace("'", "''") + "'"


def cycle_plan(rng):
    """The lengths of the cycles, oldest first: they add up to DAYS, the last one is the one in progress."""
    while True:
        lengths = [rng.choice([26, 27, 28, 28, 28, 29, 29, 30, 31]) for _ in range(60)]
        total, cycles = 0, []
        for length in lengths:
            if total + length > DAYS - TODAY_ELAPSED:
                break
            cycles.append(length)
            total += length
        rest = DAYS - TODAY_ELAPSED - total
        if 24 <= rest + cycles[-1] <= 34:     # the last finished cycle takes up the rest
            cycles[-1] += rest
            return cycles + [28]   # the current one: its days after today are never written


def kind_of_cycle(index, count):
    """The three latest cycles, the ones a screen shows first, are of three types: the one in progress with the temperature, the one before
    it symptomatic, the one before that FertilityCare. The older ones go on alternating the same way, back in time."""
    return [TYPE_TEMPERATURE, TYPE_SIMPLE, TYPE_FC][(count - 1 - index) % 3]


def make_cycle(rng, kind, length, comments, flags):
    """The days of one cycle: dicts with the columns of day_timeline and the labels, index 0 = first day. Only `elapsed`
    days are kept by the caller for the cycle in progress."""
    menses = rng.choice([4, 5, 5, 6])
    luteal = rng.choice([12, 13, 13, 14])
    peak = length - luteal                                    # day number (1-based) of the last slippery day
    mucus_start = max(menses + 2, peak - rng.choice([4, 5, 5, 6]))
    days = []
    baseline = 36.30 + rng.choice([0, 0.05, 0.10])
    shift = rng.choice([0.30, 0.35, 0.40])
    for n in range(1, length + 1):
        d = dict(stamp="", bleeding=None, brown=None, sensation=None, observation=None, number=None, pain=None, arrow=None,
                 temp=None, time=None, peak=None, intercourse=None, comment=None, labels=[], not_observed=None)
        before_peak = peak - n                                # 0 on the peak day, positive before it
        after_peak = n - peak
        if n <= menses:
            d["stamp"] = "R"
            d["bleeding"] = ["H", "M", "M", "L", "VL", "VL"][n - 1 if n - 1 < 6 else 5]
            d["brown"] = 1 if n == menses else None
            if n == menses:
                d["labels"] = ["brown", "damp"]
                d["sensation"], d["observation"], d["number"] = "2", "B", "X1"
            if n == 1 and rng.random() < 0.6:
                d["pain"] = "AP"
                if rng.random() < 0.5:
                    d["comment"] = rng.choice(comments["start"])
        elif n < mucus_start:
            d["stamp"] = "G"
            d["labels"] = ["nothing", "dry"]
            d["sensation"], d["number"] = "0", rng.choice(["AD", "AD", "X1", "X2"])
        elif before_peak >= 3:
            # the mucus comes: pasty, then creamy
            first = n - mucus_start
            if first == 0 or (first == 1 and rng.random() < 0.5):
                d["labels"] = ["white", "sticky"] if rng.random() < 0.5 else ["white", "pasty"]
                d["sensation"], d["observation"] = "2", "P" if "pasty" in d["labels"] else "G"
                d["labels"].append("damp")
            else:
                d["labels"] = ["white", "creamy", "damp"]
                d["sensation"], d["observation"] = "4", "C"
            d["number"] = rng.choice(["X1", "X2", "X2", "X3"])
            d["stamp"] = "Y"
        elif n <= peak:
            # the fertile mucus: stringy, transparent, slippery; the peak day is the last one
            if n == peak:
                d["labels"] = ["transparent", "stretchy", "slippery"]
                d["sensation"], d["observation"] = rng.choice(["10", "10SL"]), "K,L"
                d["peak"], d["number"] = 1, rng.choice(["X2", "X3", "AD"])
                if flags["pain_side"] and rng.random() < 0.4:
                    d["pain"] = flags["pain_side"].pop()
            else:
                d["labels"] = ["transparent", "stringy", "wet"]
                d["sensation"], d["observation"] = rng.choice(["8", "10"]), "K" if before_peak == 1 else "C,K"
                d["number"] = rng.choice(["X2", "X3"])
            d["stamp"] = "BB"
            if before_peak == 2:
                d["arrow"] = "↑"
        elif after_peak <= 3:
            d["stamp"] = "YBB" if kind == TYPE_FC else "BB"
            d["labels"] = ["white", "pasty", "damp"] if after_peak < 3 else ["white", "sticky", "damp"]
            d["sensation"], d["observation"] = ("8", "C") if after_peak == 1 else ("4", "P")
            d["number"] = rng.choice(["X1", "X2"])
            if after_peak == 1:
                d["arrow"] = "↓"
        else:
            d["stamp"] = "G"
            d["labels"] = ["nothing", "dry"]
            d["sensation"], d["number"] = "0", rng.choice(["AD", "AD", "X1"])
            if n == length and rng.random() < 0.35:        # spotting just before the next period
                d["stamp"] = "R"
                d["bleeding"], d["brown"] = "VL", 1
                d["labels"] = ["brown", "damp"]
                d["sensation"], d["observation"] = "2", "B"
        # temperature: a low phase, then a shift one or two days after the peak that stays up
        if kind == TYPE_TEMPERATURE:
            level = baseline + (shift if after_peak >= 2 else (shift / 2 if after_peak == 1 else 0))
            if n == length and after_peak > 6:
                level -= 0.1                                 # the drop before the period
            temp = level + rng.choice([-0.10, -0.05, -0.05, 0, 0, 0.05, 0.05, 0.10])
            d["temp"] = round(round(temp / 0.05) * 0.05, 2)
            d["time"] = "06:%02d:00" % rng.choice([10, 20, 30, 35, 40, 45, 50])
            if rng.random() < 0.05:
                d["temp"] = None
                d["time"] = None
        # a day on which a note explains a reading
        if kind == TYPE_TEMPERATURE and d["temp"] is not None and n > menses + 2 and n < peak - 3 and flags["night"] and rng.random() < 0.7:
            flags["night"] = False
            d["temp"] = round(d["temp"] + 0.55, 2)
            d["comment"] = rng.choice(comments["night"])
        elif kind == TYPE_TEMPERATURE and d["temp"] is not None and d["comment"] is None and rng.random() < 0.015:
            d["temp"] = round(d["temp"] + 0.10, 2)
            d["time"] = "09:%02d:00" % rng.choice([0, 15, 30])
            d["comment"] = rng.choice(comments["late"])
        elif d["comment"] is None and rng.random() < 0.025:
            d["comment"] = rng.choice(comments[rng.choice(["stress", "tired", "travel", "wine"])])
        # a couple that uses the method: intercourse on infertile days
        if d["stamp"] == "G" and n > menses and rng.random() < 0.22:
            d["intercourse"] = 1
        if d["stamp"] in ("BB", "YBB") and after_peak >= 3 and rng.random() < 0.2:
            d["intercourse"] = 1
        # a day nobody filled in as observed
        if d["stamp"] in ("G",) and d["comment"] is None and d["peak"] is None and rng.random() < 0.015:
            d["not_observed"] = 1
            d["stamp"], d["labels"], d["sensation"], d["observation"], d["number"], d["temp"], d["time"] = "", [], None, None, None, None, None
        # the FertilityCare notation belongs to the FertilityCare cycles, the labels to the others
        if kind == TYPE_FC:
            d["labels"] = []
        else:
            for field in ("bleeding", "brown", "sensation", "observation", "number", "pain", "arrow"):
                d[field] = None
        days.append(d)
    return days


def generate(account):
    rng = random.Random(account["seed"])
    language = account["language"]
    comments = COMMENTS[language]
    cycle_notes = CYCLE_COMMENTS[language]
    lengths = cycle_plan(rng)
    count = len(lengths)
    rows, cycles, links = [], [], []
    description_id = {name: account["first_description_id"] + i for i, name in enumerate(SENSATIONS + OBSERVATIONS)}
    day_number = 0
    previous_kind = None
    long_noted = short_noted = False
    for index, length in enumerate(lengths):
        kind = kind_of_cycle(index, count)
        flags = dict(pain_side=rng.sample(["RAP", "LAP"], 2), night=True)
        days = make_cycle(rng, kind, length, comments, flags)
        if index == count - 1:
            days = days[:TODAY_ELAPSED]
        note = None
        if index == 0:
            note = cycle_notes["first"]
        elif kind != previous_kind and index >= count - 3:
            note = {TYPE_FC: cycle_notes["fc"], TYPE_TEMPERATURE: cycle_notes["temp"], TYPE_SIMPLE: cycle_notes["back"]}[kind]
        elif length >= 31 and not long_noted and index > 3:
            note, long_noted = cycle_notes["long"], True
        elif length <= 26 and not short_noted and index > 3:
            note, short_noted = cycle_notes["short"], True
        previous_kind = kind
        first_of_cycle = account["first_day_id"] + day_number
        cycles.append((first_of_cycle, kind, note, DAYS - day_number))
        for d in days:
            no_day = account["first_day_id"] + day_number
            back = DAYS - day_number                      # the day is CURDATE() - back
            rows.append((no_day, back, d))
            for label in d["labels"]:
                links.append((no_day, description_id[label]))
            day_number += 1
    assert day_number == DAYS, (day_number, DAYS)
    return rows, cycles, links, description_id, previous_kind


def main():
    out = ["-- The public demo accounts, one a language (2 = FR, 3 = EN), made by tools/gen_demo.py: do not edit by hand, run it again.",
           "-- Days are dated from today (the last one is yesterday). 500 days an account, with their ids given, no auto increment:",
           "-- the first 10000 ids of day_timeline are the demo's (a range of 1000 an account, 500 used: French 1-500, English 1001-1500, the rest is free for",
           "-- other languages) and schema.sql starts the counter at 10000. day_description ids 1-49 are the demo's too (counter at 50).",
           "-- The three latest cycles of an account are of three types (in progress: symptomatic with the temperature, before it: symptomatic,",
           "-- before that: FertilityCare), the older ones keep alternating the same three:",
           "-- its cycles have those three types, and the account has the one of the cycle in progress. The password of both is \"demo\".",
           "",
           "SET NAMES utf8mb4;",
           "",
           "DELETE FROM `user_account` WHERE `no_user_account` IN (2, 3);",
           ""]
    accounts_sql, settings_sql, desc_sql, day_sql, cycle_sql, link_sql = [], [], [], [], [], []
    for account in ACCOUNTS:
        rows, cycles, links, description_id, last_kind = generate(account)
        accounts_sql.append("\t(%d,%s,%d,1990,%s,%s,%s,NOW())" % (account["no"], sql(account["name"]), last_kind, sql(account["email"]), sql(PASSWORD_HASH), sql(account["language"])))
        settings_sql.append("\t(%d,'totp_state',0)" % account["no"])
        settings_sql.append("\t(%d,'thermal_average',1)" % account["no"])
        for name, no in description_id.items():
            kind = 2 if name in SENSATIONS else 1
            desc_sql.append("\t(%d,%d,%s,%d,NOW()+INTERVAL-%d DAY)" % (no, account["no"], sql(account[name]), kind, DAYS))
        for no_day, back, d in rows:
            day_sql.append("\t(%d,%d,CURDATE()+INTERVAL-%d DAY,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,NOW()+INTERVAL-%d DAY)" % (
                no_day, account["no"], back, sql(d["not_observed"]), sql(d["bleeding"]), sql(d["brown"]), sql(d["sensation"]),
                sql(d["observation"]), sql(d["number"]), sql(d["pain"]), sql(d["arrow"]), sql(d["stamp"]), sql(d["temp"]),
                sql(d["time"]), sql(d["peak"]), sql(d["intercourse"]), sql(d["comment"]), "NULL", back))
        for no_day, kind, note, back in cycles:
            cycle_sql.append("\t(%d,%d,%d,%s,NOW()+INTERVAL-%d DAY)" % (account["no"], no_day, kind, sql(note), back))
        for no_day, no_description in links:
            link_sql.append("\t(%d,%d)" % (no_day, no_description))

    out.append("INSERT INTO `user_account` (`no_user_account`, `name`, `nfp_method`, `age`, `login_email`, `password`, `language`, `email_verified_at`)\nVALUES")
    out.append(",\n".join(accounts_sql) + ";\n")
    out.append("-- no two-factor authentication on the demo accounts, and the thermal average line drawn on the curves\n"
               "INSERT INTO `user_setting` (`no_user_account`, `name`, `value_int`)\nVALUES")
    out.append(",\n".join(settings_sql) + ";\n")
    out.append("INSERT INTO `day_description` (`no_day_description`, `no_user_account`, `name`, `type`, `last_write_client_UTC`)\nVALUES")
    out.append(",\n".join(desc_sql) + ";\n")
    columns = ("`no_day`, `no_user_account`, `date_obs`, `day_not_observed`, `fc_bleeding`, `fc_bleeding_brown`, `fc_mucus_sensation`, "
               "`fc_mucus_observation`, `fc_number_observations`, `fc_pain`, `fc_arrow`, `stamp`, `temperature`, `time_temp_taken`, "
               "`is_peak`, `intercourse`, `comment`, `counter_start`, `last_write_client_UTC`")
    for i in range(0, len(day_sql), 100):
        out.append("INSERT INTO `day_timeline` (%s)\nVALUES" % columns)
        out.append(",\n".join(day_sql[i:i + 100]) + ";\n")
    out.append("-- The cycles start on these days. No id: real cycles share the counter, and the cycle has no reserved range.\n"
               "INSERT INTO `cycle` (`no_user_account`, `no_day`, `nfp_method`, `comment`, `last_write_client_UTC`)\nVALUES")
    out.append(",\n".join(cycle_sql) + ";\n")
    for i in range(0, len(link_sql), 500):
        out.append("INSERT INTO `link_day_timeline_day_description` (`no_day`, `no_day_description`)\nVALUES")
        out.append(",\n".join(link_sql[i:i + 500]) + ";\n")
    print("\n".join(out), end="")


if __name__ == "__main__":
    main()
