"""Render three printable editorial cards using Pillow."""
import calendar
from datetime import date, timedelta
from PIL import Image, ImageDraw, ImageFont

PAPER, INK, TEAL, ORANGE = "#F5F1E7", "#193B39", "#127D70", "#B74920"


def font(size, serif=False):
    try:
        return ImageFont.truetype("DejaVuSerif.ttf" if serif else "DejaVuSans.ttf", size)
    except OSError:
        return ImageFont.load_default(size=size)


def fit(draw, label, size, width):
    while len(label) > 1 and draw.textlength(label, font=font(size)) > width:
        label = label[:-2].rstrip() + "…"
    return label


def render(r, s, out):
    def card(title, caption):
        image = Image.new("RGB", (1100, 700), PAPER)
        d = ImageDraw.Draw(image)
        d.text((54, 38), "AWE  /  ANNUAL WORK EXPLORER", font=font(19), fill=TEAL)
        d.text((1045, 38), str(r["year"]), anchor="ra", font=font(19), fill=TEAL)
        d.line((54, 77, 1046, 77), fill=INK, width=2)
        d.text((50, 93), title, font=font(53, True), fill=INK)
        d.text((54, 174), caption, font=font(20), fill=INK)
        d.line((54, 630, 1046, 630), fill=INK)
        footer = s["person"]["display"] + "   /   " + s["timezone"]
        if window := r.get("coverage", {}).get("window"):
            start = date.fromisoformat(window["start"])
            through = date.fromisoformat(window["end"]) - timedelta(days=1)
            if start != date(start.year, 1, 1) or through != date(start.year, 12, 31):
                footer += f"   /   {start:%b} {start.day}–{through:%b} {through.day}"
        d.text((54, 648), fit(d, footer, 18, 780), font=font(18), fill=INK)
        if s.get("demo"):
            d.text((1046, 648), "SAMPLE DATA", anchor="ra", font=font(16), fill=ORANGE)
        elif r.get("coverage", {}).get("partial"):
            d.text((1046, 648), "PARTIAL COVERAGE", anchor="ra", font=font(16), fill=ORANGE)
        return image, d

    img, d = card("The working year", "Code lines added + removed per logged hour, by month")
    rates = [m["rate"] for m in r["months"]]
    maximum = max([v for v in rates if v is not None] + [1])
    for i, v in enumerate(rates):
        x = 56 + 83*i
        h = int(184*(v or 0)/maximum)
        if h:
            d.rectangle((x, 480-h, x+46, 480), fill=ORANGE if i+1 in r["peak_months"] else TEAL)
        d.text((x+23, 474-h), "—" if v is None else f"{v:.1f}", anchor="mb", font=font(16), fill=INK)
        d.text((x+23, 495), calendar.month_abbr[i+1], anchor="ma", font=font(17), fill=INK)
    rate = r["annual_rate"]
    avg = "unavailable" if rate is None else f"{rate:,.1f} lines/h"
    d.text((54, 557), f"Year average  {avg}     /     {r['seconds']/3600:,.1f} h logged", font=font(26), fill=INK)
    peaks = ", ".join(calendar.month_abbr[month] for month in r["peak_months"])
    d.text((54, 594), f"Peak verified month  {peaks or 'unavailable'}", font=font(18), fill=INK)
    img.save(out / "year.png")

    img, d = card("Where the work went", "Leading topics by personal Jira time and authored code churn")
    for x, metric, unit, factor in [(54, "seconds", "h", 3600), (575, "lines", "lines", 1)]:
        ordered = sorted(r["topics"].items(), key=lambda t: (-t[1][metric], t[0]))
        ordered = [(name, counts[metric]/factor) for name, counts in ordered
                   if counts[metric] and name != "Unassigned"]
        d.text((x, 245), "Logged effort" if factor > 1 else "Code changes", font=font(30, True), fill=INK)
        for i, (name, value) in enumerate(ordered[:5]):
            y = 309 + 60*i
            formatted = f"{value:,.1f} h" if factor > 1 else f"{int(value):,} {unit}"
            label_width = 430 - d.textlength(formatted, font=font(19))
            d.text((x, y), fit(d, name, 20, label_width), font=font(20), fill=INK)
            d.text((x+450, y), formatted,
                   anchor="ra", font=font(19), fill=INK)
            d.rectangle((x,y+31,x+max(1,int(450*value/ordered[0][1])),y+38),
                        fill=TEAL if factor > 1 else ORANGE)
        if not ordered:
            d.text((x, 314), "No topic-attributed activity", font=font(20), fill=INK)
    if covered := r.get("topic_coverage"):
        d.text((54, 588), f"Assigned to topics  {covered['seconds']/3600:g} of {r['seconds']/3600:g} h"
               f"   /   {covered['code_lines']:,} of {r['buckets'].get('code', 0):,} code lines", font=font(18), fill=INK)
    img.save(out / "topics.png")

    img, d = card("In pull requests", "Conventional work branches targeting a development branch")
    coverage = r.get("coverage", {})
    closures_known = coverage.get("pr_closures_known", True)
    reviews_known = coverage.get("pr_reviews_known", True)
    review_label = "PRs you commented on" if coverage.get("review_basis") == "comments" else "Others’ PRs reviewed"
    for x, value, label, known in [(54, r["closed"].get("merged",0), "Yours merged", closures_known),
                                  (398, r["closed"].get("declined",0), "Yours declined", closures_known),
                                  (740, len(r["reviewed"]), review_label, reviews_known)]:
        display = str(value) if known else f"{value}+" if value else "—"
        d.text((x, 237), display, font=font(84, True), fill=TEAL)
        d.text((x, 350), label, font=font(23), fill=INK)
    if not (closures_known and reviews_known):
        d.text((54, 389), "Some Bitbucket activity is unavailable", font=font(18), fill=INK)
    d.text((54, 444), "Most directly logged PR effort", font=font(30, True), fill=INK)
    top = r["pr_effort"][:1]
    label = "No PR-specific time recorded"
    if top:
        p = top[0]
        ties = sum(x["seconds"] == p["seconds"] for x in r["pr_effort"]) - 1
        label = f"{p['repo']}  #{p['pr']}    /    {p['seconds']/3600:,.1f} h"
        if ties:
            label += f"   (tied with {ties})"
    d.text((54, 507), fit(d, label, 33, 980), font=font(33), fill=ORANGE)
    if timing := r.get("review", {}).get("timings", {}).get("commented_pr_creation_to_merge"):
        if timing["sample_size"]:
            count, hours = timing["sample_size"], timing["median_seconds"] / 3600
            d.text((54, 580), f"Median creation to merge on commented PRs  {hours:.1f} h  /  n={count}",
                   font=font(20), fill=INK)
    img.save(out / "pull-requests.png")
